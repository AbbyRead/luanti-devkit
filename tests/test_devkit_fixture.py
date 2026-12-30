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
import releases  # noqa: E402
from test_devkit_run import FakeGit, script  # noqa: E402


class FakeFixtureExec:
    """Stands in for fixture.sh: records calls, writes a world and results, returns a status."""

    def __init__(self, status=0, text="== build\nbuild: ok\nverify: ok\n", raises=None,
                 world=True, build=None, verify=None):
        self.status, self.text, self.raises = status, text, raises
        self.world, self.build, self.verify = world, build, verify
        self.cmd = self.env = None
        self.calls = 0

    def __call__(self, cmd, env, cwd, timeout, out_path):
        self.cmd, self.env, self.cwd, self.timeout = cmd, env, cwd, timeout
        self.calls += 1
        if self.raises:
            raise self.raises
        tag, out = cmd[1], cmd[3]
        with open(out_path, "w") as f:
            f.write(self.text)
        for step, data in (("build", self.build), ("verify", self.verify)):
            if data is not None:
                with open(os.path.join(out, "%s.%s.json" % (tag, step)), "w") as f:
                    json.dump({"results": data}, f)
        if self.world:
            os.makedirs(os.path.join(out, tag))
            open(os.path.join(out, tag, "world.mt"), "w").close()
        return self.status


def _write_names(argv, text="{}"):
    out = argv[argv.index("--out-dir") + 1]
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, argv[0] + ".json"), "w") as f:
        f.write(text)


class Base(unittest.TestCase):
    names_text = "{}"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.game_repo = os.path.join(self.tmp.name, "repo")
        os.makedirs(os.path.join(self.game_repo, "dumps"))
        self.project = paths.Project(self.game_repo, None, {"dumps": "dumps", "headless_suites": "h/suites"})
        self.cache = os.path.join(self.tmp.name, "cache")
        self.dump_calls = []
        real = df.fixture_names.main
        df.fixture_names.main = lambda argv: _write_names(argv, self.names_text)
        self.addCleanup(setattr, df.fixture_names, "main", real)

    def put_dump(self, label, commit="abc123"):
        with open(os.path.join(self.game_repo, "dumps", "registry_%s.json" % label), "w") as f:
            json.dump({"meta": {"commit": commit}}, f)

    def fake_run(self, outcome="ok", with_dump=True):
        """A run_fn that behaves like `devkit run REF dump`."""
        def run_fn(game_repo, ref, suite, extra, timeout, out_dir, **kw):
            self.dump_calls.append((ref, suite, timeout))
            if with_dump:
                d = os.path.join(out_dir, dr.safe_stem(ref, suite) + ".files")
                os.makedirs(d)
                with open(os.path.join(d, "registry_x.json"), "w") as f:
                    f.write("{}")
            return {"outcome": outcome, "reason": "boom" if outcome != "ok" else "", "exit": dr.EXIT[outcome]}
        return run_fn

    def go(self, ex, git=None, ref="v1", run_fn=None, rebuild=False, env=None):
        return df.run(self.game_repo, ref, 60, self.cache, rebuild, git_fn=git or FakeGit(), exec_fn=ex,
                      env=env or {"PATH": "/usr/bin"}, project=self.project, run_fn=run_fn or self.fake_run())


