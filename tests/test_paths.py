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
    e.pop("DEVKIT_GAME_REPO", None)
    e.update(env or {})
    return subprocess.run(cmd, cwd=cwd, env=e, capture_output=True, text=True)


class ProjectTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.game_repo = os.path.realpath(tmp.name)
        with open(os.path.join(self.game_repo, "devkit_project.json"), "w") as f:
            json.dump(LAYOUT, f)
        self.sub = os.path.join(self.game_repo, "a", "b")
        os.makedirs(self.sub)
        os.makedirs(os.path.join(self.game_repo, LAYOUT["dumps"]))

    def get(self, key, *extra, cwd=None, env=None):
        return run([sys.executable, os.path.join(TOOLS_DIR, "paths.py"), "--get", key, *extra], cwd or self.sub, env)


class PathsCliTest(ProjectTest):
    def test_every_key_from_a_subdirectory(self):
        for key, rel in LAYOUT.items():
            r = self.get(key)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout.strip(), os.path.join(self.game_repo, rel), key)

    def test_rel_root_tools_config(self):
        self.assertEqual(self.get("reports", "--rel").stdout.strip(), "out/reports")
        self.assertEqual(self.get("game_repo").stdout.strip(), self.game_repo)
        self.assertEqual(self.get("tools").stdout.strip(), TOOLS_DIR)
        self.assertEqual(self.get("config").stdout.strip(), os.path.join(self.game_repo, "devkit_project.json"))

    def test_unknown_key_fails(self):
        r = self.get("nope")
        self.assertEqual(r.returncode, 2)
        self.assertIn("unknown key", r.stderr)

    def test_env_overrides_cwd(self):
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        r = self.get("dumps", cwd=other.name, env={"DEVKIT_PROJECT": os.path.join(self.game_repo, "devkit_project.json")})
        self.assertEqual(r.stdout.strip(), os.path.join(self.game_repo, LAYOUT["dumps"]))

    def test_bad_config_key_fails(self):
        with open(os.path.join(self.game_repo, "devkit_project.json"), "w") as f:
            json.dump({"dumpz": "x"}, f)
        r = self.get("dumps")
        self.assertEqual(r.returncode, 2)
        self.assertIn("unknown keys", r.stderr)

    def test_devkit_location_key_is_ignored(self):
        with open(os.path.join(self.game_repo, "devkit_project.json"), "w") as f:
            json.dump(dict(LAYOUT, devkit_dir="../elsewhere"), f)
        r = self.get("dumps")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual(r.stdout.strip(), os.path.join(self.game_repo, LAYOUT["dumps"]))

    def test_defaults_without_config(self):
        os.remove(os.path.join(self.game_repo, "devkit_project.json"))
        os.makedirs(os.path.join(self.game_repo, "mods"))
        os.makedirs(os.path.join(self.game_repo, ".git"))
        r = self.get("reports", "--rel")
        self.assertEqual(r.stdout.strip(), "migration/reports")
        self.assertEqual(self.get("config").returncode, 1)

    def test_load_api(self):
        p = paths.load(game_repo=self.game_repo)
        self.assertEqual(p.mods_dir, os.path.join(self.game_repo, "content", "mods"))
        self.assertEqual(p.rel(p.index_dir), "manual")

    def test_root_is_a_read_only_alias(self):
        p = paths.load(game_repo=self.game_repo)
        self.assertEqual(p.root, p.game_repo)
        with self.assertRaises(AttributeError):
            p.root = self.sub


@unittest.skipUnless(shutil.which("bash"), "needs bash")
class HeadlessDefaultsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.game_repo = os.path.realpath(tmp.name)

    def mk(self, rel):
        path = os.path.join(self.game_repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "a").close()

    def load(self):
        err = io.StringIO()
        with mock.patch.object(sys, "stderr", err), mock.patch.dict(os.environ):
            os.environ.pop("DEVKIT_PROJECT", None)
            os.environ.pop("MIGRATE_PROJECT", None)
            project = paths.load(game_repo=self.game_repo)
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
                shutil.rmtree(os.path.join(self.game_repo, base.split("/")[0]))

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
    def test_fixture_sh_needs_a_names_file(self):
        hl = os.path.join(TOOLS_DIR, "headless")
        r = run(["bash", os.path.join(hl, "fixture.sh"), "T1", self.game_repo, os.path.join(self.game_repo, "out")], self.sub)
        self.assertEqual(r.returncode, 3)  # missing data
        self.assertIn("DEVKIT_FIXTURE_NAMES unset", r.stderr)

    def test_legacy_config_name_and_env(self):
        old = os.path.join(self.game_repo, "migrate_project.json")
        os.rename(os.path.join(self.game_repo, "devkit_project.json"), old)
        self.assertEqual(self.get("config").stdout.strip(), old)
        with tempfile.TemporaryDirectory() as other:
            r = self.get("config", cwd=other, env={"MIGRATE_PROJECT": old})
            self.assertEqual(r.stdout.strip(), old)

    def test_new_config_name_wins(self):
        with open(os.path.join(self.game_repo, "migrate_project.json"), "w") as f:
            f.write("{}")
        self.assertTrue(self.get("config").stdout.strip().endswith("devkit_project.json"))

    def test_front_door_from_subdirectory(self):
        r = run([os.path.join(TOOLS_DIR, "devkit"), "--help"], self.sub)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("usage: devkit", r.stdout)


