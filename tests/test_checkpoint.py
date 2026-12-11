from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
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
        exec(self.session()["restore_scripts"]["python"], script)
        self.assertEqual((script["p"], script["pickle"]), ([2], 2))

    def test_inactive_checkpoint_is_not_reused(self):
        first = self.project.checkpoint("load", {"n": 3})["objects"][0]["ref"]
        self.project.update_record(first, {"status": "inactive"}, "withdrawn")
        self.project.checkpoint("reload", {"n": 3})
        namespace = {}
        ProjectBundle.open(self.root).restore(namespace)
        self.assertEqual(namespace["n"], 3)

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
        self.project.save()
        code = ('p <- BioDataLedger::ProjectBundle$open(commandArgs(TRUE)[[1]]);'
                'invisible(p$checkpoint("fit", list(fit = data.frame(a = 1:3))))')
        done = subprocess.run(["Rscript", "--vanilla", "-e", code, str(self.root)], capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        report = self.session()
        self.assertEqual(report["last_steps"][-1]["step"], "fit")
        done = subprocess.run(["Rscript", "--vanilla", "-e", report["restore_scripts"]["r"] + "cat(sum(fit$a))"],
                              capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(done.stdout, "6")


if __name__ == "__main__":
    unittest.main()
