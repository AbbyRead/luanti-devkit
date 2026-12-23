"""Run: python3 tests/test_devkit_fixture.py"""

import contextlib
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
sys.path.insert(0, HERE)
import devkit  # noqa: E402
import devkit_fixture as df  # noqa: E402
import devkit_run as dr  # noqa: E402
import paths  # noqa: E402
from test_devkit_run import FakeGit, script  # noqa: E402


class FakeFixtureExec:
    """Stands in for fixture.sh: records the call, writes its output, returns a status."""

    def __init__(self, status=0, text="== build\nkept: /w/x\n", raises=None):
        self.status, self.text, self.raises = status, text, raises
        self.cmd = self.env = None

    def __call__(self, cmd, env, cwd, timeout, out_path):
        self.cmd, self.env, self.cwd, self.timeout = cmd, env, cwd, timeout
        if self.raises:
            raise self.raises
        with open(out_path, "w") as f:
            f.write(self.text)
        return self.status


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "repo")
        self.names_dir = os.path.join(self.root, "h", "fixture_names")
        os.makedirs(self.names_dir)
        os.makedirs(os.path.join(self.root, "dumps"))
        data = {"dumps": "dumps", "headless_worlds": "h/worlds"}
        self.project = paths.Project(self.root, None, data)
        self.out = os.path.join(self.tmp.name, "out")
        self.dump_calls = []

    def put_names(self, tag="v1"):
        with open(os.path.join(self.names_dir, tag + ".json"), "w") as f:
            json.dump({"tag": tag}, f)

    def put_head(self):
        with open(os.path.join(self.root, "dumps", "registry_HEAD.json"), "w") as f:
            f.write("{}")

    def fake_run(self, outcome="ok", with_dump=True):
        """A run_fn that behaves like `devkit run REF dump`."""
        def run_fn(root, ref, suite, extra, timeout, out_dir, **kw):
            self.dump_calls.append((ref, suite, timeout))
            if with_dump:
                d = os.path.join(out_dir, dr.safe_stem(ref, suite) + ".files")
                os.makedirs(d)
                with open(os.path.join(d, "registry_x.json"), "w") as f:
                    f.write("{}")
            return {"outcome": outcome, "reason": "boom" if outcome != "ok" else "", "exit": dr.EXIT[outcome]}
        return run_fn

    def go(self, ex, git=None, ref="v1", save=False, run_fn=None):
        return df.run(self.root, ref, 60, self.out, save, git_fn=git or FakeGit(), exec_fn=ex,
                      env={"PATH": "/usr/bin"}, project=self.project, run_fn=run_fn or self.fake_run())


