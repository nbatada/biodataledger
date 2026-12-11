"""Per-step checkpoints and a restore script for a new chat with an empty console."""
import json
import os
from pathlib import Path
import pickle
import tempfile
import types
import uuid

from .core import BundleError, fingerprint, parse_json, require, valid_uuid

KEY = "session_object"
MANIFEST = "checkpoint_manifest"
LOADERS = {"python": "pickle", "r": "rds"}


class _Pickler(pickle.Pickler):
    def persistent_id(self, value):
        owner = value if isinstance(value, (type, types.FunctionType)) else type(value)
        require(getattr(owner, "__module__", None) != "__main__",
                "SESSION_DEFINITION: %s is defined only in this console; move it to a module before checkpointing" % owner.__qualname__)
        return None


def checkpoint(project, step, objects=None, next_task=None, refs=None):
    require(isinstance(step, str) and step.strip(), "step text required")
    try:
        step.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise BundleError("step must be valid UTF-8") from exc
    require(next_task is not None or refs is None, "refs require next_task")
    task = project._next_task_text(next_task, refs) if next_task is not None else project.state["project"]["next_task"]
    objects = {} if objects is None else objects
    require(isinstance(objects, dict) and all(isinstance(name, str) and name.isidentifier() for name in objects),
            "objects must map identifier names to values")
    folder = project.get_output_dir("objects")
    folder.mkdir(parents=True, exist_ok=True)
    latest, kept = _latest(project), []
    payloads = []
    with tempfile.TemporaryDirectory(dir=folder) as scratch:
        for index, (name, value) in enumerate(objects.items()):
            temp = Path(scratch) / str(index)
            with temp.open("wb") as output:
                _Pickler(output, protocol=pickle.HIGHEST_PROTOCOL).dump(value)
                output.flush()
                os.fsync(output.fileno())
            digest = fingerprint(temp)
            path = folder / ("%s-%s.pkl" % (name, digest[:12]))
            payloads.append((temp, path, name, digest))
        for temp, path, _, _ in payloads:
            os.replace(temp, path)
    for _, path, name, digest in payloads:
        previous = latest.get(("pickle", name))
        ref = (project._ref(previous) if previous is not None and previous["status"] == "active" and previous["sha256"] == digest
                and previous["locator"] == {"kind": "project", "value": "results/objects/" + path.name}
               else project.register_data(path, KEY, name=name, hash=True, **{KEY: {"name": name, "format": "pickle"}}))
        kept.append({"name": name, "ref": ref, "path": str(path)})
    if next_task is not None:
        project.set_context({"next_task": task})
    manifest = {"checkpoint_id": str(uuid.uuid4()), "step": step,
                "objects": [{"name": item["name"], "ref": item["ref"]} for item in kept],
                "next_task": task,
                "task_source": "supplied" if next_task is not None else "carried_forward"}
    # Use the existing append-only history so the manifest and its records commit together.
    project._event(MANIFEST, reason=json.dumps(manifest, ensure_ascii=False, separators=(",", ":")))
    saved = project.save()
    return {"checkpoint_id": manifest["checkpoint_id"], "step": step, "objects": kept,
            "state_revision": saved["state_revision"]}


def _latest(project):
    latest, revised = {}, {}
    for rec in project.state["records"]:
        if rec["kind"] == "data" and isinstance(rec["details"].get(KEY), dict):
            revised[rec["id"]] = rec
            if rec["revision"] == 1:
                latest[(rec["details"][KEY]["format"], rec["details"][KEY]["name"])] = rec["id"]
    return {key: revised[id] for key, id in latest.items()}


def _steps(project):
    steps = []
    for event in project.state["history"]:
        if event["action"] == MANIFEST:
            require(isinstance(event["reason"], str), "invalid checkpoint manifest")
            manifest = parse_json(event["reason"].encode("utf-8"))
            require(isinstance(manifest, dict) and valid_uuid(manifest.get("checkpoint_id"))
                    and isinstance(manifest.get("step"), str)
                    and manifest.get("task_source") in ("supplied", "carried_forward")
                    and "next_task" in manifest
                    and (manifest["next_task"] is None or isinstance(manifest["next_task"], str))
                    and isinstance(manifest.get("objects"), list), "invalid checkpoint manifest")
            steps.append(dict(manifest, at=event["at"]))
        elif event["action"] == "checkpoint":
            steps.append({"at": event["at"], "step": event["reason"], "checkpoint_id": None})
    return steps


