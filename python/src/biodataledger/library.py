"""Versioned script library: list, run, publish and audit reusable analysis scripts."""
import argparse
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from .core import BundleError, ProjectBundle, require

TAG = "bdl-script"
PLOT_TABLE_TAG = "bdl-plot-table-output-2"
LANGUAGES = {".py": "Python", ".R": "R", ".r": "R"}
FIELDS = ("PURPOSE", "INPUTS", "OUTPUTS", "LIMITATIONS", "PARAMS")
_R_CALL = ("a<-commandArgs(TRUE);utils::capture.output(r<-BioDataLedger::%s,file=stderr());"
           "cat(jsonlite::toJSON(r,auto_unbox=TRUE,null='null',digits=NA))")


def _library(library):
    library = library or os.environ.get("BDL_SCRIPT_LIBRARY")
    require(library, "no script library: pass library or set BDL_SCRIPT_LIBRARY")
    return Path(library).expanduser().resolve()


def _scripts(lib, language=None):
    out = {}
    for rec in lib._latest("decision"):
        descriptor, _ = lib._helper_for_record(rec)
        if descriptor and rec["status"] == "active" and TAG in descriptor["tags"] and language in (None, descriptor["language"]):
            out[(rec["name"], descriptor["language"])] = (rec, descriptor)
    return out


def catalog(library=None, language=None):
    lib = ProjectBundle.open(_library(library))
    return [{"name": name, "version": rec["revision"], "language": lang, "purpose": d["purpose"],
             "inputs": d["contract"]["inputs"], "outputs": d["contract"]["outputs"],
             "params": json.loads(d["contract"]["parameters"]), "last_change": rec["details"]["reason"]}
            for (name, lang), (rec, d) in sorted(_scripts(lib, language).items())]


def _resolve_input(project, value):
    if isinstance(value, dict) or re.fullmatch(r"[A-Z]+-\d+@\d+", str(value)):
        return project.get_data(ref=value).ref
    return project.get_data(purpose=value).ref


def run_script(project, name, inputs, params=None, outputs=None, seeds=None, library=None):
    name, _, pinned = name.partition("@")
    root, state, sha = project._foreign_helper_state(_library(library))
    lib = ProjectBundle(root, state, sha)
    found = _scripts(lib, "Python").get((name, "Python"))
    require(found, "SCRIPT_NOT_FOUND: " + name + " (Python); list with bdl-scripts")
    rec, descriptor = found
    if pinned:
        rec = lib._record(dict(lib._ref(rec), revision=int(pinned)), "decision")
        descriptor, _ = lib._helper_for_record(rec)
    defaults = json.loads(descriptor["contract"]["parameters"])
    params = params or {}
    unknown = sorted(set(params) - set(defaults))
    require(not unknown, "PARAM_NOT_EXPOSED: " + ", ".join(unknown) + "; params: " + ", ".join(sorted(defaults)))
    helper = project.register_helper_from({"ref": lib._ref(rec), "source_project": {"id": state["project"]["id"], "location": str(root), "current": False},
                                           "snapshot": {"revision": state["state_revision"], "sha256": sha, "imported": state["imported"]}})
    project.save_and_confirm()
    snapshot = project.get_helper(helper, verify="snapshot")["verification"]
    require(snapshot["status"] == "pass", "retained script snapshot failed verification")
    version = rec["revision"]
    analysis = project.register_analysis("%s@%d" % (name, version), [_resolve_input(project, x) for x in inputs],
                                         code=snapshot["files"][0]["path"], method="%s@%d" % (name, version),
                                         params=dict(defaults, **params), helper_refs=[helper])
    outputs = outputs or [{"path": name + ".pdf", "kind": "figure", "type": name}]
    if (PLOT_TABLE_TAG in descriptor["tags"] and len(outputs) >= 2
            and all(isinstance(item, dict) for item in outputs[:2])
            and outputs[0].get("kind") == "figure" and outputs[1].get("kind") == "result"
            and not {"figure_sources", "rendering_output"}.intersection(outputs[0])):
        outputs = [dict(outputs[0], rendering_output=2), *outputs[1:]]
    return project.run_analysis(analysis, "run", outputs, seeds)


def _exec(path):
    namespace = {"__name__": "__bdl_script__", "__file__": str(path)}
    exec(compile(Path(path).read_bytes(), str(path), "exec"), namespace, namespace)
    require(all(key in namespace for key in FIELDS) and callable(namespace.get("run")) and callable(namespace.get("test")),
            "script must define " + ", ".join(FIELDS) + ", run and test")
    return namespace