def make(*parts, **kw):
    """Make a folder, or with exe=True an executable file; return its path."""
    path = os.path.join(*parts)
    os.makedirs(os.path.dirname(path) if kw.get("exe") else path, exist_ok=True)
    if kw.get("exe"):
        with open(path, "w") as f:
            f.write("#!/bin/sh\n")
        os.chmod(path, 0o755)
    return path


class LuantiRootTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = os.path.realpath(tmp.name)
        self.env = {"HOME": self.home}

    def at(self, *parts):
        return os.path.join(self.home, *parts)

    def found(self, platform="linux", **env):
        return paths.luanti_root(dict(self.env, **env), platform)

    def test_defaults_per_os(self):
        self.assertEqual(self.found(), self.at(".minetest"))
        self.assertEqual(self.found("darwin"), self.at("Library", "Application Support", "minetest"))
        self.assertEqual(self.found("win32", APPDATA=self.at("ad")), self.at("ad", "Minetest"))

    def test_variables_in_order(self):
        env = {"LUANTI_ROOT": "~/a", "LUANTI_USER_PATH": self.at("b"), "MINETEST_USER_PATH": self.at("c")}
        for name, want in (("LUANTI_ROOT", "a"), ("LUANTI_USER_PATH", "b"), ("MINETEST_USER_PATH", "c")):
            self.assertEqual(self.found(**env), self.at(want), name)
            del env[name]
        self.assertEqual(self.found(LUANTI_ROOT=""), self.at(".minetest"))

    def test_existing_folders(self):
        flatpak = self.at(".var", "app", "org.luanti.luanti", ".minetest")
        xdg = make(self.home, "data", "luanti")
        make(xdg, "worlds")
        self.assertEqual(self.found(XDG_DATA_HOME=self.at("data")), xdg)
        make(flatpak, "games")
        make(self.home, ".minetest")  # empty: holds no data
        self.assertEqual(self.found(XDG_DATA_HOME=self.at("data")), flatpak)
        make(self.home, ".minetest", "worlds")
        self.assertEqual(self.found(XDG_DATA_HOME=self.at("data")), self.at(".minetest"))

    def test_server_only_in_an_explicit_root(self):
        make(self.home, ".minetest", "bin", "luantiserver", exe=True)
        self.assertIsNone(paths.luanti_server(self.env))
        old = make(self.home, "old", "bin", "minetestserver", exe=True)
        self.assertEqual(paths.luanti_server(dict(self.env, LUANTI_ROOT="~/old")), old)
        self.assertIsNone(paths.luanti_server(dict(self.env, LUANTI_ROOT=self.at("none"))))

    def test_every_finder_agrees(self):
        import devkit_fixture
        import devkit_release
        server = make(self.home, "l", "bin", "luantiserver", exe=True)
        env = {"LUANTI_ROOT": self.at("l"), "PATH": os.environ["PATH"]}
        for find in (devkit_fixture.find_binary, devkit_release.find_server):
            self.assertEqual(find(env), server)
            self.assertEqual(find(dict(env, LUANTI_BIN="/bin/sh")), "/bin/sh")

    def test_cli(self):
        cli = [sys.executable, os.path.join(TOOLS_DIR, "paths.py")]
        r = run(cli + ["--luanti-root"], self.home, {"LUANTI_ROOT": "rel"})
        self.assertEqual((r.returncode, r.stdout.strip()), (0, self.at("rel")), r.stderr)
        r = run(cli + ["--luanti-server"], self.home, {"LUANTI_ROOT": self.home})
        self.assertEqual((r.returncode, r.stdout), (1, ""), r.stderr)


if __name__ == "__main__":
    unittest.main()
