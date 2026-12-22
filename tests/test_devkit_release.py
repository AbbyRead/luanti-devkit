"""devkit release: arguments, conf edits, worldmod install and build staging."""

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import devkit_icon  # noqa: E402
import devkit_profile  # noqa: E402
import devkit_release as rel  # noqa: E402

SBZ = devkit_profile.BUILTIN["skyblock_zero"]


class Temp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def path(self, *parts):
        return os.path.join(self.tmp, *parts)


class ArgTests(unittest.TestCase):
    def test_defaults(self):
        args = rel.parse_args(["--into", "d", "1", "46.1"])
        self.assertEqual((args.center, args.refs), ("0,0,0", ["1", "46.1"]))

    def test_refused(self):
        for argv in (["1"], ["--into", "d"], ["--into", "d", "--all", "1"],
                     ["--into", "d", "--center", "1,2", "1"], ["--into", "d", "-x"],
                     ["--into", "d", "--update", "--center", "0,0,0"]):
            with self.assertRaises(rel.dr.UsageError, msg=argv):
                rel.parse_args(argv)


class ConfTests(unittest.TestCase):
    def test_set_key_replaces_or_appends(self):
        self.assertEqual(rel.set_key("title = A\nx = 1", "title", "B"), "title = B\nx = 1")
        self.assertEqual(rel.set_key("x = 1", "title", "B"), "x = 1\ntitle = B\n")

    def test_mapgen(self):
        self.assertEqual(rel.pick_mapgen("name = a\n"), "singlenode")
        self.assertEqual(rel.pick_mapgen("allowed_mapgens = v7, singlenode\n"), "singlenode")
        self.assertEqual(rel.pick_mapgen("allowed_mapgens = v7,flat\n"), "v7")

    def test_names_and_network(self):
        self.assertIn("gameid = sbz_46.1\nworld_name = SBZ_46.1\n", rel.world_mt("46.1", SBZ))
        conf = rel.build_conf("v7", "0,200,0")
        for line in ("enable_ipv6 = false", "bind_address = 127.0.0.1", "mg_name = v7",
                     "showcase_center = 0,200,0"):
            self.assertIn(line + "\n", conf)
        self.assertNotIn("secure.", conf)
        self.assertIn("showcase_layout = diagonal\n", conf)
        self.assertIn("showcase_layout = spiral\n", rel.build_conf("v7", "0,0,0", "spiral"))
        self.assertNotIn("showcase_browser", conf)
        self.assertIn("showcase_browser = true\n",
                      rel.build_conf("v7", "0,0,0", options=["browser"]))

    def test_layout_option(self):
        self.assertEqual(rel.parse_args(["--into", "d", "v1"]).layout, "diagonal")
        self.assertEqual(rel.parse_args(["--into", "d", "--layout", "spiral", "v1"]).layout, "spiral")
        for bad in (["--layout", "ring", "v1"], ["--layout", "spiral", "--update"]):
            with self.assertRaises((rel.dr.UsageError, SystemExit)), contextlib.redirect_stderr(io.StringIO()):
                rel.parse_args(["--into", "d"] + bad)


class ModTests(Temp):
    def test_install_and_replace(self):
        world = self.path("w")
        rel.install_mod(world)
        mod = os.path.join(world, "worldmods", rel.MOD)
        for name, source in rel.SOURCES.items():
            if name.startswith("textures/") and not os.path.isfile(os.path.join(rel.TOOLS_DIR, source)):
                continue  # optional art
            self.assertTrue(os.path.isfile(os.path.join(mod, name)), name)
        with open(os.path.join(mod, "stale.lua"), "w") as f:
            f.write("x")
        rel.install_mod(world)
        self.assertFalse(os.path.exists(os.path.join(mod, "stale.lua")))
        self.assertEqual(os.listdir(os.path.join(world, "worldmods")), [rel.MOD])
        self.assertTrue(rel.is_showcase_world(world))

    def test_update_keeps_other_files_and_refuses_foreign_worlds(self):
        world = self.path("worlds", "SBZ_1")
        rel.install_mod(world)
        with open(os.path.join(world, "map.sqlite"), "w") as f:
            f.write("map")
        os.makedirs(self.path("worlds", "SBZ_2"))
        self.assertEqual(rel.showcase_worlds(self.tmp, SBZ), ["1"])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(rel.update(self.tmp, ["1", "2"], SBZ), ["2"])
        with open(os.path.join(world, "map.sqlite")) as f:
            self.assertEqual(f.read(), "map")