class NamesTest(Base):
    def test_committed_dumps_of_the_same_commit_skip_the_dump(self):
        self.put_dump("v1")
        self.put_dump("HEAD")
        res = self.go(FakeFixtureExec())
        self.assertEqual(self.dump_calls, [])
        self.assertEqual((res["outcome"], res["exit"]), ("ok", 0))

    def test_stale_or_missing_dumps_are_made(self):
        self.put_dump("v1", commit="other")
        res = self.go(FakeFixtureExec())
        self.assertEqual(res["outcome"], "ok", res["reason"])
        self.assertEqual([c[:2] for c in self.dump_calls], [("v1", "dump"), ("HEAD", "dump")])

    def test_dump_failure_is_reported_with_its_outcome(self):
        res = self.go(FakeFixtureExec(), run_fn=self.fake_run("missing_deps", with_dump=False))
        self.assertEqual((res["outcome"], res["exit"]), ("missing_deps", dr.EXIT["missing_deps"]))
        self.assertIn("dump of v1: boom", res["reason"])

    def test_dump_without_registry_file(self):
        res = self.go(FakeFixtureExec(), run_fn=self.fake_run(with_dump=False))
        self.assertEqual(res["outcome"], "error")
        self.assertIn("registry files", res["reason"])

    def test_unsafe_ref_makes_a_safe_tag(self):
        self.assertEqual(releases.resolve_ref("v1", lambda *a: FakeGit()("", *a))[3], "v1")


class CacheTest(Base):
    def test_second_run_comes_from_the_cache(self):
        ex = FakeFixtureExec()
        first = self.go(ex)
        second = self.go(ex)
        self.assertEqual(ex.calls, 1)
        self.assertEqual((first["cached"], second["cached"]), (False, True))
        self.assertEqual(second["world"], first["world"])
        self.assertTrue(os.path.isfile(os.path.join(second["world"], "world.mt")))
        self.assertTrue(second["world"].startswith(self.cache))
        self.go(ex, rebuild=True)
        self.assertEqual(ex.calls, 2)

    def test_key_follows_names_suites_and_engine(self):
        ex = FakeFixtureExec()
        self.go(ex)
        self.names_text = '{"nodes": []}'
        self.go(ex)
        self.assertEqual(ex.calls, 2)
        os.makedirs(self.project.headless_suites)
        with open(os.path.join(self.project.headless_suites, "fixture_data.lua"), "w") as f:
            f.write("return {}")
        self.go(ex)
        self.assertEqual(ex.calls, 3)
        binary = os.path.join(self.tmp.name, "server")
        script(binary, "echo 1\n")
        self.go(ex, env={"PATH": "/usr/bin:/bin", "LUANTI_BIN": binary})
        self.assertEqual(ex.calls, 4)
        script(binary, "echo 'Luanti 5.17.0 (Linux)'\n")
        res = self.go(ex, env={"PATH": "/usr/bin:/bin", "LUANTI_BIN": binary})
        self.assertIn("(engine 5.17.0)", df.report_line(res))

    def test_build_failure_has_no_world_and_is_cached(self):
        ex = FakeFixtureExec(status=1, text="build: failed\n", world=False)
        res = self.go(ex)
        self.assertEqual((res["outcome"], res["world"], res["build"]), ("unsupported", "", "failed"))
        self.assertTrue(res["reason"].startswith("build failed"), res["reason"])
        self.assertTrue(self.go(ex)["cached"])

    def test_verify_failure_keeps_the_world_and_lists_mismatches(self):
        ex = FakeFixtureExec(status=1, text="build: ok\nverify: failed\n",
                             verify={"mismatches": ["node m:a at 1,2,3: want m:b, got air"]})
        res = self.go(ex)
        self.assertEqual(res["outcome"], "unsupported")
        self.assertTrue(res["world"])
        self.assertEqual(res["mismatches"], ["node m:a: want m:b, got air"])

    def test_tool_errors_are_not_cached(self):
        ex = FakeFixtureExec(status=70, text="fixture.sh: tool error: x\n", world=False)
        self.go(ex)
        res = self.go(ex)
        self.assertEqual(ex.calls, 2)
        self.assertTrue(os.path.isfile(res["log"]))


