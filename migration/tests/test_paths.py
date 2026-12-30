"""The headless scripts: project lookup from a layout that is not the Skyblock Zero one.

paths.py itself is tested in devkit's tests/test_paths.py.
"""

import json
import os
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(HERE)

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
def run(cmd, cwd, env=None):
    e = dict(os.environ)
    e.pop("MIGRATE_PROJECT", None)
    e.update(env or {})
    return subprocess.run(cmd, cwd=cwd, env=e, capture_output=True, text=True)


class ProjectTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.game_repo = os.path.realpath(tmp.name)
        with open(os.path.join(self.game_repo, "migrate_project.json"), "w") as f:
            json.dump(LAYOUT, f)
        self.sub = os.path.join(self.game_repo, "a", "b")
        os.makedirs(self.sub)
        os.makedirs(os.path.join(self.game_repo, LAYOUT["dumps"]))


class ShellTest(ProjectTest):
    def test_replay_names_a_release_without_a_world(self):
        hl = os.path.join(TOOLS_DIR, "headless")
        saved = os.path.join(self.game_repo, "saved")
        os.makedirs(saved)
        r = run(["bash", os.path.join(hl, "load.sh"), "replay", "T1", "off"], self.sub,
                {"MIGRATE_WORLDS": saved, "TMPDIR": self.game_repo})
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("no world: T1: no world in %s" % saved, r.stderr)


if __name__ == "__main__":
    unittest.main()
