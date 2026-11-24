import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from biodataledger import BundleError, ProjectBundle
from biodataledger.execution import ExecutionError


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
        unhashed = self.project.register_data("input.csv", "unhashed")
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


if __name__ == "__main__":
    unittest.main()
