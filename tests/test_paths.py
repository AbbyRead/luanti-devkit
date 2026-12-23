"""paths.py CLI and the shell scripts: project lookup from a layout that is not the Skyblock Zero one.

Run: python3 tests/test_paths.py
"""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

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
def run(cmd, cwd, env=None):
    e = dict(os.environ)
    e.pop("DEVKIT_PROJECT", None)
    e.pop("MIGRATE_PROJECT", None)
    e.pop("DEVKIT_ROOT", None)
    e.update(env or {})
    return subprocess.run(cmd, cwd=cwd, env=e, capture_output=True, text=True)


class ProjectTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        with open(os.path.join(self.root, "devkit_project.json"), "w") as f:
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
        self.assertEqual(self.get("config").stdout.strip(), os.path.join(self.root, "devkit_project.json"))

    def test_unknown_key_fails(self):
        r = self.get("nope")
        self.assertEqual(r.returncode, 2)
        self.assertIn("unknown key", r.stderr)

    def test_env_overrides_cwd(self):
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        r = self.get("dumps", cwd=other.name, env={"DEVKIT_PROJECT": os.path.join(self.root, "devkit_project.json")})
        self.assertEqual(r.stdout.strip(), os.path.join(self.root, LAYOUT["dumps"]))

    def test_bad_config_key_fails(self):
        with open(os.path.join(self.root, "devkit_project.json"), "w") as f:
            json.dump({"dumpz": "x"}, f)
        r = self.get("dumps")
        self.assertEqual(r.returncode, 2)
        self.assertIn("unknown keys", r.stderr)

    def test_devkit_location_key_is_ignored(self):
        with open(os.path.join(self.root, "devkit_project.json"), "w") as f:
            json.dump(dict(LAYOUT, devkit_dir="../elsewhere"), f)
        r = self.get("dumps")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual(r.stdout.strip(), os.path.join(self.root, LAYOUT["dumps"]))

    def test_defaults_without_config(self):
        os.remove(os.path.join(self.root, "devkit_project.json"))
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
class HeadlessDefaultsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)

    def mk(self, rel):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "a").close()

    def load(self):
        err = io.StringIO()
        with mock.patch.object(sys, "stderr", err), mock.patch.dict(os.environ):
            os.environ.pop("DEVKIT_PROJECT", None)
            os.environ.pop("MIGRATE_PROJECT", None)
            project = paths.load(root=self.root)
        return project, err.getvalue()

    def got(self):
        project = self.load()[0]
        return [project.rel(getattr(project, k)) for k in paths.HEADLESS_ITEMS]

    def under(self, *bases):
        return ["%s/%s" % (b, i) for b, i in zip(bases, paths.HEADLESS_ITEMS.values())]

    def test_neither_folder(self):
        self.assertEqual(self.got(), self.under(*["migration/headless"] * 4))

    def test_one_folder(self):
        for base in paths.HEADLESS_BASES:
            with self.subTest(base):
                self.mk(base + "/x")
                self.assertEqual(self.got(), self.under(*[base] * 4))
                self.assertEqual(self.load()[1], "")
                shutil.rmtree(os.path.join(self.root, base.split("/")[0]))

    def test_split_layout_keeps_every_file(self):
        for rel in ("util_headless/suites/a.lua", "migration/headless/adapter.lua",
                    "migration/headless/server.conf", "util_headless/server.conf"):
            self.mk(rel)
        u, m = paths.HEADLESS_BASES
        self.assertEqual(self.got(), self.under(u, u, m, u))

    def test_both_folders_warn_once(self):
        self.mk("util_headless/x")
        self.mk("migration/headless/x")
        self.assertIn("has both util_headless/ and migration/headless/", self.load()[1])
        self.assertEqual(self.load()[1], "")


class ShellTest(ProjectTest):
    def test_headless_scripts_read_worlds_from_config(self):
        hl = os.path.join(TOOLS_DIR, "headless")
        r = run(["bash", os.path.join(hl, "fixture.sh"), "T1", self.root], self.sub)
        self.assertEqual(r.returncode, 3)  # missing data
        self.assertIn(os.path.join(self.root, "hl", "fixture_names", "T1.json"), r.stderr)

    def test_legacy_config_name_and_env(self):
        old = os.path.join(self.root, "migrate_project.json")
        os.rename(os.path.join(self.root, "devkit_project.json"), old)
        self.assertEqual(self.get("config").stdout.strip(), old)
        with tempfile.TemporaryDirectory() as other:
            r = self.get("config", cwd=other, env={"MIGRATE_PROJECT": old})
            self.assertEqual(r.stdout.strip(), old)

    def test_new_config_name_wins(self):
        with open(os.path.join(self.root, "migrate_project.json"), "w") as f:
            f.write("{}")
        self.assertTrue(self.get("config").stdout.strip().endswith("devkit_project.json"))

    def test_front_door_from_subdirectory(self):
        r = run([os.path.join(TOOLS_DIR, "devkit"), "--help"], self.sub)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("usage: devkit", r.stdout)


if __name__ == "__main__":
    unittest.main()
