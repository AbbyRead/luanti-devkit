"""check.sh and check_all.sh resolve relative paths from the caller's folder.

A spy stands in for python3, so only path and devkit lookup really run.
Run: python3 mods/migrate/tools/tests/test_relative_paths.py
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPY = """#!/bin/sh
case "$1" in
  *dumplib.py|*paths.py|*external_devkit.py) exec python3 "$@" ;;
esac
printf '%s\\n' "$*" >> "$SPY_LOG"
"""


@unittest.skipUnless(shutil.which("bash"), "needs bash")
class RelativePaths(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.game = os.path.join(self.tmp, "game")
        self.sub = os.path.join(self.game, "sub")
        self.dumps = os.path.join(self.sub, "dumps")
        self.log = os.path.join(self.tmp, "spy.log")
        os.makedirs(os.path.join(self.game, ".git"))
        os.makedirs(os.path.join(self.game, "mods"))
        os.makedirs(self.dumps)
        self.write(os.path.join(self.game, "migrate_project.json"), "{}")
        self.write(os.path.join(self.dumps, "registry_HEAD.json"), json.dumps({"meta": {"label": "HEAD"}}))
        # A devkit beside the game, whose runner only says it ran.
        self.write(os.path.join(self.tmp, "devkit", "devkit.py"), "")
        self.write(os.path.join(self.tmp, "devkit", "headless", "run.sh"), "echo fake runner ran\nexit 2\n")
        self.write(os.path.join(self.tmp, "devkit", "headless", "parse_result.py"), "")
        self.spy = os.path.join(self.tmp, "spy.sh")
        self.write(self.spy, SPY)
        os.chmod(self.spy, 0o755)

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def run_script(self, script, *args, **env):
        base = {k: v for k, v in os.environ.items() if k not in ("MIGRATE_DEVKIT", "MIGRATE_PROJECT")}
        base.update(PYTHON=self.spy, BUSTED=self.spy, SPY_LOG=self.log, TMPDIR=self.tmp, **env)
        return subprocess.run(["bash", os.path.join(TOOLS, script)] + list(args), cwd=self.sub, env=base,
                              capture_output=True, text=True, timeout=60)

    def calls(self):
        with open(self.log, encoding="utf-8") as f:
            return f.read()

    def dump(self):
        return os.path.join(self.dumps, "registry_HEAD.json")

    def test_devkit_for_early_check_and_step_9(self):
        res = self.run_script("check.sh", "--no-lua", "--engine", MIGRATE_DEVKIT="../../devkit")
        self.assertEqual(res.stderr, "")
        self.assertIn("[9/9] boot_ported FAILED (exit 2)", res.stdout)
        self.assertIn("fake runner ran", res.stdout)

    def test_project_file(self):
        for script in ("check.sh", "check_all.sh"):
            with self.subTest(script=script):
                res = self.run_script(script, MIGRATE_PROJECT="../migrate_project.json")
                self.assertNotIn("No such file", res.stdout + res.stderr)
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_check_dump_dir(self):
        res = self.run_script("check.sh", "--no-lua", "-d", "dumps")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("--new " + self.dump(), self.calls())

    def test_check_all_dump_dir_and_report_dir(self):
        res = self.run_script("check_all.sh", "-d", "dumps", "-o", "out")
        self.assertIn("Dumps: 1 found", res.stdout, res.stderr)
        self.assertTrue(os.path.isfile(os.path.join(self.sub, "out", "2e.md")))

    def test_check_all_dump_files(self):
        res = self.run_script("check_all.sh", "dumps/registry_HEAD.json")
        self.assertIn("Dumps: 1 found", res.stdout, res.stderr)


if __name__ == "__main__":
    unittest.main()
