"""Regressions for the 2026-12-10 purpose-audit corrections."""
import os
import tempfile
import unittest
from pathlib import Path

from biodataledger import BundleError, ProjectBundle


class PurposeAuditFixTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name in ("x.csv", "y.csv"):
            (self.root / name).write_text(name + "\n")
        self.p = ProjectBundle.create("purpose audit", self.root)
        self.d = self.p.register_data("x.csv", "counts")
        self.e = self.p.register_data("y.csv", "other")
        self.a = self.p.register_analysis("analysis", [self.d])
        self.p.save()

    def test_text_refs_in_update_record_are_normalized_or_rejected_cleanly(self):
        self.p.update_record(self.a, {"inputs": ["DATA-002@1"]}, "text ref")
        self.p.update_record(self.e, {"inputs": ["DATA-001@1"]}, "text ref")
        with self.assertRaises(BundleError):
            self.p.update_record(self.e, {"details": {"parent": "DATA-001@1"}}, "unnormalized link")
        self.p.save()
        reopened = ProjectBundle.open(self.root)
        self.assertEqual(reopened.get_analysis("ANA-001@2").inputs[0]["id"], "DATA-002")

    def test_local_files_are_hashed_by_default(self):
        self.assertIsNotNone(self.p._record(self.d)["sha256"])
        self.assertEqual(self.p.resolve_data(self.d, verify="sha256").ref, self.d)
        self.assertIsNone(self.p._record(self.p.register_data("y.csv", "opt out", hash=False))["sha256"])

    def test_relative_path_shadowed_in_working_directory_is_refused(self):
        (self.root / "sub").mkdir()
        (self.root / "sub" / "x.csv").write_text("other\n")
        cwd = os.getcwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(self.root / "sub")
        with self.assertRaisesRegex(BundleError, "ambiguous relative path"):
            self.p.register_data("x.csv", "shadowed")
        os.chdir(self.root)
        self.assertEqual(self.p._record(self.p.register_data("x.csv", "same"))["locator"]["value"], "x.csv")

    def test_concurrent_writers_merge_and_true_conflicts_refuse(self):
        one, two = ProjectBundle.open(self.root), ProjectBundle.open(self.root)
        first, second = one.register_data("x.csv", "one"), two.register_data("y.csv", "two")
        self.assertNotEqual(first["id"], second["id"])
        one.set_current(first, "one", "writer one")
        two.set_current(second, "two", "writer two")
        one.save(next_task="from one")
        two.save()
        merged = ProjectBundle.open(self.root)
        self.assertEqual({merged.get_data(purpose=p).ref["id"] for p in ("one", "two")}, {first["id"], second["id"]})
        self.assertEqual(merged.resume()["next_task"], "from one")
        three, four = ProjectBundle.open(self.root), ProjectBundle.open(self.root)
        three.update_record(self.d, {"name": "three"}, "rename")
        four.update_record(self.d, {"name": "four"}, "rename")
        three.save()
        with self.assertRaisesRegex(BundleError, "stale state"):
            four.save()
        self.assertTrue(four.unsaved)
        five, six = ProjectBundle.open(self.root), ProjectBundle.open(self.root)
        five.ensure_data("y.csv", "shared")
        six.ensure_data("y.csv", "shared")
        five.save()
        with self.assertRaisesRegex(BundleError, "same file registered concurrently"):
            six.save()
        self.assertEqual(ProjectBundle.open(self.root).ensure_data("y.csv", "shared")["id"], five.get_data(role="shared").ref["id"])

    def test_rebase_refuses_records_staged_under_an_older_figure_policy(self):
        (self.root / "figure.svg").write_text("<svg/>\n")
        guarded, stale = ProjectBundle.open(self.root), ProjectBundle.open(self.root)
        guarded.require_approved_figures("renderers only")
        guarded.save()
        stale.register_figure("figure.svg", "plot", inputs=[self.d])
        with self.assertRaisesRegex(BundleError, "figure_policy changed"):
            stale.save()
        self.assertTrue(stale.unsaved)
        governed, selector = ProjectBundle.open(self.root), ProjectBundle.open(self.root)
        governed.set_context({"authorities": ["external manifest"]})
        governed.save()
        selector.set_current(self.e, "other", "stale selection")
        with self.assertRaisesRegex(BundleError, "authorities changed"):
            selector.save()


if __name__ == "__main__":
    unittest.main()
