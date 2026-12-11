"""One-call lookup: the startup brief and a ranked search returning data, script and params together."""
import argparse
import calendar
import copy
import json
import re
import sys
import time

from .core import HELPER_KEY, BundleError, ProjectBundle, canonical, fingerprint, locator_key, require

BRIEF_BYTES = 2048
FIND_BYTES = 4096
_KIND_RANK = {"figure": 0, "analysis": 1, "data": 2}


def _text(ref):
    return ref["id"] + "@" + str(ref["revision"])


def _words(value):
    return set(re.findall(r"[a-z0-9]+", value.casefold()))


def _file(project, locator, size, created_at):
    if locator is None or locator["kind"] == "uri" and locator_key(locator) not in project.state["bindings"]:
        return "not_local"
    try:
        path = project._resolve(locator)
        stat = path.stat() if path is not None else None
    except (BundleError, OSError):
        stat = None
    if stat is None:
        return "missing"
    if size is not None and stat.st_size != size:
        return "changed"
    return "modified_after_record" if int(stat.st_mtime) > calendar.timegm(time.strptime(created_at, "%Y-%m-%dT%H:%M:%SZ")) else "unchanged"


def _input(project, ref):
    item = project._record(ref, "data")
    return {"ref": _text(item), "path": _path(project, item), "file": _file(project, item["locator"], item["size"], item["created_at"])}


def _code(project, entry):
    try:
        path = project._resolve(entry["locator"])
        state = "missing" if path is None or not path.is_file() else "match" if fingerprint(path) == entry["sha256"] else "changed"
    except (BundleError, OSError):
        path, state = None, "missing"
    return {"path": str(path) if path is not None else entry["locator"]["value"],
            "snapshot": str(project.root / entry["snapshot"]) if entry["snapshot"] else None, "file": state}


def _path(project, rec):
    try:
        path = project._resolve(rec["locator"])
    except BundleError:
        path = None
    return str(path) if path is not None else rec["locator"]["value"]


def _card(project, rec, purposes):
    ref = _text(rec)
    card = {"ref": ref, "kind": rec["kind"], "name": rec["name"]}
    if rec["kind"] != "analysis":
        card.update(path=_path(project, rec), file=_file(project, rec["locator"], rec["size"], rec["created_at"]))
    if rec["kind"] == "data":
        producer = (rec.get("scope") or {}).get("transformation_ref")
        card.update(role=rec["role"], current_for=purposes.get(ref, []), produced_by=_text(producer) if producer else None)
        return card
    source = project._record(rec["analysis"], "analysis") if rec["kind"] == "figure" and rec["analysis"] else rec
    if rec["kind"] == "figure":
        card.update(type=rec["type"], analysis=_text(rec["analysis"]) if rec["analysis"] else None)
    card.update(method=source["method"], params=copy.deepcopy(source["params"]),
                inputs=None if source["inputs"] is None else [_input(project, ref) for ref in source["inputs"]],
                code=[_code(project, entry) for entry in source["code"]])
    if rec["kind"] == "figure":
        from .figure_sources import KEY, recognized
        sources = rec["details"].get(KEY)
        declared = sources.get("rendering_inputs") if recognized(sources) else None
        card["rendering_inputs"] = None if declared is None else [_input(project, ref) for ref in declared]
        card["rendering_relationship"] = sources.get("relationship", "unknown") if recognized(sources) else "unknown"
        selector = sources.get("generating_code") if recognized(sources) else None
        card["generating_code"] = None if selector is None else _code(project, project._record(selector["record"])["code"][selector["index"]])
        dependencies = sources.get("dependencies") if recognized(sources) else None
        card["dependencies"] = None if dependencies is None else [dict(_input(project, item["ref"]), required_path=item["path"]) for item in dependencies]
    if "execution_receipt" in source["details"]:
        card["entry_point"] = source["details"]["execution_receipt"]["entry_point"]
        card["seeds"] = copy.deepcopy(source["details"]["execution_receipt"]["seeds"])
    return card


