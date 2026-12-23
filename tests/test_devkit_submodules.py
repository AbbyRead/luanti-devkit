import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import devkit_submodules  # noqa: E402

ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
           GIT_COMMITTER_EMAIL="t@t", GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="protocol.file.allow",
           GIT_CONFIG_VALUE_0="always")


def git(cwd, *argv):
    return subprocess.check_output(["git", "-C", cwd] + list(argv), env=ENV,
                                   stderr=subprocess.DEVNULL, universal_newlines=True).strip()


def repo(path, files):
    os.makedirs(path)
    git(path, "init", "-q")
    for name, text in files.items():
        with open(os.path.join(path, name), "w") as f:
            f.write(text)
    git(path, "add", ".")
    git(path, "commit", "-qm", "c")
    return path


class Populate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        inner = repo(os.path.join(self.tmp, "inner"), {"init.lua": "-- inner\n"})
        mod = repo(os.path.join(self.tmp, "mod"), {"init.lua": "-- mod\n"})
        git(mod, "submodule", "add", "-q", inner, "inner")
        git(mod, "commit", "-qm", "nest")
        self.game = repo(os.path.join(self.tmp, "game"), {"game.conf": "name = g\n"})
        git(self.game, "submodule", "add", "-q", mod, "mods/m")
        git(self.game, "submodule", "update", "-q", "--init", "--recursive")
        git(self.game, "commit", "-qm", "sub")
        self.commit = git(self.game, "rev-parse", "HEAD")

    def checkout(self):
        dest = os.path.join(self.tmp, "wt")
        git(self.game, "worktree", "add", "-q", "--detach", dest, self.commit)
        return dest

    def assert_filled(self):
        dest = self.checkout()
        self.assertEqual(devkit_submodules.populate(self.game, self.commit, dest), [])
        for name in ("mods/m/init.lua", "mods/m/inner/init.lua"):
            self.assertTrue(os.path.isfile(os.path.join(dest, name)), name)

    def test_nested_and_clone_index_untouched(self):
        self.assert_filled()
        self.assertEqual(git(os.path.join(self.game, "mods/m"), "status", "--porcelain"), "")

    def test_deinitialized(self):
        git(self.game, "submodule", "deinit", "-q", "-f", "--all")
        self.assert_filled()

    def test_removed_since_the_ref(self):
        git(self.game, "rm", "-q", "-f", "mods/m")
        git(self.game, "commit", "-qm", "rm")
        self.assert_filled()

    def test_missing_clone_is_reported(self):
        git(self.game, "submodule", "deinit", "-q", "-f", "--all")
        shutil.rmtree(os.path.join(self.game, ".git", "modules"))
        dest = self.checkout()
        self.assertEqual(devkit_submodules.populate(self.game, self.commit, dest), ["mods/m"])


if __name__ == "__main__":
    unittest.main()
