"""`devkit screenshot`, with the build and capture.py stubbed; no display, Luanti or pyobjc.

Run: python3 tests/test_devkit_screenshot.py
"""

import contextlib
import io
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import devkit  # noqa: E402
import devkit_screenshot as ds  # noqa: E402

# Behaves by the world's name, and records its command line.
FAKE_CAPTURE = r'''
import os, subprocess, sys, time
world, games, out = sys.argv[1:4]
name = os.path.basename(world)
args = sys.argv[4:]
log = args[args.index("--log") + 1]
with open(os.environ["FAKE_SEEN"], "a") as f:
    f.write("%s %s\n" % (name, " ".join(args)))
game = os.path.join(games, name)
if "elsewhere" in name:
    game = "/usr/share/luanti/games/" + name
with open(log, "w") as f:
    f.write("2030-01-01: INFO[ServerStart]: - game:   %s\n" % game)
if "hang" in name:
    child = subprocess.Popen(["sleep", "60"])
    with open(os.environ["FAKE_PIDS"] + ".tmp", "w") as f:
        f.write("%d %d" % (os.getpid(), child.pid))
    os.rename(os.environ["FAKE_PIDS"] + ".tmp", os.environ["FAKE_PIDS"])
    time.sleep(60)
if "leak" in name:
    child = subprocess.Popen(["sleep", "60"])
    with open(os.environ["FAKE_PIDS"], "w") as f:
        f.write(str(child.pid))
if "broken" in name:
    print("capture: earlier line\ncapture: frame is one solid color", file=sys.stderr)
    sys.exit(1)
with open(out, "w") as f:
    f.write("png of " + name)
sys.exit(3 if "moving" in name else 0)
'''

# No such folder: makes process listing fall back to `ps`, as on macOS.
NO_PROC = "/nonexistent/proc"

# Replaces build(), capture.py and the tool checks in a child process.
DRIVER = r'''
import os, sys
sys.path.insert(0, %(tests)r)
import test_devkit_screenshot as t
with t.stubs(os.environ["FAKE_CAPTURE"], platform=os.environ["FAKE_PLATFORM"]):
    sys.exit(t.devkit.main(sys.argv[1:]))
'''


def fake_build(game_repo, ref, into, binary, flag, center, timeout, exec_fn=None,
               layout=None, options=(), magick=None, mapgen=None, name=None, **kw):
    """Stand in for release build(): make the folders, or fail by ref name."""
    fake_build.calls.append(dict(ref=ref, flag=flag, layout=layout, options=list(options), mapgen=mapgen,
                                 name=name, compat=os.environ.get("DEVKIT_COMPAT")))
    stage = os.path.join(into, ".devkit_release", name)
    os.makedirs(stage)
    if ref == "hangbuild":
        code = ("import os, time; open(%r, 'w').write(str(os.getpid())); time.sleep(60)"
                % os.environ["FAKE_PIDS"])
        exec_fn([sys.executable, "-c", code], dict(os.environ), stage, 60, os.path.join(stage, "console.txt"))
    if ref == "shadowed":
        exec_fn([sys.executable, "-c", "print('- game:   /opt/luanti/games/toy_shadowed')"],
                dict(os.environ), stage, 60, os.path.join(stage, "console.txt"))
    if ref == "nobuild":
        with open(os.path.join(stage, "build.log"), "w") as f:
            f.write("ModError: boom\n")
        return "FAIL no report, see %s\n  hint: try a shim" % os.path.join(stage, "build.log")
    for sub in ("games", "worlds"):
        os.makedirs(os.path.join(into, sub, "toy_" + name))
    return "OK grid" + (" (with compat: x)" if os.environ.get("DEVKIT_COMPAT") else "")


@contextlib.contextmanager
def pinned(platform):
    """Run as PLATFORM, with its default --size, whatever the real system is."""
    with mock.patch.object(ds.sys, "platform", platform), \
            mock.patch.object(ds, "DEFAULT_SIZE", 1600 if platform == "darwin" else 2160):
        yield