def _haystack(project, rec, purposes):
    fields = [rec["name"], rec["role"], rec["type"], rec["method"], rec["details"].get("description"),
              rec["locator"]["value"] if rec["locator"] else None, *purposes.get(_text(rec), [])]
    params = rec["params"]
    if rec["kind"] == "figure" and rec["analysis"]:
        analysis = project._record(rec["analysis"], "analysis")
        fields += [analysis["name"], analysis["method"], analysis["details"].get("description")]
        params = analysis["params"]
    for key, value in (params or {}).items():
        fields += [key, value if isinstance(value, str) else json.dumps(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None]
    return set().union(*(_words(value) for value in fields if isinstance(value, str)))


def _fit(report, key, cards, budget):
    report["omitted"] = 999999
    for card in cards:
        report[key].append(card)
        if len(canonical(report)) <= budget:
            continue
        report[key].pop()
        if card.get("params") is not None and not report[key]:
            report[key].append(dict(card, params=None, params_omitted=True))
            if len(canonical(report)) <= budget:
                continue
            report[key].pop()
        report["truncated"] = True
    report["omitted"] = len(cards) - len(report[key])
    require(len(canonical(report)) <= budget, "lookup report exceeds its byte budget")
    return report


def find(project, query=None, limit=5):
    require(query is None or isinstance(query, str) and len(query) <= 200, "query must be text of at most 200 characters")
    require(type(limit) is int and 1 <= limit <= 20, "limit must be an integer from 1 to 20")
    purposes = {}
    for purpose, ref in sorted(project.state["current"].items()):
        purposes.setdefault(_text(ref), []).append(purpose)
    latest = [rec for rec in project._latest() if rec["kind"] in _KIND_RANK and rec["status"] == "active"
              and HELPER_KEY not in rec["details"] and "execution_receipt" not in rec["details"]]
    candidates = {_text(rec): rec for rec in latest}
    for ref in sorted(purposes.keys() - candidates.keys()):
        candidates[ref] = project._record(ref, "data")
    if query is None or not query.strip():
        changed, checked = [], 0
        for rec in candidates.values():
            if rec["locator"] is not None:
                checked += 1
                state = _file(project, rec["locator"], rec["size"], rec["created_at"])
                if state in ("missing", "changed", "modified_after_record"):
                    changed.append({"ref": _text(rec), "file": state})
        from .related_work import _clip
        (name, name_cut), (purpose, purpose_cut), (task, task_cut) = (_clip(project.state["project"][key], limit) for key, limit in (("name", 80), ("purpose", 300), ("next_task", 300)))
        report = {"project": name, "purpose": purpose or None,
                  "next_task": task or None, "registry_revision": project.state["state_revision"],
                  "unsaved": project.unsaved, "file_check": "size_mtime", "checked": checked,
                  "changed_total": len(changed), "changed": changed[:10], "current": [], "truncated": name_cut or purpose_cut or task_cut}
        cards = [dict(_card(project, project._record(ref, "data"), purposes), purpose=purpose)
                 for purpose, ref in sorted(project.state["current"].items())]
        return _fit(report, "current", cards, BRIEF_BYTES)
    terms = sorted(_words(query))
    selected = project.state["current"].get(query.strip())
    selected_ref = _text(selected) if selected else None
    scored = []
    for rec in candidates.values():
        words = _haystack(project, rec, purposes)
        hits = [t for t in terms if t in words or len(t) >= 3 and any(w.startswith(t) for w in words)]
        if hits or _text(rec) == selected_ref:
            scored.append((rec, hits))
    scored.sort(key=lambda item: (item[0]["id"], item[0]["revision"]), reverse=True)
    scored.sort(key=lambda item: item[0]["created_at"], reverse=True)
    scored.sort(key=lambda item: (_text(item[0]) != selected_ref, -len(item[1]), _KIND_RANK[item[0]["kind"]]))
    report = {"query": query, "terms": terms, "matched": len(scored), "file_check": "size_mtime", "items": [], "truncated": False}
    cards = [dict(_card(project, rec, purposes), hits=hits) for rec, hits in scored[:limit]]
    report = _fit(report, "items", cards, FIND_BYTES)
    report["omitted"] = len(scored) - len(report["items"])
    report["truncated"] = report["truncated"] or report["omitted"] > 0
    require(len(canonical(report)) <= FIND_BYTES, "lookup report exceeds its byte budget")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description="Print the project brief, or the best matching data, script and params, as JSON.")
    parser.add_argument("query", nargs="*", help="plain words, such as: PCA cohort B (omit for the startup brief)")
    parser.add_argument("--limit", type=int, default=5, help="most matches to return, 1 to 20 (default 5)")
    parser.add_argument("--project", default=".", help="project directory (default: current directory)")
    args = parser.parse_args(argv)
    try:
        report = find(ProjectBundle.open(args.project), " ".join(args.query) or None, args.limit)
    except (ValueError, OSError, RuntimeError) as error:
        parser.exit(1, "%s: %s\n" % (parser.prog, error))
    print(json.dumps(report, ensure_ascii=False, separators=(",", ":"), allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