class ObservedTest(unittest.TestCase):
    def test_positions_and_counts_are_dropped(self):
        got = df.observed({"results": {"gaps": ["hologram: self_removed (x)"], "skipped_items": ["m:i"],
                                       "construct_errors": ["m:n: boom at 1"]}},
                          {"results": {"drifts": ["node m:a at -1,2,3: now m:b", "entity m:e: gap 1 -> 0"],
                                       "mismatches": None}})
        self.assertEqual(got, {"gaps": ["hologram: self_removed", "construct error: m:n"],
                               "drifts": ["entity m:e: count differs", "node m:a: now m:b"],
                               "mismatches": ["item not stored: m:i"]})

    def test_compare_lists_new_and_lost(self):
        rec = {"outcome": "ok", "drifts": ["a"]}
        self.assertEqual(df.compare(rec, {"outcome": "ok", "drifts": ["a"]}), [])
        self.assertEqual(df.compare(rec, {"outcome": "unsupported", "drifts": ["b"]}),
                         ["outcome: recorded ok, got unsupported", "drifts: new b", "drifts: no longer a"])

    def test_worst_exit(self):
        self.assertEqual(df.worst([0, 1, 2]), 2)
        self.assertEqual(df.worst([0, 0]), 0)


class AllTagsTest(Base):
    def main(self, argv, ex, tags=("v1",), unparsed=()):
        out = io.StringIO()
        with mock.patch.object(df.releases, "release_tags", return_value=(list(tags), list(unparsed))), \
                contextlib.redirect_stdout(out):
            rc = df.main(argv + ["--cache", self.cache], game_repo=self.game_repo, git_fn=FakeGit(refs=("v1", "v2", "HEAD")),
                         exec_fn=ex, env={"PATH": "/usr/bin"}, project=self.project, run_fn=self.fake_run())
        return rc, out.getvalue()

    def test_every_tag_and_unparsed_are_reported(self):
        report = os.path.join(self.tmp.name, "r.json")
        rc, out = self.main(["--all-tags", "--json", report], FakeFixtureExec(), ("v1", "v2"), ("odd",))
        self.assertEqual(rc, 0, out)
        self.assertIn("not version tags (ignored): odd", out)
        self.assertIn("2 refs: 2 ok, 0 not ok; no world: none", out)
        with open(report) as f:
            data = json.load(f)
        self.assertEqual([r["ref"] for r in data["results"]], ["v1", "v2"])
        self.assertEqual(data["unparsed"], ["odd"])

    def test_budget_reports_the_refs_left(self):
        ex = FakeFixtureExec()
        rc, out = self.main(["--all-tags", "--budget", "0"], ex, ("v1", "v2"))
        self.assertEqual((rc, ex.calls), (1, 0))
        self.assertIn("left by --budget (run again): v1, v2", out)

    def test_record_then_differences_fail(self):
        ex = FakeFixtureExec(verify={"drifts": ["d"]})
        self.assertEqual(self.main(["v1", "--record"], ex)[0], 0)
        with open(df.expected_path(self.project)) as f:
            self.assertEqual(json.load(f)["v1"]["drifts"], ["d"])
        rc, out = self.main(["v1", "--rebuild"], FakeFixtureExec(verify={"drifts": []}))
        self.assertEqual(rc, 1)
        self.assertIn("differs from record: drifts: no longer d", out)


