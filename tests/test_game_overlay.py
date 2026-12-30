"""devkit's games/<name>/ overlay: devkit only, game only, both, and no entry.

Run: python3 tests/test_game_overlay.py
"""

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
import devkit_fixture  # noqa: E402
import devkit_profile  # noqa: E402
import devkit_run  # noqa: E402
import paths  # noqa: E402

# Saves what the server would have seen.
FAKE_SERVER = """#!/bin/sh
case $1 in --version|--help) exit 0 ;; esac
while [ $# -gt 0 ]; do
    case $1 in --config) conf=$2 ;; --world) world=$2 ;; esac
    shift
done
cp "$conf" "$SEEN/server.conf"
cp -a "$world" "$SEEN/world"
"""


def write(base, rel, text=""):
    path = os.path.join(base, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    return path


def read(*parts):
    with open(os.path.join(*parts)) as f:
        return f.read()


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.game = os.path.join(self.tmp, "game")
        write(self.game, "game.conf", "name = g\n")
        os.makedirs(os.path.join(self.game, "mods"))
        self.games = os.path.join(self.tmp, "games")
        self.over = os.path.join(self.games, "g")
        patcher = mock.patch.object(paths, "GAMES", self.games)
        patcher.start()
        self.addCleanup(patcher.stop)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for name in list(os.environ):
            if name.startswith(("DEVKIT_", "MIGRATE_")):
                del os.environ[name]

    def load(self):
        return paths.load(game_repo=self.game)

    def rel(self, path):
        return os.path.relpath(path, self.tmp).replace(os.sep, "/")

    def layers(self, key):
        return [self.rel(p) for p in self.load().layers(key)]


class ConfigTest(Base):
    def config(self, base, **data):
        write(base, "devkit_project.json", json.dumps(data))

    def test_no_entry_behaves_as_before(self):
        project = self.load()
        self.assertIsNone(project.overlay)
        self.assertEqual(self.layers("headless_suites"), ["game/migration/headless/suites"])
        self.assertEqual(project.rel(project.dumps), "migration/dumps")

    def test_devkit_only(self):
        self.config(self.over, dumps="d/over", tag_format="rel-{version}")
        project = self.load()
        self.assertEqual(project.rel(project.dumps), "d/over")  # relative to the game
        self.assertEqual(devkit_profile.load(self.game).tag_format, "rel-{version}")

    def test_game_only(self):
        os.makedirs(self.over)
        self.config(self.game, dumps="d/game")
        self.assertEqual(self.load().rel(self.load().dumps), "d/game")

    def test_both_merge_and_the_game_wins(self):
        self.config(self.over, dumps="d/over", reports="r/over")
        self.config(self.game, dumps="d/game", ignore="i.txt")
        project = self.load()
        self.assertEqual([project.rel(p) for p in (project.dumps, project.reports, project.ignore)],
                         ["d/game", "r/over", "i.txt"])

    def test_overlay_headless_keys_are_relative_to_the_overlay(self):
        write(self.over, "hl/s/a.lua")
        self.config(self.over, headless_suites="hl/s")
        self.config(self.game, headless_suites="mine")
        self.assertEqual(self.layers("headless_suites"), ["games/g/hl/s", "game/mine"])
        self.assertEqual(self.rel(self.load().headless_suites), "game/mine")

    def test_game_config_pointing_at_the_overlay_counts_once(self):
        write(self.over, "util_headless/server.conf")
        self.config(self.game, headless_conf=os.path.join(self.over, "util_headless", "server.conf"))
        self.assertEqual(self.layers("headless_conf"), ["games/g/util_headless/server.conf"])

    def test_bad_overlay_key_fails(self):
        self.config(self.over, dumpz="x")
        self.assertRaisesRegex(ValueError, "unknown keys", self.load)

    def test_name_from_folder_but_only_with_a_game_conf(self):
        os.makedirs(os.path.join(self.games, "game"))
        write(self.game, "game.conf", "title = T\n")
        self.assertEqual(self.load().overlay, os.path.join(self.games, "game"))
        os.remove(os.path.join(self.game, "game.conf"))
        self.assertIsNone(self.load().overlay)

    def test_unsafe_name_loads_nothing(self):
        os.makedirs(self.games)
        for name in ("..", ".", "../games"):
            write(self.game, "game.conf", "name = %s\n" % name)
            self.assertIsNone(self.load().overlay, name)


class SuiteListTest(Base):
    def suite(self, base, name, text="return function() end\n"):
        write(base, "util_headless/suites/%s.lua" % name, text)

    def found(self):
        return {k: self.rel(v) for k, v in devkit_run.suite_dirs(self.load(), {}).items() if k.startswith("x_")}

    def test_union_and_the_game_wins(self):
        self.suite(self.over, "x_over")
        self.suite(self.over, "x_both")
        self.assertEqual(self.found(), dict.fromkeys(["x_over", "x_both"], "games/g/util_headless/suites"))
        self.suite(self.game, "x_both")
        self.suite(self.game, "x_game")
        self.assertEqual(self.found(), {"x_over": "games/g/util_headless/suites",
                                        "x_both": "game/util_headless/suites",
                                        "x_game": "game/util_headless/suites"})


class WorldFilesTest(Base):
    def test_copied_adapters_are_not_suite_output(self):
        run_dir = os.path.join(self.tmp, "run")
        for name in ("adapter.lua", "adapter_base.lua", "made.txt"):
            write(run_dir, "world/" + name)
        out = os.path.join(self.tmp, "out")
        self.assertEqual(devkit_run.collect_world_files({"run dir": run_dir}, out, "s"), ["made.txt"])


class FixtureRecordTest(Base):
    def test_game_record_replaces_the_overlay_one(self):
        os.makedirs(os.path.join(self.over, "util_headless", "suites"))
        os.makedirs(os.path.join(self.game, "util_headless", "suites"))
        over = write(self.over, "util_headless/fixture_expected.json", '{"v1": {"outcome": "ok"}}')
        project = self.load()
        own = devkit_fixture.expected_path(project)
        self.assertEqual(devkit_fixture.recorded_path(project), over)
        # Recording seeds the game's file from the overlay and leaves the overlay alone.
        devkit_fixture.record_results(own, [{"ref": "v2", "outcome": "ok"}], over)
        self.assertEqual(sorted(json.loads(read(own))), ["v1", "v2"])
        self.assertEqual(devkit_fixture.recorded_path(project), own)
        self.assertEqual(read(over), '{"v1": {"outcome": "ok"}}')

    def test_overlay_edits_change_the_cache_hash(self):
        data = write(self.over, "util_headless/suites/fixture_data.lua", "return {}\n")
        before = devkit_fixture.suite_hash(self.load(), {})
        write(self.over, "util_headless/suites/fixture_data.lua", "return { 1 }\n")
        self.assertNotEqual(devkit_fixture.suite_hash(self.load(), {}), before)
        self.assertTrue(os.path.isfile(data))


@unittest.skipUnless(shutil.which("bash") and shutil.which("timeout"), "needs bash and timeout")
class RunShTest(Base):
    """run.sh in a copy of devkit, so its games/ folder is ours."""

    def setUp(self):
        super().setUp()
        self.dk = os.path.join(self.tmp, "dk")
        shutil.copytree(os.path.join(TOOLS_DIR, "headless"), os.path.join(self.dk, "headless"))
        for name in ("paths.py", "dump.lua", "node_grid.lua"):
            shutil.copyfile(os.path.join(TOOLS_DIR, name), os.path.join(self.dk, name))
        self.over = os.path.join(self.dk, "games", "g")
        self.seen = os.path.join(self.tmp, "seen")
        os.chmod(write(self.tmp, "server", FAKE_SERVER), 0o755)

    def run_sh(self, *args, suite="boot"):
        shutil.rmtree(self.seen, ignore_errors=True)
        os.makedirs(self.seen)
        env = dict(os.environ, LUANTI_BIN=os.path.join(self.tmp, "server"), SEEN=self.seen,
                   TMPDIR=self.tmp, DEVKIT_GAME_REPO=self.game, DEVKIT_HEADLESS_PORT="30999")
        res = subprocess.run(["bash", os.path.join(self.dk, "headless", "run.sh"), *args, self.game, "-", suite],
                             env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(res.returncode, 0, res.stderr)
        return read(self.seen, "server.conf")

    def world(self, rel):
        path = os.path.join(self.seen, "world", rel)
        return read(path) if os.path.isfile(path) else None

    def fill(self, base, tag):
        write(base, "util_headless/suites/%s.lua" % tag, tag)
        write(base, "util_headless/suites/shared.lua", tag)
        write(base, "util_headless/adapter.lua", tag)
        write(base, "util_headless/server.conf", "who = %s" % tag)  # no final newline

    def check(self, suites, shared, adapter, base):
        for name in ("over", "mine"):
            self.assertEqual(self.world("suites_extra/%s.lua" % name), name if name in suites else None)
        self.assertEqual(self.world("suites_extra/shared.lua"), shared)
        self.assertEqual(self.world("adapter.lua"), adapter)
        self.assertEqual(self.world("adapter_base.lua"), base)

    def test_devkit_only(self):
        self.fill(self.over, "over")
        conf = self.run_sh(suite="over")
        self.check(["over"], "over", "over", None)
        self.assertIn("\nwho = over\nenable_ipv6 = false\n", conf)
        self.assertNotIn("devkit_dump_adapter_base", conf)

    def test_game_only(self):
        self.fill(self.game, "mine")
        conf = self.run_sh(suite="mine")
        self.check(["mine"], "mine", "mine", None)
        self.assertIn("\nwho = mine\nenable_ipv6 = false\n", conf)

    def test_both(self):
        self.fill(self.over, "over")
        self.fill(self.game, "mine")
        conf = self.run_sh(suite="over")
        self.check(["over", "mine"], "mine", "mine", "over")
        self.assertIn("\nwho = over\nwho = mine\n", conf)
        self.assertRegex(conf, r"devkit_dump_adapter_base = \S+/adapter_base\.lua\n")

    def test_game_defs_replace_the_overlay_defs(self):
        write(self.over, "util_headless/suites/fx.lua")
        write(self.over, "util_headless/suites/fx_defs.lua", "-- conf: from = over\n")
        self.assertIn("\nfrom = over\n", self.run_sh(suite="fx"))
        write(self.game, "util_headless/suites/fx_defs.lua", "-- conf: from = mine\n")
        conf = self.run_sh(suite="fx")
        self.assertIn("\nfrom = mine\n", conf)
        self.assertNotIn("from = over", conf)

    def test_bare_loads_neither(self):
        self.fill(self.over, "over")
        self.fill(self.game, "mine")
        conf = self.run_sh("--bare")
        self.check([], None, None, None)
        self.assertNotIn("who", conf)

    def test_no_entry(self):
        conf = self.run_sh()
        self.check([], None, None, None)
        self.assertNotIn("suites_dir", conf)


class SkyblockZeroTest(unittest.TestCase):
    def test_shipped_entry_loads(self):
        with tempfile.TemporaryDirectory() as game_repo:
            write(game_repo, "game.conf", "name = skyblock_zero\n")
            project = paths.load(game_repo=game_repo)
        self.assertEqual(sorted(project.overlay_headless), ["headless_conf", "headless_suites"])


if __name__ == "__main__":
    unittest.main()
