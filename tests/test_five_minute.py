import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class FreshProcessDemoTests(unittest.TestCase):
    def test_saved_checkpoint_survives_fresh_process_and_newer_revision(self):
        script = Path(__file__).resolve().parents[1] / 'examples' / 'five_minute.py'
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / 'synthetic'
            def run(mode):
                result = subprocess.run([sys.executable, str(script), mode, str(root)], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                return json.loads(result.stdout)
            saved = run('create')
            registry = root / '.nb_project_bundle' / 'project.json'
            before = registry.read_bytes()
            recovered = run('resume')
            self.assertEqual(recovered['figure_table']['table_ref'], saved['saved_table'])
            self.assertEqual(registry.read_bytes(), before)
            # An ordinary later edit must be detected, never silently used.
            (root / 'table-v1.csv').write_text('metric,value\ntotal,8\n')
            refused = subprocess.run([sys.executable, str(script), 'resume', str(root)], capture_output=True, text=True)
            self.assertNotEqual(refused.returncode, 0)
            self.assertIn('DIGEST_MISMATCH', refused.stderr)
            self.assertEqual(registry.read_bytes(), before)