class NamesFileTest(Base):
    def test_existing_names_skip_the_dump(self):
        self.put_names()
        ex = FakeFixtureExec()
        res = self.go(ex)
        self.assertEqual(self.dump_calls, [])
        self.assertEqual((res["outcome"], res["exit"], res["generated"]), ("ok", 0, False))
        self.assertEqual(ex.env["DEVKIT_FIXTURE_NAMES"], os.path.join(self.names_dir, "v1.json"))
        self.assertEqual(res["world"], "/w/x")

    def test_missing_names_are_made_in_a_temp_dir(self):
        self.put_head()
        made = {}

        def fake_names(argv):
            made["argv"] = argv
            out = argv[argv.index("--out-dir") + 1]
            os.makedirs(out)
            with open(os.path.join(out, argv[0] + ".json"), "w") as f:
                f.write("{}")
            self.assertTrue(os.path.isfile(os.path.join(argv[argv.index("--dumps") + 1], "registry_v1.json")))

        real, df.fixture_names.main = df.fixture_names.main, fake_names
        self.addCleanup(setattr, df.fixture_names, "main", real)
        ex = FakeFixtureExec()
        res = self.go(ex)
        self.assertEqual(self.dump_calls, [("v1", "dump", df.DUMP_TIMEOUT)])
        self.assertTrue(res["generated"])
        self.assertTrue(ex.env["DEVKIT_FIXTURE_NAMES"].endswith("names/v1.json"))
        self.assertFalse(os.path.exists(os.path.join(self.names_dir, "v1.json")), "repo must stay untouched")
        self.assertFalse(os.path.exists(ex.env["DEVKIT_FIXTURE_NAMES"]), "temp dir must be removed")
        self.assertTrue(os.path.isfile(os.path.join(self.out, "v1.fixture.names.json")))
        self.assertIn(os.path.join(self.out, "fixtures"), ex.cmd)

    def test_save_writes_names_and_uses_the_default_world_dir(self):
        self.put_head()
        real, df.fixture_names.main = df.fixture_names.main, lambda argv: _write_names(argv)
        self.addCleanup(setattr, df.fixture_names, "main", real)
        ex = FakeFixtureExec()
        res = self.go(ex, save=True)
        self.assertTrue(os.path.isfile(os.path.join(self.names_dir, "v1.json")))
        self.assertEqual(res["saved_names"], os.path.join(self.names_dir, "v1.json"))
        self.assertEqual(len(ex.cmd), 3)  # no OUT_DIR argument: fixture.sh keeps its default

    def test_failed_fixture_does_not_save_names(self):
        self.put_head()
        real, df.fixture_names.main = df.fixture_names.main, lambda argv: _write_names(argv)
        self.addCleanup(setattr, df.fixture_names, "main", real)
        self.go(FakeFixtureExec(status=1), save=True)
        self.assertFalse(os.path.exists(os.path.join(self.names_dir, "v1.json")))

    def test_missing_head_dump_is_made_from_head(self):
        real, df.fixture_names.main = df.fixture_names.main, _write_names
        self.addCleanup(setattr, df.fixture_names, "main", real)
        res = self.go(FakeFixtureExec())
        self.assertEqual(res["outcome"], "ok", res["reason"])
        self.assertEqual([c[:2] for c in self.dump_calls], [("v1", "dump"), ("HEAD", "dump")])

    def test_dump_failure_is_reported_with_its_outcome(self):
        self.put_head()
        res = self.go(FakeFixtureExec(), run_fn=self.fake_run("missing_deps", with_dump=False))
        self.assertEqual((res["outcome"], res["exit"]), ("missing_deps", dr.EXIT["missing_deps"]))
        self.assertIn("dump of v1: boom", res["reason"])

    def test_dump_without_registry_file(self):
        self.put_head()
        res = self.go(FakeFixtureExec(), run_fn=self.fake_run(with_dump=False))
        self.assertEqual(res["outcome"], "error")
        self.assertIn("registry files", res["reason"])

    def test_unsafe_ref_makes_a_safe_tag(self):
        self.assertEqual(df.tag_of("origin/feat x"), "origin_feat_x")


def _write_names(argv):
    out = argv[argv.index("--out-dir") + 1]
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, argv[0] + ".json"), "w") as f:
        f.write("{}")


