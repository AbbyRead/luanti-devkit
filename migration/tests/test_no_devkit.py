"""Every script that needs devkit says so once, under its own name, and exits 2.

Each test copies this checkout into a throwaway game that has no devkit.
Run: python3 mods/migrate/tools/tests/test_no_devkit.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

CHECKOUT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
RUN, PARSE = "headless/run.sh", "headless/parse_result.py"
FIXTURE, RELEASES = "devkit_fixture.py", "releases.py"
# Script (under tools/), arguments and the devkit files it uses; {game} is the throwaway project.
SCRIPTS = (
    ("headless/run.sh", ["{game}"], (RUN,)),
    ("headless/minimal.sh", [], (RUN, PARSE)),
    ("headless/load.sh", ["replay", "1", "off"], (RUN, PARSE, FIXTURE, RELEASES)),
    ("headless/worlds.py", ["--refs", "1"], (FIXTURE, RELEASES)),
    ("headless/load.sh", ["extras", "on"], (RUN, PARSE)),
    ("headless/load.sh", ["dump", "off"], (RUN,)),
    ("headless/probe.sh", ["{game}"], (RUN,)),
    ("headless/probe.sh", ["--bare", "{game}"], (RUN,)),
    ("headless/legacy_tips.sh", [], (RUN, PARSE)),
    ("headless/recycle_truth.sh", [], (RUN, PARSE)),
    ("headless/live_vs_baked.py", ["{game}"], (RUN,)),
    ("headless/parse_result.py", ["result.json"], (PARSE,)),
    ("check.sh", ["--engine"], (RUN,)),
)
# Enough of each file for a script to get past its check.
STUBS = {RUN: "exit 2\n", PARSE: "def summary(data):\n    return ''\n\n\ndef main():\n    pass\n",
         FIXTURE: "", RELEASES: ""}


@unittest.skipUnless(shutil.which("bash"), "needs bash")
class NoDevkit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.game = os.path.join(self.tmp, "games", "g")
        self.mod = os.path.join(self.game, "mods", "migrate")
        self.scratch = os.path.join(self.tmp, "scratch")
        os.makedirs(os.path.join(self.game, ".git"))
        os.makedirs(self.scratch)
        shutil.copytree(CHECKOUT, self.mod, ignore=shutil.ignore_patterns(".git", "__pycache__", "tests"))

    def config(self, **data):
        with open(os.path.join(self.game, "migrate_project.json"), "w") as f:
            json.dump(data, f)

    def run_tool(self, script, args, **env):
        base = {k: v for k, v in os.environ.items() if k not in ("MIGRATE_DEVKIT", "MIGRATE_PROJECT")}
        path = os.path.join(self.mod, "tools", script)
        cmd = [sys.executable if script.endswith(".py") else "bash", path]
        return subprocess.run(cmd + [a.format(game=self.game) for a in args], cwd=self.game,
                              env=dict(base, TMPDIR=self.scratch, PYTHONDONTWRITEBYTECODE="1", **env),
                              capture_output=True, text=True, timeout=60)

    def check_all_scripts(self, *wanted, **env):
        for script, args, _ in SCRIPTS:
            with self.subTest(script=script, args=args):
                res = self.run_tool(script, args, **env)
                name = os.path.basename(script) + (" --engine" if script == "check.sh" else "")
                self.assertEqual((res.returncode, res.stdout), (2, ""), res.stderr)
                self.assertTrue(res.stderr.startswith(name + ": tool error: needs devkit.\n"), res.stderr)
                self.assertEqual(res.stderr.count("tool error"), 1, res.stderr)
                for text in ("separate, optional download", "MIGRATE_DEVKIT", "devkit_dir") + wanted:
                    self.assertIn(text, res.stderr)
                self.assertEqual(os.listdir(self.scratch), [])

    def test_no_setting(self):
        self.config()
        self.check_all_scripts("devkit not found", os.path.join(self.game, "mods", "devkit"))

    def test_devkit_dir_points_nowhere(self):
        self.config(devkit_dir="util/devkit")
        self.check_all_scripts('"devkit_dir" in', os.path.join(self.game, "util", "devkit"))

    def test_bad_variable_does_not_fall_through(self):
        self.config()
        beside = os.path.join(self.game, "mods", "devkit")
        os.makedirs(beside)
        open(os.path.join(beside, "devkit.py"), "w").close()
        self.check_all_scripts("$MIGRATE_DEVKIT points to", MIGRATE_DEVKIT=os.path.join(self.tmp, "none"))

    def test_every_headless_script_is_listed(self):
        found = {"headless/" + n for n in os.listdir(os.path.join(CHECKOUT, "tools", "headless"))
                 if n.endswith((".sh", ".py"))}
        self.assertEqual(found, {s for s, _, _ in SCRIPTS if s.startswith("headless/")})

    def devkit(self, where, files):
        """A devkit in folder WHERE with devkit.py and FILES only."""
        shutil.rmtree(where, ignore_errors=True)
        os.makedirs(os.path.join(where, "headless"))
        for name, text in [("devkit.py", "")] + [(f, STUBS[f]) for f in files]:
            with open(os.path.join(where, name), "w", encoding="utf-8") as f:
                f.write(text)
        return where

    def test_incomplete_devkit(self):
        self.config()
        # A complete copy where the search would look next: it must not be used.
        self.devkit(os.path.join(self.game, "mods", "devkit"), (RUN, PARSE))
        chosen = os.path.join(self.tmp, "partial")
        for script, args, needs in SCRIPTS:
            for gone in [(f,) for f in needs] + ([needs] if len(needs) > 1 else []):
                with self.subTest(script=script, args=args, gone=gone):
                    self.devkit(chosen, [f for f in STUBS if f not in gone])
                    res = self.run_tool(script, args, MIGRATE_DEVKIT=chosen)
                    name = os.path.basename(script) + (" --engine" if script == "check.sh" else "")
                    self.assertEqual((res.returncode, res.stdout), (2, ""), res.stderr)
                    self.assertTrue(res.stderr.startswith(name + ": tool error: needs devkit.\n"), res.stderr)
                    self.assertEqual(res.stderr.count("tool error"), 1, res.stderr)
                    self.assertIn("%s is incomplete, missing: %s\n" % (chosen, ", ".join(gone)), res.stderr)
                    self.assertEqual(os.listdir(self.scratch), [])

    def test_unused_files_are_not_required(self):
        self.config()
        for script, args, needs in SCRIPTS:
            with self.subTest(script=script, args=args):
                res = self.run_tool(script, args, MIGRATE_DEVKIT=self.devkit(os.path.join(self.tmp, "partial"), needs))
                self.assertNotIn("needs devkit", res.stderr)

    def test_migrate_devkit_needs_only_its_entry_point(self):
        self.config()
        res = self.run_tool("migrate.py", ["devkit", "suites"], MIGRATE_DEVKIT=self.devkit(os.path.join(self.tmp, "bare"), ()))
        self.assertEqual(res.returncode, 0, res.stderr)


if __name__ == "__main__":
    unittest.main()
