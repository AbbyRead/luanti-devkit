"""Run: python3 tests/test_releases.py"""
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import releases  # noqa: E402


class SplitTest(unittest.TestCase):
    def test_version_order_and_unparsed(self):
        good, bad = releases.split(["2.1", "9", "2", "100", "1.2", "v3", "v10.1", "2-lts", "vnext"])
        self.assertEqual(good, ["1.2", "2", "2.1", "v3", "9", "v10.1", "100"])
        self.assertEqual(bad, ["2-lts", "vnext"])

    def test_tag_format_and_game_name(self):
        good, bad = releases.split(["release-10", "release-2", "asuna-3", "nightly"], "release-{version}", "asuna")
        self.assertEqual(good, ["release-2", "asuna-3", "release-10"])
        self.assertEqual(bad, ["nightly"])
        self.assertRaises(ValueError, releases.format_regex, "release-*")

    def test_tags_off_the_head_branch_count(self):
        with tempfile.TemporaryDirectory() as d:
            def git(*a):
                subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@t", *a],
                               check=True, capture_output=True)
            git("init", "-q", "-b", "main")
            git("commit", "-qm", "a", "--allow-empty")
            git("tag", "1")
            git("checkout", "-qb", "lts")
            git("commit", "-qm", "b", "--allow-empty")
            git("tag", "1.1")
            git("checkout", "-q", "main")
            self.assertEqual(releases.release_tags(d)[0], ["1", "1.1"])


if __name__ == "__main__":
    unittest.main()
