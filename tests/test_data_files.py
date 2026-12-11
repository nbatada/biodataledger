"""Exact DATA file lookup and verified ordinary registration retries."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from biodataledger import BundleError, ProjectBundle
from biodataledger.core import canonical, fingerprint


class DataFileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project = ProjectBundle.create("file lookup", self.root)

    def file(self, name, data=b"abc"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def test_lookup_uses_stored_locators_even_when_files_are_missing(self):
        first = self.file("a/source.csv")
        self.file("b/source.csv")
        a = self.project.register_data(first, "input", name="display label")
        b = self.project.register_data("b/source.csv", "table")
        self.project.register_data("https://example.invalid/sets/source.csv?download=1", "remote")
        latest = self.project.update_record(a, {"name": "renamed"}, "correct label")
        self.project.update_record(b, {"status": "inactive"}, "retire table")
        first.unlink()
        state = canonical(self.project.state)
        with patch.object(Path, "stat", side_effect=AssertionError("unexpected filesystem probe")), patch.object(Path, "open", side_effect=AssertionError("unexpected payload read")), patch("os.scandir", side_effect=AssertionError("unexpected crawl")):
            direct = self.project.find_data(path="a/source.csv")
            self.assertEqual(direct, self.project.find_data(path=first))
            self.assertEqual(direct["items"], [{"ref": latest, "locator": {"kind": "project", "value": "a/source.csv"}, "role": "input", "name": "renamed", "status": "active"}])
            page = self.project.find_data(filename="source.csv", limit=1)
            self.assertEqual((page["total"], page["next_offset"]), (2, 1))
            next_page = self.project.find_data(filename="source.csv", limit=1, offset=page["next_offset"])
            self.assertEqual(next_page["items"][0]["locator"]["kind"], "uri")
            self.assertEqual(self.project.find_data(filename="display label")["total"], 0)
            self.assertEqual(self.project.find_data(filename="SOURCE.csv")["total"], 0)
            history = self.project.find_data(filename="source.csv", historical=True)
            self.assertEqual(history["total"], 5)
            self.assertEqual([item["status"] for item in history["items"]][:4], ["active", "active", "active", "inactive"])
        self.assertEqual(canonical(self.project.state), state)
        for kwargs in ({}, {"filename": "a/source.csv"}, {"filename": "source.csv", "path": first}, {"path": first, "historical": 1}, {"path": first, "limit": -1}):
            with self.assertRaises(BundleError):
                self.project.find_data(**kwargs)

    def test_exact_retry_and_conflicts_preserve_state(self):
        source = self.file("a/source.csv")
        ref = self.project.ensure_data("a/source.csv", "input", context={"b": [None, True], "a": 1})
        self.assertIsNotNone(self.project.get_data(ref=ref).sha256)
        self.project.save()
        self.project = ProjectBundle.open(self.root)
        state = canonical(self.project.state)
        self.assertEqual(self.project.ensure_data(source, "input", name="source.csv", context={"a": 1, "b": [None, True]}), ref)
        for kwargs in ({}, {"name": "other"}, {"context": {"a": True, "b": [None, True]}}, {"hash": False}, {"provenance": {"file": "captured"}}):
            with self.assertRaises(BundleError):
                self.project.ensure_data(source, "input", **kwargs)
        source.write_bytes(b"def")
        with self.assertRaisesRegex(BundleError, "DIGEST_MISMATCH"):
            self.project.ensure_data(source, "input", context={"a": 1, "b": [None, True]})
        self.assertEqual(canonical(self.project.state), state)
        self.assertFalse(self.project.unsaved)
        self.assertNotEqual(self.project.ensure_data(source, "other"), ref)

    def test_legacy_duplicates_lifecycle_and_unsafe_targets(self):
        source = self.file("source.csv")
        ref = self.project.register_data(source, "input", hash=True)
        other = self.project.register_data(source, "input", hash=True)
        legacy = self.project.register_data(source, "legacy", hash=False)
        with self.assertRaisesRegex(BundleError, "ambiguous"):
            self.project.ensure_data(source, "input")
        with self.assertRaisesRegex(BundleError, "MISSING_DIGEST"):
            self.project.ensure_data(source, "legacy")
        self.project.update_record(other, {"status": "inactive"}, "resolve duplicate")
        self.assertEqual(self.project.ensure_data(source, "input"), ref)
        self.project.update_record(legacy, {"status": "inactive"}, "retire")
        with self.assertRaisesRegex(BundleError, "inactive"):
            self.project.ensure_data(source, "legacy")
        self.project.update_record(ref, {"params": {"seed": 1}}, "record provenance")
        with self.assertRaisesRegex(BundleError, "plain"):
            self.project.ensure_data(source, "input")
        for candidate in (self.root, "https://example.invalid/x", "missing.csv"):
            with self.assertRaises(BundleError):
                self.project.ensure_data(candidate, "other")
        with self.assertRaisesRegex(BundleError, "regular file"):
            self.project.ensure_data("/dev/null", "other")

    def test_rebinding_does_not_change_requested_file(self):
        with tempfile.TemporaryDirectory() as outside:
            external = Path(outside).resolve() / "external.csv"
            external.write_bytes(b"abc")
            ref = self.project.ensure_data(external, "input")
            replacement = self.file("replacement.csv")
            self.project.rebind_external(ref, replacement, "verified alternate host copy")
            state = canonical(self.project.state)
            with self.assertRaisesRegex(BundleError, "binding"):
                self.project.ensure_data(external, "input")
            with self.assertRaisesRegex(BundleError, "binding"):
                self.project.ensure_data(external, "new-role")
            with self.assertRaisesRegex(BundleError, "binding"):
                self.project.ensure_data(replacement, "input")
            self.assertEqual(self.project.find_data(path=external)["items"][0]["ref"], ref)
            self.assertEqual(self.project.find_data(path=replacement)["total"], 0)
            self.assertEqual(canonical(self.project.state), state)

    def test_first_capture_rejects_a_file_that_changes_while_hashing(self):
        source = self.file("growing.csv")
        state = canonical(self.project.state)

        def change_then_hash(path):
            path.write_bytes(b"longer payload")
            return fingerprint(path)

        with patch("biodataledger.core.fingerprint", side_effect=change_then_hash) as capture:
            with self.assertRaisesRegex(BundleError, "FILE_CHANGED"):
                self.project.ensure_data(source, "input")
            capture.assert_called_once_with(source)
        self.assertEqual(canonical(self.project.state), state)

    def test_moved_records_and_imported_external_paths(self):
        source = self.file("old.csv")
        new_path = self.file("new.csv")
        old_ref = self.project.ensure_data(source, "input")
        self.project.update_record(old_ref, {"path": new_path}, "move recorded locator")
        with self.assertRaisesRegex(BundleError, "historical"):
            self.project.ensure_data(source, "input")
        source.unlink()
        source.symlink_to(new_path)
        with self.assertRaisesRegex(BundleError, "symbolic-link"):
            self.project.ensure_data(source, "input")
        self.assertEqual(self.project.find_data(path=source, historical=True)["items"][0]["ref"], old_ref)
        with tempfile.TemporaryDirectory() as outside:
            external = Path(outside).resolve() / "external.csv"
            external.write_bytes(b"abc")
            ref = self.project.ensure_data(external, "external input")
            self.project.save()
            archive = self.root / "context.zip"
            self.project.export_zip(self.project.preview_export("context"), archive)
            imported = ProjectBundle.import_zip(archive, self.root / "imported")
            self.assertEqual(imported.find_data(path=external)["items"][0]["ref"], ref)
            with self.assertRaisesRegex(BundleError, "imported"):
                imported.ensure_data(external, "external input")
            self.assertFalse(imported.unsaved)

    @unittest.skipUnless(os.environ.get("BDL_R_LIB"), "installed R package required")
    def test_native_round_trip(self):
        self.file("py.csv")
        self.file("r.csv")
        py_ref = self.project.ensure_data("py.csv", "input", details_map={"b": [True, None], "a": 1.25})
        self.project.register_data("https://example.invalid/archive/remote.csv?format=raw", "remote")
        self.project.save()
        other_source = self.file("read-only/empty.csv")
        other = ProjectBundle.create("empty JSON key", other_source.parent)
        other.ensure_data("empty.csv", "input", details_map={"": "empty key"})
        other.save()
        subprocess.run(["Rscript", "--vanilla", "-e", '''
          library(BioDataLedger, lib.loc = Sys.getenv("BDL_R_LIB"))
          args <- commandArgs(TRUE)
          project <- ProjectBundle$open(args[[1L]])
          original <- project$find_data(filename = "py.csv")$items[[1L]]$ref
          stopifnot(project$find_data(filename = "remote.csv")$items[[1L]]$locator$kind == "uri")
          stopifnot(original$id == args[[2L]], identical(original, project$ensure_data(
            "py.csv", "input", details_map = list(a = 1.25, b = list(TRUE, NULL)))))
          other <- ProjectBundle$open(args[[3L]])
          empty <- other$find_data(filename = "empty.csv")$items[[1L]]$ref
          stopifnot(identical(empty, other$ensure_data("empty.csv", "input", details_map = setNames(list("empty key"), ""))))
          conflict <- try(other$ensure_data("empty.csv", "input", details_map = setNames(list("changed"), "")), silent = TRUE)
          stopifnot(inherits(conflict, "try-error"), !other$status()$unsaved)
          project$ensure_data("r.csv", "input", details_map = list(b = list(TRUE, NULL), a = 1.25))
          project$save()
        ''', str(self.root), py_ref["id"], str(other_source.parent)], check=True, capture_output=True, text=True)
        reopened = ProjectBundle.open(self.root)
        r_ref = reopened.find_data(filename="r.csv")["items"][0]["ref"]
        self.assertEqual(reopened.ensure_data("r.csv", "input", details_map={"a": 1.25, "b": [True, None]}), r_ref)
        self.assertFalse(reopened.unsaved)
