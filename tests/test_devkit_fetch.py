"""Run: python3 tests/test_devkit_fetch.py"""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import devkit_submodules as sm  # noqa: E402
from test_devkit_submodules import git, repo  # noqa: E402


class Fetch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        env = mock.patch.dict(os.environ, DEVKIT_CACHE=os.path.join(self.tmp, "cache"),
                              GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="protocol.file.allow",
                              GIT_CONFIG_VALUE_0="always")
        env.start()
        self.addCleanup(env.stop)
        inner = repo(os.path.join(self.tmp, "inner"), {"init.lua": "-- inner\n"})
        self.mod = repo(os.path.join(self.tmp, "mod"), {"init.lua": "-- mod\n"})
        git(self.mod, "submodule", "add", "-q", inner, "inner")
        git(self.mod, "commit", "-qm", "nest")
        src = repo(os.path.join(self.tmp, "src"), {"game.conf": "name = g\n"})
        git(src, "submodule", "add", "-q", self.mod, "mods/m")
        git(src, "commit", "-qm", "sub")
        # A clone without submodules, like a bundle or a fresh clone.
        self.game = os.path.join(self.tmp, "game")
        git(self.tmp, "clone", "-q", src, self.game)
        self.commit = git(self.game, "rev-parse", "HEAD")

    def fill(self):
        dest = os.path.join(self.tmp, "wt")
        git(self.game, "worktree", "add", "-q", "--detach", dest, self.commit)
        return dest, sm.populate(self.game, self.commit, dest)

    def test_fetch_then_populate_leaves_game_repo_alone(self):
        self.assertEqual(self.fill()[1], ["mods/m"])
        shutil.rmtree(os.path.join(self.tmp, "wt"))
        git(self.game, "worktree", "prune")
        needed, local, fetched, failures = sm.fetch(self.game, [self.commit], report=lambda _: None)
        self.assertEqual((needed, local, fetched, failures), (2, 0, 2, []))
        dest, missing = self.fill()
        self.assertEqual(missing, [])
        self.assertTrue(os.path.isfile(os.path.join(dest, "mods/m/inner/init.lua")))
        self.assertEqual(git(self.game, "status", "--porcelain"), "")
        self.assertFalse(os.path.exists(os.path.join(self.game, ".git", "modules")))
        self.assertEqual(sm.fetch(self.game, [self.commit], report=lambda _: None)[1:3], (2, 0))

    def test_changed(self):
        sm.fetch(self.game, [self.commit], report=lambda _: None)
        dest, _ = self.fill()
        self.assertEqual(sm.changed(self.game, self.commit, dest), [])
        with open(os.path.join(dest, "mods/m/inner/new.lua"), "w") as f:
            f.write("x\n")
        self.assertIn("mods/m/inner", sm.changed(self.game, self.commit, dest))
        os.remove(os.path.join(dest, "mods/m/inner/new.lua"))
        with open(os.path.join(dest, "mods/m/init.lua"), "a") as f:
            f.write("-- edit\n")
        self.assertEqual(sm.changed(self.game, self.commit, dest), ["mods/m"])

    def test_unreachable_url_is_reported(self):
        shutil.rmtree(self.mod)
        failures = sm.fetch(self.game, [self.commit], report=lambda _: None)[3]
        self.assertEqual(len(failures), 1)

    def test_relative_urls(self):
        for base, url, want in (
                ("https://h/o/game.git", "../mod", "https://h/o/mod"),
                ("git@h:o/game", "../mod.git", "git@h:o/mod.git"),
                ("/a/b/game", "./mod", "/a/b/game/mod"),
                ("https://h/o/game", "https://x/y", "https://x/y")):
            self.assertEqual(sm.resolve_url(base, url), want)


if __name__ == "__main__":
    unittest.main()