class OutcomeTest(Base):
    def setUp(self):
        super().setUp()
        self.put_names()

    def test_exit_codes(self):
        for status, outcome in ((0, "ok"), (1, "unsupported"), (2, "unbootable")):
            res = self.go(FakeFixtureExec(status=status, text="fixture.sh: no server\n"))
            self.assertEqual((res["outcome"], res["exit"]), (outcome, dr.EXIT[outcome]))

    def test_missing_data_and_tool_error_exits(self):
        for status, outcome in ((3, "missing_data"), (70, "error")):
            self.put_names()
            res = self.go(FakeFixtureExec(status=status, text="== build\nfixture.sh: it says why\n"))
            self.assertEqual((res["outcome"], res["exit"]), (outcome, dr.EXIT[outcome]))
            self.assertEqual(res["reason"], "fixture.sh: it says why")

    def test_error_is_not_called_unbootable_or_unsupported(self):
        self.put_names()
        res = self.go(FakeFixtureExec(status=70, text="fixture.sh: tool error: server does not start\n"))
        self.assertNotIn(res["outcome"], ("unbootable", "unsupported"))
        self.assertEqual(res["exit"], 70)

    def test_unknown_ref_makes_no_worktree(self):
        git = FakeGit()
        with self.assertRaisesRegex(dr.UsageError, "unknown ref: nope .*git branch -a"):
            self.go(FakeFixtureExec(), git, ref="nope")
        self.assertEqual([c[0] for c in git.calls], ["rev-parse"])

    def test_checkout_failure_is_tool_error(self):
        ex = FakeFixtureExec()
        res = self.go(ex, FakeGit(add_rc=128))
        self.assertEqual((res["outcome"], res["exit"]), ("error", dr.EXIT["error"]))
        self.assertIsNone(ex.cmd)

    def test_runner_timeout_is_tool_error(self):
        import subprocess
        res = self.go(FakeFixtureExec(raises=subprocess.TimeoutExpired("x", 1)))
        self.assertEqual(res["outcome"], "error")
        self.assertIn("exceeded", res["reason"])

    def test_worktree_and_temp_dirs_removed_also_on_interrupt(self):
        git = FakeGit()
        seen = {}

        def spy(cmd, env, cwd, timeout, out_path):
            seen["base"] = env["TMPDIR"]
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            df.run(self.root, "v1", 60, self.out, git_fn=git, exec_fn=spy, env={}, project=self.project,
                   run_fn=self.fake_run())
        self.assertFalse(os.path.exists(seen["base"]))
        self.assertEqual(git.verbs()[-2:], ["worktree remove", "worktree prune"])

    def test_fixture_sh_gets_tag_game_and_cwd(self):
        ex = FakeFixtureExec()
        self.go(ex)
        self.assertEqual(ex.cmd[0], df.FIXTURE_SH)
        self.assertEqual(ex.cmd[1], "v1")
        self.assertEqual(ex.cwd, os.path.abspath(self.root))
        self.assertTrue(os.path.isfile(os.path.join(self.out, "v1.fixture.txt")))


class InterruptTest(Base):
    """Real SIGINT through main(), with SIGINT inherited as ignored (`cmd &`)."""

    def interrupted_main(self, **kw):
        git = FakeGit()
        err = io.StringIO()
        old = signal.signal(signal.SIGINT, signal.SIG_IGN)
        try:
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                rc = df.main(["--out", self.out, "v1"], root=self.root, git_fn=git, env={"PATH": os.environ["PATH"]},
                             project=self.project, **kw)
            self.assertEqual(signal.getsignal(signal.SIGINT), signal.SIG_IGN)
        finally:
            signal.signal(signal.SIGINT, old)
        self.assertEqual(rc, dr.EXIT["interrupted"])
        self.assertIn("interrupted", err.getvalue())
        return git

    def interrupt(self):
        os.kill(os.getpid(), signal.SIGINT)
        time.sleep(2)  # the handler raises before this ends

    def test_during_the_dump_removes_the_work_dir(self):
        self.put_head()
        seen = {}

        def run_fn(root, ref, suite, extra, timeout, out_dir, **kw):
            seen["work"] = os.path.dirname(out_dir)
            self.interrupt()

        git = self.interrupted_main(run_fn=run_fn)
        self.assertFalse(os.path.exists(seen["work"]))
        self.assertNotIn("worktree add", git.verbs())

    def test_during_fixture_sh_removes_the_worktree(self):
        self.put_names()
        seen = {}

        def exec_fn(cmd, env, cwd, timeout, out_path):
            seen["base"] = env["TMPDIR"]
            self.interrupt()

        git = self.interrupted_main(exec_fn=exec_fn)
        self.assertFalse(os.path.exists(seen["base"]))
        self.assertEqual(git.verbs()[-2:], ["worktree remove", "worktree prune"])

    def test_kills_the_real_fixture_process_tree(self):
        self.put_names()
        pidf = os.path.join(self.tmp.name, "pid")
        fake = os.path.join(self.tmp.name, "fixture.sh")
        # $PPID is this test process, since exec_runner starts the script directly.
        # Delay the signal: one that lands inside Popen itself still leaks the tree.
        script(fake, "sleep 20 &\necho $! > '%s'\nsleep 0.5\nkill -INT $PPID\nwait\n" % pidf)
        with mock.patch.object(df, "FIXTURE_SH", fake):
            self.interrupted_main()
        with open(pidf) as f:
            pid = f.read().strip()
        time.sleep(0.3)
        stat = subprocess.run(["ps", "-o", "stat=", "-p", pid], capture_output=True, text=True).stdout.strip()
        self.assertTrue(not stat or stat.startswith("Z"), "child leaked")