@contextlib.contextmanager
def stubs(capture, missing=(), platform="linux"):
    tools = {"client": "/fake/client", "server": "/fake/server", "server_flag": ["--server"]}
    fake_build.calls = []
    # FAKE_NO_PROC also applies to dr.descendants().
    proc = NO_PROC if os.environ.get("FAKE_NO_PROC") else ds.dr.PROC
    with pinned(platform), mock.patch.object(ds.dr, "PROC", proc), \
            mock.patch.object(ds, "CAPTURE", capture), \
            mock.patch.object(ds, "find_tools", lambda client, **kw: (tools, list(missing))), \
            mock.patch.object(ds.devkit_release, "build", fake_build):
        yield


class Base(unittest.TestCase):
    refs = ("moving", "broken", "nobuild", "elsewhere", "shadowed", "hang", "hangbuild", "leak",
            "good", "a/b", "a_b")

    @classmethod
    def setUpClass(cls):
        cls.base = tempfile.mkdtemp(prefix="screenshot_test.")
        cls.addClassCleanup(shutil.rmtree, cls.base)
        cls.repo = os.path.join(cls.base, "game")
        os.makedirs(cls.repo)
        with open(os.path.join(cls.repo, "game.conf"), "w") as f:
            f.write("name = toy\ntitle = Toy\n")
        git = ["git", "-C", cls.repo, "-c", "user.name=t", "-c", "user.email=t@t"]
        for argv in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "one"]):
            subprocess.check_call(git + argv)
        for ref in cls.refs:
            subprocess.check_call(git + ["branch", ref])
        for tag in ("v1.0", "v10.0"):
            subprocess.check_call(git + ["tag", tag])
        cls.capture = os.path.join(cls.base, "fake_capture.py")
        with open(cls.capture, "w") as f:
            f.write(FAKE_CAPTURE)

    def setUp(self):
        self.work = tempfile.mkdtemp(dir=self.base)
        self.out = os.path.join(self.work, "new", "out")
        self.tmp = os.path.join(self.work, "tmp")
        os.makedirs(self.tmp)
        self.seen = os.path.join(self.work, "seen")
        self.pids = os.path.join(self.work, "pids")
        env = {"FAKE_SEEN": self.seen, "FAKE_PIDS": self.pids, "TMPDIR": self.tmp}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        for name in ("DEVKIT_COMPAT", "LUANTI_CLIENT", "LUANTI_BIN", "LUANTI_ROOT", "DEVKIT_INTO", "DEVKIT_PROJECT", "DEVKIT_GAME_REPO", "DEVKIT_ROOT"):
            os.environ.pop(name, None)
        tempfile.tempdir = None  # re-read TMPDIR
        self.addCleanup(setattr, tempfile, "tempdir", None)

    def call(self, *words, missing=(), platform="linux"):
        out, err = io.StringIO(), io.StringIO()
        argv = ["screenshot", "--game-repo", self.repo] + list(words)
        with stubs(self.capture, missing, platform), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = devkit.main(argv)
        return rc, out.getvalue().splitlines(), err.getvalue()

    def shoot(self, *words):
        return self.call("--out", self.out, *words)

    def read(self, *parts):
        with open(os.path.join(*parts)) as f:
            return f.read()

    def assert_clean(self):
        self.assertEqual(os.listdir(self.tmp), [])

    def assert_gone(self, pids):
        deadline = time.time() + 5
        while any(ds.alive(p) for p in pids) and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual([p for p in pids if ds.alive(p)], [])


class SettleTest(unittest.TestCase):
    def test_parse(self):
        import devkit_screenshot
        self.assertEqual(devkit_screenshot.parse_args(["good", "--settle-timeout", "10"]).settle_timeout, 10)