def _select(steps, checkpoint_id, cumulative):
    require(type(cumulative) is bool, "cumulative must be boolean")
    if cumulative:
        require(checkpoint_id is None, "checkpoint_id and cumulative are mutually exclusive")
        return None, "cumulative"
    if checkpoint_id is not None:
        require(valid_uuid(checkpoint_id), "checkpoint_id must be a UUID")
        selected = next((step for step in steps if step["checkpoint_id"] == checkpoint_id), None)
        require(selected is not None, "unknown checkpoint_id")
        return selected, "exact"
    if not steps:
        return None, "no_checkpoint"
    return (steps[-1], "exact") if steps[-1]["checkpoint_id"] else (None, "legacy_membership_unknown")


def _objects(project, selected, status):
    if status == "cumulative":
        entries = _latest(project).items()
    elif status == "exact":
        entries = []
        names = set()
        for item in selected["objects"]:
            require(isinstance(item, dict) and isinstance(item.get("name"), str)
                    and item["name"] not in names and "ref" in item, "invalid checkpoint object")
            names.add(item["name"])
            record = project._record(item["ref"], "data")
            info = record["details"].get(KEY, {})
            require(isinstance(info, dict) and info.get("name") == item["name"] and info.get("format") in LOADERS.values(),
                    "invalid checkpoint object reference")
            entries.append(((info["format"], info["name"]), record))
    else:
        return []
    return [{"name": name, "format": fmt, "ref": "%s@%d" % (rec["id"], rec["revision"]),
             "path": str(project._resolve(rec["locator"]))} for (fmt, name), rec in entries]


def restore_script(project, language, objects=None, checkpoint_id=None, cumulative=False):
    if project.state["imported"]:
        return None
    if objects is None:
        selected, status = _select(_steps(project), checkpoint_id, cumulative)
        objects = _objects(project, selected, status)
        checkpoint_id = selected["checkpoint_id"] if selected else None
    if not any(item["format"] == LOADERS[language] for item in objects):
        return None
    if language == "r":
        root = json.dumps(str(project.root), ensure_ascii=False)
        argument = "cumulative = TRUE" if cumulative else "checkpoint_id = " + json.dumps(checkpoint_id)
        return f"BioDataLedger::ProjectBundle$open({root})$restore({argument})\n"
    argument = "cumulative=True" if cumulative else f"checkpoint_id={checkpoint_id!r}"
    return f'__import__("biodataledger").ProjectBundle.open({str(project.root)!r}).restore(globals(), {argument})\n'


def restore(project, namespace, checkpoint_id=None, cumulative=False):
    require(not project.state["imported"], "IMPORTED_OBJECTS: restore loads only objects checkpointed in this project, not an imported archive")
    require(isinstance(namespace, dict), "restore requires a dict destination")
    selected, status = _select(_steps(project), checkpoint_id, cumulative)
    require(status != "legacy_membership_unknown",
            "CHECKPOINT_MEMBERSHIP_UNKNOWN: use cumulative=True to recover legacy objects")
    items = [item for item in _objects(project, selected, status) if item["format"] == "pickle"]
    loaded = {}
    for item in items:
        with project.resolve_data(ref=item["ref"], verify="sha256").path.open("rb") as stream:
            loaded[item["name"]] = pickle.load(stream)
    dict.update(namespace, loaded)
    return list(loaded)


def brief(project, steps=5, checkpoint_id=None, cumulative=False):
    report = project.resume()
    done = _steps(project)
    selected, status = _select(done, checkpoint_id, cumulative)
    objects = _objects(project, selected, status)
    summary = {k: v for k, v in selected.items() if k != "objects"} if selected else None
    selection = selected["checkpoint_id"] if selected else None
    report.update(
        last_steps=[{k: step[k] for k in ("at", "step", "checkpoint_id")} for step in done[-steps:]],
        current_data={purpose: "%s@%d" % (ref["id"], ref["revision"])
                      for purpose, ref in project.state["current"].items()},
        checkpoint=summary, checkpoint_status=status, objects=objects,
        restore_scripts={language: restore_script(project, language, objects, selection, cumulative)
                         for language in LOADERS})
    return report