class OutcomeTest(Base):
    def test_exit_codes(self):
        for status, outcome in ((0, "ok"), (1, "unsupported"), (2, "unbootable")):
            res = self.go(FakeFixtureExec(status=status, text="fixture.sh: no server\n"), rebuild=True)
            self.assertEqual((res["outcome"], res["exit"]), (outcome, dr.EXIT[outcome]))

    def test_missing_data_and_tool_error_exits(self):
        for status, outcome in ((3, "missing_data"), (70, "error")):
            res = self.go(FakeFixtureExec(status=status, text="== build\nfixture.sh: it says why\n"))
            self.assertEqual((res["outcome"], res["exit"]), (outcome, dr.EXIT[outcome]))
            self.assertEqual(res["reason"], "fixture.sh: it says why")

    def test_unknown_ref_makes_no_worktree(self):
        git = FakeGit()
        with self.assertRaisesRegex(dr.UsageError, "unknown ref: nope .*git branch -a"):
            self.go(FakeFixtureExec(), git, ref="nope")
        self.assertEqual([c[0] for c in git.calls], ["show-ref", "rev-parse"])

    def test_checkout_failure_is_tool_error(self):
        ex = FakeFixtureExec()
        res = self.go(ex, FakeGit(add_rc=128))
        self.assertEqual((res["outcome"], res["exit"]), ("error", dr.EXIT["error"]))
        self.assertIsNone(ex.cmd)

    def test_runner_timeout_is_tool_error(self):
        res = self.go(FakeFixtureExec(raises=subprocess.TimeoutExpired("x", 1)))
        self.assertEqual(res["outcome"], "error")
        self.assertIn("exceeded", res["reason"])

    def test_worktree_and_temp_dirs_removed_also_on_interrupt(self):
        git = FakeGit()
        ex = FakeFixtureExec(raises=KeyboardInterrupt)
        with self.assertRaises(KeyboardInterrupt):
            self.go(ex, git)
        self.assertFalse(os.path.exists(ex.env["TMPDIR"]))
        self.assertEqual(git.verbs()[-2:], ["worktree remove", "worktree prune"])
        self.assertEqual(os.listdir(os.path.join(self.cache, "fixtures")), [])

    def test_fixture_sh_gets_tag_game_and_cwd(self):
        ex = FakeFixtureExec()
        res = self.go(ex)
        self.assertEqual(ex.cmd[0], df.FIXTURE_SH)
        self.assertEqual(ex.cmd[1], "v1")
        self.assertEqual(ex.cwd, os.path.abspath(self.game_repo))
        self.assertTrue(os.path.isfile(res["log"]))


class InterruptTest(Base):
    """Real SIGINT through main(), with SIGINT inherited as ignored (`cmd &`)."""

    def interrupted_main(self, **kw):
        git = FakeGit()
        err = io.StringIO()
        old = signal.signal(signal.SIGINT, signal.SIG_IGN)
        kw.setdefault("run_fn", self.fake_run())
        try:
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                rc = df.main(["--cache", self.cache, "v1"], game_repo=self.game_repo, git_fn=git,
                             env={"PATH": os.environ["PATH"]}, project=self.project, **kw)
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
        seen = {}

        def run_fn(game_repo, ref, suite, extra, timeout, out_dir, **kw):
            seen["work"] = os.path.dirname(out_dir)
            self.interrupt()

        git = self.interrupted_main(run_fn=run_fn)
        self.assertFalse(os.path.exists(seen["work"]))
        self.assertNotIn("worktree add", git.verbs())

    def test_during_fixture_sh_removes_the_worktree(self):
        seen = {}

        def exec_fn(cmd, env, cwd, timeout, out_path):
            seen["base"] = env["TMPDIR"]
            self.interrupt()

        git = self.interrupted_main(exec_fn=exec_fn)
        self.assertFalse(os.path.exists(seen["base"]))
        self.assertEqual(git.verbs()[-2:], ["worktree remove", "worktree prune"])

    def test_kills_the_real_fixture_process_tree(self):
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
        result = json.dumps({"suite": "fixture_build", "ok": True, "results": {}, "errors": [], "engine": "fake"})
        with open(fake, "w") as f:  # writes only the manifest and result fixture.sh requires
            f.write('#!/bin/sh\nwhile [ $# -gt 0 ]; do\n    if [ "$1" = --world ]; then\n'
                    '        : >"$2/fixture_manifest.json"\n'
                    "        printf '%%s' '%s' >\"$2/selftest_fixture_build.json\"\n"
                    '    fi\n    shift\ndone\n' % result)
        os.chmod(fake, 0o755)
        _, out = self.run_sh(names, fake)
        kept = os.path.join(self.tmp.name, "out", "v1")
        self.assertTrue(os.path.isdir(kept), out)
        self.assertEqual(sorted(os.listdir(kept)), ["fixture_manifest.json", "fixture_names.json", "world.mt"])


if __name__ == "__main__":
    unittest.main()
