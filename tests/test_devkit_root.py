"""`--root DIR` anywhere before `--`, and $DEVKIT_ROOT.

Run: python3 tests/test_devkit_root.py
"""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import devkit  # noqa: E402
import paths  # noqa: E402


class RootTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        os.mkdir(os.path.join(self.root, ".git"))
        self.seen = []

    def call(self, argv, env=None, name="run"):
        def command(words, root):
            self.seen.append((words, root, os.environ.get(paths.ROOT_ENV), os.environ.get(paths.ENV)))
            return 0

        with mock.patch.dict(os.environ, env or {}), mock.patch.dict(devkit.COMMANDS, {name: command}), \
                contextlib.redirect_stderr(io.StringIO()) as self.err:
            if not env:
                os.environ.pop(paths.ROOT_ENV, None)
                os.environ.pop(paths.ENV, None)
            return devkit.main(argv)

    def test_flag_in_both_forms(self):
        for argv in (["--root", self.root, "run", "x"], ["--root=" + self.root, "run", "x"]):
            self.assertEqual(self.call(argv), 0)
            self.assertEqual(self.seen[-1], (["x"], self.root, self.root, None))

    def test_anywhere_for_every_command(self):
        for name in list(devkit.COMMANDS):
            for flag in (["--root", self.root], ["--root=" + self.root]):
                for argv in ([*flag, name, "a", "b"], [name, *flag, "a", "b"],
                             [name, "a", *flag, "b"], [name, "a", "b", *flag]):
                    self.assertEqual(self.call(argv, name=name), 0, argv)
                    self.assertEqual(self.seen[-1], (["a", "b"], self.root, self.root, None), argv)

    def test_words_after_double_dash_are_left_alone(self):
        tail = ["--", "--root", "/x", "--root=", "--root"]
        self.assertEqual(self.call(["run", "a", "--root", self.root] + tail), 0)
        self.assertEqual(self.seen[-1][:2], (["a"] + tail, self.root))

    def test_env(self):
        self.assertEqual(self.call(["run"], {paths.ROOT_ENV: self.root}), 0)
        self.assertEqual(self.seen[-1][1], self.root)

    def test_flag_beats_env_and_drops_foreign_config(self):
        env = {paths.ROOT_ENV: "/nonexistent", paths.ENV: "/elsewhere/devkit_project.json"}
        self.assertEqual(self.call(["--root", self.root, "run"], env), 0)
        self.assertEqual(self.seen[-1][1:], (self.root, self.root, None))

    def test_repeated_or_empty_is_a_usage_error(self):
        flag = ["--root", self.root]
        repeated = (flag + ["run"] + flag, ["run", "--root=" + self.root] + flag,
                    ["run", "--root"] + flag,
                    ["run", "--root", "--root=" + self.root])
        empty = (["run", "--root"], ["run", "--root="], ["run", "--root", ""],
                 ["run", "--root", "--", self.root])
        for cases, text in ((repeated, "given more than once"), (empty, "needs a directory")):
            for argv in cases:
                self.assertEqual(self.call(argv), devkit.devkit_run.EXIT["usage"], argv)
                self.assertIn("devkit: --root " + text + "\nusage: ", self.err.getvalue(), argv)
        self.assertEqual(self.seen, [])

    def test_scan_takes_root_after_the_command(self):
        os.rmdir(os.path.join(self.root, ".git"))
        for argv in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                                      "commit", "-q", "--allow-empty", "-m", "c"], ["tag", "v1"]):
            subprocess.run(["git", "-C", self.root, "-c", "core.hooksPath=/dev/null"] + argv, check=True)
        out = os.path.join(self.root, "out")
        with mock.patch.dict(os.environ), contextlib.redirect_stdout(io.StringIO()) as printed:
            os.environ.pop(paths.ROOT_ENV, None)
            self.assertEqual(devkit.main(["scan", "--dry-run", "--out", out, "--root", self.root]), 0)
        self.assertEqual(printed.getvalue(), "grid v1\nreopen v1 (if grid ok)\n")

    def test_bad_root(self):
        for argv in (["--root"], ["--root=", "run"], ["--root", os.path.join(self.root, "no"), "run"]):
            self.assertEqual(self.call(argv), devkit.devkit_run.EXIT["usage"], argv)
        self.assertEqual(self.seen, [])


if __name__ == "__main__":
    unittest.main()
