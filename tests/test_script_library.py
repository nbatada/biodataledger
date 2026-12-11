from pathlib import Path
import csv
import json
import os
import runpy
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

from biodataledger import BundleError, ProjectBundle
from biodataledger.library import catalog, main, outdated, publish, run_script
from biodataledger.recipe import rerun_figure

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "library" / "python"


class ScriptLibraryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.lib = self.tmp / "lib"
        self.lib.mkdir()
        self.root = self.tmp / "project"
        self.root.mkdir()
        (self.root / "de.csv").write_text("gene,log2FoldChange,padj\nA,3,1e-10\nB,-2.5,1e-4\nC,0.2,1e-6\nD,4,0.2\n")
        self.p = ProjectBundle.create("Analysis", self.root)
        self.de = self.p.register_data("de.csv", "result", hash=True)
        self.p.save()

    def test_each_shipped_script_passes_its_own_test(self):
        for path in sorted(SCRIPTS.glob("*.py")):
            with self.subTest(path.name), tempfile.TemporaryDirectory() as work:
                runpy.run_path(str(path))["test"](work)

    def test_publish_list_run_and_record_exact_version(self):
        self.assertEqual(publish(SCRIPTS / "volcano.py", "initial", self.lib)["version"], 1)
        entry = catalog(self.lib)[0]
        self.assertEqual((entry["name"], entry["version"], entry["language"], entry["last_change"]), ("volcano", 1, "Python", "initial"))
        self.assertEqual(entry["params"]["p_col"], "padj")
        receipt = run_script(self.p, "volcano", [self.de], {"logfc_cutoff": 2},
                             [{"path": "v.pdf", "kind": "figure", "type": "volcano"}, {"path": "v.csv", "kind": "result"}],
                             library=self.lib)
        self.assertEqual(receipt["status"], "succeeded")
        self.assertIn("A,3.0,1e-10", (self.root / "v.csv").read_text())
        run = self.p.get_analysis(receipt["receipt_ref"])
        self.assertEqual(run.params["logfc_cutoff"], 2)
        self.assertEqual(run.params["p_col"], "padj")
        helper = self.p.get_helper(run.details["bl_helper_refs"][0])
        self.assertEqual(helper["foreign_refs"][0]["ref"]["revision"], 1)
        self.assertEqual(helper["code"][0]["sha256"], run.code[0]["sha256"])

    def test_volcano_preserves_exact_feature_ids(self):
        import csv
        publish(SCRIPTS / "volcano.py", "test numeric-looking identifiers", self.lib)
        for filename, sep, columns, params in (
            ("default.csv", ",", ["gene", "log2FoldChange", "padj"], {}),
            ("named.tsv", "\t", ["log2FoldChange", "gene", "padj"], {"label_col": "gene"}),
        ):
            with (self.root / filename).open("w", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=columns, delimiter=sep)
                writer.writeheader()
                for gene in ("1", "001", "002", "003"):
                    writer.writerow({"gene": gene, "log2FoldChange": 2, "padj": 0.01})
            data = self.p.register_data(filename, "result")
            run_script(self.p, "volcano", [data], dict(params, exclude=["001"]),
                       [{"path": filename + ".pdf", "kind": "figure", "type": "volcano"},
                        {"path": filename + ".csv", "kind": "result"}], library=self.lib)
            with (self.root / (filename + ".csv")).open() as stream:
                self.assertEqual([row["gene"] for row in csv.DictReader(stream)], ["1", "002", "003"])

    def test_unknown_param_and_failing_test_are_refused(self):
        publish(SCRIPTS / "volcano.py", "initial", self.lib)
        with self.assertRaisesRegex(BundleError, "PARAM_NOT_EXPOSED: colour"):
            run_script(self.p, "volcano", [self.de], {"colour": "red"}, library=self.lib)
        broken = self.tmp / "volcano.py"
        broken.write_text((SCRIPTS / "volcano.py").read_text().replace('>= p["logfc_cutoff"]', '> 9'))
        with self.assertRaisesRegex(BundleError, "TEST_FAILED"):
            publish(broken, "flip", self.lib)
        self.assertEqual(catalog(self.lib)[0]["version"], 1)

    def test_plot_table_link_follows_library_rerun(self):
        from biodataledger import pl

        publish(SCRIPTS / "volcano.py", "initial", self.lib)
        with patch.object(pl, "volcano", wraps=pl.volcano) as draw:
            original = run_script(self.p, "volcano", [self.de], {"exclude": ["C"]},
                [{"path": "v.pdf", "kind": "figure", "type": "volcano"},
                 {"path": "v.csv", "kind": "result"}], library=self.lib)
            figure, table = [item["record_ref"] for item in original["outputs"]]
            new = rerun_figure(self.p, figure, {"exclude": ["D"]})
        reopened = ProjectBundle.open(self.root)
        refs = [figure, new["figure_ref"]]
        tables = [table, new["outputs"][1]["record_ref"]]
        self.assertNotEqual(*tables)
        for idx, (fig_ref, table_ref) in enumerate(zip(refs, tables)):
            self.assertEqual(reopened.get_figure(fig_ref).rendering_inputs, [table_ref])
            path = reopened.resolve_data(ref=table_ref, verify="sha256").path
            with path.open(newline="") as stream:
                rows = [row["gene"] for row in csv.DictReader(stream)]
            self.assertEqual(rows, list(draw.call_args_list[idx].args[0]["gene"]))
        self.assertEqual(list(draw.call_args_list[0].args[0]["gene"]), ["A", "B", "D"])
        self.assertEqual(list(draw.call_args_list[1].args[0]["gene"]), ["A", "B", "C"])

    def test_new_version_is_reported_outdated_and_old_version_can_be_pinned(self):
        publish(SCRIPTS / "volcano.py", "initial", self.lib)
        first = run_script(self.p, "volcano", [self.de], library=self.lib)
        improved = self.tmp / "volcano.py"
        improved.write_text((SCRIPTS / "volcano.py").read_text().replace('"top_labels": 10', '"top_labels": 20'))
        self.assertEqual(publish(improved, "label more hits", self.lib)["version"], 2)
        self.assertEqual(catalog(self.lib)[0]["last_change"], "label more hits")
        stale = outdated(self.p, self.lib)
        self.assertEqual([(x["name"], x["used"], x["current"]) for x in stale], [("volcano", 1, 2)])
        self.assertEqual(stale[0]["figures"], ["%s@%d" % (first["outputs"][0]["record_ref"]["id"], 1)])
        pinned = run_script(self.p, "volcano@1", [self.de], outputs=[{"path": "v1.pdf", "kind": "figure", "type": "volcano"}], library=self.lib)
        self.assertEqual(self.p.get_analysis(pinned["receipt_ref"]).params["top_labels"], 10)
        current = run_script(self.p, "volcano", [self.de], outputs=[{"path": "v2.pdf", "kind": "figure", "type": "volcano"}], library=self.lib)
        self.assertEqual(self.p.get_analysis(current["receipt_ref"]).params["top_labels"], 20)

    def test_script_runs_beyond_helper_search_limits(self):
        minimal = 'PURPOSE = "plot"\nINPUTS = OUTPUTS = LIMITATIONS = "none"\nPARAMS = {}\n' \
                  'def run(inputs, params, seeds, outputs):\n    open(outputs[0], "w").write("x")\n' \
                  'def test(directory):\n    pass\n'
        for name in ["plot_%02d" % i for i in range(24)] + ["plot"]:
            (self.tmp / (name + ".py")).write_text(minimal)
            publish(self.tmp / (name + ".py"), "initial", self.lib)
        receipt = run_script(self.p, "plot", [], outputs=[{"path": "x.txt", "kind": "result"}], library=self.lib)
        self.assertEqual(receipt["status"], "succeeded")

    def test_cli_lists_and_runs_by_purpose(self):
        self.p.set_current(self.de, "de_table", "DE table for plotting")
        self.p.save()
        with redirect_stdout(StringIO()):
            main(["publish", str(SCRIPTS / "pca.py"), "--library", str(self.lib), "--note", "initial"])
            main(["publish", str(SCRIPTS / "volcano.py"), "--library", str(self.lib), "--note", "initial"])
        out = StringIO()
        with redirect_stdout(out):
            main(["list", "--library", str(self.lib)])
        self.assertEqual([x["name"] for x in json.loads(out.getvalue())], ["pca", "volcano"])
        out = StringIO()
        with redirect_stdout(out):
            main(["run", "volcano", "--library", str(self.lib), "--project", str(self.root), "--input", "de_table",
                  "--set", "contrast=DE", "--out", "fig.pdf"])
        report = json.loads(out.getvalue())
        self.assertEqual(report["status"], "succeeded")
        self.assertTrue((self.root / "fig.pdf").is_file())


    @unittest.skipUnless(os.environ.get("BDL_R_LIB"), "set BDL_R_LIB to an installed BioDataLedger R library")
    def test_r_scripts_and_library_layer(self):
        env = dict(os.environ, R_LIBS_USER=os.pathsep.join(filter(None, (os.environ["BDL_R_LIB"], os.environ.get("R_LIBS_USER")))))
        done = subprocess.run(["Rscript", "--vanilla", str(REPO / "tests" / "r_script_library.R"), str(REPO)],
                              capture_output=True, text=True, env=env)
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