def publish(path, note, library=None):
    path = Path(path).expanduser().resolve()
    language = LANGUAGES.get(path.suffix)
    require(language == "Python", "publish R scripts with BioDataLedger::bdl_publish_script")
    require(isinstance(note, str) and note.strip(), "a change note is required")
    root = _library(library)
    script = _exec(path)
    plot_table = script.get("PLOT_TABLE_OUTPUT")
    require(plot_table is None or type(plot_table) is int and plot_table == 2, "PLOT_TABLE_OUTPUT must be 2")
    with tempfile.TemporaryDirectory() as tmp:
        try:
            script["test"](tmp)
        except Exception as exc:
            raise BundleError("TEST_FAILED: %s: %s" % (path.name, exc)) from exc
    lib = ProjectBundle.open(root) if (root / ".nb_project_bundle").is_dir() else ProjectBundle.create("Script library", root)
    target = root / path.name
    if target != path:
        shutil.copyfile(path, target)
    prior = _scripts(lib, language).get((path.stem, language))
    contract = {"inputs": script["INPUTS"], "outputs": script["OUTPUTS"], "limitations": script["LIMITATIONS"],
                "parameters": json.dumps(script["PARAMS"], sort_keys=True),
                "example": "bdl-scripts run %s --input REF --set NAME=VALUE" % path.stem}
    ref = lib.register_helper(path.stem, language=language, purpose=script["PURPOSE"], contract=contract,
                              source=target.name, function="run", tags=[TAG] if plot_table is None else [TAG, PLOT_TABLE_TAG],
                              ref=lib._ref(prior[0]) if prior else None, reason=note)
    lib.save_and_confirm()
    return {"name": path.stem, "version": ref["revision"], "language": language, "note": note}


def outdated(project, library=None):
    lib = ProjectBundle.open(_library(library))
    current = {rec["id"]: rec["revision"] for rec, _ in _scripts(lib).values()}
    stale = []
    for rec in project._latest("decision"):
        origin = next((x["ref"] for x in rec["foreign_refs"] if isinstance(x, dict) and x.get("kind") == "helper_origin"
                       and x["ref"]["project_id"] == lib.state["project"]["id"]), None)
        if origin and origin["id"] in current and origin["revision"] < current[origin["id"]]:
            runs = {a["id"] for a in project._latest("analysis") if any(h["id"] == rec["id"] for h in a["details"].get("bl_helper_refs", []))}
            figures = ["%s@%d" % (f["id"], f["revision"]) for f in project._latest("figure") if (f["analysis"] or {}).get("id") in runs]
            stale.append({"name": rec["name"], "used": origin["revision"], "current": current[origin["id"]], "figures": figures})
    return stale


def _value(text):
    try:
        return json.loads(text)
    except ValueError:
        return text


def _rscript(call, *args):
    done = subprocess.run(["Rscript", "-e", _R_CALL % call, *args], capture_output=True, text=True)
    require(done.returncode == 0, "R call failed: " + done.stderr.strip())
    return json.loads(done.stdout)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="bdl-scripts", description="List, run, publish or audit library scripts.")
    parser.add_argument("command", nargs="?", default="list", choices=("list", "run", "publish", "outdated"))
    parser.add_argument("target", nargs="?", help="run: NAME or NAME@VERSION; publish: script file")
    parser.add_argument("--library", help="library directory (default: $BDL_SCRIPT_LIBRARY)")
    parser.add_argument("--language", choices=("Python", "R"), help="list or run scripts in this language only")
    parser.add_argument("--project", default=".", help="project directory (default: current directory)")
    parser.add_argument("--input", action="append", default=[], help="data ref (DATA-001@1) or current purpose (repeatable)")
    parser.add_argument("--set", action="append", default=[], metavar="NAME=VALUE", help="param override; VALUE is JSON or text")
    parser.add_argument("--out", action="append", default=[], help="output path; first is the figure, second the plot table")
    parser.add_argument("--note", help="publish: what changed and why")
    args = parser.parse_args(argv)
    try:
        if args.command == "list":
            report = catalog(args.library, args.language)
        elif args.command == "outdated":
            report = outdated(ProjectBundle.open(args.project), args.library)
        elif args.command == "publish":
            report = (_rscript("bdl_publish_script(a[[1]],a[[2]],a[[3]])", args.target, args.note or "", str(_library(args.library)))
                      if LANGUAGES.get(Path(args.target).suffix) == "R" else publish(args.target, args.note, args.library))
        else:
            require(all("=" in item for item in args.set), "--set requires NAME=VALUE")
            params = {key: _value(value) for key, value in (item.split("=", 1) for item in args.set)}
            name = args.target.partition("@")[0]
            outputs = [dict({"path": path, "kind": "figure" if i == 0 else "result"}, **({"type": name} if i == 0 else {}))
                       for i, path in enumerate(args.out)] or None
            if args.language == "R":
                receipt = _rscript("bdl_run_script(BioDataLedger::ProjectBundle$open(a[[1]]),a[[2]],"
                                  "jsonlite::fromJSON(a[[3]],simplifyVector=FALSE),jsonlite::fromJSON(a[[4]],simplifyVector=FALSE),"
                                  "jsonlite::fromJSON(a[[5]],simplifyVector=FALSE),library=a[[6]])",
                                  args.project, args.target, json.dumps(args.input), json.dumps(params or {}),
                                  json.dumps(outputs), str(_library(args.library)))
            else:
                with redirect_stdout(sys.stderr):
                    receipt = run_script(ProjectBundle.open(args.project), args.target, args.input, params, outputs,
                                         library=args.library)
            report = {"status": receipt["status"], "receipt_ref": receipt["receipt_ref"],
                      "outputs": [{"path": x["path"], "record_ref": x["record_ref"]} for x in receipt["outputs"]]}
    except (BundleError, ValueError, OSError, RuntimeError) as error:
        parser.exit(1, "%s: %s\n" % (parser.prog, error))
    print(json.dumps(report, separators=(",", ":"), allow_nan=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
