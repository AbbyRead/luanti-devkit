"""`devkit migration manifest --bake` and `--baked-check`.

Run: python3 -m unittest discover -s migration/tests -p test_bake_cli.py
"""

import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
DEVKIT = os.path.dirname(TOOLS)
sys.path.insert(0, TOOLS)
import bake  # noqa: E402
import modsrc  # noqa: E402

MANIFEST = """return {
    schema = 2,
    migrations = {
        { as = "node", since = 2, swap = "a:old", to = "a:new" },
    },
}
"""
BAKED = "mods/legacy_content"


class Cli(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.game_repo = tmp.name
        subprocess.run(["git", "init", "-q", self.game_repo], check=True)
        self.put("mods/a/migrations.lua", MANIFEST)
        modsrc.install_api(self.game_repo)

    def put(self, rel, text):
        path = os.path.join(self.game_repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def read(self, rel):
        with open(os.path.join(self.game_repo, rel), encoding="utf-8") as f:
            return f.read()

    def has(self, rel):
        return os.path.exists(os.path.join(self.game_repo, rel))

    def run_cli(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("MIGRATE_", "DEVKIT_"))}
        cmd = [sys.executable, os.path.join(DEVKIT, "devkit.py"), "migration", "manifest", "--game-repo", self.game_repo]
        return subprocess.run(cmd + list(args), capture_output=True, text=True, env=env, cwd=self.game_repo)

    def ok(self, *args):
        res = self.run_cli(*args)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        return res.stdout

    def test_bake_then_check(self):
        self.assertIn("no baked mod", self.ok("--baked-check"))
        self.assertEqual(self.ok("--bake", "--game-version", "3"), "baked %s: 1 names, game_version 3\n" % BAKED)
        head = self.read(BAKED + "/init.lua").splitlines()[0]
        self.assertEqual(head, bake.HEADER_LINE)
        self.assertIn("`devkit migration manifest --bake`", head)
        self.assertIn("source_hash matches", self.ok("--baked-check"))
        now = self.ok("--baked-check", "--hash").strip()
        self.assertIn(now, self.read(BAKED + "/" + bake.FILE))

    def test_dry_run_writes_nothing(self):
        out = self.ok("--bake", "--dry-run", "--game-version", "3")
        self.assertIn("would bake", out)
        self.assertFalse(self.has(BAKED))

    def test_stale_and_hand_edited(self):
        self.ok("--bake", "--game-version", "3")
        self.put("mods/a/migrations.lua", MANIFEST.replace("a:new", "a:newer"))
        res = self.run_cli("--baked-check")
        self.assertEqual(res.returncode, 1)
        self.assertIn("STALE", res.stdout)
        self.put(BAKED + "/init.lua", "-- mine\n")
        self.assertIn("hand-edited", self.run_cli("--baked-check").stdout)
        res = self.run_cli("--bake", "--game-version", "3")
        self.assertEqual(res.returncode, 1)
        self.assertIn("not overwriting", res.stderr)

    def test_options(self):
        self.ok("--bake", "--game-version", "3", "--mod", "mods/other", "--no-guard")
        self.assertNotIn("migrate.is_replaced", self.read("mods/other/init.lua"))
        self.assertFalse(self.has(BAKED))

    def assert_refused(self, *words):
        for extra in ((), ("--dry-run",)):
            res = self.run_cli("--bake", "--game-version", "3", *extra)
            self.assertEqual(res.returncode, 1, res.stdout)
            self.assertTrue(res.stderr.startswith("devkit migration manifest --bake: "), res.stderr)
            for word in words:
                self.assertIn(word, res.stderr)
            self.assertFalse(self.has(BAKED))

    def test_refuses_unsupported_api(self):
        modsrc.install_api(self.game_repo, "local M = {}\nM.api_version = 2\nreturn M\n")
        self.assert_refused("api_version 2", "supports 1")

    def test_refuses_missing_api_version(self):
        modsrc.install_api(self.game_repo, "local M = {}\n-- M.api_version = 1\nreturn M\n")
        self.assert_refused("declares no api_version")

    def test_refuses_without_the_mod(self):
        os.remove(os.path.join(self.game_repo, "mods", "migrate", "api.lua"))
        self.assert_refused("no migrate mod", "install migrate")

    def test_mode_conflicts_are_usage_errors(self):
        for args in (("--bake", "--baked-check"), ("--dry-run",), ("--baked-check", "--dry-run"),
                     ("--bake", "--hash"), ("--bake", "--check"), ("--bake", "--dumps", "d")):
            self.assertEqual(self.run_cli(*args).returncode, 64, args)

    @modsrc.needs_mod
    def test_installed_mod_is_supported(self):
        with open(os.path.join(modsrc.SRC, "api.lua"), encoding="utf-8") as f:
            modsrc.install_api(self.game_repo, f.read())
        self.ok("--bake", "--dry-run", "--game-version", "3")


if __name__ == "__main__":
    unittest.main()
