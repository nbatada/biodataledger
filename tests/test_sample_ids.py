import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from biodataledger import ProjectBundle


class SampleIdComparisonTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        self.project = ProjectBundle.create("synthetic ID comparison", self.root)

    def tearDown(self):
        self.folder.cleanup()

    def test_exact_differences_and_empty_lists(self):
        report = self.project.compare_sample_ids(["S1", "S2", "S3"], ["S2", "S4"])
        self.assertEqual(report["status"], "MISMATCH")
        self.assertEqual(report["missing_ids"], ["S1", "S3"])
        self.assertEqual(report["extra_ids"], ["S4"])
        self.assertEqual(report["missing_count"], 2)
        self.assertEqual(report["extra_count"], 1)
        empty = self.project.compare_sample_ids([], [])
        self.assertEqual(empty["status"], "MATCH")
        self.assertEqual((empty["expected_count"], empty["observed_count"]), (0, 0))
        self.assertEqual(self.project.compare_sample_ids(["S2", "S1"], ["S1", "S2"])["status"], "MATCH")
        substitution = self.project.compare_sample_ids(["S1", "S2"], ["S1", "S3"])
        self.assertEqual((substitution["missing_ids"], substitution["extra_ids"]), (["S2"], ["S3"]))
        self.assertEqual(self.project.compare_sample_ids(["Sample 01"], ["Sample 01"])["status"], "MATCH")

    def test_absent_invalid_and_duplicate_evidence_do_not_compare(self):
        absent = self.project.compare_sample_ids(None, [])
        self.assertEqual(absent["status"], "UNKNOWN")
        self.assertEqual(absent["unknown"], ["expected_ids_absent"])
        duplicate = self.project.compare_sample_ids(["S1", "S1"], ["S1"])
        self.assertEqual(duplicate["status"], "INVALID")
        self.assertEqual(duplicate["duplicate_expected_ids"], ["S1"])
        self.assertIsNone(duplicate["missing_ids"])
        self.assertIsNone(duplicate["missing_count"])
        invalid = self.project.compare_sample_ids(["S1", " "], ["S1"])
        self.assertEqual(invalid["status"], "INVALID")
        self.assertEqual(invalid["invalid_expected_positions"], [2])
        self.assertIsNone(invalid["missing_ids"])

    def test_read_only_and_native_r_parity(self):
        registry = self.root / ".nb_project_bundle" / "project.json"
        before = registry.read_bytes()
        report = self.project.compare_sample_ids(["L1", "L3"], ["L2", "L3"])
        self.assertEqual(before, registry.read_bytes())
        self.assertFalse(self.project.unsaved)
        env = dict(os.environ)
        library = env.get("BDL_R_LIB", str(Path(__file__).resolve().parents[1] / ".r-library"))
        env["R_LIBS_USER"] = os.pathsep.join(filter(None, (library, env.get("R_LIBS_USER", ""))))
        script = Path(__file__).with_name("r_sample_ids_exchange.R")
        for expected_ids, observed_ids in ((["L1", "L3"], ["L2", "L3"]),
                                           (None, ["L1"]),
                                           (["L1", "L1"], ["L1"]),
                                           (["L1", " L2"], ["L1"])):
            request = self.root / "sample-id-request.json"
            request.write_text(json.dumps({"expected_ids": expected_ids, "observed_ids": observed_ids}))
            result = subprocess.run(["Rscript", "--vanilla", str(script), str(self.root), str(request)],
                                    capture_output=True, text=True, env=env, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(json.loads(result.stdout), self.project.compare_sample_ids(expected_ids, observed_ids))


if __name__ == "__main__":
    unittest.main()
