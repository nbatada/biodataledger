from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import subprocess
import sysconfig
import tempfile
import unittest
from unittest.mock import patch

from biodataledger import BundleError, ProjectBundle
from biodataledger.execution import ExecutionError
from biodataledger.handoff import main as resume_main


class HandoffInspectionTests(unittest.TestCase):
    maxDiff = None
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "input.csv").write_text("sample,value\nS1,1\n")
        (self.root / "run.py").write_text(
            "from pathlib import Path\n"
            "def good(inputs, params, seeds, outputs): Path(outputs[0]).write_text('sample,value\\nS1,2\\n')\n"
            "def partial(inputs, params, seeds, outputs):\n Path(outputs[0]).write_text('sample,value\\nS1,3\\n'); raise RuntimeError('synthetic failure')\n")
        self.project = ProjectBundle.create("Synthetic handoff", self.root)
        self.input = self.project.register_data("input.csv", "input", hash=True)
        self.analysis = self.project.register_analysis("full producer name", [self.input], code="run.py")
        self.project.set_context({"next_task": "Review retained table: " + "x" * 400})

    def successful_output(self):
        receipt = self.project.run_analysis(self.analysis, "good", [{"path": "result.csv", "kind": "result"}])
        return receipt, receipt["outputs"][0]["record_ref"]

    def test_exact_success_and_cross_language_parity(self):
        receipt, output = self.successful_output()
        report = self.project.inspect_handoff(self.input, output)
        self.assertEqual(report["next_task"], "Review retained table: " + "x" * 400)
        self.assertEqual(report["registry_revision"], self.project.state["state_revision"])
        self.assertFalse(report["unsaved"])
        self.assertEqual(report["input"]["status"], "verified")
        self.assertEqual(report["output"]["status"], "verified")
        self.assertEqual(report["producer"], {"status": "declared", "ref": receipt["run_ref"], "name": "full producer name execution"})
        self.assertEqual(report["input_linkage"]["status"], "listed")
        evidence = report["execution_evidence"]
        self.assertEqual((evidence["status"], evidence["relationship"], evidence["receipt_ref"]),
                         ("succeeded", "registered_output", receipt["receipt_ref"]))
        self.assertEqual(evidence["input_consumption"], "unknown")
        request = self.root / "handoff-request.json"
        request.write_text(json.dumps({"input_ref": self.input, "output_ref": output}))
        env = dict(os.environ); library = env.get("BDL_R_LIB", str(Path(__file__).resolve().parents[1] / ".r-library"))
        env["R_LIBS_USER"] = os.pathsep.join(filter(None, (library, env.get("R_LIBS_USER", ""))))
        result = subprocess.run(["Rscript", "--vanilla", str(Path(__file__).with_name("r_handoff_exchange.R")), str(self.root), str(request)],
                                capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout), report)

    def test_imported_terminal_receipt_remains_qualified_on_read_only_inspection(self):
        _, output = self.successful_output()
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            archive = folder / "handoff.zip"
            self.project.export_zip(self.project.preview_export("working"), archive)
            imported = ProjectBundle.import_zip(archive, folder / "imported")
            registry = imported.root / ".nb_project_bundle" / "project.json"
            before = registry.read_bytes()
            report = imported.inspect_handoff(self.input, output)
            evidence = report["execution_evidence"]
            self.assertEqual(evidence["status"], "succeeded")
            self.assertEqual(evidence["authenticity"], "untrusted_imported_claim")
            self.assertEqual(evidence["start_authenticity"], "untrusted_imported_claim")
            self.assertEqual(registry.read_bytes(), before)
            self.assertFalse(imported.unsaved)

    def test_failed_partial_output_and_unknown_unrecorded_execution(self):
        with self.assertRaises(ExecutionError) as raised:
            self.project.run_analysis(self.analysis, "partial", [{"path": "partial.csv", "kind": "result"}])
        output = raised.exception.receipt["outputs"][0]["record_ref"]
        evidence = self.project.inspect_handoff(self.input, output)["execution_evidence"]
        self.assertEqual((evidence["status"], evidence["relationship"]), ("failed", "registered_output"))
        manual = self.project.register_result("input.csv", self.analysis, hash=True)
        unknown = self.project.inspect_handoff(self.input, manual)["execution_evidence"]
        self.assertEqual((unknown["status"], unknown["start_status"]), ("unknown", "unknown"))

    def test_independent_failures_and_unversioned_rejection(self):
        _, output = self.successful_output()
        wrong = {**self.input, "id": "DATA-999"}
        report = self.project.inspect_handoff(wrong, output)
        self.assertEqual(report["input"]["status"], "verification_error")
        self.assertIsNone(report["input"]["ref"])
        (self.root / "result.csv").write_text("sample,value\nS1,9\n")
        report = self.project.inspect_handoff(self.input, output)
        self.assertEqual(report["input"]["status"], "verified")
        self.assertIn("DIGEST_MISMATCH", report["output"]["verification_error"])
        with self.assertRaisesRegex(BundleError, "EXACT_REF"):
            self.project.inspect_handoff("DATA-001", output)
        unhashed = self.project.register_data("input.csv", "unhashed", hash=False)
        report = self.project.inspect_handoff(unhashed, output)
        self.assertIn("MISSING_DIGEST", report["input"]["verification_error"])

    def test_wrong_but_verified_input_is_not_a_declared_producer_input(self):
        _, output = self.successful_output()
        (self.root / "other.csv").write_text("sample,value\nS2,4\n")
        other = self.project.register_data("other.csv", "other", hash=True)
        report = self.project.inspect_handoff(other, output)
        self.assertEqual((report["input"]["status"], report["output"]["status"]), ("verified", "verified"))
        self.assertEqual(report["input_linkage"]["status"], "not_listed")

    def test_same_exact_ref_is_hashed_once(self):
        calls = []
        original = self.project._verify_file
        def checked(record, *args, **kwargs):
            calls.append(record["id"] + "@" + str(record["revision"]))
            return original(record, *args, **kwargs)
        self.project._verify_file = checked
        try:
            report = self.project.inspect_handoff(self.input, self.input)
        finally:
            self.project._verify_file = original
        self.assertEqual(report["input"]["status"], "verified")
        self.assertEqual(calls, ["DATA-001@1"])


class ResumeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.project = ProjectBundle.create("Synthetic resume", self.root)

    def r_resume(self):
        env = dict(os.environ)
        library = env.get("BDL_R_LIB", str(Path(__file__).resolve().parents[1] / ".r-library"))
        env["R_LIBS_USER"] = os.pathsep.join(filter(None, (library, env.get("R_LIBS_USER", ""))))
        result = subprocess.run(["Rscript", "--vanilla", str(Path(__file__).with_name("r_handoff_exchange.R")), str(self.root), "resume"],
                                capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def cli_resume(self, *args):
        launcher = Path(sysconfig.get_path('scripts')) / ('bdl-resume.exe' if os.name == 'nt' else 'bdl-resume')
        return subprocess.run([str(launcher), *args], cwd=self.root, capture_output=True, text=True, timeout=10)

    def figure_table(self, raw=b"sample,value\nS1,1\n", *, name="table.csv"):
        (self.root / name).write_bytes(raw)
        (self.root / "plot.svg").write_text("<svg/>")
        producer = self.project.register_analysis("Original producer", [])
        table = self.project.register_result(name, producer, hash=True, observation_unit="sample")
        figure = self.project.register_figure("plot.svg", "plot", analysis=producer,
            figure_sources={"rendering_inputs": [table], "relationship": "declared"})
        return producer, table, figure

    def assert_figure_table_refused(self, message):
        result = self.cli_resume("--figure-table")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertIn(message, result.stderr)

    def test_figure_table_verifies_exact_historical_refs_and_recorded_decisions(self):
        raw = "sample,value\r\nSá,1\r\n".encode("utf-8")
        producer, table, figure = self.figure_table(raw)
        decision = self.project.record_decision("Use the first table", "The figure uses that revision", [figure])
        self.project.update_record(decision, {"name": "Newer decision"}, "revision")
        long_decision = self.project.record_decision("é" * 600, "Recorded reason", [figure])
        typed_decision = self.project.record_scientific_decision(
            "Earlier annotation", "Historical record", [{"ref": producer, "annotation": "A"}],
            scientific_status="superseded")
        inactive = self.project.update_record(typed_decision, {"status": "inactive"}, "lifecycle correction")
        self.project.record_decision("Uncited", "No task linkage", [figure])
        self.project.update_record(producer, {"name": "Newer producer"}, "revision")
        (self.root / "replacement.csv").write_text("sample,value\nS2,9\n")
        newer_table = self.project.register_result("replacement.csv", producer, ref=table,
                                                   hash=True, observation_unit="cell")
        self.project.update_record(figure, {"figure_sources": {
            "rendering_inputs": [newer_table], "relationship": "declared"}}, "revision")
        self.project.save(next_task="Inspect this figure", refs=[figure, decision, long_decision, inactive])
        registry = self.root / ".nb_project_bundle" / "project.json"
        before = registry.read_bytes()

        result = self.cli_resume("--figure-table", str(self.root))
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report.pop("figure_table"), {
            "figure_ref": figure, "table_ref": table, "relationship": "declared",
            "path": str(self.project.get_data(ref=table).path), "recorded_row_unit": "sample",
            "registered_sha256": sha256(raw).hexdigest(), "observed_sha256": sha256(raw).hexdigest(),
            "producer": {"status": "declared", "ref": producer, "name": "Original producer"},
            "inline_csv": {"status": "included", "reason": "verified_utf8_csv", "text": raw.decode("utf-8")},
        })
        self.assertEqual(report.pop("recorded_decisions"), [
            {"ref": decision, "status": "recorded", "text": "Use the first table",
             "rationale": "The figure uses that revision", "omitted_fields": [],
             "approval": "not_authenticated", "imported_claim": None, "record_status": "active",
             "scientific_status": None, "unknown": ["legacy_untyped_decision"]},
            {"ref": long_decision, "status": "recorded", "text": None,
             "rationale": "Recorded reason", "omitted_fields": ["text"],
             "approval": "not_authenticated", "imported_claim": None, "record_status": "active",
             "scientific_status": None, "unknown": ["legacy_untyped_decision"]},
            {"ref": inactive, "status": "recorded", "text": "Earlier annotation",
             "rationale": "Historical record", "omitted_fields": [],
             "approval": "not_authenticated", "imported_claim": None, "record_status": "inactive",
             "scientific_status": "superseded", "unknown": []},
        ])
        (self.root / "table.csv").unlink()
        default = self.cli_resume()
        self.assertEqual(default.returncode, 0, default.stderr)
        self.assertEqual(json.loads(default.stdout), report)
        self.assertEqual(registry.read_bytes(), before)

    def test_figure_table_refuses_incomplete_or_ambiguous_references(self):
        producer, table, figure = self.figure_table()
        mention = f"{figure['id']}@{figure['revision']}"
        for text, message in [
            (f"Read {mention} in this task", "complete, interpreted"),
            (f"Read it\nRefs: {mention},", "complete, interpreted"),
            ("Read it\nRefs: " + ", ".join([mention] + [f"DEC-{i:03d}@1" for i in range(8)]),
             "complete, interpreted"),
            (f"Read it\nRefs: {mention}, FIG-999@1", "exactly one cited"),
            ("Read it\nRefs: FIG-999@1", "exactly one cited"),
        ]:
            with self.subTest(text=text):
                self.project.set_context({"next_task": text})
                self.project.save()
                self.assert_figure_table_refused(message)
        for inputs, relationship in [([table], "unknown"), ([table, table], "declared")]:
            with self.subTest(inputs=inputs, relationship=relationship):
                wrong = self.project.register_figure("plot.svg", "plot", analysis=producer,
                    figure_sources={"rendering_inputs": inputs, "relationship": relationship})
                self.project.save(next_task="Inspect this figure", refs=[wrong])
                self.assert_figure_table_refused("exactly one declared rendering input")

    def test_figure_table_refuses_changed_or_unhashed_bytes(self):
        producer, _, figure = self.figure_table()
        self.project.save(next_task="Inspect this figure", refs=[figure])
        (self.root / "table.csv").write_bytes(b"sample,value\nS1,9\n")
        self.assert_figure_table_refused("DIGEST_MISMATCH")
        unhashed = self.project.register_data("table.csv", "rendering", hash=False)
        wrong = self.project.register_figure("plot.svg", "plot", analysis=producer,
            figure_sources={"rendering_inputs": [unhashed], "relationship": "declared"})
        self.project.save(next_task="Inspect this figure", refs=[wrong])
        self.assert_figure_table_refused("MISSING_DIGEST")

    def test_figure_table_bounds_inline_and_checks_bytes_after_verification(self):
        raw = b"value\n" + b"1\n" * 4094
        _, _, large = self.figure_table(raw)
        self.project.save(next_task="Inspect this figure", refs=[large])
        out = io.StringIO()
        with redirect_stdout(out), patch("biodataledger.handoff.read_bounded", side_effect=AssertionError("unexpected second read")):
            self.assertEqual(resume_main(["--figure-table", str(self.root)]), 0)
        table = json.loads(out.getvalue())["figure_table"]
        self.assertEqual(table["observed_sha256"], sha256(raw).hexdigest())
        self.assertEqual(table["inline_csv"], {"status": "omitted", "reason": "size_limit", "text": None})

        for name, data, reason in [("bad.csv", b"value\n\xff\n", "invalid_utf8"),
                                   ("table.tsv", b"value\n2\n", "not_csv")]:
            with self.subTest(name=name):
                _, _, figure = self.figure_table(data, name=name)
                self.project.save(next_task="Inspect this figure", refs=[figure])
                result = self.cli_resume("--figure-table")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)["figure_table"]["inline_csv"],
                                 {"status": "omitted", "reason": reason, "text": None})

        _, _, small = self.figure_table(b"value\n1\n")
        self.project.save(next_task="Inspect this figure", refs=[small])
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), patch("biodataledger.handoff.read_bounded", return_value=b"value\n2\n"):
            with self.assertRaises(SystemExit) as raised:
                resume_main(["--figure-table", str(self.root)])
        self.assertEqual(raised.exception.code, 1)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("FILE_CHANGED", err.getvalue())

    def test_saved_exact_local_reference_is_read_only_and_matches_r(self):
        payload = self.root / "input.csv"
        payload.write_text("value\n1\n")
        original = self.project.register_data("input.csv", "input", hash=True)
        latest = self.project.update_record(original, {"name": "revised"}, "synthetic correction")
        self.project.set_context({"purpose": "Inspect retained results " + "é" * 200})
        text = "Inspect the earlier revision " + "é" * 200
        self.assertTrue(self.project.resume()["unsaved"])
        self.project.save(next_task=text, refs=[original])
        payload.unlink()
        registry = self.root / ".nb_project_bundle" / "project.json"
        before = registry.read_bytes()
        opened = ProjectBundle.open(self.root)
        with patch.object(Path, "open", side_effect=AssertionError("unexpected file access")), \
             patch.object(Path, "stat", side_effect=AssertionError("unexpected filesystem check")):
            report = opened.resume()
        self.assertEqual(report["next_task"], text + "\nRefs: DATA-001@1")
        self.assertEqual(report["purpose"], "Inspect retained results " + "é" * 200)
        self.assertEqual(report["project"], {"id": original["project_id"], "name": "Synthetic resume"})
        self.assertEqual(report["status"], "recorded_task")
        self.assertEqual(report["registry_revision"], opened.state["state_revision"])
        self.assertEqual(report["citations"], [{"mention": "DATA-001@1", "status": "found", "ref": original}])
        self.assertEqual(latest["revision"], 2)
        self.assertFalse(report["unsaved"])
        self.assertEqual(self.r_resume(), report)
        command = self.cli_resume(str(self.root))
        self.assertEqual(command.returncode, 0, command.stderr)
        self.assertEqual(command.stderr, '')
        self.assertEqual(command.stdout.count('\n'), 1)
        self.assertEqual(json.loads(command.stdout), report)
        self.assertEqual(registry.read_bytes(), before)

    def test_cli_uses_cwd_and_reports_missing_or_malformed_registry(self):
        command = self.cli_resume()
        self.assertEqual(command.returncode, 0, command.stderr)
        self.assertEqual(json.loads(command.stdout), self.project.resume())
        missing = self.cli_resume('missing-project')
        self.assertNotEqual(missing.returncode, 0)
        self.assertEqual(missing.stdout, '')
        self.assertIn('project registry missing', missing.stderr)
        (self.root / '.nb_project_bundle' / 'project.json').write_text('{')
        malformed = self.cli_resume()
        self.assertNotEqual(malformed.returncode, 0)
        self.assertEqual(malformed.stdout, '')
        self.assertIn('malformed JSON', malformed.stderr)
        (self.root / '.nb_project_bundle' / 'project.json').write_text('{"state_revision":' + '1' * 5000 + '}')
        oversized = self.cli_resume()
        self.assertNotEqual(oversized.returncode, 0)
        self.assertEqual(oversized.stdout, '')
        self.assertTrue(oversized.stderr.startswith('bdl-resume:'))
        self.assertNotIn('Traceback', oversized.stderr)

    def test_missing_legacy_malformed_and_bounded_citations(self):
        for task, task_status, citations_status in [
            (None, "no_recorded_task", "absent"),
            (" \r\n\u00a0\t", "no_recorded_task", "absent"),
            ("\u180e", "recorded_task", "absent"),
            ("Read https://example.org/path/DATA-001@1", "recorded_task", "absent"),
            ("Refs: foreign/DATA-001@1, DATA-001@1", "recorded_task", "uninterpreted"),
            ("Refs: DATA-001@1,", "recorded_task", "uninterpreted"),
            ("Refs: DATA-001@1\r\nRefs: DATA-001@1", "recorded_task", "uninterpreted"),
            (f"Refs: DATA-001@{2**53}", "recorded_task", "uninterpreted"),
            ("Refs: DATA-001@" + "9" * 100, "recorded_task", "uninterpreted"),
        ]:
            with self.subTest(task=task):
                self.project.set_context({"next_task": task})
                report = self.project.resume()
                self.assertIsNone(report["purpose"])
                self.assertEqual(report["next_task"], task if task_status == "recorded_task" else None)
                self.assertEqual((report["status"], report["citations_status"], report["citations"], report["citations_omitted"]),
                                 (task_status, citations_status, [], 0))
        first = f"DATA-001@{2**53 - 1}"
        mentions = [first] + [f"FIG-{i:03d}@1" for i in range(1, 10)]
        self.project.set_context({"next_task": "Check references\r\nRefs: " + ",\t".join([first] + mentions)})
        self.project.save()
        report = self.project.resume()
        self.assertEqual(report["citations_status"], "interpreted")
        self.assertEqual(report["citations_omitted"], 2)
        self.assertEqual(report["citations"], [{"mention": token, "status": "missing", "ref": None} for token in mentions[:8]])
        self.assertEqual(self.r_resume(), report)

    def test_writer_rejects_invalid_task_or_references_without_staging(self):
        (self.root / "input.csv").write_text("value\n1\n")
        exact = self.project.register_data("input.csv", "input")
        self.project.set_next_task("Keep this task", ["DATA-001@1"])
        self.project.save()
        before = self.project.resume()
        for text, refs in [(" ", []), ("Task\rRefs: DATA-001@1", []), ("New", [exact] * 9),
                           ("Task\0hidden", []), ("Task\ud800", []), ("New", [f"DATA-001@{2**53}"]),
                           ("New", ["DATA-001"]), ("New", [exact, "DATA-001@99"]),
                           ("New", [{**exact, "project_id": "foreign"}])]:
            with self.subTest(text=text, refs=refs), self.assertRaises(BundleError):
                self.project.set_next_task(text, refs)
            self.assertEqual(self.project.resume(), before)


if __name__ == "__main__":
    unittest.main()