class CliTest(unittest.TestCase):
    def test_usage_errors(self):
        for argv in ([], ["--timeout", "9", "v1"], ["--timeout", "271", "v1"], ["bad ref"], ["--nope", "v1"]):
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(df.main(argv), dr.EXIT["usage"], argv)

    def test_timeout_range_and_default(self):
        self.assertEqual(df.parse_args(["v1"]).timeout, 250)
        for good in ("10", "270"):
            self.assertEqual(df.parse_args(["--timeout", good, "v1"]).timeout, int(good))

    def test_front_door_dispatch(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(devkit.main(["fixture"]), dr.EXIT["usage"])
            self.assertEqual(devkit.main(["suites", "x"]), dr.EXIT["usage"])

    def test_fixture_sh_honours_the_names_override(self):
        with open(df.FIXTURE_SH, encoding="utf-8") as f:
            self.assertIn("DEVKIT_FIXTURE_NAMES", f.read())


class FixtureShTest(unittest.TestCase):
    """The real fixture.sh: exits that say nothing about the tag."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.game = os.path.join(self.tmp.name, "game")
        os.makedirs(os.path.join(self.game, "mods"))
        open(os.path.join(self.game, "game.conf"), "w").close()
        self.broken = os.path.join(self.tmp.name, "broken_server")
        script(self.broken, "exit 1\n")

    def run_sh(self, names, binary):
        env = dict(os.environ, TMPDIR=self.tmp.name, DEVKIT_FIXTURE_NAMES=names, LUANTI_BIN=binary)
        p = subprocess.run([df.FIXTURE_SH, "v1", self.game, os.path.join(self.tmp.name, "out")], env=env,
                           capture_output=True, text=True, timeout=120)
        return p.returncode, p.stdout + p.stderr

    def test_no_names_file_is_missing_data_exit_3(self):
        rc, out = self.run_sh(os.path.join(self.tmp.name, "nope.json"), self.broken)
        self.assertEqual(rc, 3)
        self.assertIn("missing data:", out)

    def test_unusable_server_is_tool_error_exit_70(self):
        names = os.path.join(self.tmp.name, "names.json")
        with open(names, "w") as f:
            json.dump({"tag": "v1", "nodes": [], "items": [], "entities": []}, f)
        rc, out = self.run_sh(names, self.broken)
        self.assertEqual(rc, 70)
        self.assertIn("tool error: ", out)
        self.assertIn("server does not start", out)

    def test_kept_world_has_no_runner_logs(self):
        names = os.path.join(self.tmp.name, "names.json")
        with open(names, "w") as f:
            json.dump({"tag": "v1", "nodes": [], "items": [], "entities": []}, f)
        fake = os.path.join(self.tmp.name, "luantiserver")
        with open(fake, "w") as f:  # writes only the manifest fixture.sh requires
            f.write('#!/bin/sh\nwhile [ $# -gt 0 ]; do\n'
                    '    [ "$1" = --world ] && : >"$2/fixture_manifest.json"\n    shift\ndone\n')
        os.chmod(fake, 0o755)
        _, out = self.run_sh(names, fake)
        kept = os.path.join(self.tmp.name, "out", "v1")
        self.assertTrue(os.path.isdir(kept), out)
        self.assertEqual(sorted(os.listdir(kept)), ["fixture_manifest.json", "fixture_names.json", "world.mt"])


if __name__ == "__main__":
    unittest.main()
