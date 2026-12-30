"""`devkit sync`.

Run: python3 tests/test_devkit_sync.py
"""

import contextlib
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_devkit_submodules import ENV, git, repo  # noqa: E402

import devkit  # noqa: E402


def write(path, text):
    with open(path, "w") as f:
        f.write(text)


def commit(path, message):
    git(path, "add", "-A")
    git(path, "commit", "-qm", message)


class Sync(unittest.TestCase):
    """Tag v1: mods/m (with nested inner). Tag v2: both newer."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.inner = repo(os.path.join(self.tmp, "inner"), {"init.lua": "1\n"})
        self.mod = repo(os.path.join(self.tmp, "mod"), {"init.lua": "1\n"})
        git(self.mod, "submodule", "add", "-q", self.inner, "inner")
        commit(self.mod, "nest")
        self.up = repo(os.path.join(self.tmp, "up"), {"game.conf": "name = g\n"})
        git(self.up, "submodule", "add", "-q", self.mod, "mods/m")
        git(self.up, "submodule", "update", "-q", "--init", "--recursive")
        commit(self.up, "v1")
        git(self.up, "tag", "v1")

        write(os.path.join(self.inner, "init.lua"), "2\n")
        commit(self.inner, "2")
        write(os.path.join(self.mod, "init.lua"), "2\n")
        git(os.path.join(self.mod, "inner"), "pull", "-q", "origin", "HEAD")
        commit(self.mod, "2")
        self.bump("v2")

        self.game = os.path.join(self.tmp, "game")
        git(self.tmp, "clone", "-q", "-b", "v1", self.up, self.game)

    def bump(self, tag):
        """Point the upstream game at the current mod and tag it."""
        git(os.path.join(self.up, "mods/m"), "pull", "-q", "origin", git(self.mod, "branch", "--show-current"))
        commit(self.up, tag)
        git(self.up, "tag", tag)

    def sync(self):
        """Return (exit code, output), including what git writes to the terminal."""
        with tempfile.TemporaryFile("w+") as log:
            saved = os.dup(1), os.dup(2)
            try:
                os.dup2(log.fileno(), 1)
                os.dup2(log.fileno(), 2)
                with mock.patch.dict(os.environ, ENV), contextlib.redirect_stdout(log), \
                        contextlib.redirect_stderr(log):
                    code = devkit.main(["--game-repo", self.game, "sync"])
            finally:
                for fd, old in zip((1, 2), saved):
                    os.dup2(old, fd)
                    os.close(old)
            log.seek(0)
            return code, log.read()

    def read(self, path):
        with open(os.path.join(self.game, path)) as f:
            return f.read()

    def heads(self):
        return [git(os.path.join(self.game, p), "rev-parse", "HEAD")
                for p in (".", "mods/m", "mods/m/inner")]

    def switch(self, tag):
        git(self.game, "checkout", "-q", tag)

    def test_init_and_tag_switch_with_nested(self):
        for tag, text in (("v1", "1\n"), ("v2", "2\n"), ("v1", "1\n")):
            self.switch(tag)
            head = git(self.game, "rev-parse", "HEAD")
            code, out = self.sync()
            self.assertEqual(code, 0, out)
            self.assertEqual(self.read("mods/m/init.lua"), text)
            self.assertEqual(self.read("mods/m/inner/init.lua"), text)
            self.assertEqual(git(self.game, "rev-parse", "HEAD"), head)
            self.assertEqual(git(self.game, "status", "--porcelain"), "")

    def test_dirty_changes_nothing(self):
        self.assertEqual(self.sync()[0], 0)
        self.switch("v2")
        before = self.heads()
        for path, text in (("mods/m/new.txt", "x\n"), ("mods/m/inner/init.lua", "mine\n")):
            write(os.path.join(self.game, path), text)
        code, out = self.sync()
        self.assertEqual(code, 1, out)
        for part in ("  mods/m\n    ?? new.txt", "  mods/m/inner\n     M init.lua"):
            self.assertIn(part, out)
        self.assertEqual(self.heads(), before)
        self.assertEqual(self.read("mods/m/inner/init.lua"), "mine\n")

    def test_staged_nested_pointer_is_dirty(self):
        self.assertEqual(self.sync()[0], 0)
        git(os.path.join(self.game, "mods/m/inner"), "fetch", "-q", "origin")
        git(os.path.join(self.game, "mods/m/inner"), "checkout", "-q", "origin/HEAD")
        git(os.path.join(self.game, "mods/m"), "add", "inner")
        code, out = self.sync()
        self.assertEqual(code, 1, out)
        self.assertIn("staged inner", out)

    def test_files_in_deinitialized_folder(self):
        self.assertEqual(self.sync()[0], 0)
        git(self.game, "submodule", "deinit", "-q", "-f", "--all")
        write(os.path.join(self.game, "mods/m/init.lua"), "mine\n")
        code, out = self.sync()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.read("mods/m/init.lua"), "mine\n")

    def test_removed_submodule_is_kept(self):
        self.assertEqual(self.sync()[0], 0)
        git(self.up, "rm", "-q", "-f", "mods/m")
        commit(self.up, "rm")
        git(self.game, "fetch", "-q")
        self.switch("origin/HEAD")
        code, out = self.sync()
        self.assertEqual(code, 0, out)
        self.assertIn("(kept): mods/m\n", out)
        self.assertEqual(self.read("mods/m/init.lua"), "1\n")

    def test_removed_nested_submodule_does_not_block(self):
        git(self.mod, "rm", "-q", "-f", "inner")
        commit(self.mod, "drop")
        self.bump("v3")
        self.assertEqual(self.sync()[0], 0)
        git(self.game, "fetch", "-q", "--tags")
        self.switch("v3")
        for _ in range(2):
            code, out = self.sync()
            self.assertEqual(code, 0, out)
            self.assertIn("(kept): mods/m/inner\n", out)
        write(os.path.join(self.game, "mods/m/inner/init.lua"), "mine\n")
        self.assertEqual(self.sync()[0], 1)


if __name__ == "__main__":
    unittest.main()
