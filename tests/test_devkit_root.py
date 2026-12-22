"""`devkit --root DIR` and $DEVKIT_ROOT.

Run: python3 tests/test_devkit_root.py
"""

import contextlib
import io
import os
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

    def call(self, argv, env=None):
        def command(words, root):
            self.seen.append((words, root, os.environ.get(paths.ROOT_ENV), os.environ.get(paths.ENV)))
            return 0

        with mock.patch.dict(os.environ, env or {}), mock.patch.dict(devkit.COMMANDS, {"run": command}), \
                contextlib.redirect_stderr(io.StringIO()):
            if not env:
                os.environ.pop(paths.ROOT_ENV, None)
                os.environ.pop(paths.ENV, None)
            return devkit.main(argv)

    def test_flag_in_both_forms(self):
        for argv in (["--root", self.root, "run", "x"], ["--root=" + self.root, "run", "x"]):
            self.assertEqual(self.call(argv), 0)
            self.assertEqual(self.seen[-1], (["x"], self.root, self.root, None))

    def test_env(self):
        self.assertEqual(self.call(["run"], {paths.ROOT_ENV: self.root}), 0)
        self.assertEqual(self.seen[-1][1], self.root)

    def test_flag_beats_env_and_drops_foreign_config(self):
        env = {paths.ROOT_ENV: "/nonexistent", paths.ENV: "/elsewhere/migrate_project.json"}
        self.assertEqual(self.call(["--root", self.root, "run"], env), 0)
        self.assertEqual(self.seen[-1][1:], (self.root, self.root, None))

    def test_bad_root(self):
        for argv in (["--root"], ["--root=", "run"], ["--root", os.path.join(self.root, "no"), "run"]):
            self.assertEqual(self.call(argv), devkit.devkit_run.EXIT["usage"], argv)
        self.assertEqual(self.seen, [])


if __name__ == "__main__":
    unittest.main()
