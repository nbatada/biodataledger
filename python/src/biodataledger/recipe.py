"""Figure recipes: one-call lookup and parameter-only reruns through run_analysis."""
import argparse
import copy
from contextlib import redirect_stdout
import json
from pathlib import Path
import re
import subprocess
import sys

from .core import ANALYSIS_PROTOCOL_KEY, BundleError, ProjectBundle, now, require
from .execution import run_analysis
from .metadata import BINDINGS_KEY

KEY = "figure_rerun"
_R_MAIN = ("a<-commandArgs(TRUE);utils::capture.output(r<-BioDataLedger::bdl_rerun_figure(BioDataLedger::ProjectBundle$open(a[[1]]),"
           "a[[2]],jsonlite::fromJSON(a[[3]],simplifyVector=FALSE)),file=stderr());"
           "cat(jsonlite::toJSON(r,auto_unbox=TRUE,null='null',digits=NA))")


def recipe(project, ref):
    fig = project.get_figure(ref)
    receipt = project.get_execution(fig.analysis) if fig.analysis else {"status": "unknown"}
    if receipt["status"] == "started":
        try:
            receipt = project.get_execution(dict(fig.analysis, revision=2))
        except BundleError:
            pass
    outputs = [item for item in receipt.get("outputs", []) if item.get("record_ref") == fig.ref]
    template = project.get_analysis(receipt["template_ref"]) if receipt["status"] != "unknown" else None
    reason = ("figure was not produced by run_analysis" if receipt["status"] == "unknown" else
              "run status is " + receipt["status"] if receipt["status"] != "succeeded" else
              "figure is not a registered output of its run" if not outputs else
              "run used another run as its template; rerun from the original template" if "execution_receipt" in template.details else
              "template records no params to change" if not receipt["params"] else None)
    out = {"figure_ref": fig.ref, "figure_path": str(fig.path), "rerunnable": reason is None, "reason": reason,
           "method": fig.method, "params": fig.params, "code": fig.code}
    if receipt["status"] == "unknown":
        return out
    ancestry = template.details.get(KEY)
    if isinstance(ancestry, dict) and ancestry.get("parent_in_receipt") is True:
        parents = receipt.get("rerun_output_parents") or []
        parent = next((parent for item, parent in zip(receipt["outputs"], parents)
                       if item.get("record_ref") == fig.ref), None)
        ancestry = {"of": parent, "set": ancestry.get("set")} if parent is not None else None
    inputs = [project.get_data(ref=item["ref"]) for item in receipt["inputs"]]
    out.update(language=receipt["language"], entry_point=receipt["entry_point"], template_ref=receipt["template_ref"],
               run_ref=receipt["run_ref"], seeds=receipt["seeds"],
               code={"path": receipt["code"]["path"], "snapshot": str(project.root / receipt["code"]["snapshot"]),
                     "sha256": receipt["code"]["digest"]},
               inputs=[{"ref": data.ref, "name": data.name, "path": str(data.path)} for data in inputs],
               outputs=[{"kind": item["kind"], "type": item.get("type"), "record_ref": item.get("record_ref"),
                        "path": str((project.get_figure if item["kind"] == "figure" else project.get_data)(ref=item["record_ref"]).path)
                        if item.get("record_ref") else item["path"],
                        **{key: item[key] for key in ("figure_sources", "rendering_output") if key in item}}
                       for item in receipt["outputs"]],
               upstream_not_rerun=[(data.scope or {}).get("transformation_ref") for data in inputs
                                   if (data.scope or {}).get("transformation_ref")],
               rerun_of=ancestry)
    return out


def _next_path(path, taken):
    path = Path(path)
    stem = re.sub(r"-r\d+$", "", path.stem)
    n = 2
    while path.with_name("%s-r%d%s" % (stem, n, path.suffix)).exists() or str(path.with_name("%s-r%d%s" % (stem, n, path.suffix))) in taken:
        n += 1
    taken.append(str(path.with_name("%s-r%d%s" % (stem, n, path.suffix))))
    return taken[-1]


