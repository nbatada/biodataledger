from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from biodataledger import ProjectBundle
from biodataledger.checkpoint import restore_script
from biodataledger.handoff import main as resume_main


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "input.csv").write_text("sample,value\nS1,1\n")
        self.project = ProjectBundle.create("Synthetic checkpoint", self.root, purpose="Normalize counts")
        self.input = self.project.register_data("input.csv", "input", hash=True)
        self.project.set_current(self.input, "counts", "selected input")

    def session(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(resume_main(["--session", str(self.root)]), 0)
        return json.loads(out.getvalue())

    def test_each_checkpoint_commits_and_a_new_process_restores_objects(self):
        first = self.project.checkpoint("load counts", {"table": {"S1": 1}, "n": 3}, next_task="Normalize", refs=["DATA-001@1"])
        second = self.project.checkpoint("normalize", {"table": {"S1": 1}, "scaled": [0.5]})
        self.assertEqual(second["objects"][0]["ref"], first["objects"][0]["ref"])
        self.assertFalse(self.project.unsaved)
        namespace = {}
        self.assertEqual(ProjectBundle.open(self.root).restore(namespace), ["table", "n", "scaled"])
        self.assertEqual(namespace, {"table": {"S1": 1}, "n": 3, "scaled": [0.5]})
        report = self.session()
        self.assertEqual([item["step"] for item in report["last_steps"]], ["load counts", "normalize"])
        self.assertEqual(report["current_data"], {"counts": "DATA-001@1"})
        self.assertEqual(report["next_task"], "Normalize\nRefs: DATA-001@1")
        self.assertEqual(report["checkpoint"]["task_source"], "carried_forward")
        self.assertIsNone(report["restore_scripts"]["r"])
        script = {}
        exec(report["restore_scripts"]["python"], script)
        self.assertEqual(script["scaled"], [0.5])

    def test_restore_follows_checkpoints_not_later_metadata_revisions(self):
        first = self.project.checkpoint("load", {"p": [1], "pickle": 2})["objects"][0]["ref"]
        self.project.checkpoint("update", {"p": [2]})
        self.project.update_record(first, {"name": "renamed"}, "metadata correction")
        self.project.save()
        script = {}
        ProjectBundle.open(self.root).restore(script)
        self.assertEqual((script["p"], script["pickle"]), ([2], 2))

    def test_crash_after_step_restores_earlier_unchanged_objects(self):
        self.project.checkpoint("Filtered counts", {"counts": [1, 2]}, next_task="Run DESeq")
        self.project.checkpoint("Ran DESeq", {"dds": {"fit": 1}}, next_task="Plot")
        report = self.session()
        self.assertEqual({item["name"]: item["saved_at_step"] for item in report["objects"]},
                         {"counts": "Filtered counts", "dds": "Ran DESeq"})
        restored = {}
        exec(report["restore_scripts"]["python"], restored)
        self.assertEqual((restored["counts"], restored["dds"]), ([1, 2], {"fit": 1}))

    def test_moved_project_restores_latest_objects_and_can_select_an_older_step(self):
        older = self.project.checkpoint("fit A", {"counts": ["A"], "fit": {"cohort": "A"}},
                                        next_task="Review fit A")
        latest = self.project.checkpoint("load B", {"counts": ["B"]})
        moved = Path(self.temp.name + "-moved")
        self.addCleanup(shutil.rmtree, moved)
        shutil.copytree(self.root, moved)
        shutil.rmtree(self.root)
        output = io.StringIO()
        with redirect_stdout(output):
            resume_main(["--session", str(moved)])
        report = json.loads(output.getvalue())
        self.assertEqual(report["checkpoint"]["checkpoint_id"], latest["checkpoint_id"])
        self.assertEqual(report["checkpoint"]["task_source"], "carried_forward")
        self.assertEqual(report["checkpoint_status"], "cumulative")
        self.assertEqual({item["name"]: item["saved_at_step"] for item in report["objects"]},
                         {"counts": "load B", "fit": "fit A"})
        restored = {}
        exec(report["restore_scripts"]["python"], restored)
        self.assertEqual((restored["counts"], restored["fit"]), (["B"], {"cohort": "A"}))
        with redirect_stdout(io.StringIO()) as output:
            resume_main(["--session", "--checkpoint", older["checkpoint_id"], str(moved)])
        earlier = json.loads(output.getvalue())
        self.assertEqual(earlier["checkpoint_status"], "exact")
        self.assertEqual(earlier["checkpoint"]["next_task"], "Review fit A")
        self.assertEqual(earlier["checkpoint"]["task_source"], "supplied")
        exp = {}
        exec(earlier["restore_scripts"]["python"], exp)
        self.assertEqual((exp["counts"], exp["fit"]), (["A"], {"cohort": "A"}))

    def test_failed_restore_leaves_existing_values_and_new_names_untouched(self):
        checkpoint = self.project.checkpoint("fit", {"counts": [1], "fit": {"value": 2}})
        bad_file = Path(checkpoint["objects"][1]["path"])
        namespace = {"counts": ["old"], "unrelated": 3}
        good_bytes = bad_file.read_bytes()
        for bytes_left in (None, good_bytes + b"x"):
            with self.subTest(bytes_left=bytes_left):
                if bytes_left is None:
                    bad_file.unlink()
                else:
                    bad_file.write_bytes(bytes_left)
                with self.assertRaises(ValueError):
                    ProjectBundle.open(self.root).restore(namespace)
                self.assertEqual(namespace, {"counts": ["old"], "unrelated": 3})

    def test_legacy_checkpoint_restores_by_default(self):
        self.project.checkpoint("old step", {"counts": [1]})
        self.project.state["history"][-1].update(action="checkpoint", reason="old step")
        self.project._event("fixture")
        self.project.save()
        report = self.session()
        self.assertEqual(report["checkpoint_status"], "cumulative")
        self.assertIsNone(report["objects"][0]["saved_at_step"])
        namespace = {}
        exec(report["restore_scripts"]["python"], namespace)
        self.assertEqual(namespace["counts"], [1])

    def test_incomplete_manifest_rejects_exact_restore_before_writing_bindings(self):
        checkpoint = self.project.checkpoint("fit", {"counts": [1], "fit": {"ready": True}})
        event = self.project.state["history"][-1]
        manifest = json.loads(event["reason"])
        del manifest["objects"][1]["ref"]
        event["reason"] = json.dumps(manifest)
        self.project._event("fixture")
        self.project.save()
        reopened = ProjectBundle.open(self.root)
        namespace = {"counts": ["existing"]}
        with self.assertRaisesRegex(ValueError, "invalid checkpoint object"):
            reopened.restore(namespace, checkpoint_id=checkpoint["checkpoint_id"])
        self.assertEqual(namespace, {"counts": ["existing"]})
        reopened.restore(namespace)
        self.assertEqual(namespace, {"counts": [1], "fit": {"ready": True}})

    def test_concurrent_checkpoints_keep_separate_manifests(self):
        self.project.save()
        second_writer = ProjectBundle.open(self.root)
        older = self.project.checkpoint("step", {"fit": {"cohort": "A"}})
        later = second_writer.checkpoint("step", {"counts": ["B"]})
        reopened = ProjectBundle.open(self.root)
        expected = [
            (older, {"fit": {"cohort": "A"}}),
            (later, {"counts": ["B"]}),
        ]
        for checkpoint, objects in expected:
            namespace = {}
            reopened.restore(namespace, checkpoint_id=checkpoint["checkpoint_id"])
            self.assertEqual(namespace, objects)
        self.assertEqual(self.session()["checkpoint"]["checkpoint_id"], later["checkpoint_id"])

    def test_inactive_checkpoint_is_not_reused(self):
        first = self.project.checkpoint("load", {"n": 3})["objects"][0]["ref"]
        self.project.update_record(first, {"status": "inactive"}, "withdrawn")
        self.project.checkpoint("reload", {"n": 3})
        namespace = {}
        ProjectBundle.open(self.root).restore(namespace)
        self.assertEqual(namespace["n"], 3)

    def test_withdrawn_object_does_not_block_restore(self):
        withdrawn = self.project.checkpoint("keep", {"m": 1})["objects"][0]["ref"]
        self.project.update_record(withdrawn, {"status": "inactive"}, "withdrawn")
        self.project.checkpoint("fit", {"dds": {"fit": 1}})
        namespace = {}
        self.assertEqual(ProjectBundle.open(self.root).restore(namespace), ["dds"])

    def test_relocated_checkpoint_is_not_reused(self):
        first = self.project.checkpoint("load", {"n": 3})["objects"][0]
        moved = self.root / "moved.pkl"
        Path(first["path"]).rename(moved)
        self.project.update_record(first["ref"], {"path": str(moved)}, "relocated")
        self.project.save()
        moved.unlink()
        self.project.checkpoint("reload", {"n": 3})
        namespace = {}
        ProjectBundle.open(self.root).restore(namespace)
        self.assertEqual(namespace["n"], 3)

    def test_rejects_console_only_definitions(self):
        exec("class Result: pass\nvalue = Result()", vars(__import__("__main__")))
        with self.assertRaisesRegex(ValueError, "SESSION_DEFINITION"):
            self.project.checkpoint("fit", {"value": [__import__("__main__").value]})
        self.assertEqual(list(self.project.get_output_dir("objects").iterdir()), [])

    def test_failed_checkpoint_cannot_leak_partial_objects_or_task(self):
        self.project.save(next_task="Preserve this task")
        definition = type("ConsoleOnly", (), {"__module__": "__main__"})
        attempts = [
            ({"counts": [1], "fit": definition()}, "new task", None),
            ({"counts": [1]}, " ", None),
            ({"counts": [1]}, "new task", ["DATA-999@1"]),
            ({"counts": [1]}, None, ["DATA-001@1"]),
        ]
        for objects, task, refs in attempts:
            with self.subTest(task=task, refs=refs):
                with self.assertRaises(ValueError):
                    self.project.checkpoint("incomplete", objects, next_task=task, refs=refs)
                self.assertFalse(self.project.unsaved)
                self.assertEqual(self.project.resume()["next_task"], "Preserve this task")
        self.project.checkpoint("finished", {"complete": 7})
        namespace = {}
        ProjectBundle.open(self.root).restore(namespace)
        self.assertEqual(namespace, {"complete": 7})

    def test_imported_project_does_not_restore(self):
        self.project.checkpoint("load", {"n": 3})
        self.project.state["imported"] = True
        self.assertIsNone(restore_script(self.project, "python"))
        with self.assertRaisesRegex(ValueError, "IMPORTED_OBJECTS"):
            self.project.restore({})

    def test_changed_object_bytes_fail_restore(self):
        path = Path(self.project.checkpoint("load", {"n": 3})["objects"][0]["path"])
        path.write_bytes(path.read_bytes() + b"x")
        with self.assertRaises(ValueError):
            ProjectBundle.open(self.root).restore({})

    def test_rejects_invalid_names_without_saving(self):
        with self.assertRaises(ValueError):
            self.project.checkpoint("load", {"not valid": 1})
        with self.assertRaises(ValueError):
            self.project.checkpoint(" ", {})

    def test_r_checkpoint_restores_through_python_brief(self):
        env = dict(os.environ)
        library = env.get("BDL_R_LIB", str(Path(__file__).resolve().parents[1] / ".r-library"))
        env["R_LIBS_USER"] = os.pathsep.join(filter(None, (library, env.get("R_LIBS_USER", ""))))
        first = self.project.checkpoint("Python fit", {"n": 17})
        code = ('p <- BioDataLedger::ProjectBundle$open(commandArgs(TRUE)[[1]]);'
                'invisible(p$checkpoint("fit", list(fit = data.frame(a = 1:3))))')
        done = subprocess.run(["Rscript", "--vanilla", "-e", code, str(self.root)], capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        report = self.session()
        self.assertEqual(report["last_steps"][-1]["step"], "fit")
        self.assertEqual(report["last_steps"][-2]["checkpoint_id"], first["checkpoint_id"])
        self.assertEqual(ProjectBundle.open(self.root).restore({}), ["n"])
        self.assertEqual({item["name"]: item["saved_at_step"] for item in report["objects"]}, {"n": "Python fit", "fit": "fit"})
        done = subprocess.run(["Rscript", "--vanilla", "-e", report["restore_scripts"]["r"] + "cat(sum(fit$a))"],
                              capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(done.stdout, "6")
        code = f'p <- BioDataLedger::ProjectBundle$open(commandArgs(TRUE)[1]); cat(length(p$restore(checkpoint_id="{first["checkpoint_id"]}")))'
        done = subprocess.run(["Rscript", "--vanilla", "-e", code, str(self.root)],
                              capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(done.stdout, "0")


if __name__ == "__main__":
    unittest.main()
