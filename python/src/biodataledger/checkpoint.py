"""Per-step checkpoints and a restore script for a new chat with an empty console."""
import json
import os
import pickle
import tempfile
import types

from .core import fingerprint, require

KEY = "session_object"


class _Pickler(pickle.Pickler):
    def persistent_id(self, value):
        owner = value if isinstance(value, (type, types.FunctionType)) else type(value)
        require(getattr(owner, "__module__", None) != "__main__",
                "SESSION_DEFINITION: %s is defined only in this console; move it to a module before checkpointing" % owner.__qualname__)
        return None
LOADERS = {"python": "pickle", "r": "rds"}


def checkpoint(project, step, objects=None, next_task=None, refs=None):
    require(isinstance(step, str) and step.strip(), "step text required")
    objects = objects or {}
    require(isinstance(objects, dict) and all(isinstance(name, str) and name.isidentifier() for name in objects),
            "objects must map identifier names to values")
    folder = project.get_output_dir("objects")
    folder.mkdir(parents=True, exist_ok=True)
    latest, kept = _latest(project), []
    for name, value in objects.items():
        handle, temp = tempfile.mkstemp(dir=folder)
        try:
            with os.fdopen(handle, "wb") as output:
                _Pickler(output, protocol=pickle.HIGHEST_PROTOCOL).dump(value)
                output.flush()
                os.fsync(output.fileno())
        except BaseException:
            os.unlink(temp)
            raise
        digest = fingerprint(temp)
        path = folder / ("%s-%s.pkl" % (name, digest[:12]))
        os.replace(temp, path)
        previous = latest.get(("pickle", name))
        ref = (project._ref(previous) if previous is not None and previous["status"] == "active" and previous["sha256"] == digest
                and previous["locator"] == {"kind": "project", "value": "results/objects/" + path.name}
               else project.register_data(path, KEY, name=name, hash=True, **{KEY: {"name": name, "format": "pickle"}}))
        kept.append({"name": name, "ref": ref, "path": str(path)})
    project._event("checkpoint", reason=step)
    saved = project.save(next_task=next_task, refs=refs)
    return {"step": step, "objects": kept, "state_revision": saved["state_revision"]}


def _latest(project):
    latest, revised = {}, {}
    for rec in project.state["records"]:
        if rec["kind"] == "data" and isinstance(rec["details"].get(KEY), dict):
            revised[rec["id"]] = rec
            if rec["revision"] == 1:
                latest[(rec["details"][KEY]["format"], rec["details"][KEY]["name"])] = rec["id"]
    return {key: revised[id] for key, id in latest.items()}


def session_objects(project):
    return [{"name": name, "format": fmt, "ref": "%s@%d" % (rec["id"], rec["revision"]),
             "path": str(project._resolve(rec["locator"]))} for (fmt, name), rec in _latest(project).items()]


def restore_script(project, language):
    if project.state["imported"] or not any(item["format"] == LOADERS[language] for item in session_objects(project)):
        return None
    root = json.dumps(str(project.root))
    if language == "r":
        return "BioDataLedger::ProjectBundle$open(%s)$restore()\n" % root
    return '__import__("biodataledger").ProjectBundle.open(%s).restore(globals())\n' % root


def restore(project, namespace):
    require(not project.state["imported"], "IMPORTED_OBJECTS: restore loads only objects checkpointed in this project, not an imported archive")
    items = [item for item in session_objects(project) if item["format"] == "pickle"]
    for item in items:
        with project.resolve_data(ref=item["ref"], verify="sha256").path.open("rb") as stream:
            namespace[item["name"]] = pickle.load(stream)
    return [item["name"] for item in items]


def brief(project, steps=5):
    report = project.resume()
    done = [{"at": event["at"], "step": event["reason"]} for event in project.state["history"] if event["action"] == "checkpoint"]
    report.update(last_steps=done[-steps:], current_data={purpose: "%s@%d" % (ref["id"], ref["revision"])
                                                          for purpose, ref in project.state["current"].items()},
                  objects=session_objects(project),
                  restore_scripts={language: restore_script(project, language) for language in LOADERS})
    return report
