import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from biodataledger import ProjectBundle


class ObservationUnitResultTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "table.csv").write_text("sample,value\nS1,1\n")
        (self.root / "plot.svg").write_text("<svg/>")
        self.project = ProjectBundle.create("Synthetic observation units", self.root)
        source = self.project.register_data("table.csv", "input", hash=True)
        self.source = self.project.set_data_scope(source, {"observation_unit": "cell", "assay": "RNA"}, "Synthetic source scope")
        self.analysis = self.project.register_analysis("plot table", [self.source])

    def figure(self, rendering):
        return self.project.register_figure("plot.svg", "plot", analysis=self.analysis,
                                            figure_sources={"rendering_inputs": [rendering], "relationship": "declared"})

    def test_explicit_unit_preserves_producer_and_rendering_views(self):
        result = self.project.register_result(self.source, self.analysis, hash=True, observation_unit="sample")
        scope = self.project.get_data(ref=result).scope
        self.assertEqual(scope["observation_unit"], "sample")
        self.assertEqual(scope["transformation_ref"], self.analysis)
        self.assertIsNone(scope["assay"])
        figure = self.figure(result)
        normal = self.project.get_figure(figure)
        detail = normal.figure_sources["rendering_details"][0]
        self.assertEqual((detail["ref"], detail["name"], detail["observation_unit"], detail["observation_unit_status"]),
                         (result, "table.csv", "sample", "recorded"))
        compact = self.project.get_figure(figure, compact=True)
        self.assertEqual(compact["rendering_details"][0]["observation_unit"], "sample")
        info = self.project.get_info(figure)
        self.assertEqual((info["rendering_inputs"]["items"][0]["name"],
                          info["rendering_inputs"]["items"][0]["observation_unit"]), ("table.csv", "sample"))
        self.project.save_and_confirm()
        request = self.root / "observation-unit-request.json"
        request.write_text(json.dumps({"figure": figure, "result": result}))
        env = dict(os.environ); library = env.get("BDL_R_LIB", str(Path(__file__).resolve().parents[1] / ".r-library"))
        env["R_LIBS_USER"] = os.pathsep.join(filter(None, (library, env.get("R_LIBS_USER", ""))))
        result_r = subprocess.run(["Rscript", "--vanilla", str(Path(__file__).with_name("r_observation_unit_exchange.R")), str(self.root), str(request)],
                                  capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(result_r.returncode, 0, result_r.stdout + result_r.stderr)
        expected = {"scope": self.project.get_data(ref=result).scope,
                    "normal": normal.figure_sources["rendering_details"],
                    "compact": compact["rendering_details"],
                    "info": info["rendering_inputs"]["items"]}
        self.assertEqual(json.loads(result_r.stdout), expected)

    def test_exact_source_only_inheritance_and_unknown(self):
        inherited = self.project.register_result(self.source, self.analysis, hash=True)
        self.assertEqual(self.project.get_data(ref=inherited).scope["observation_unit"], "cell")
        explicit = self.project.register_result(self.source, self.analysis, ref=inherited, hash=True, observation_unit="sample")
        rerun_from_path = self.project.register_result("table.csv", self.analysis, ref=explicit, hash=True)
        self.assertIsNone(self.project.get_data(ref=rerun_from_path).scope["observation_unit"])
        figure = self.figure(rerun_from_path)
        rendering = self.project.get_figure(figure).figure_sources["rendering_details"][0]
        self.assertEqual((rendering["observation_unit"], rendering["observation_unit_status"]), (None, "unknown"))

    def test_figure_lookup_example_requires_exact_declared_verified_table(self):
        table = self.project.register_result("table.csv", self.analysis, hash=True)
        figure = self.figure(table)
        multiple = self.project.register_figure("plot.svg", "plot", analysis=self.analysis,
            figure_sources={"rendering_inputs": [self.source, table], "relationship": "declared"})
        uncertain = self.project.register_figure("plot.svg", "plot", analysis=self.analysis,
            figure_sources={"rendering_inputs": [table], "relationship": "unknown"})
        self.project.register_result("table.csv", self.analysis, ref=table, hash=True, observation_unit="cell")
        self.project.save()
        registry = self.root / ".nb_project_bundle" / "project.json"
        saved = registry.read_bytes()
        script = Path(__file__).resolve().parents[1] / "examples" / "trace_figure.py"
        command = [sys.executable, str(script), str(self.root)]
        def run(*args):
            return subprocess.run(command + list(args), capture_output=True, text=True, timeout=10)

        exact = f"{figure['id']}@{figure['revision']}"
        ok = run(exact, "--project-id", figure["project_id"])
        self.assertEqual(ok.returncode, 0, ok.stderr)
        answer = json.loads(ok.stdout)
        self.assertEqual(answer["figure_ref"], figure)
        self.assertEqual(answer["table_ref"], table)
        self.assertIsNone(answer["recorded_row_unit"])
        self.assertEqual(answer["observed_sha256"], self.project.get_data(ref=table).sha256)
        self.assertNotEqual(run(figure["id"]).returncode, 0)
        self.assertNotEqual(run(exact, "--project-id", "00000000-0000-4000-8000-000000000001").returncode, 0)
        for other in [multiple, uncertain]:
            refused = run(f"{other['id']}@{other['revision']}")
            self.assertNotEqual(refused.returncode, 0)
            self.assertIn("Expected one declared plotting table", refused.stderr)
        (self.root / "table.csv").write_text("sample,value\nS1,9\n")
        changed = run(exact)
        self.assertNotEqual(changed.returncode, 0)
        self.assertIn("DIGEST_MISMATCH", changed.stderr)
        self.assertEqual(changed.stdout, "")
        self.assertEqual(registry.read_bytes(), saved)

    def test_compact_clips_long_rendering_name_and_unit(self):
        result = self.project.register_result(self.source, self.analysis, hash=True, observation_unit="sample")
        rec = self.project._record(result)
        rec["name"] = "x" * 200
        rec["scope"]["observation_unit"] = "u" * 300
        figure = self.figure(result)
        compact = self.project.get_figure(figure, compact=True)
        item = compact["rendering_details"][0]
        self.assertIsNone(item["name"])
        self.assertIsNone(item["observation_unit"])
        self.assertIn("rendering_name", compact["truncated"]["fields"])
        self.assertIn("rendering_observation_unit", compact["truncated"]["fields"])
        info_item = self.project.get_info(figure)["rendering_inputs"]["items"][0]
        self.assertTrue(info_item["observation_unit_clipped"])
        self.assertEqual(len(info_item["observation_unit"]), 192)


if __name__ == "__main__":
    unittest.main()