def rerun_figure(project, ref, set):
    info = recipe(project, ref)
    require(info["rerunnable"], "RECIPE_NOT_RERUNNABLE: " + str(info["reason"]))
    require(isinstance(set, dict) and set, "set must be a nonempty object of recorded params")
    unknown = sorted(key for key in set if key not in info["params"])
    require(not unknown, "PARAM_NOT_EXPOSED: " + ", ".join(unknown) + "; recorded params: "
            + ", ".join(sorted(info["params"])) + "; edit the recipe code instead")
    taken = []
    specs = []
    for item in info["outputs"]:
        spec = {"path": _next_path(item["path"], taken), "kind": item["kind"]}
        if item["kind"] == "figure":
            spec["type"] = item["type"]
            if "figure_sources" in item:
                spec["figure_sources"] = dict(item["figure_sources"], asset_id=None)
            if "rendering_output" in item:
                spec["rendering_output"] = item["rendering_output"]
        specs.append(spec)
    template = project._record(info["template_ref"], "analysis")
    parents = [item["record_ref"] if item["kind"] == "figure" else None for item in info["outputs"]]
    details = dict(template["details"], **{KEY: {"of": info["figure_ref"], "set": set,
                                               "parent_in_receipt": True}})
    label = "%s@%d" % (info["figure_ref"]["id"], info["figure_ref"]["revision"])
    reason = "rerun " + label + " with " + json.dumps(set, sort_keys=True)
    params = dict(info["params"], **set)
    if BINDINGS_KEY in template["details"]:
        require({ANALYSIS_PROTOCOL_KEY, "comparison_plan", "comparison_assessment"}.isdisjoint(template["details"]),
                "protected analysis requires its dedicated writer")
        # The recipe revises parameters and ancestry while preserving the exact metadata bindings.
        revised = copy.deepcopy(template)
        revised.update(params=params, details=details, created_at=now(),
                       revision=project._latest_index[template["id"]]["revision"] + 1)
        template_ref = project._stage(revised, "update_record", reason, context_check=False, capture_code=False)
    else:
        template_ref = project.update_record(info["template_ref"], {"params": params, "details": details}, reason)
    receipt = run_analysis(project, template_ref, info["entry_point"], specs, info["seeds"],
                           verify_code=False, rerun_output_parents=parents)
    index = next(i for i, item in enumerate(info["outputs"]) if item["record_ref"] == info["figure_ref"])
    output = receipt["outputs"][index]
    return {"figure_ref": output["record_ref"], "path": output["path"], "previous_ref": info["figure_ref"],
            "set": set, "template_ref": template_ref, "receipt_ref": receipt["receipt_ref"],
            "outputs": [{"kind": item["kind"], "path": item["path"], "record_ref": item["record_ref"]} for item in receipt["outputs"]],
            "upstream_not_rerun": info["upstream_not_rerun"]}


def _value(text):
    try:
        return json.loads(text)
    except ValueError:
        return text


def main(argv=None):
    parser = argparse.ArgumentParser(description="Print a figure's recipe, or rerun it with changed params, as JSON.")
    parser.add_argument("figure_ref", metavar="FIG_REF", help="exact figure reference, such as FIG-012@1")
    parser.add_argument("--set", action="append", default=[], metavar="NAME=VALUE",
                        help="rerun with this recorded param changed; VALUE is JSON or plain text (repeatable)")
    parser.add_argument("--project", default=".", help="project directory (default: current directory)")
    args = parser.parse_args(argv)
    try:
        require(all("=" in item for item in args.set), "--set requires NAME=VALUE")
        changes = {key: _value(value) for key, value in (item.split("=", 1) for item in args.set)}
        project = ProjectBundle.open(args.project)
        info = recipe(project, args.figure_ref)
        if not changes:
            report = info
        elif info.get("language") == "r":
            done = subprocess.run(["Rscript", "-e", _R_MAIN, str(project.root), args.figure_ref, json.dumps(changes)],
                                  capture_output=True, text=True)
            require(done.returncode == 0, "R rerun failed: " + done.stderr.strip())
            report = json.loads(done.stdout)
        else:
            with redirect_stdout(sys.stderr):
                report = rerun_figure(project, args.figure_ref, changes)
    except (BundleError, ValueError, OSError, RuntimeError) as error:
        parser.exit(1, "%s: %s\n" % (parser.prog, error))
    print(json.dumps(report, separators=(",", ":"), allow_nan=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
