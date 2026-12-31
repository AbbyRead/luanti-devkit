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
# The tests must not depend on the caller's settings.
for name in (rel.INTO_ENV, rel.paths.LUANTI_ENV) + rel.paths.LUANTI_USER_ENVS:
    os.environ.pop(name, None)


class Temp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def path(self, *parts):
        return os.path.join(self.tmp, *parts)

    def install(self, ref):
        """A game and world as `release` leaves them."""
        game = self.path("games", "sbz_" + ref)
        os.makedirs(game)
        with open(os.path.join(game, "game.conf"), "w") as f:
            f.write("name = sbz_%s\ntitle = SBZ_%s\n" % (ref, ref))
        world = self.path("worlds", "SBZ_" + ref)
        rel.install_mod(world)
        with open(os.path.join(world, "world.mt"), "w") as f:
            f.write(rel.world_mt(ref, SBZ))
        return game, world


class ArgTests(unittest.TestCase):
    def test_defaults(self):
        for flag in ("--luanti-root", "--into"):  # --into is the old name
            self.assertEqual(rel.parse_args([flag, "d", "1"]).into, os.path.abspath("d"))
        args = rel.parse_args(["--luanti-root", "d", "1", "2.1"])
        self.assertEqual((args.center, args.refs), ("0,0,0", ["1", "2.1"]))

    def test_timeout_range_and_default(self):
        base = ["--into", "d", "1"]
        self.assertEqual(rel.parse_args(base).timeout, 200)
        for good in ("10", "270"):
            self.assertEqual(rel.parse_args(["--timeout", good] + base).timeout, int(good))
        for bad in ("9", "271"):
            with self.assertRaisesRegex(rel.dr.UsageError, "10..270", msg=bad):
                rel.parse_args(["--timeout", bad] + base)

    def test_refused(self):
        for argv in (["--into", "d"], ["--into", "d", "--all", "1"],
                     ["--into", "d", "--center", "1,2", "1"], ["--into", "d", "-x"],
                     ["--into=", "1"], ["--luanti-root=", "1"]):
            with self.assertRaises(rel.dr.UsageError, msg=argv):
                rel.parse_args(argv)

    def test_into_defaults_to_the_env_var(self):
        with mock.patch.dict(os.environ, {rel.INTO_ENV: "d"}):
            self.assertEqual(rel.parse_args(["1"]).into, os.path.abspath("d"))
            self.assertEqual(rel.parse_args(["--into", "e", "1"]).into, os.path.abspath("e"))

    def test_into_falls_back_to_the_luanti_folder(self):
        with tempfile.TemporaryDirectory() as home:
            with mock.patch.dict(os.environ, {"HOME": home, rel.INTO_ENV: ""}):
                args = rel.parse_args(["1"])
                self.assertTrue(args.into_guessed)
                self.assertEqual(args.into, rel.paths.luanti_root())
                self.assertTrue(args.into.startswith(home))
            with mock.patch.dict(os.environ, {"LUANTI_ROOT": "l"}):
                args = rel.parse_args(["1"])
                self.assertEqual((args.into, args.into_guessed), (os.path.abspath("l"), False))
                with mock.patch.dict(os.environ, {rel.INTO_ENV: "d"}):
                    self.assertEqual(rel.parse_args(["1"]).into, os.path.abspath("d"))

    def test_old_flags_name_the_new_command(self):
        for flag, command in (("--update", "devkit update [--luanti-root DIR] [REF...]"),
                              ("--remove", "devkit remove [--luanti-root DIR] REF...")):
            for argv in ([flag], [flag, "1"], ["--into", "d", flag, "--all"],
                         ["--into", "d", flag, "--layout", "spiral", "1"]):
                with self.assertRaises(rel.dr.UsageError, msg=argv) as raised:
                    rel.parse_args(argv)
                self.assertIn(command, str(raised.exception))


class ConfTests(unittest.TestCase):
    def test_set_key_replaces_or_appends(self):
        self.assertEqual(rel.set_key("title = A\nx = 1", "title", "B"), "title = B\nx = 1")
        self.assertEqual(rel.set_key("x = 1", "title", "B"), "x = 1\ntitle = B\n")

    def test_void_by_default(self):
        self.assertTrue(rel.parse_args(["--into", "x", "1"]).void)
        for flags in (["--terrain"], ["--mapgen", "v7"]):
            self.assertFalse(rel.parse_args(["--into", "x"] + flags + ["1"]).void, flags)

    def test_light_default(self):
        for flags, light in (([], True), (["--no-light"], False), (["--terrain"], False),
                             (["--terrain", "--light"], True)):
            self.assertEqual(rel.parse_args(["--into", "x"] + flags + ["1"]).light, light, flags)

    def test_mapgen(self):
        self.assertEqual(rel.pick_mapgen("name = a\n"), "singlenode")
        self.assertEqual(rel.pick_mapgen("allowed_mapgens = v7, singlenode\n"), "singlenode")
        self.assertEqual(rel.pick_mapgen("allowed_mapgens = v7,flat\n"), "v7")

    def test_names_and_network(self):
        self.assertIn("gameid = sbz_2.1\nworld_name = SBZ_2.1\n", rel.world_mt("2.1", SBZ))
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
        for bad in (["--layout", "ring", "v1"], ["--layout", "spiral"]):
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