class BuildTests(Temp):
    def fake_export(self, root, ref, dest, profile):
        return "singlenode"

    def build(self, report):
        def fake_exec(cmd, env, cwd, timeout, out):
            world = cmd[cmd.index("--world") + 1]
            if report:
                with open(os.path.join(world, "showcase_report.txt"), "w") as f:
                    f.write(report + "\n")
            return 0

        for sub in ("games", "worlds"):
            os.makedirs(self.path(sub), exist_ok=True)
        with mock.patch.object(rel, "export_game", self.fake_export), \
                mock.patch.object(rel.devkit_profile, "load", lambda root: SBZ):
            return rel.build("root", "1", self.tmp, "bin", [], "0,0,0", 20, exec_fn=fake_exec)

    def test_ok_moves_into_place(self):
        self.assertTrue(self.build("OK placed 1/1").startswith("OK"))
        self.assertTrue(os.path.isfile(self.path("worlds", "SBZ_001", "world.mt")))
        self.assertTrue(os.path.isdir(self.path("games", "sbz_001")))
        self.assertFalse(os.path.exists(self.path(rel.STAGING, "001")))

    def test_failure_installs_nothing(self):
        for report in ("", "FAIL no nodes"):
            self.assertTrue(self.build(report).startswith("FAIL"))
            self.assertEqual(os.listdir(self.path("games")) + os.listdir(self.path("worlds")), [])

    def test_timeout(self):
        def slow(*a):
            raise subprocess.TimeoutExpired("x", 1)

        with mock.patch.object(rel, "export_game", self.fake_export):
            line = rel.build("root", "1", self.tmp, "bin", [], "0,0,0", 20, exec_fn=slow)
        self.assertTrue(line.startswith("FAIL timed out"))


class RemoveTests(Temp):
    def install(self, ref):
        game = self.path("games", "sbz_" + ref)
        os.makedirs(game)
        with open(os.path.join(game, "game.conf"), "w") as f:
            f.write("name = sbz_%s\ntitle = SBZ_%s\n" % (ref, ref))
        world = self.path("worlds", "SBZ_" + ref)
        rel.install_mod(world)
        with open(os.path.join(world, "world.mt"), "w") as f:
            f.write(rel.world_mt(ref, SBZ))
        return game, world

    def test_removes_game_world_and_staging_of_one_ref(self):
        game, world = self.install("1")
        other = self.install("2")
        stage = self.path(rel.STAGING, "1")
        os.makedirs(stage)
        self.assertTrue(rel.remove(self.tmp, "1", SBZ).startswith("removed"))
        self.assertFalse(any(os.path.exists(p) for p in (game, world, stage)))
        self.assertTrue(all(os.path.isdir(p) for p in other))

    def test_removes_a_half_left_over(self):
        game, world = self.install("1")
        shutil.rmtree(game)
        self.assertTrue(rel.remove(self.tmp, "1", SBZ).startswith("removed"))
        self.assertFalse(os.path.exists(world))

    def test_refuses_both_when_one_is_foreign(self):
        game, world = self.install("1")
        with open(os.path.join(game, ".git"), "w") as f:
            f.write("gitdir: x\n")
        line = rel.remove(self.tmp, "1", SBZ)
        self.assertIn("devkit play --remove 1", line)
        self.assertTrue(os.path.isdir(game) and os.path.isdir(world))
        os.remove(os.path.join(game, ".git"))
        shutil.rmtree(os.path.join(world, "worldmods"))
        self.assertTrue(rel.remove(self.tmp, "1", SBZ).startswith("FAIL"))
        self.assertTrue(os.path.isdir(game) and os.path.isdir(world))

    def test_nothing_to_remove(self):
        self.assertIn("nothing to remove", rel.remove(self.tmp, "9", SBZ))

    def test_cli(self):
        self.install("1")
        args = rel.parse_args(["--into", self.tmp, "--remove", "1", "9"])
        with mock.patch.object(rel.devkit_profile, "load", lambda root: SBZ), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(rel.run("root", args), rel.EXIT["unsupported"])
        self.assertEqual(os.listdir(self.path("games")), [])
        for bad in (["--remove"], ["--remove", "--all"], ["--remove", "--update", "1"],
                    ["--remove", "--layout", "spiral", "1"]):
            with self.assertRaises(rel.dr.UsageError, msg=bad):
                rel.parse_args(["--into", "d"] + bad)


