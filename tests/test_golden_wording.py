"""Skyblock Zero goldens: a commit outside HEAD's history compares the same
whether or not the clone holds it.

Run: python3 tests/test_golden_wording.py
"""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

TOOLS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(TOOLS_DIR, "tests", "golden", "migration"))
sys.path.insert(0, os.path.join(TOOLS_DIR, "migration"))

import golden  # noqa: E402
import report_freshness  # noqa: E402
import skyblock  # noqa: E402

ABSENT = "  a.md   recorded 4876621c is not a commit of this repo\n"
DIVERGED = "  a.md   recorded 4876621c is not an ancestor of HEAD\n"


class StaleWordingTest(unittest.TestCase):
    def test_the_tool_wordings_match(self):
        """Render both cases with report_freshness, so a reworded tool fails here."""
        with tempfile.TemporaryDirectory() as repo, mock.patch.dict(os.environ, golden.clean_env(), clear=True):
            def git(*args):
                return subprocess.run(["git", "-C", repo] + list(args), check=True,
                                      capture_output=True, text=True).stdout.strip()

            git("init", "-q", "-b", "main")
            git("commit", "-q", "--allow-empty", "-m", "first")
            git("checkout", "-q", "-b", "side")
            git("commit", "-q", "--allow-empty", "-m", "side")
            side = git("rev-parse", "HEAD")
            git("checkout", "-q", "main")
            reports = os.path.join(repo, "reports")
            os.mkdir(reports)

            def render(stamp):
                with open(os.path.join(reports, "a.md"), "w", encoding="utf-8") as f:
                    f.write("Repo HEAD: `%s`\n" % stamp)
                return report_freshness.render(report_freshness.scan(repo, reports))

            diverged = render(side)
            # Same hash prefix, but no such object.
            absent = render(side[:8] + ("0" if side[8] != "0" else "1") * 32)

        self.assertIn("is not an ancestor of HEAD", diverged)
        self.assertIn("is not a commit of this repo", absent)
        self.assertEqual(golden.stale_wording(diverged), golden.stale_wording(absent))

    def test_other_differences_remain(self):
        want = golden.stale_wording(ABSENT)
        for other in (DIVERGED.replace("4876621c", "0ba213c6"),
                      DIVERGED.replace("a.md", "b.md"),
                      DIVERGED.replace("HEAD\n", "HEAD (changed)\n"),
                      "  a.md   recorded 4876621c, 3 commit(s) behind HEAD\n"):
            with self.subTest(other=other):
                self.assertNotEqual(golden.stale_wording(other), want)

    def test_skyblock_compare(self):
        with tempfile.TemporaryDirectory() as tmp:
            expected, out = os.path.join(tmp, "expected"), os.path.join(tmp, "out")
            for folder, text in ((expected, ABSENT), (out, DIVERGED)):
                skyblock.Run.write(os.path.join(folder, "lint.txt"), text)
            with mock.patch.object(skyblock, "EXPECTED", expected), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(skyblock.compare(out, False), 0)


if __name__ == "__main__":
    unittest.main()
