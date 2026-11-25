"""Read-only inspection of retained project handoffs."""
import argparse
from copy import deepcopy
import json

from .core import BundleError, ProjectBundle, require


def main(argv=None):
    parser = argparse.ArgumentParser(description="Read the saved BioDataLedger next task as JSON.")
    parser.add_argument("project_dir", metavar="PROJECT_DIR", nargs="?", default=".",
                        help="project directory (default: current directory)")
    args = parser.parse_args(argv)
    try:
        report = ProjectBundle.open(args.project_dir).resume()
    except (ValueError, OSError, RuntimeError) as error:
        parser.exit(1, f"bdl-resume: {error}\n")
    print(json.dumps(report, separators=(",", ":"), allow_nan=False))
    return 0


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