class BuildTests(Temp):
    def fake_export(self, game_repo, ref, dest, profile, **_):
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
                mock.patch.object(rel.devkit_profile, "load", lambda game_repo: SBZ):
            return rel.build("game_repo", "1", self.tmp, "bin", [], "0,0,0", 20, exec_fn=fake_exec)

    def test_ok_moves_into_place(self):
        self.assertTrue(self.build("OK placed 1/1").startswith("OK"))
        self.assertTrue(os.path.isfile(self.path("worlds", "SBZ_1", "world.mt")))
        self.assertTrue(os.path.isdir(self.path("games", "sbz_1")))
        self.assertFalse(os.path.exists(self.path(rel.STAGING, "001")))

    def test_failure_installs_nothing(self):
        for report in ("", "FAIL no nodes"):
            self.assertTrue(self.build(report).startswith("FAIL"))
            self.assertEqual(os.listdir(self.path("games")) + os.listdir(self.path("worlds")), [])

    def test_timeout(self):
        def slow(*a):
            raise subprocess.TimeoutExpired("x", 1)

        with mock.patch.object(rel, "export_game", self.fake_export):
            line = rel.build("game_repo", "1", self.tmp, "bin", [], "0,0,0", 20, exec_fn=slow)
        self.assertTrue(line.startswith("FAIL timed out"))


class NameTests(unittest.TestCase):
    def test_versions_are_not_padded_by_default(self):
        for ref, name in (("3", "3"), ("v2.1", "2.1"), ("003", "3"), ("100", "100")):
            self.assertEqual(devkit_profile.install_name(ref), name)

    def test_pad_takes_the_digits_the_tags_need(self):
        widths = devkit_profile.pad_widths
        self.assertEqual(widths(["1", "9"]), (1,))
        self.assertEqual(widths(["9", "49", "main"]), (2,))
        self.assertEqual(widths(["1.2", "1.17"]), (1, 2))
        self.assertEqual(devkit_profile.install_name("2.10", widths=widths(["49"])), "02.10")

    def test_semver_pads_each_part(self):
        tags = ["v0.19.0", "v1.0.7", "v1.1.5"]
        widths = devkit_profile.pad_widths(tags, semver=True)
        self.assertEqual(widths, (1, 2, 1))
        for ref, name in (("v1.1.5", "1.01.5"), ("v2", "v2"), ("1.1", "1.01.0"),
                          ("v1.0.0-rc.1", "1.00.0-rc.1")):
            self.assertEqual(devkit_profile.install_name(ref, widths=widths, semver=True), name)

    def test_freeze_is_the_default(self):
        args = ["--into", "d", "1"]
        self.assertTrue(rel.parse_args(args).freeze)
        self.assertFalse(rel.parse_args(args + ["--no-freeze"]).freeze)
        for bad in (["--freeze", "--no-freeze"], ["--game-only", "--no-freeze"]):
            with self.assertRaises(rel.dr.UsageError):
                rel.parse_args(args + bad)

    def test_padding_is_the_default(self):
        self.assertTrue(rel.parse_args(["--check", "1"]).pad)
        self.assertFalse(rel.parse_args(["--check", "--no-pad", "1"]).pad)
        with self.assertRaises(rel.dr.UsageError):
            rel.parse_args(["--check", "--no-pad", "--min-digits", "2", "1"])

    def test_game_name_and_tag_format(self):
        profile = devkit_profile.Profile("asuna", "a_", "a_", "Asuna", ())
        for ref in ("asuna-1.2", "Asuna_v1.2", "v1.2"):
            self.assertEqual(devkit_profile.install_name(ref, profile), "1.2")
        custom = profile._replace(tag_format="{version}_*")
        self.assertEqual(devkit_profile.install_name("45_hotfix", custom), "45")
        self.assertEqual(devkit_profile.install_name("v1.2", custom), "1.2")  # plain still counts

    def test_minimums_widen_but_never_narrow(self):
        widths = devkit_profile.pad_widths
        tags = ["1.2.100"]
        self.assertEqual(widths(tags, semver=True, minimums=(3, 0, 2)), (3, 1, 3))
        self.assertEqual(widths(tags, semver=True, minimums=(0, 0, 0, 2)), (1, 1, 3, 2))
        self.assertEqual(widths(tags, minimums=(1, 3)), (1, 3, 3))

    def test_semver_reads_dev_snapshots(self):
        ref = "0.4.dev-20120326"
        self.assertEqual(devkit_profile.install_name(ref, widths=(2, 2, 3), semver=True),
                         "00.04.000-dev-20120326")
        self.assertEqual(devkit_profile.install_name(ref), ref)

    def test_min_digits_argument(self):
        self.assertEqual(rel.parse_min_digits("2,0,3"), (2, 0, 3))
        for bad in ("", "2,", "a", "-1", "10"):
            with self.assertRaises(rel.dr.UsageError):
                rel.parse_min_digits(bad)

    def test_matching_ignores_padding(self):
        match = devkit_profile.matching_names
        have = ["3", "003", "3.0.0", "03.1", "30", "main"]
        self.assertEqual(match("3", have), ["003", "3", "3.0.0"])
        self.assertEqual(match("3", have, tags=["3", "3.0.0"]), ["003", "3"])
        self.assertEqual(match("main", have), ["main"])

    def test_other_refs_are_unchanged(self):
        for ref in ("main", "v3", "1d5074f1", "1234567", "3~1"):
            self.assertIsNone(devkit_profile.version_of(ref), ref)
            self.assertEqual(devkit_profile.install_name(ref), devkit_profile.safe_name(ref))


