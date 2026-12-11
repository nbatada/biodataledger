"""Read-only inspection of retained project handoffs."""
import argparse
from copy import deepcopy
import json

from .checkpoint import brief
from .core import BundleError, ProjectBundle, digest_bytes, read_bounded, require

_INLINE_CSV_BYTES = 8192
_DECISION_FIELD_BYTES = 1024


def main(argv=None):
    parser = argparse.ArgumentParser(description="Read the saved BioDataLedger next task as JSON.")
    parser.add_argument("project_dir", metavar="PROJECT_DIR", nargs="?", default=".",
                        help="project directory (default: current directory)")
    parser.add_argument("--figure-table", action="store_true",
                        help="verify the sole declared rendering table of the cited figure")
    parser.add_argument("--session", action="store_true",
                        help="add the last checkpointed steps, current data and scripts that reload saved objects")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--checkpoint", metavar="CHECKPOINT_ID", help="select an earlier checkpoint from --session")
    group.add_argument("--cumulative", action="store_true", help="recover the latest saved object of each name")
    args = parser.parse_args(argv)
    if not args.session and (args.checkpoint is not None or args.cumulative):
        parser.error("--checkpoint and --cumulative require --session")
    try:
        project = ProjectBundle.open(args.project_dir)
        report = (brief(project, checkpoint_id=args.checkpoint, cumulative=args.cumulative)
                  if args.session else project.resume())
        if args.figure_table:
            report["figure_table"] = _figure_table(project, report)
            report["recorded_decisions"] = _recorded_decisions(project, report["citations"])
    except (ValueError, OSError, RuntimeError) as error:
        parser.exit(1, f"bdl-resume: {error}\n")
    print(json.dumps(report, separators=(",", ":"), allow_nan=False))
    return 0


def _figure_table(project, report):
    require(report["citations_status"] == "interpreted" and report["citations_omitted"] == 0,
            "figure-table requires a complete, interpreted task citation list")
    figures = [item for item in report["citations"] if item["mention"].startswith("FIG-")]
    require(len(figures) == 1 and figures[0]["status"] == "found",
            "figure-table requires exactly one cited, registered FIG revision")
    info = project.get_info(figures[0]["ref"], limit=1)
    inputs = info["rendering_inputs"]
    require(inputs["relationship"] == "declared" and inputs["total"] == 1,
            "figure-table requires exactly one declared rendering input")
    data = project.resolve_data(ref=inputs["items"][0]["ref"], verify="sha256")
    scope = data.scope or {}
    producer_ref = scope.get("transformation_ref")
    producer = project.get_analysis(producer_ref) if producer_ref is not None else None
    verification = data.verification
    return {"figure_ref": info["ref"], "table_ref": data.ref, "relationship": inputs["relationship"],
            "path": str(data.path), "recorded_row_unit": scope.get("observation_unit"),
            "registered_sha256": verification["baseline_sha256"], "observed_sha256": verification["observed_sha256"],
            "producer": {"status": "declared" if producer is not None else "unknown",
                         "ref": producer_ref, "name": producer.name if producer is not None else None},
            "inline_csv": _inline_csv(data)}


def _inline_csv(data):
    if data.path.suffix.lower() != ".csv":
        return {"status": "omitted", "reason": "not_csv", "text": None}
    size = data.size if data.size is not None else data.path.stat().st_size
    if size > _INLINE_CSV_BYTES:
        return {"status": "omitted", "reason": "size_limit", "text": None}
    message = f"FILE_CHANGED: {data.id}@{data.revision} while reading inline CSV"
    raw = read_bounded(data.path, _INLINE_CSV_BYTES, message)
    require(digest_bytes(raw) == data.verification["observed_sha256"], message)
    try:
        return {"status": "included", "reason": "verified_utf8_csv", "text": raw.decode("utf-8")}
    except UnicodeDecodeError:
        return {"status": "omitted", "reason": "invalid_utf8", "text": None}


def _recorded_decisions(project, citations):
    decisions = []
    for item in citations:
        if item["status"] != "found" or not item["mention"].startswith("DEC-"):
            continue
        decision = project.get_decision(item["ref"])
        entry = {"ref": decision["ref"], "status": "recorded", "approval": decision["approval"],
                 "record_status": decision["record_status"],
                 "scientific_status": (decision["scientific"] or {}).get("scientific_status"),
                 "unknown": decision["unknown"], "imported_claim": decision["imported_claim"],
                 "omitted_fields": []}
        for field, value in (("text", decision["text"]), ("rationale", decision["reason"])):
            entry[field] = None
            if isinstance(value, str):
                if len(value) <= _DECISION_FIELD_BYTES and len(value.encode("utf-8")) <= _DECISION_FIELD_BYTES:
                    entry[field] = value
                else:
                    entry["omitted_fields"].append(field)
        decisions.append(entry)
    return decisions


