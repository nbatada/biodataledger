import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from biodataledger import BundleError, ProjectBundle
from biodataledger.lookup import main as find_main

R_FIND = ("a<-commandArgs(TRUE);p<-BioDataLedger::ProjectBundle$open(a[[1]]);"
          "cat(jsonlite::toJSON(p$find(if (nzchar(a[[2]])) a[[2]] else NULL,5L),auto_unbox=TRUE,null='null',digits=NA))")


class LookupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        (self.root / "cohortB_counts.csv").write_text("sample,PC1\nS1,1\n")
        (self.root / "cohortA_counts.csv").write_text("sample,PC1\nS2,1\n")
        (self.root / "pca.py").write_text("from pathlib import Path\ndef pca(inputs, params, seeds, outputs): Path(outputs[0]).write_text('x')\n")
        p = ProjectBundle.create("Lookup", self.root, purpose="cohort PCA")
        self.b = p.register_data("cohortB_counts.csv", "counts", hash=True, description="normalized counts")
        self.a = p.register_data("cohortA_counts.csv", "counts", hash=True)
        p.set_current(self.b, "pca", "agreed input")
        self.ana = p.register_analysis("PCA", [self.b], code="pca.py", method="prcomp", params={"cohort": "B", "n_pcs": 10})
        self.receipt = p.run_analysis(self.ana, "pca", [{"path": "pca_B.png", "kind": "figure", "type": "pca"}], seeds={"random": 42})
        p.save(next_task="Enlarge the legend")
        self.fig = "%s@%d" % (self.receipt["outputs"][0]["record_ref"]["id"], self.receipt["outputs"][0]["record_ref"]["revision"])
        self.project = ProjectBundle.open(self.root)

    def r_env(self):
        env = dict(os.environ); library = env.get("BDL_R_LIB", str(Path(__file__).resolve().parents[1] / ".r-library"))
        env["R_LIBS_USER"] = os.pathsep.join(filter(None, (library, env.get("R_LIBS_USER", ""))))
        return env

    def test_brief_lists_current_data_and_flags_changed_files(self):
        brief = self.project.find()
        self.assertEqual((brief["project"], brief["next_task"], brief["changed"], brief["omitted"]), ("Lookup", "Enlarge the legend", [], 0))
        self.assertEqual(brief["current"], [{"ref": "DATA-001@1", "kind": "data", "name": "cohortB_counts.csv",
                                             "path": str(self.root / "cohortB_counts.csv"), "file": "unchanged", "role": "counts",
                                             "current_for": ["pca"], "produced_by": None, "purpose": "pca"}])
        (self.root / "cohortB_counts.csv").write_text("sample,PC1\nS1,1\nS3,2\n")
        (self.root / "pca_B.png").unlink()
        brief = ProjectBundle.open(self.root).find()
        self.assertEqual(brief["changed"], [{"ref": "DATA-001@1", "file": "changed"}, {"ref": self.fig, "file": "missing"}])
        self.assertEqual(brief["current"][0]["file"], "changed")
        stamp = os.stat(self.root / "cohortA_counts.csv").st_mtime + 5
        os.utime(self.root / "cohortA_counts.csv", (stamp, stamp))
        self.assertIn({"ref": "DATA-002@1", "file": "modified_after_record"}, ProjectBundle.open(self.root).find()["changed"])

    def test_query_returns_figure_with_data_script_and_params_first(self):
        report = self.project.find("PCA for cohort B", limit=1)
        item = report["items"][0]
        self.assertEqual((report["matched"], report["omitted"], report["truncated"]), (4, 3, True))
        self.assertEqual((item["ref"], item["kind"], item["entry_point"], item["seeds"], item["params"], item["hits"]),
                         (self.fig, "figure", "pca", {"random": 42}, {"cohort": "B", "n_pcs": 10}, ["b", "cohort", "pca"]))
        self.assertEqual(item["inputs"], [{"ref": "DATA-001@1", "path": str(self.root / "cohortB_counts.csv"), "file": "unchanged"}])
        self.assertEqual((item["code"][0]["path"], item["code"][0]["file"]), (str(self.root / "pca.py"), "match"))
        self.assertTrue(Path(item["code"][0]["snapshot"]).is_file())
        (self.root / "pca.py").write_text("changed\n")
        self.assertEqual(ProjectBundle.open(self.root).find("PCA for cohort B", limit=1)["items"][0]["code"][0]["file"], "changed")
        self.assertEqual(self.project.find("cohortA")["items"][0]["ref"], "DATA-002@1")
        self.assertEqual(self.project.find("nothing here")["items"], [])

    def test_current_purpose_finds_older_revision_and_counts_its_missing_file_once(self):
        p = self.project
        p.set_current(self.b, "backup", "same selected input")
        (self.root / "next.csv").write_text("sample,PC1\nS3,2\n")
        p.update_record(self.b, {"path": "next.csv"}, "replacement export")
        p.save()
        (self.root / "cohortB_counts.csv").unlink()
        for query in ("", "pca"):
            python = p.find(query)
            proc = subprocess.run(["Rscript", "--vanilla", "-e", R_FIND, str(self.root), query],
                                  capture_output=True, text=True, env=self.r_env(), check=True)
            for report in (python, json.loads(proc.stdout)):
                if query:
                    self.assertEqual(report["items"][0]["ref"], "DATA-001@1")
                else:
                    self.assertEqual(report["changed_total"], 1)
                    self.assertEqual(report["changed"], [{"ref": "DATA-001@1", "file": "missing"}])
                    self.assertTrue(all(c["file"] == "missing" for c in report["current"]))

    def test_bounds_and_cli(self):
        with self.assertRaises(BundleError):
            self.project.find("pca", limit=21)
        p = ProjectBundle.open(self.root)
        p.update_record(self.ana, {"params": {"cohort": "B", "notes": "x" * 5000}}, "long params")
        item = p.find("notes", limit=1)["items"][0]
        self.assertEqual((item["ref"], item["params"], item["params_omitted"]), ("ANA-001@2", None, True))
        p.find("PCA for cohort B", limit=1)["items"][0]["params"]["cohort"] = "A"
        self.assertEqual(p.get_analysis("ANA-002@1").params["cohort"], "B")
        with self.assertRaises(BundleError):
            p.find("x" * 201)
        p.state["project"]["purpose"] = "y" * 3000
        brief = p.find()
        self.assertEqual((len(brief["purpose"]), brief["truncated"]), (300, True))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            find_main(["--project", str(self.root), "cohort", "B", "--limit", "2"])
        self.assertEqual(json.loads(out.getvalue()), self.project.find("cohort B", limit=2))

    def test_figure_card_lists_declared_plotting_table(self):
        p = ProjectBundle.open(self.root)
        (self.root / "table.csv").write_text("PC1,PC2\n1,2\n")
        (self.root / "plot.png").write_text("x")
        table = p.register_data("table.csv", "plot_table", hash=True)
        (self.root / "plot.py").write_text("print(1)\n")
        drawer = p.register_analysis("draw", [table], code="plot.py")
        (self.root / "helper.py").write_text("COLOR = 1\n")
        helper = p.register_data("helper.py", "dependency", hash=True)
        p.register_figure("plot.png", "scatter", self.ana, figure_sources={"rendering_inputs": [table], "relationship": "declared",
                                                                          "generating_code": {"record": drawer, "index": 0},
                                                                          "dependencies": [{"path": "helper.py", "ref": helper}]})
        (self.root / "table.csv").unlink()
        card = p.find("scatter", limit=1)["items"][0]
        self.assertEqual(card["rendering_inputs"], [{"ref": "DATA-003@1", "path": str(self.root / "table.csv"), "file": "missing"}])
        self.assertEqual((card["generating_code"]["path"], card["generating_code"]["file"]), (str(self.root / "plot.py"), "match"))
        (self.root / "helper.py").unlink()
        self.assertEqual(p.find("scatter", limit=1)["items"][0]["dependencies"],
                         [{"ref": "DATA-004@1", "path": str(self.root / "helper.py"), "file": "missing", "required_path": "helper.py"}])
        self.assertEqual([entry["path"] for entry in card["code"]], [str(self.root / "pca.py")])
        original = next(item for item in p.find("pca")["items"] if item["ref"] == self.fig)
        self.assertEqual((original["rendering_inputs"], original["generating_code"], original["rendering_relationship"], original["dependencies"]), (None, None, "unknown", None))
        self.assertEqual(card["rendering_relationship"], "declared")
        p.register_analysis("unknown inputs", None)
        p.register_analysis("no inputs", [])
        self.assertEqual([item["inputs"] for item in p.find("inputs")["items"]], [[], None])
        p.save()
        result = subprocess.run(["Rscript", "--vanilla", "-e", R_FIND, str(self.root), "inputs"], capture_output=True, text=True, env=self.r_env())
        self.assertEqual(json.loads(result.stdout), ProjectBundle.open(self.root).find("inputs"))
        result = subprocess.run(["Rscript", "--vanilla", "-e", R_FIND, str(self.root), "scatter"], capture_output=True, text=True, env=self.r_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), ProjectBundle.open(self.root).find("scatter"))

    def test_bound_uri_and_utf8_cli(self):
        p = ProjectBundle.open(self.root)
        uri = p.register_data("https://example.org/counts.csv", "remote")
        self.assertIn("not_local", [item["file"] for item in p.find("remote")["items"]])
        local = self.root / "downloaded.csv"
        local.write_text("a\n")
        p.rebind_external(uri, local, "downloaded")
        p.state["project"]["purpose"] = "é" * 300
        p.save()
        local.unlink()
        self.assertIn({"ref": "DATA-003@1", "file": "missing"}, ProjectBundle.open(self.root).find()["changed"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            find_main(["--project", str(self.root)])
        self.assertIn("é", out.getvalue())
        self.assertLessEqual(len(out.getvalue().strip().encode("utf-8")), 2048)

    def test_brief_clips_multibyte_text_by_bytes(self):
        p = ProjectBundle.open(self.root)
        p.state["project"].update(name="项" * 80, purpose="目" * 300, next_task="务" * 300)
        brief = p.find()
        self.assertEqual((len(brief["project"].encode()), len(brief["purpose"].encode()), len(brief["next_task"].encode()), brief["truncated"]), (78, 300, 300, True))
        p.save()
        result = subprocess.run(["Rscript", "--vanilla", "-e", R_FIND, str(self.root), ""], capture_output=True, text=True, env=self.r_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), ProjectBundle.open(self.root).find())

    def test_r_parity(self):
        for query in ("", "PCA for cohort B"):
            result = subprocess.run(["Rscript", "--vanilla", "-e", R_FIND, str(self.root), query], capture_output=True, text=True, env=self.r_env())
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), self.project.find(query or None))


if __name__ == "__main__":
    unittest.main()