class ProfileTests(unittest.TestCase):
    def load(self, conf):
        with tempfile.TemporaryDirectory() as game_repo:
            with open(os.path.join(game_repo, "game.conf"), "w") as f:
                f.write(conf)
            return devkit_profile.load(game_repo)

    def test_builtin_and_derived_names(self):
        sbz = self.load("name = skyblock_zero\n")
        self.assertEqual((sbz.prefix, sbz.world_prefix), ("sbz_", "SBZ_"))
        other = self.load("name = other\ntitle = Other Game\n")
        self.assertEqual((other.prefix, other.world_prefix, other.title), ("other_", "other_", "Other Game"))
        self.assertEqual(other.skip_files, ())

    def test_release_copy_keeps_the_source_name(self):
        copy = self.load("name = other_HEAD\ndevkit_game = other\n")
        self.assertEqual((copy.name, copy.prefix), ("other", "other_"))
        sbz = self.load("name = sbz_3\ndevkit_game = skyblock_zero\n")
        self.assertEqual(sbz.prefix, "sbz_")
        renamed = self.load("name = fork\ndevkit_game = other\n")
        self.assertEqual(renamed.prefix, "fork_")


class OldNameTests(Temp):
    def test_skip_names_the_removal_command(self):
        game, _ = self.install("003")
        reason = rel.skip_reason(self.tmp, "3", SBZ)
        self.assertIn(game, reason)
        self.assertIn("devkit remove --luanti-root %s 3" % self.tmp, reason)


class IconTests(Temp):
    def run_release(self, *argv, server=None):
        err = io.StringIO()
        args = rel.parse_args(["--into", self.tmp] + list(argv))
        with mock.patch.object(rel.devkit_profile, "load", lambda game_repo: SBZ), \
                mock.patch.object(rel.dr, "git", lambda *a: (0, "")), \
                mock.patch.object(rel.devkit_icon, "find_magick", lambda: None), \
                mock.patch.object(rel, "find_server", lambda: server), \
                contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            return rel.run("game_repo", args), err.getvalue()

    def test_missing_imagemagick_stops_before_building(self):
        code, err = self.run_release("3")
        self.assertEqual(code, rel.EXIT["error"])
        self.assertIn("ImageMagick is required", err)
        self.assertEqual(os.listdir(self.tmp), [])

    def test_frozen_build_warns(self):
        warning = "late errors may be missed"
        self.assertIn(warning, self.build_stderr("main"))
        for option in ("--no-freeze", "--game-only"):
            self.assertNotIn(warning, self.build_stderr(option, "main"))

    def build_stderr(self, *argv):
        with mock.patch.object(rel, "skip_reason", lambda *a: "skipped by the test"), \
                mock.patch.object(rel, "server_flag", lambda binary: []), \
                mock.patch.object(rel.dr.run_outcome, "binary_engine", lambda binary: "0"):
            return self.run_release(*argv, server="server")[1]

    def test_not_needed_for_other_refs(self):
        self.assertNotIn("ImageMagick", self.run_release("main")[1])

    def test_install_help_per_os(self):
        for platform, word in (("darwin", "brew"), ("linux", "apt"), ("win32", "winget")):
            self.assertIn(word, devkit_icon.install_help(platform))

    def test_foreign_convert_is_rejected(self):
        done = mock.Mock(stdout=b"Invalid drive specification.")
        with mock.patch.object(devkit_icon.shutil, "which", lambda n: n if n == "convert" else None), \
                mock.patch.object(devkit_icon.subprocess, "run", lambda *a, **k: done):
            self.assertIsNone(devkit_icon.find_magick())

    def test_layout_fits(self):
        for text, size in (("3", (515, 543)), ("1.1", (515, 543)), ("1.1", (64, 64))):
            for x0, y0, x1, y1 in devkit_icon.layout(text, *size)[0]:
                self.assertTrue(0 <= x0 <= x1 < size[0] and 0 <= y0 <= y1 < size[1], (text, size))


if __name__ == "__main__":
    unittest.main()
