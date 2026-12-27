"""The doc tests run from a copy of devkit that is not inside a game."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import modsrc

CHECKOUT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
MODULES = ("test_doc_links", "test_docs", "test_tutorial")


@modsrc.needs_mod
class Standalone(unittest.TestCase):
    def test_doc_tests_pass_without_a_game(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Deep and oddly named: no host game above it.
            copy = os.path.join(tmp, "a", "b", "checkout")
            shutil.copytree(CHECKOUT, copy, ignore=shutil.ignore_patterns(".git", "__pycache__"))
            res = subprocess.run([sys.executable, "-m", "unittest", "-v"] + list(MODULES),
                                 cwd=os.path.join(copy, "migration", "tests"),
                                 env=dict(os.environ, MIGRATE_SRC=modsrc.SRC), capture_output=True, text=True, timeout=240)
        self.assertEqual(res.returncode, 0, res.stderr[-3000:])
        self.assertNotIn("not in this checkout", res.stderr)


if __name__ == "__main__":
    unittest.main()