class RunTest(Base):
    def test_ok(self):
        rc, out, err = self.shoot("good")
        self.assertEqual((rc, err), (0, ""))
        png = os.path.join(self.out, "toy_good.png")
        self.assertEqual(out, ["good: OK " + png])
        self.assertEqual(sorted(os.listdir(self.out)), ["toy_good.log", "toy_good.png"])
        call = fake_build.calls[0]
        self.assertEqual((call["layout"], call["options"], call["mapgen"]), ("diagonal", ["freeze", "light", "void"], None))
        self.assertEqual(call["flag"], ["--server", "--info"])
        seen = self.read(self.seen)
        self.assertIn("--size 2160", seen)
        self.assertNotIn("--sky", seen)
        self.assert_clean()

    def test_macos_default_size(self):
        self.assertEqual(self.call("--out", self.out, "good", platform="darwin")[0], 0)
        self.assertIn("--size 1600", self.read(self.seen))

    def test_default_out_is_the_current_directory(self):
        old = os.getcwd()
        os.chdir(self.work)
        self.addCleanup(os.chdir, old)
        self.assertEqual(self.call("good")[0], 0)
        self.assertTrue(os.path.isfile(os.path.join(self.work, "toy_good.png")))

    def test_options_pass_through(self):
        os.environ["DEVKIT_COMPAT"] = ""
        shim = ds.devkit_compat.available()[0]
        rc, out, _ = self.shoot("--size", "64", "--sky", "", "--mapgen", "v7", "--compat", shim, "good")
        self.assertEqual(rc, 0)
        self.assertTrue(out[0].endswith(" (with compat: x)"), out)
        self.assertEqual((fake_build.calls[0]["mapgen"], fake_build.calls[0]["compat"]), ("v7", shim))
        self.assertEqual(fake_build.calls[0]["options"], ["freeze", "light"])  # --mapgen keeps terrain
        self.assertEqual(os.environ["DEVKIT_COMPAT"], "")
        self.assertRegex(self.read(self.seen), r"--size 64 .*--sky=$")

    def test_transparent_passes_through(self):
        self.assertEqual(self.shoot("--transparent", "good")[0], 0)
        self.assertIn("--transparent", self.read(self.seen))

    def test_transparent_with_sky_builds_nothing(self):
        self.assertEqual(self.shoot("--transparent", "--sky", "", "good")[0], 64)
        self.assertEqual(fake_build.calls, [])

    def test_batch_goes_on_after_failures(self):
        rc, out, _ = self.shoot("nobuild", "broken", "moving", "elsewhere", "shadowed", "good")
        self.assertEqual(rc, 1)
        self.assertEqual([ln.split()[:2] for ln in out],
                         [["nobuild:", "FAIL"], ["broken:", "FAIL"], ["moving:", "UNSETTLED"],
                          ["elsewhere:", "FAIL"], ["shadowed:", "FAIL"], ["good:", "OK"]])
        log = os.path.join(self.out, "toy_nobuild.log")
        self.assertEqual(out[0], "nobuild: FAIL no report, see %s; hint: try a shim" % log)
        self.assertEqual(self.read(log), "ModError: boom\n")
        self.assertIn("frame is one solid color, see ", out[1])
        self.assertIn("/usr/share/luanti/games/toy_elsewhere instead of the ref", out[3])
        self.assertIn("/opt/luanti/games/toy_shadowed instead of the ref", out[4])
        pngs = sorted(n for n in os.listdir(self.out) if not n.endswith(".log"))
        self.assertEqual(pngs, ["toy_good.png", "toy_moving.png"])
        self.assert_clean()

    def test_capture_status_is_not_the_exit_code(self):
        # capture.py's 3 would read as devkit's missing_data.
        for ref, word in (("moving", "UNSETTLED"), ("broken", "FAIL")):
            rc, out, _ = self.shoot(ref)
            self.assertEqual((rc, out[0].split()[1]), (1, word), ref)

    def test_stale_outputs_do_not_survive_a_failure(self):
        os.makedirs(self.out)
        for name in ("toy_broken.png", "toy_broken.log.first", "other.png"):
            open(os.path.join(self.out, name), "w").close()
        self.shoot("broken")
        self.assertEqual(sorted(os.listdir(self.out)), ["other.png", "toy_broken.log"])

    def test_names_are_padded_as_release_pads(self):
        rc, out, _ = self.shoot("v1.0", "v10.0")
        self.assertEqual(rc, 0, out)
        self.assertIn("toy_01.0.png", os.listdir(self.out))
        self.assertIn("toy_10.0.png", os.listdir(self.out))

    def test_two_refs_with_one_name(self):
        rc, out, _ = self.shoot("a/b", "a_b", "a/b")
        self.assertEqual(rc, 1)
        self.assertEqual(len(out), 2, out)
        self.assertEqual(out[1], "a_b: FAIL same file names (toy_a_b) as a/b")

    def test_leftover_child_of_capture_is_killed(self):
        self.assertEqual(self.shoot("leak")[0], 0)
        self.assert_gone([int(self.read(self.pids))])

    def test_slow_capture_is_stopped(self):
        with mock.patch.object(ds, "run_capture",
                               lambda cmd, env, out, real=ds.run_capture: real(cmd, env, out, limit=1)):
            rc, out, _ = self.shoot("hang")
        self.assertEqual(rc, 1)
        self.assertIn("capture took over", out[0])
        self.assert_gone([int(p) for p in self.read(self.pids).split()])
        self.assert_clean()


