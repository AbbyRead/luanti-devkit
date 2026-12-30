"""runner.py and devroot.py: what devkit is started with."""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import devroot  # noqa: E402
import runner  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.game = os.path.join(self.tmp, "games", "g")
        os.makedirs(os.path.join(self.game, "mods"))
        os.makedirs(os.path.join(self.game, ".git"))
        patch = mock.patch.dict(os.environ)
        patch.start()
        self.addCleanup(patch.stop)
        for key in ("MIGRATE_SRC", "MIGRATE_PROJECT", "DEVKIT_GAME_REPO", "DEVKIT_ROOT", "DEVKIT_PROJECT"):
            os.environ.pop(key, None)


class ModDirTest(Base):
    def test_follows_mods_dir(self):
        self.assertEqual(devroot.mod_dir(self.game), os.path.join(self.game, "mods", "migrate"))
        with open(os.path.join(self.game, "migrate_project.json"), "w", encoding="utf-8") as f:
            f.write('{"mods_dir": "content"}')
        self.assertEqual(devroot.mod_dir(self.game), os.path.join(self.game, "content", "migrate"))

    def test_migrate_src_overrides_only_mod_source(self):
        os.environ["MIGRATE_SRC"] = self.tmp
        self.assertEqual(devroot.mod_source(self.game), self.tmp)
        self.assertEqual(devroot.mod_dir(self.game), os.path.join(self.game, "mods", "migrate"))


class RunnerTest(Base):
    def test_finds_the_server_above_the_game(self):
        server = os.path.join(self.tmp, "bin", "luantiserver")
        os.makedirs(os.path.dirname(server))
        with open(server, "w", encoding="utf-8"):
            pass
        os.chmod(server, 0o755)
        env = runner.runner_env({}, self.game)
        self.assertEqual((env["DEVKIT_GAME_REPO"], env["LUANTI_BIN"]), (self.game, server))

    def test_env_keeps_callers_values_and_merges_conf(self):
        env = runner.runner_env({"DEVKIT_GAME_REPO": "/a", "LUANTI_BIN": "/b", "DEVKIT_HEADLESS_CONF": "x = 1",
                                 "MIGRATE_HEADLESS_CONF": "y = 2"}, "/other")
        self.assertEqual((env["DEVKIT_GAME_REPO"], env["LUANTI_BIN"]), ("/a", "/b"))
        self.assertEqual(env["DEVKIT_HEADLESS_CONF"], "x = 1\ny = 2")

    def test_old_variable_still_names_the_game_repo(self):
        env = runner.runner_env({"DEVKIT_ROOT": "/old", "LUANTI_BIN": "/b"}, self.game)
        self.assertEqual((env["DEVKIT_GAME_REPO"], env["DEVKIT_ROOT"]), ("/old", "/old"))
        env = runner.runner_env({"DEVKIT_ROOT": "/old", "DEVKIT_GAME_REPO": "/new", "LUANTI_BIN": "/b"}, self.game)
        self.assertEqual((env["DEVKIT_GAME_REPO"], env["DEVKIT_ROOT"]), ("/new", "/new"))

    def test_exports_quote_what_run_sh_needs(self):
        text = runner.exports({"LUANTI_BIN": "/a b/server"}, "/r")
        self.assertEqual(text, "export DEVKIT_GAME_REPO=/r\nexport DEVKIT_ROOT=/r\nexport LUANTI_BIN='/a b/server'\n")



if __name__ == "__main__":
    unittest.main()