def _reject_unversioned(value):
    require(not isinstance(value, str) or "@" in value, "EXACT_REF: input_ref and output_ref require ID@revision")


def _checked(project, selected_ref):
    item = {"ref": None, "status": "verification_error", "path": None,
            "observed_sha256": None, "verification_error": None}
    try:
        record = project._record(selected_ref, "data")
    except BundleError as exc:
        item["verification_error"] = str(exc)
        return item, None
    item["ref"] = project._ref(record)
    try:
        verified = project.resolve_data(ref=item["ref"], verify="sha256")
    except BundleError as exc:
        item["verification_error"] = str(exc)
        return item, record
    item.update(status="verified", path=str(verified.path),
                observed_sha256=verified.verification["observed_sha256"])
    return item, record


def _execution(project, producer, output_ref):
    def unknown(reason, start_status="unknown", start_authenticity=None):
        return {"scope": "exact_producer_revision", "status": "unknown", "reason": reason,
                "relationship": "not_recorded", "receipt_ref": None, "run_ref": None,
                "start_status": start_status, "start_authenticity": start_authenticity,
                "input_consumption": "unknown", "scientific_validity": "unknown", "authenticity": None}
    if producer is None:
        return unknown("producer_unknown")
    try:
        start = project.get_execution(producer)
    except BundleError as exc:
        return unknown(str(exc))
    start_status = start["status"]
    if producer["revision"] != 1:
        return unknown("terminal_receipt_not_recorded", start_status, start.get("authenticity"))
    try:
        terminal = project._record({**producer, "revision": 2}, "analysis")
    except BundleError:
        return unknown("terminal_receipt_not_recorded", start_status, start.get("authenticity"))
    try:
        receipt = project.get_execution(project._ref(terminal))
    except BundleError as exc:
        return unknown(str(exc), start_status, start.get("authenticity"))
    bound = receipt.get("run_ref") == producer and any(
        item.get("status") == "registered" and item.get("record_ref") == output_ref
        for item in receipt.get("outputs", []))
    if receipt["status"] == "unknown" or not bound:
        return unknown("terminal_receipt_not_bound_to_exact_output", start_status, start.get("authenticity"))
    return {"scope": "exact_producer_revision", "status": receipt["status"], "reason": receipt.get("error"),
            "relationship": "registered_output", "receipt_ref": deepcopy(receipt.get("receipt_ref")),
            "run_ref": deepcopy(receipt.get("run_ref")),
            "start_status": start_status, "start_authenticity": start.get("authenticity"),
            "input_consumption": receipt.get("input_consumption", "unknown"),
            "scientific_validity": receipt.get("scientific_validity", "unknown"),
            "authenticity": receipt.get("authenticity")}


def inspect_handoff(project, input_ref, output_ref):
    """Verify caller-selected files and report only their recorded handoff links."""
    _reject_unversioned(input_ref)
    _reject_unversioned(output_ref)
    input_item, input_record = _checked(project, input_ref)
    try:
        selected_output = project._record(output_ref, "data")
    except BundleError:
        selected_output = None
    if input_record is not None and selected_output is not None and project._ref(input_record) == project._ref(selected_output):
        output_item, output = deepcopy(input_item), input_record
    else:
        output_item, output = _checked(project, output_ref)
    producer = (output.get("scope") or {}).get("transformation_ref") if output is not None else None
    try:
        producer_record = project._record(producer, "analysis") if producer is not None else None
    except BundleError:
        producer, producer_record = None, None
    if producer_record is None or producer_record.get("inputs") is None or input_item["ref"] is None:
        linkage = "unknown"
    else:
        linkage = "listed" if input_item["ref"] in producer_record["inputs"] else "not_listed"
    return {"next_task": deepcopy(project.state["project"]["next_task"]),
            "registry_revision": project.state["state_revision"], "unsaved": project.unsaved,
            "input": input_item, "output": output_item,
            "producer": {"status": "declared" if producer_record is not None else "unknown",
                         "ref": deepcopy(producer), "name": producer_record["name"] if producer_record is not None else None},
            "input_linkage": {"scope": "declared_producer_inputs", "status": linkage,
                              "qualification": "declared_link_only_not_input_consumption"},
            "execution_evidence": _execution(project, producer, output_item["ref"])}