class UsageTest(Base):
    def test_usage_errors_build_nothing(self):
        for words in ([], ["-x"], ["good", "no-such-ref"], ["--size", "0", "good"],
                      ["--size", "big", "good"], ["--mapgen", "V 7", "good"], ["--settle-timeout", "-1", "good"],
                      ["--compat", "nope", "good"], ["--out", "", "good"]):
            rc, out, err = self.call(*words)
            self.assertEqual((rc, out), (64, []), words)
            self.assertIn("usage: devkit screenshot", err)
            self.assertEqual(fake_build.calls, [], words)

    def test_out_that_is_a_file(self):
        path = os.path.join(self.work, "file")
        open(path, "w").close()
        self.assertEqual(self.call("--out", path, "good")[0], 64)

    def test_missing_tool_is_reported_before_any_build(self):
        rc, out, err = self.call("--out", self.out, "good", missing=["Xvfb is not on PATH"])
        self.assertEqual((rc, out, fake_build.calls), (70, [], []))
        self.assertIn("Xvfb is not on PATH", err)
        self.assertFalse(os.path.exists(self.out))

    def test_unsupported_platform(self):
        rc, out, err = self.call("--out", self.out, "good", platform="win32")
        self.assertEqual((rc, out, fake_build.calls), (70, [], []))
        self.assertIn("only Linux and macOS", err)
        self.assertFalse(os.path.exists(self.out))


class AllTest(Base):
    def setUp(self):
        super().setUp()
        self.root = os.path.join(self.work, "luanti")
        os.makedirs(os.path.join(self.root, "worlds"))
        os.makedirs(os.path.join(self.root, "games"))

    def install(self, name, game=True, world=True, grid=True):
        """Lay out what `release` makes for NAME."""
        game_dir, world_dir = ds.devkit_release.install_paths(
            self.root, name, ds.devkit_release.load_profile(self.repo))
        files = {}
        if game:
            files[os.path.join(game_dir, "game.conf")] = "name = toy_%s\ntitle = toy_%s\n" % (name, name)
        if world:
            mod = os.path.join(world_dir, "worldmods", "showcase")
            files[os.path.join(world_dir, "world.mt")] = "gameid = toy_%s\n" % name
            files[os.path.join(mod, "mod.conf")] = "name = showcase\n"
            files[os.path.join(mod, "init.lua")] = "-- showcase_report.txt\n"
            if grid:
                files[os.path.join(world_dir, "node_grid_positions.txt")] = "0 0 0\n"
        for path, text in files.items():
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write(text)

    def all(self, *words):
        return self.shoot("--all", "--luanti-root", self.root, *words)

    def test_photographs_installs_without_building(self):
        self.install("1.0")
        self.install("10.0")
        rc, out, _ = self.all()
        self.assertEqual(rc, 0, out)
        self.assertEqual([line.split(" ")[:2] for line in out], [["1.0:", "OK"], ["10.0:", "OK"]])
        self.assertEqual(fake_build.calls, [])
        self.assertTrue(os.path.isfile(os.path.join(self.out, "toy_10.0.png")))
        self.assert_clean()

    def test_padded_install_covers_its_tag(self):
        self.install("01.0")
        self.install("10.0")
        out = self.all()[1]
        self.assertFalse([line for line in out if "not included" in line], out)

    def test_lists_tags_left_out(self):
        self.install("1.0", world=False)
        rc, out, err = self.all()
        self.assertEqual(rc, 1)
        self.assertIn("no release worlds", err)
        self.assertIn("tags not included (2 of 2):", out)
        self.assertIn("  not installed: v10.0", out)
        self.assertIn("  game only, no world: v1.0", out)

    def test_broken_install_is_skipped(self):
        self.install("1.0", grid=False)
        self.install("10.0")
        rc, out, _ = self.all()
        self.assertEqual(rc, 1)
        self.assertIn("1.0: SKIP no node grid in this world", out)
        self.assertIn("  skipped, see SKIP above: v1.0", out)

    def test_root_from_environment(self):
        self.install("1.0")
        os.environ["LUANTI_ROOT"] = self.root
        self.assertEqual(self.shoot("--all")[1][0].split(" ")[:2], ["1.0:", "OK"])

    def test_bad_combinations(self):
        for words in (["--all", "good"], ["--all", "--terrain"], ["--all", "--compat", "x"],
                      ["--luanti-root", self.root, "good"],
                      ["--all", "--luanti-root", os.path.join(self.root, "none")]):
            self.assertEqual(self.shoot(*words)[0], 64, words)
        self.assertEqual(fake_build.calls, [])


