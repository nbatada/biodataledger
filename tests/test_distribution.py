"""Exercise the source archive, not just a wheel built from the checkout."""
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest


class SourceDistributionTests(unittest.TestCase):
    def test_source_archive_retains_runtime_resources(self):
        source = Path(__file__).resolve().parents[1] / 'python'
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            shutil.copytree(source, root / 'python', ignore=shutil.ignore_patterns(
                'build', 'dist', '*.egg-info', '__pycache__'))
            built = subprocess.run([sys.executable, 'setup.py', 'sdist', '--dist-dir', str(root / 'dist')],
                                   cwd=root / 'python', capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            with tarfile.open(next((root / 'dist').glob('*.tar.gz'))) as archive:
                members = {name.split('/', 1)[1] for name in archive.getnames() if '/' in name}
            for resource in ('viewer.html', 'project.schema.json', 'API_0.11.0.md', 'EXECUTION_V1.md'):
                self.assertIn('src/biodataledger/' + resource, members)
