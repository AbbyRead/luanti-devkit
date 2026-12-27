import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import devroot  # noqa: F401,E402
import repostamp  # noqa: E402


def git(cwd, *args):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    return subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True).stdout.strip()


class RepoStampTest(unittest.TestCase):
    def test_head_matches_git(self):
        with tempfile.TemporaryDirectory() as d:
            git(d, "init", "-q")
            git(d, "commit", "-q", "--allow-empty", "-m", "x")
            want = git(d, "rev-parse", "HEAD")
            self.assertEqual(repostamp.head(d), want)
            self.assertEqual(repostamp.line(d), "Repo HEAD: `%s`" % want)
            self.assertEqual(repostamp.head(d), repostamp.head(d))

    def test_no_git_metadata(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(repostamp.head(d))
            self.assertEqual(repostamp.line(d), "Repo HEAD: unavailable")

    def test_empty_repo_has_no_head(self):
        with tempfile.TemporaryDirectory() as d:
            git(d, "init", "-q")
            self.assertIsNone(repostamp.head(d))

    def test_subdir_of_repo_is_not_a_repo(self):
        with tempfile.TemporaryDirectory() as d:
            git(d, "init", "-q")
            git(d, "commit", "-q", "--allow-empty", "-m", "x")
            sub = os.path.join(d, "sub")
            os.mkdir(sub)
            self.assertIsNone(repostamp.head(sub))

    def test_stamp_md_inserts_after_title(self):
        with tempfile.TemporaryDirectory() as d:
            out = repostamp.stamp_md("# Title\n\nBody\n", d)
        self.assertEqual(out, "# Title\n\nRepo HEAD: unavailable\n\nBody\n")

    def test_stamp_md_title_only_and_untitled(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(repostamp.stamp_md("# T", d), "# T\n\nRepo HEAD: unavailable\n")
            self.assertEqual(repostamp.stamp_md("plain\n", d), "Repo HEAD: unavailable\n\nplain\n")


class ReadStampTest(unittest.TestCase):
    def test_read_md(self):
        h = "a" * 40
        self.assertEqual(repostamp.read_md("# T\n\nRepo HEAD: `%s`\n" % h), ("hash", h))
        self.assertEqual(repostamp.read_md("# T\n\nRepo HEAD: unavailable\n"), ("unavailable", None))
        self.assertEqual(repostamp.read_md("# T\n\nbody\n"), ("missing", None))
        self.assertEqual(repostamp.read_md("# T\n\nRepo HEAD: `abc`\n")[0], "malformed")

    def test_read_json(self):
        h = "b" * 40
        self.assertEqual(repostamp.read_json({"repo_head": h}), ("hash", h))
        self.assertEqual(repostamp.read_json({"repo_head": None}), ("unavailable", None))
        self.assertEqual(repostamp.read_json({}), ("missing", None))
        self.assertEqual(repostamp.read_json([1]), ("missing", None))
        self.assertEqual(repostamp.read_json({"repo_head": "x"})[0], "malformed")


if __name__ == "__main__":
    unittest.main()