class ToolsTest(Base):
    def binary(self, name, help_text):
        path = os.path.join(self.work, name)
        with open(path, "w") as f:
            f.write("#!/bin/sh\necho '%s'\n" % help_text)
        os.chmod(path, 0o755)
        return path

    def find(self, client, platform="linux", absent=(), modules=True):
        """find_tools() on PLATFORM; ABSENT programs are not on PATH."""
        which = shutil.which
        fake = {"Xvfb": "/usr/bin/Xvfb", "screencapture": "/usr/sbin/screencapture"}

        def fake_which(name):
            if name in absent:
                return None
            return fake.get(name) or which(name)

        def unexpected():
            self.fail("checked the other system's modules")

        # Each system must run only its own module check.
        mine, other = ("mac_modules", "pillow_grabs") if platform == "darwin" else ("pillow_grabs", "mac_modules")
        with pinned(platform), mock.patch.object(ds.shutil, "which", fake_which), \
                mock.patch.object(ds, mine, lambda: modules), mock.patch.object(ds, other, unexpected):
            return ds.find_tools(client)

    def setUp(self):
        super().setUp()
        self.client = self.binary("client", "  --server  Behave as server")
        self.server = self.binary("server", "  --world  World")
        os.environ["LUANTI_BIN"] = self.server

    def test_all_found(self):
        tools, missing = self.find(self.client)
        self.assertEqual(missing, [])
        self.assertEqual(tools, {"client": self.client, "server": self.server, "server_flag": []})

    def test_client_from_environment(self):
        os.environ["LUANTI_CLIENT"] = self.client
        self.assertEqual(self.find(None)[1], [])

    def test_client_defaults_to_luanti_bin(self):
        os.environ["LUANTI_BIN"] = self.client
        tools, missing = self.find(None)
        self.assertEqual((tools["client"], missing), (self.client, []))

    def test_luanti_client_wins_over_luanti_bin(self):
        os.environ["LUANTI_CLIENT"] = self.client
        self.assertEqual(self.find(None)[0]["client"], self.client)

    def test_server_only_luanti_bin_is_named_as_the_source(self):
        self.assertIn("(from $LUANTI_BIN)", self.find(None)[1][0])

    def test_each_missing_tool(self):
        for kwargs, text in ((dict(client=None), "server build cannot"),
                             (dict(client="/no/such"), "not found"),
                             (dict(client=self.server), "server build cannot"),
                             (dict(client=self.client, absent=("Xvfb",)), "Xvfb"),
                             (dict(client=self.client, modules=False), "Pillow with X")):
            missing = self.find(**kwargs)[1]
            self.assertEqual(len(missing), 1, missing)
            self.assertIn(text, missing[0])
        os.environ["LUANTI_BIN"] = "/no/such"
        self.assertIn("no Luanti server", self.find(self.client)[1][0])
        del os.environ["LUANTI_BIN"]
        self.assertIn("no Luanti client", self.find(None)[1][0])

    def test_macos_needs_no_xvfb(self):
        self.assertEqual(self.find(self.client, platform="darwin", absent=("Xvfb",))[1], [])

    def test_linux_needs_no_screencapture(self):
        self.assertEqual(self.find(self.client, absent=("screencapture",))[1], [])

    def test_each_missing_macos_tool(self):
        for kwargs, text in ((dict(absent=("screencapture",)), "screencapture is not on PATH"),
                             (dict(modules=False), "cannot import PIL, Quartz and AppKit")):
            missing = self.find(self.client, platform="darwin", **kwargs)[1]
            self.assertEqual(len(missing), 1, missing)
            self.assertIn(text, missing[0])

    def test_module_checks_run_this_python(self):
        for check, names in ((ds.pillow_grabs, ("xcb",)), (ds.mac_modules, ("PIL", "Quartz", "AppKit"))):
            with mock.patch.object(ds.subprocess, "run") as run:
                run.return_value.returncode = 1
                self.assertFalse(check())
            cmd = run.call_args[0][0]
            self.assertEqual(cmd[:2], [sys.executable, "-c"])
            for name in names:
                self.assertIn(name, cmd[2])

    def test_private_env_keeps_user_folders_out(self):
        env = ds.private_env({"HOME": "/home/u", "MINETEST_USER_PATH": "/u", "XDG_CACHE_HOME": "/c"}, self.tmp)
        self.assertNotIn("MINETEST_USER_PATH", env)
        for name in ("HOME", "LUANTI_USER_PATH", "XDG_CACHE_HOME", "TMPDIR"):
            self.assertTrue(env[name].startswith(self.tmp), name)