class NameTests(unittest.TestCase):
    def test_versions_are_padded(self):
        for ref, name in (("3", "003"), ("45.1", "045.1"), ("003", "003"), ("100", "100")):
            self.assertEqual(devkit_profile.install_name(ref), name)
        self.assertEqual(devkit_profile.version_of("045.1"), "45.1")
        self.assertEqual(devkit_profile.install_names("3"), ["003", "3"])
        self.assertEqual(devkit_profile.install_names("100"), ["100"])

    def test_other_refs_are_unchanged(self):
        for ref in ("migrate", "v3", "1d5074f1", "1234567", "3~1"):
            self.assertIsNone(devkit_profile.version_of(ref), ref)
            self.assertEqual(devkit_profile.install_names(ref), [devkit_profile.safe_name(ref)])


class OldNameTests(Temp):
    install = RemoveTests.install

    def test_skip_names_the_removal_command(self):
        game, _ = self.install("3")
        reason = rel.skip_reason(self.tmp, "3", SBZ)
        self.assertIn(game, reason)
        self.assertIn("--remove 3", reason)

    def test_remove_finds_both_spellings(self):
        paths = self.install("3") + self.install("003")
        self.assertTrue(rel.remove(self.tmp, "3", SBZ).startswith("removed"))
        self.assertFalse(any(os.path.exists(p) for p in paths))

    def test_update_finds_old_names(self):
        self.install("3")
        self.assertEqual(rel.update_names(self.tmp, ["3"], SBZ), ["3"])
        self.assertEqual(rel.update_names(self.tmp, ["4"], SBZ), ["004"])


class IconTests(Temp):
    def run_release(self, *argv):
        err = io.StringIO()
        args = rel.parse_args(["--into", self.tmp] + list(argv))
        with mock.patch.object(rel.devkit_profile, "load", lambda root: SBZ), \
                mock.patch.object(rel.dr, "git", lambda *a: (0, "")), \
                mock.patch.object(rel.devkit_icon, "find_magick", lambda: None), \
                mock.patch.object(rel, "find_server", lambda: None), \
                contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            return rel.run("root", args), err.getvalue()

    def test_missing_imagemagick_stops_before_building(self):
        code, err = self.run_release("3")
        self.assertEqual(code, rel.EXIT["error"])
        self.assertIn("ImageMagick is required", err)
        self.assertEqual(os.listdir(self.tmp), [])

    def test_not_needed_for_other_refs_or_removal(self):
        self.assertNotIn("ImageMagick", self.run_release("migrate")[1])
        for flag in ("--remove", "--update"):
            self.assertNotIn("ImageMagick", self.run_release(flag, "3")[1])

    def test_install_help_per_os(self):
        for platform, word in (("darwin", "brew"), ("linux", "apt"), ("win32", "winget")):
            self.assertIn(word, devkit_icon.install_help(platform))

    def test_foreign_convert_is_rejected(self):
        done = mock.Mock(stdout=b"Invalid drive specification.")
        with mock.patch.object(devkit_icon.shutil, "which", lambda n: n if n == "convert" else None), \
                mock.patch.object(devkit_icon.subprocess, "run", lambda *a, **k: done):
            self.assertIsNone(devkit_icon.find_magick())

    def test_layout_fits(self):
        for text, size in (("3", (515, 543)), ("45.1", (515, 543)), ("45.1", (64, 64))):
            for x0, y0, x1, y1 in devkit_icon.layout(text, *size)[0]:
                self.assertTrue(0 <= x0 <= x1 < size[0] and 0 <= y0 <= y1 < size[1], (text, size))


if __name__ == "__main__":
    unittest.main()
