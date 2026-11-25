import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from biodataledger import BundleError, ProjectBundle
from biodataledger.presentation import KEY


class NamedOutputResolutionTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        (self.root / "result.csv").write_text("sample,value\nS1,1\n")
        (self.root / "other.csv").write_text("sample,value\nS2,2\n")
        self.project = ProjectBundle.create("Synthetic named output", self.root)

    def tag(self, ref, topic="ticket-018", description="shared-higher"):
        return self.project.set_presentation(ref, primary_topic=topic, description=description,
                                             generated_on="2026-11-24", reason="Synthetic output label")

    def result(self):
        source = self.project.register_data("result.csv", "input", hash=True)
        analysis = self.project.register_analysis("synthetic producer", [source])
        return self.tag(self.project.register_result("result.csv", analysis, hash=True)), analysis

    def test_resolves_exact_active_latest_data_and_native_parity(self):
        ref, producer = self.result()
        report = self.project.resolve_named_output("ticket-018", "shared-higher")
        self.assertEqual(report["ref"], ref)
        self.assertEqual(report["path"], str((self.root / "result.csv").resolve()))
        self.assertEqual(report["producer_ref"], producer)
        self.assertEqual(report["producer_name"], "synthetic producer")
        self.assertEqual(report["producer_status"], "declared")
        self.assertEqual(len(report["observed_sha256"]), 64)
        self.project.save_and_confirm()
        request = self.root / "named-output-request.json"
        request.write_text(json.dumps({"topic": "ticket-018", "description": "shared-higher"}))
        env = dict(os.environ)
        library = env.get("BDL_R_LIB", str(Path(__file__).resolve().parents[1] / ".r-library"))
        env["R_LIBS_USER"] = os.pathsep.join(filter(None, (library, env.get("R_LIBS_USER", ""))))
        script = Path(__file__).with_name("r_named_output_exchange.R")
        result = subprocess.run(["Rscript", "--vanilla", str(script), str(self.root), str(request)],
                                capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout), report)

    def test_unknown_producer_and_explicit_selection_failures(self):
        plain = self.tag(self.project.register_data("result.csv", "saved", hash=True))
        report = self.project.resolve_named_output("ticket-018", "shared-higher")
        self.assertEqual(report["ref"], plain)
        self.assertEqual((report["producer_ref"], report["producer_status"]), (None, "unknown"))
        other = self.tag(self.project.register_data("other.csv", "saved", hash=True))
        with self.assertRaisesRegex(BundleError, "AMBIGUOUS"):
            self.project.resolve_named_output("ticket-018", "shared-higher")
        inactive = self.project.update_record(plain, {"status": "inactive"}, "Synthetic retirement")
        self.assertNotEqual(inactive, plain)
        self.assertEqual(self.project.resolve_named_output("ticket-018", "shared-higher")["ref"], other)
        inactive_other = self.project.update_record(other, {"status": "inactive"}, "Synthetic retirement")
        self.assertIsNotNone(inactive_other)
        with self.assertRaisesRegex(BundleError, "NO_MATCH"):
            self.project.resolve_named_output("ticket-018", "shared-higher")

    def test_many_decoys_and_changed_selected_bytes_do_not_resolve(self):
        ref, _ = self.result()
        for index in range(101):
            decoy = self.project.register_data("other.csv", "saved", hash=True)
            self.tag(decoy, description="shared-higher-" + str(index))
        self.assertEqual(self.project.resolve_named_output("ticket-018", "shared-higher")["ref"], ref)
        (self.root / "result.csv").write_text("sample,value\nS1,2\n")
        with self.assertRaisesRegex(BundleError, "DIGEST_MISMATCH"):
            self.project.resolve_named_output("ticket-018", "shared-higher")
        self.assertEqual(ref["id"], "DATA-002")

    def test_malformed_matching_labels_do_not_bypass_descriptor_validation(self):
        self.project.register_data("result.csv", "saved", hash=True,
                                   **{KEY: {"primary_topic": "ticket-018", "description": "shared-higher"}})
        with self.assertRaisesRegex(BundleError, "NO_MATCH"):
            self.project.resolve_named_output("ticket-018", "shared-higher")


if __name__ == "__main__":
    unittest.main()
