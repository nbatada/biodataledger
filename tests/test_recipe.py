from pathlib import Path
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

from biodataledger import BundleError, ProjectBundle
from biodataledger.recipe import main, recipe, rerun_figure


class RecipeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "table.csv").write_text("sample,value\nS1,1\nS2,2\nS3,3\n")
        (self.root / "plot.py").write_text(
            "import csv, json\n"
            "def run(inputs, params, seeds, outputs):\n"
            "    rows = [r for r in csv.DictReader(open(inputs[0])) if r['sample'] not in params['exclude']]\n"
            "    print('drawing')\n"
            "    open(outputs[0], 'w').write(json.dumps({'rows': [r['sample'] for r in rows], 'params': params}))\n"
        )
        self.p = ProjectBundle.create("Recipe fixture", self.root)
        self.prep = self.p.register_analysis("Prepare table", [], method="normalize")
        table = self.p.register_result("table.csv", self.prep, hash=True)
        self.template = self.p.register_analysis("Plot", [table], code="plot.py", method="scatter",
                                                 params={"font_size": 10, "legend": "right", "exclude": []})
        receipt = self.p.run_analysis(self.template, "run", [{"path": "fig.json", "kind": "figure", "type": "scatter"}])
        self.fig = receipt["outputs"][0]["record_ref"]

    def test_recipe_returns_everything_needed_in_one_call(self):
        info = recipe(self.p, self.fig)
        self.assertTrue(info["rerunnable"])
        self.assertEqual((info["language"], info["entry_point"]), ("python", "run"))
        self.assertEqual(info["params"]["legend"], "right")
        self.assertTrue(Path(info["code"]["snapshot"]).is_file())
        self.assertEqual(Path(info["inputs"][0]["path"]).resolve(), (self.root / "table.csv").resolve())
        self.assertEqual(info["upstream_not_rerun"], [self.prep])

    def test_rerun_changes_only_given_params_and_links_new_figure(self):
        (self.root / "plot.py").write_text("raise RuntimeError('edited source must not run')\n")
        out = rerun_figure(self.p, self.fig, {"legend": "bottom", "exclude": ["S2"]})
        written = json.loads(Path(out["path"]).read_text())
        self.assertEqual(written["rows"], ["S1", "S3"])
        self.assertEqual(written["params"], {"font_size": 10, "legend": "bottom", "exclude": ["S2"]})
        self.assertEqual(Path(out["path"]).name, "fig-r2.json")
        self.assertNotEqual(out["figure_ref"], self.fig)
        again = recipe(ProjectBundle.open(self.root), out["figure_ref"])
        self.assertEqual(again["rerun_of"], {"of": self.fig, "set": {"legend": "bottom", "exclude": ["S2"]}})
        self.assertEqual(again["template_ref"]["revision"], 2)
        third = rerun_figure(self.p, out["figure_ref"], {"font_size": 14})
        self.assertEqual(Path(third["path"]).name, "fig-r3.json")
        self.assertEqual(json.loads(Path(third["path"]).read_text())["params"]["legend"], "bottom")

    def test_unexposed_param_and_manual_figure_are_refused(self):
        with self.assertRaisesRegex(BundleError, "PARAM_NOT_EXPOSED: colour"):
            rerun_figure(self.p, self.fig, {"colour": "red"})
        (self.root / "manual.svg").write_text("<svg/>")
        manual = self.p.register_figure("manual.svg", "scatter", analysis=self.template)
        self.assertFalse(recipe(self.p, manual)["rerunnable"])
        with self.assertRaisesRegex(BundleError, "RECIPE_NOT_RERUNNABLE"):
            rerun_figure(self.p, manual, {"legend": "bottom"})

    def test_cli_rerun_reports_upstream_steps_not_rerun(self):
        ref = "%s@%d" % (self.fig["id"], self.fig["revision"])
        buffer = StringIO()
        with redirect_stdout(buffer):
            main([ref, "--project", str(self.root), "--set", "font_size=14", "--set", "legend=top"])
        out = json.loads(buffer.getvalue())
        self.assertEqual(out["set"], {"font_size": 14, "legend": "top"})
        self.assertEqual(out["upstream_not_rerun"], [self.prep])
        self.assertEqual(json.loads(Path(out["path"]).read_text())["params"]["font_size"], 14)
        buffer = StringIO()
        with redirect_stdout(buffer):
            main([ref, "--project", str(self.root)])
        self.assertTrue(json.loads(buffer.getvalue())["rerunnable"])


    def test_sibling_outputs_get_distinct_rerun_paths(self):
        (self.root / "two.py").write_text("def run(inputs, params, seeds, outputs):\n    [open(x, 'w').write(str(params)) for x in outputs]\n")
        a = self.p.register_analysis("Two", [], code="two.py", params={"size": 1})
        receipt = self.p.run_analysis(a, "run", [{"path": "two.svg", "kind": "figure", "type": "x"},
                                                 {"path": "two-r2.svg", "kind": "figure", "type": "x"}])
        out = rerun_figure(self.p, receipt["outputs"][0]["record_ref"], {"size": 2})
        self.assertEqual([Path(x["path"]).name for x in out["outputs"]], ["two-r3.svg", "two-r4.svg"])

    def test_failed_run_figure_reports_not_rerunnable(self):
        from biodataledger.execution import ExecutionError
        (self.root / "half.py").write_text("def run(inputs, params, seeds, outputs):\n    open(outputs[0], 'w').write('x')\n    raise RuntimeError('stop')\n")
        a = self.p.register_analysis("Half", [], code="half.py", params={"size": 1})
        with self.assertRaises(ExecutionError) as raised:
            self.p.run_analysis(a, "run", [{"path": "half.svg", "kind": "figure", "type": "x"},
                                           {"path": "half.csv", "kind": "result"}])
        info = recipe(self.p, raised.exception.receipt["outputs"][0]["record_ref"])
        self.assertEqual((info["rerunnable"], info["reason"]), (False, "run status is failed"))

    def test_figure_from_run_used_as_template_is_not_rerunnable(self):
        run = self.p.get_figure(self.fig).analysis
        receipt = self.p.run_analysis(dict(run, revision=2), "run", [{"path": "again.json", "kind": "figure", "type": "scatter"}])
        info = recipe(self.p, receipt["outputs"][0]["record_ref"])
        self.assertFalse(info["rerunnable"])
        self.assertIn("original template", info["reason"])

    def test_metadata_bound_template_reruns(self):
        (self.root / "meta.csv").write_text("sample,patient\nS1,P1\n")
        meta = self.p.register_metadata(self.root / "meta.csv", "sample_preparation", ["sample"], authority="lab", reason="fixture")
        bound = self.p.bind_metadata(self.template, [meta], "attach samples")
        receipt = self.p.run_analysis(bound, "run", [{"path": "bound.json", "kind": "figure", "type": "scatter"}])
        out = rerun_figure(self.p, receipt["outputs"][0]["record_ref"], {"legend": "top"})
        self.assertEqual(json.loads(Path(out["path"]).read_text())["params"]["legend"], "top")

    def test_moved_project_reruns_beside_its_own_figure(self):
        import shutil
        moved = Path(self.tmp.name + "-moved")
        self.p.save()
        shutil.copytree(self.root, moved)
        self.addCleanup(shutil.rmtree, moved)
        out = rerun_figure(ProjectBundle.open(moved), self.fig, {"font_size": 12})
        self.assertEqual(Path(out["path"]).resolve(), (moved / "fig-r2.json").resolve())
        self.assertFalse((self.root / "fig-r2.json").exists())

    @unittest.skipUnless(os.environ.get("BDL_R_LIB"), "needs the installed R package")
    def test_cli_reruns_an_r_figure_through_rscript(self):
        root = self.root / "r_project"
        root.mkdir()
        (root / "plot.R").write_text("run <- function(inputs, params, seeds, outputs) {print('drawing'); writeLines(params$legend, outputs[[1]])}\n")
        made = subprocess.run(["Rscript", "--vanilla", "-", os.environ["BDL_R_LIB"], str(root)], input=(
            "a <- commandArgs(TRUE); library(BioDataLedger, lib.loc = a[[1]]); p <- ProjectBundle$create('R recipe', a[[2]])\n"
            "t <- p$register_analysis('Plot', list(), code = 'plot.R', params = list(legend = 'right'))\n"
            "r <- p$run_analysis(t, 'run', list(list(path = 'fig.txt', kind = 'figure', type = 'legend')))$outputs[[1]]$record_ref\n"
            "cat(r$id, '@', r$revision, sep = '')\n"), capture_output=True, text=True, timeout=60)
        self.assertEqual(made.returncode, 0, made.stderr)
        buffer = StringIO()
        with patch.dict(os.environ, {"R_LIBS": os.environ["BDL_R_LIB"]}), redirect_stdout(buffer):
            main([made.stdout.split()[-1], "--project", str(root), "--set", "legend=bottom"])
        out = json.loads(buffer.getvalue())
        self.assertEqual(Path(out["path"]).read_text(), "bottom\n")
        self.assertEqual(recipe(ProjectBundle.open(root), out["figure_ref"])["language"], "r")


if __name__ == "__main__":
    unittest.main()