class PsFallbackTest(Base):
    """Process listing without /proc."""

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(ds.dr, "PROC", NO_PROC)
        patch.start()
        self.addCleanup(patch.stop)

    def test_parses_ps(self):
        text = "  10  10 Ss\n  11  10 S+\n  12  10 Z\n  13  10 Z+\n  14  99 R\njunk\n"
        with mock.patch.object(ds.subprocess, "check_output", return_value=text):
            self.assertEqual(ds.group_members(10), {10, 11})
            self.assertEqual([p for p in range(9, 16) if ds.alive(p)], [10, 11, 14])

    def test_failing_ps_lists_nothing(self):
        for error in (OSError(), subprocess.CalledProcessError(1, "ps")):
            with mock.patch.object(ds.subprocess, "check_output", side_effect=error):
                self.assertEqual(ds.group_members(10), set())
                self.assertFalse(ds.alive(10))

    def test_real_ps(self):
        proc = subprocess.Popen(["sleep", "60"], start_new_session=True)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        self.assertEqual(ds.group_members(proc.pid), {proc.pid})
        self.assertTrue(ds.alive(proc.pid))
        proc.kill()
        self.assert_gone([proc.pid])  # still a zombie here: not reaped

    def test_slow_capture_is_stopped(self):
        os.environ["FAKE_NO_PROC"] = "1"
        with mock.patch.object(ds, "run_capture",
                               lambda cmd, env, out, real=ds.run_capture: real(cmd, env, out, limit=1)):
            rc, out, _ = self.call("--out", self.out, "hang", platform="darwin")
        self.assertEqual(rc, 1)
        self.assertIn("capture took over", out[0])
        self.assert_gone([int(p) for p in self.read(self.pids).split()])
        self.assert_clean()


class InterruptTest(Base):
    def interrupt(self, ref, sig, platform="linux", no_proc=""):
        driver = DRIVER % {"tests": os.path.dirname(os.path.abspath(__file__))}
        env = dict(os.environ, FAKE_CAPTURE=self.capture, FAKE_PLATFORM=platform, FAKE_NO_PROC=no_proc)
        proc = subprocess.Popen(
            [sys.executable, "-c", driver, "screenshot", "--game-repo", self.repo, "--out", self.out,
             ref, "good"],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.addCleanup(proc.kill)
        deadline = time.time() + 30
        while not (os.path.isfile(self.pids) and self.read(self.pids)):
            self.assertLess(time.time(), deadline, "never started")
            self.assertIsNone(proc.poll())
            time.sleep(0.05)
        proc.send_signal(sig)
        out, err = proc.communicate(timeout=30)
        self.assertEqual((proc.returncode, out), (130, ""), err)
        self.assertIn("interrupted", err)
        self.assert_gone([int(p) for p in self.read(self.pids).split()])
        self.assert_clean()
        self.assertEqual([n for n in os.listdir(self.out) if ".png" in n], [])

    def test_sigterm_during_capture(self):
        self.interrupt("hang", signal.SIGTERM)

    def test_sigint_during_capture(self):
        self.interrupt("hang", signal.SIGINT)

    def test_sigterm_during_build(self):
        self.interrupt("hangbuild", signal.SIGTERM)

    def test_sigint_during_capture_on_macos_with_ps(self):
        self.interrupt("hang", signal.SIGINT, "darwin", no_proc="1")

    def test_sigterm_during_build_on_macos_with_ps(self):
        self.interrupt("hangbuild", signal.SIGTERM, "darwin", no_proc="1")


if __name__ == "__main__":
    unittest.main()
