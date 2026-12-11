"""Per-step checkpoints and a restore script for a new chat with an empty console."""
import json
import os
import pickle
import tempfile

from .core import fingerprint, require

KEY = "session_object"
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
        with os.fdopen(handle, "wb") as output:
            pickle.dump(value, output, protocol=pickle.HIGHEST_PROTOCOL)
            output.flush()
            os.fsync(output.fileno())
        digest = fingerprint(temp)
        path = folder / ("%s-%s.pkl" % (name, digest[:12]))
        os.replace(temp, path)
        previous = latest.get(("pickle", name))
        ref = (project._ref(previous) if previous is not None and previous["sha256"] == digest
               else project.register_data(path, KEY, name=name, hash=True, **{KEY: {"name": name, "format": "pickle"}}))
        kept.append({"name": name, "ref": ref, "path": str(path)})
    project._event("checkpoint", reason=step)
    saved = project.save(next_task=next_task, refs=refs)
    return {"step": step, "objects": kept, "state_revision": saved["state_revision"]}


def _latest(project):
    latest = {}
    for rec in project.state["records"]:
        if rec["kind"] == "data" and isinstance(rec["details"].get(KEY), dict):
            latest[(rec["details"][KEY]["format"], rec["details"][KEY]["name"])] = rec
    return latest


def session_objects(project):
    return [{"name": name, "format": fmt, "ref": "%s@%d" % (rec["id"], rec["revision"]),
             "path": str(project._resolve(rec["locator"]))} for (fmt, name), rec in _latest(project).items()]


def restore_script(project, language):
    root = json.dumps(str(project.root))
    items = [item for item in session_objects(project) if item["format"] == LOADERS[language]]
    if not items:
        return None
    if language == "r":
        return "\n".join(["p <- BioDataLedger::ProjectBundle$open(%s)" % root] +
                         ['%s <- readRDS(p$resolve_data(ref = "%s", verify = "sha256")$path)' % (item["name"], item["ref"])
                          for item in items]) + "\n"
    return "\n".join(["import pickle", "from biodataledger import ProjectBundle", "p = ProjectBundle.open(%s)" % root] +
                     ['%s = pickle.loads(p.resolve_data(ref="%s", verify="sha256").path.read_bytes())' % (item["name"], item["ref"])
                      for item in items]) + "\n"


def restore(project, namespace):
    items = [item for item in session_objects(project) if item["format"] == "pickle"]
    for item in items:
        namespace[item["name"]] = pickle.loads(project.resolve_data(ref=item["ref"], verify="sha256").path.read_bytes())
    return [item["name"] for item in items]


def brief(project, steps=5):
    report = project.resume()
    done = [{"at": event["at"], "step": event["reason"]} for event in project.state["history"] if event["action"] == "checkpoint"]
    report.update(last_steps=done[-steps:], current_data={purpose: "%s@%d" % (ref["id"], ref["revision"])
                                                          for purpose, ref in project.state["current"].items()},
                  objects=session_objects(project),
                  restore_scripts={language: restore_script(project, language) for language in LOADERS})
    return report
