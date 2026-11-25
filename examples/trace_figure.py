"""Print verified evidence for a figure with one declared plotting table."""
import argparse
import json
import re

from biodataledger import ProjectBundle


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir")
    parser.add_argument("figure_ref", help="exact revision, e.g. FIG-001@1")
    parser.add_argument("--project-id", help="expected project UUID from the ticket")
    args = parser.parse_args()
    if not re.fullmatch(r"FIG-[0-9]+@[1-9][0-9]*", args.figure_ref):
        parser.error("supply an exact FIG ID@revision")

    figure = args.figure_ref
    if args.project_id:
        record_id, revision = figure.split("@")
        figure = {"project_id": args.project_id, "id": record_id, "revision": int(revision)}
    try:
        project = ProjectBundle.open(args.project_dir)
        project.status()
        info = project.get_info(figure, limit=2)
        inputs = info["rendering_inputs"]
        if inputs["relationship"] != "declared" or inputs["total"] != 1:
            parser.exit(1, f"Expected one declared plotting table. Found {inputs['total']} "
                           f"rendering inputs with relationship {inputs['relationship']}.\n")
        data = project.resolve_data(ref=inputs["items"][0]["ref"], verify="sha256")
    except (ValueError, OSError) as exc:
        parser.exit(1, f"{exc}\n")
    print(json.dumps({
        "figure_ref": info["ref"],
        "relationship": inputs["relationship"],
        "table_ref": data.ref,
        "path": str(data.path),
        "recorded_row_unit": (data.scope or {}).get("observation_unit"),
        "observed_sha256": data.verification["observed_sha256"],
    }, indent=2))


if __name__ == "__main__":
    main()
