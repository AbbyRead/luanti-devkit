"""paths.py CLI and the shell scripts: project lookup from a layout that is not the Skyblock Zero one.

Run: python3 tests/test_paths.py
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(HERE)
sys.path.insert(0, TOOLS_DIR)
import paths  # noqa: E402

LAYOUT = {
    "dumps": "data/dumps",
    "reports": "out/reports",
    "lbm_ledger": "data/ledger.txt",
    "ignore": "data/ignore.txt",
    "progress": "notes/PROGRESS.md",
    "mods_dir": "content/mods",
    "index_dir": "manual",
    "headless_worlds": "hl/worlds",
}
# Logs its arguments and the cwd; real python3 only for paths.py and dumplib.py.
SPY = """#!/bin/sh
case "$1" in
  *dumplib.py|*paths.py) exec python3 "$@" ;;
esac
echo "$(pwd) $*" >> "$SPY_LOG"
exit 0
"""


def run(cmd, cwd, env=None):
    e = dict(os.environ)
    e.pop("MIGRATE_PROJECT", None)
    e.update(env or {})
    return subprocess.run(cmd, cwd=cwd, env=e, capture_output=True, text=True)


class ProjectTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        with open(os.path.join(self.root, "migrate_project.json"), "w") as f:
            json.dump(LAYOUT, f)
        self.sub = os.path.join(self.root, "a", "b")
        os.makedirs(self.sub)
        os.makedirs(os.path.join(self.root, LAYOUT["dumps"]))

    def get(self, key, *extra, cwd=None, env=None):
        return run([sys.executable, os.path.join(TOOLS_DIR, "paths.py"), "--get", key, *extra], cwd or self.sub, env)


class PathsCliTest(ProjectTest):
    def test_every_key_from_a_subdirectory(self):
        for key, rel in LAYOUT.items():
            r = self.get(key)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout.strip(), os.path.join(self.root, rel), key)

    def test_rel_root_tools_config(self):
        self.assertEqual(self.get("reports", "--rel").stdout.strip(), "out/reports")
        self.assertEqual(self.get("root").stdout.strip(), self.root)
        self.assertEqual(self.get("tools").stdout.strip(), TOOLS_DIR)
        self.assertEqual(self.get("config").stdout.strip(), os.path.join(self.root, "migrate_project.json"))

    def test_unknown_key_fails(self):
        r = self.get("nope")
        self.assertEqual(r.returncode, 2)
        self.assertIn("unknown key", r.stderr)

    def test_env_overrides_cwd(self):
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        r = self.get("dumps", cwd=other.name, env={"MIGRATE_PROJECT": os.path.join(self.root, "migrate_project.json")})
        self.assertEqual(r.stdout.strip(), os.path.join(self.root, LAYOUT["dumps"]))

    def test_bad_config_key_fails(self):
        with open(os.path.join(self.root, "migrate_project.json"), "w") as f:
            json.dump({"dumpz": "x"}, f)
        r = self.get("dumps")
        self.assertEqual(r.returncode, 2)
        self.assertIn("unknown keys", r.stderr)

    def test_defaults_without_config(self):
        os.remove(os.path.join(self.root, "migrate_project.json"))
        os.makedirs(os.path.join(self.root, "mods"))
        os.makedirs(os.path.join(self.root, ".git"))
        r = self.get("reports", "--rel")
        self.assertEqual(r.stdout.strip(), "migration/reports")
        self.assertEqual(self.get("config").returncode, 1)

    def test_load_api(self):
        p = paths.load(root=self.root)
        self.assertEqual(p.mods_dir, os.path.join(self.root, "content", "mods"))
        self.assertEqual(p.rel(p.index_dir), "manual")


@unittest.skipUnless(shutil.which("bash"), "needs bash")
class ShellTest(ProjectTest):
    def setUp(self):
        super().setUp()
        self.spy = os.path.join(self.root, "spy.sh")
        with open(self.spy, "w") as f:
            f.write(SPY)
        os.chmod(self.spy, 0o755)
        self.log = os.path.join(self.root, "spy.log")
        for label in ("45", "HEAD"):
            with open(os.path.join(self.root, LAYOUT["dumps"], "registry_%s.json" % label), "w") as f:
                json.dump({"meta": {"label": label}, "nodes": {}, "lbms": [], "aliases": {}}, f)

    def spy_env(self):
        return {"PYTHON": self.spy, "SPY_LOG": self.log}

    def need_tool(self, *name):
        if not os.path.isfile(os.path.join(TOOLS_DIR, *name)):
            self.skipTest("migrate tool not in this repo: " + "/".join(name))

    def test_check_from_subdirectory(self):
        self.need_tool("check.sh")
        r = run(["bash", os.path.join(TOOLS_DIR, "check.sh"), "--no-lua"], self.sub, self.spy_env())
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(self.log) as f:
            lines = f.read().splitlines()
        self.assertTrue(lines and all(ln.startswith(self.root + " ") for ln in lines), lines)
        self.assertTrue(any(os.path.join(self.root, LAYOUT["dumps"]) in ln for ln in lines))
        self.assertTrue(any(ln.endswith("-s %s -p test_*.py" % os.path.join(TOOLS_DIR, "tests")) for ln in lines))
        self.assertIn("All migration checks passed.", r.stdout)

    def test_check_with_env_from_elsewhere(self):
        self.need_tool("check.sh")
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        env = self.spy_env()
        env["MIGRATE_PROJECT"] = os.path.join(self.root, "migrate_project.json")
        r = run(["bash", os.path.join(TOOLS_DIR, "check.sh"), "--no-lua"], other.name, env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(self.log) as f:
            self.assertTrue(all(ln.startswith(self.root + " ") for ln in f.read().splitlines()))

    def test_check_all_from_subdirectory(self):
        self.need_tool("check_all.sh")
        out = os.path.join(self.root, "out_all")
        r = run(["bash", os.path.join(TOOLS_DIR, "check_all.sh"), "-o", out], self.sub, self.spy_env())
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Dumps: 2 found", r.stdout)

    def test_headless_scripts_read_worlds_from_config(self):
        hl = os.path.join(TOOLS_DIR, "headless")
        if os.path.isfile(os.path.join(hl, "load.sh")):  # migrate only
            r = run(["bash", os.path.join(hl, "load.sh"), "replay", "T1", "off"], self.sub)
            self.assertEqual(r.returncode, 2)
            self.assertIn(os.path.join(self.root, "hl", "worlds", "T1"), r.stderr)
        r = run(["bash", os.path.join(hl, "fixture.sh"), "T1", self.root], self.sub)
        self.assertEqual(r.returncode, 3)  # missing data
        self.assertIn(os.path.join(self.root, "hl", "fixture_names", "T1.json"), r.stderr)

    def test_migrate_front_door_from_subdirectory(self):
        self.need_tool("migrate")
        r = run([os.path.join(TOOLS_DIR, "migrate"), "--help"], self.sub)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("usage", r.stdout.lower())


if __name__ == "__main__":
    unittest.main()
