"""Run: python3 tests/test_devkit_run.py"""

import contextlib
import io
import json
import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
import devkit  # noqa: E402
import devkit_run as dr  # noqa: E402
import free_port  # noqa: E402
import paths  # noqa: E402


class FakeGit:
    """Records calls; `worktree add` makes a game dir, `remove` deletes it."""

    def __init__(self, refs=("v1", "HEAD"), add_rc=0):
        self.refs, self.add_rc, self.calls = set(refs), add_rc, []

    def __call__(self, game_repo, *argv):
        self.calls.append(argv)
        if argv[0] == "show-ref":
            name = argv[-1][len("refs/tags/"):]
            return (0 if name in self.refs and name != "HEAD" else 1), ""
        if argv[0] == "rev-parse":
            ref = argv[-1].split("^")[0]
            return (0, "abc123\n") if ref in self.refs else (1, "")
        if argv[:2] == ("worktree", "add"):
            if self.add_rc:
                return self.add_rc, "fatal: invalid reference\n"
            game = argv[-2]
            os.makedirs(os.path.join(game, "mods"))
            open(os.path.join(game, "game.conf"), "w").close()
        elif argv[:2] == ("worktree", "remove"):
            shutil.rmtree(argv[-1], ignore_errors=True)
        return 0, ""

    def verbs(self):
        return [" ".join(c[:2]) if c[0] == "worktree" else c[0] for c in self.calls]


class FakeExec:
    """Stands in for run.sh: writes its stdout and, optionally, a result file."""

    def __init__(self, result=None, log="", status="0", raises=None, on_call=None, files=None,
                 console="", raw=None):
        self.result, self.log, self.status, self.files = result, log, status, files or {}
        self.console, self.raw = console, raw  # raw: run.sh output when it stops before launching
        self.raises, self.on_call = raises, on_call
        self.cmd = self.env = self.base = None

    def __call__(self, cmd, env, cwd, timeout, out_path):
        self.cmd, self.env, self.timeout = cmd, env, timeout
        self.base = env["TMPDIR"]
        if self.on_call:
            self.on_call(self)
        if self.raises:
            raise self.raises
        if self.raw is not None:
            with open(out_path, "w") as f:
                f.write(self.raw)
            return int(self.status)
        world = os.path.join(self.base, "devkit_headless.X", "world")
        os.makedirs(world)
        lines = ["label: t", "run dir: " + os.path.dirname(world), "log: " + os.path.join(world, "debug.txt"),
                 "console: " + os.path.join(os.path.dirname(world), "console.txt")]
        for name, text in (("world/debug.txt", self.log), ("console.txt", self.console)):
            with open(os.path.join(os.path.dirname(world), name), "w") as f:
                f.write(text)
        for name, text in self.files.items():
            with open(os.path.join(world, name), "w") as f:
                f.write(text)
        if self.result is None:
            lines.append("result: MISSING (x)")
        else:
            path = os.path.join(world, "selftest_s.json")
            with open(path, "w") as f:
                json.dump(self.result, f)
            lines.append("result: " + path)
        lines.append("exit status: " + self.status)
        with open(out_path, "w") as f:
            f.write("\n".join(lines) + "\n")
        return int(self.status)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.game_repo = os.path.join(self.tmp.name, "repo")
        suites = os.path.join(self.game_repo, "suites")
        os.makedirs(suites)
        for name in ("census.lua", "census_defs.lua"):
            open(os.path.join(suites, name), "w").close()
        self.project = paths.Project(self.game_repo, None, {"headless_suites": "suites"})
        self.out = os.path.join(self.tmp.name, "out")

    def go(self, ex, git=None, ref="v1", suite="census", extra=(), timeout=60):
        git = git or FakeGit()
        res = dr.run(self.game_repo, ref, suite, extra, timeout, self.out, git_fn=git, exec_fn=ex,
                     env={"PATH": "/usr/bin"}, project=self.project)
        return res, git


class ParseTest(unittest.TestCase):
    def test_census_all_is_forwarded_with_or_without_separator(self):
        for argv in (["v1", "census", "all"], ["v1", "census", "--", "all"],
                     ["v1", "--", "census", "all"], ["--", "v1", "census", "all"]):
            a = dr.parse_args(argv)
            self.assertEqual((a.ref, a.suite, a.args), ("v1", "census", ["all"]), argv)

    def test_ok_with_passthrough(self):
        a = dr.parse_args(["--timeout", "30", "v1", "census", "scope=all", "y"])
        self.assertEqual((a.ref, a.suite, a.args, a.timeout), ("v1", "census", ["scope=all", "y"], 30))

    def test_dash_word_after_suite_is_rejected(self):
        for words in (["--timeout", "20"], ["--timeout=20"], ["x", "--flag"], ["-5"], ["-"],
                      ["--help"], ["--out", "d", "--", "x"]):
            with self.assertRaises(dr.UsageError, msg=words) as caught:
                dr.parse_args(["v1", "census"] + words)
            for part in (next(w for w in words if w.startswith("-")), "before REF", "after `--`"):
                self.assertIn(part, str(caught.exception), words)

    def test_double_dash_passes_the_rest(self):
        for words, want in ((["--", "--flag", "x"], ["--flag", "x"]),
                            (["a", "--", "-b"], ["a", "-b"]),
                            (["--", "--", "y"], ["--", "y"]),
                            (["--", "--timeout", "20"], ["--timeout", "20"]),
                            (["a", "--"], ["a"]),
                            (["--"], [])):
            a = dr.parse_args(["v1", "census"] + words)
            self.assertEqual((a.args, a.timeout), (want, dr.DEFAULT_TIMEOUT), words)

    def test_double_dash_before_ref_or_suite(self):
        for argv in (["--", "v1", "census", "-x"], ["v1", "--", "census", "-x"]):
            a = dr.parse_args(argv)
            self.assertEqual((a.ref, a.suite, a.args), ("v1", "census", ["-x"]), argv)

    def test_suite_defaults_to_boot(self):
        for argv, want in ((["v1"], []), (["--", "v1"], []), (["v1", "--"], []),
                           (["v1", "--", "-x", "y"], ["-x", "y"]),
                           (["v1", "--", "--timeout", "20"], ["--timeout", "20"]),
                           (["--", "v1", "-x"], ["-x"]), (["v1", "--", "--", "y"], ["--", "y"])):
            a = dr.parse_args(argv)
            self.assertEqual((a.ref, a.suite, a.args, a.timeout), ("v1", "boot", want, dr.DEFAULT_TIMEOUT), argv)

    def test_option_after_ref_is_not_a_suite(self):
        for words in (["--verbose"], ["-x"], ["-1"], ["-"], ["--help"], ["--timeout", "20"],
                      ["--timeout=20", "census"], ["--out", "d", "--", "x"]):
            with self.assertRaises(dr.UsageError, msg=words) as caught:
                dr.parse_args(["v1"] + words)
            self.assertIn("%s after REF" % words[0], str(caught.exception), words)

    def test_empty_suite_is_not_defaulted(self):
        with self.assertRaisesRegex(dr.UsageError, "bad suite name"):
            dr.parse_args(["v1", ""])

    def test_default_suite_exists(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIn(dr.DEFAULT_SUITE, dr.suite_dirs(dr.paths.load(game_repo=tmp)))

    def test_missing_ref(self):
        for argv, msg in (([], "REF"), (["--timeout", "20"], "REF"), (["--"], "REF")):
            with self.assertRaisesRegex(dr.UsageError, msg):
                dr.parse_args(argv)

    def test_bad_values(self):
        for argv in (["-x", "census"], ["v1", "bad-suite"], ["--timeout", "5", "v1", "s"],
                     ["--timeout", "999", "v1", "s"], ["v1", "s", "a\nb"],
                     ["v1", "s", "--", "a\nb"]):
            with self.assertRaises(dr.UsageError, msg=argv):
                dr.parse_args(argv)

    def test_timeout_range_and_default(self):
        self.assertEqual(dr.parse_args(["v1"]).timeout, 200)
        for good in ("10", "270"):
            self.assertEqual(dr.parse_args(["--timeout", good, "v1"]).timeout, int(good))
        for bad in ("9", "271"):
            with self.assertRaisesRegex(dr.UsageError, "10..270", msg=bad):
                dr.parse_args(["--timeout", bad, "v1"])

    def test_exit_codes_distinct(self):
        self.assertEqual(len(set(dr.EXIT.values())), len(dr.EXIT))

    def test_main_usage_exit(self):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(dr.main([]), dr.EXIT["usage"])
            self.assertEqual(devkit.main([]), dr.EXIT["usage"])
            self.assertEqual(devkit.main(["run"]), dr.EXIT["usage"])


class HelpTest(unittest.TestCase):
    def call(self, fn, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = fn(argv)
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue(), err.getvalue()

    def test_subcommands_print_help_and_exit_0(self):
        for words, option in ((["run"], "--keep-world"), (["fixture"], "--all-tags"),
                              (["suites"], "needed inputs"),
                              (["remove"], "--luanti-root"), (["update"], "--luanti-root")):
            for flag in ("-h", "--help"):
                rc, out, err = self.call(devkit.main, words + [flag])
                self.assertEqual((rc, err), (0, ""), words)
                self.assertIn("usage: devkit " + words[0], out)
                self.assertIn(option, out)

    def test_devkit_help_matches_bare_usage(self):
        rc, out, bare = self.call(devkit.main, [])
        self.assertEqual((rc, out), (64, ""))
        self.assertIn("\nCommands:\n", bare)
        for flag in ("-h", "--help"):
            self.assertEqual(self.call(devkit.main, [flag]), (0, bare, ""))

    def test_help_after_suite_is_a_usage_error(self):
        rc, out, err = self.call(devkit.main, ["run", "v1", "census", "--help"])
        self.assertEqual((rc, out), (dr.EXIT["usage"], ""))
        self.assertIn("--help after SUITE", err)
        self.assertEqual(dr.parse_args(["v1", "census", "--", "--help"]).args, ["--help"])


class UsageTest(Base):
    def test_unknown_suite_makes_no_worktree(self):
        git = FakeGit()
        with self.assertRaisesRegex(dr.UsageError, "unknown suite: nope"):
            self.go(FakeExec(), git, suite="nope")
        self.assertEqual(git.calls, [])

    def test_unknown_ref_makes_no_worktree(self):
        git = FakeGit()
        with self.assertRaisesRegex(dr.UsageError, "unknown ref"):
            self.go(FakeExec(), git, ref="zzz")
        self.assertEqual(git.verbs(), ["rev-parse"])

    def test_unknown_ref_hint_text(self):
        self.assertEqual(dr.unknown_ref_text("zzz"),
                         "unknown ref: zzz (see `git tag` / `git branch -a`)")
        with self.assertRaisesRegex(dr.UsageError, r"zzz \(see `git tag` / `git branch -a`\)"):
            self.go(FakeExec(), FakeGit(), ref="zzz")

    def test_guide_documents_unknown_ref_hint(self):
        guide = os.path.join(TOOLS, "docs", "OUTCOMES.md")
        with open(guide, encoding="utf-8") as f:
            row = [ln for ln in f if ln.startswith("| 64 |")][0]
        for cmd in ("git tag", "git branch -a"):
            self.assertIn(cmd, row)
            self.assertIn(cmd, dr.UNKNOWN_REF_HINT)

    def test_suite_listing_has_generic_and_project(self):
        names = dr.suite_dirs(self.project)
        for n in ("boot", "census", "devkit_probe"):
            self.assertIn(n, names)
        self.assertNotIn("census_defs", names)


class OutcomeTest(Base):
    def check(self, ex, outcome, kind=None, **kw):
        res, _ = self.go(ex, **kw)
        self.assertEqual(res["outcome"], outcome, res)
        if kind is not None:
            self.assertEqual(res["kind"], kind)
        self.assertEqual(res["exit"], dr.EXIT[outcome])
        return res

    def test_ok(self):
        res = self.check(FakeExec({"ok": True}), "ok")
        self.assertIn("verified headless", dr.format_line("v1", "census", res))

    def test_unsupported_devkit(self):
        res = self.check(FakeExec({"ok": False, "errors": ["devkit: node_grid.lua failed"]}), "unsupported", "devkit")
        self.assertIn("node_grid", res["reason"])

    def test_unsupported_checks(self):
        self.check(FakeExec({"ok": False, "results": {"checks": {"a": False}}}), "unsupported", "checks")

    def test_missing_data(self):
        self.check(FakeExec({"ok": False, "errors": ["missing data: no dump"]}), "missing_data", "missing_data")

    def test_unbootable_crash(self):
        self.check(FakeExec(None, log="ERROR[Main]: boom"), "unbootable", "crash")

    def test_unbootable_hang(self):
        self.check(FakeExec(None, status="124"), "unbootable", "hang")

    def test_missing_deps(self):
        log = "unsatisfied dependencies\n - m is missing: pipeworks"
        self.check(FakeExec(None, log=log), "missing_deps", "missing_deps")

    def test_tool_error_marker_is_error_exit_70(self):
        raw = "run.sh: tool error: server does not start: /bin/false\n"
        res = self.check(FakeExec(raw=raw, status="2"), "error", "tool")
        self.assertEqual(res["exit"], 70)
        self.assertIn("server does not start", res["reason"])
        self.assertIn("error [tool]", dr.format_line("v1", "census", res))
        self.assertNotIn("verified headless", dr.format_line("v1", "census", res))

    def test_unmarked_setup_failure_is_still_unbootable(self):
        self.check(FakeExec(raw="run.sh: bad suite name: x\n", status="2"), "unbootable", "setup")

    def test_bind_failure_is_error_exit_70(self):
        line = "t: ERROR[Main]: SocketException: Failed to bind socket"
        for kw in ({"log": line}, {"console": line}):
            res = self.check(FakeExec(None, status="1", **kw), "error", "bind")
            self.assertEqual(res["exit"], 70)

    def test_error_outcome_json_and_logs_are_kept(self):
        line = "t: ERROR[Main]: SocketException: Failed to bind socket"
        self.go(FakeExec(None, status="1", log=line))
        with open(os.path.join(self.out, "v1.census.outcome.json")) as f:
            data = json.load(f)
        self.assertEqual((data["outcome"], data["kind"], data["exit"]), ("error", "bind", 70))
        self.assertTrue(os.path.isfile(os.path.join(self.out, "v1.census.log.txt")))

    def test_final_outcome_maps_error_through(self):
        self.assertEqual(dr.final_outcome({"outcome": "error", "kind": "tool"}), ("error", "tool"))
        self.assertEqual(dr.final_outcome({"outcome": "unbootable", "kind": "crash"}), ("unbootable", "crash"))

    def test_checkout_failure_is_tool_error(self):
        ex = FakeExec({"ok": True})
        res, git = self.go(ex, FakeGit(add_rc=128))
        self.assertEqual((res["outcome"], res["exit"]), ("error", dr.EXIT["error"]))
        self.assertIsNone(ex.cmd)
        self.assertIn("cannot check out", res["reason"])
        self.assertIn("worktree prune", git.verbs())

    def test_outcome_files_copied(self):
        res, _ = self.go(FakeExec({"ok": True}))
        for suffix in ("result.json", "log.txt", "console.txt", "run.txt", "outcome.json"):
            self.assertTrue(os.path.isfile(os.path.join(self.out, "v1.census." + suffix)), suffix)
        with open(os.path.join(self.out, "v1.census.outcome.json")) as f:
            self.assertEqual(json.load(f)["outcome"], "ok")

    def saved(self):
        with open(os.path.join(self.out, "v1.census.outcome.json")) as f:
            return json.load(f)

    def engine_run(self, result):
        ex = FakeExec(result, status="1" if result is None else "0")

        def with_engine(cmd, env, cwd, timeout, out_path):
            ex(cmd, env, cwd, timeout, out_path)
            with open(out_path) as f:
                text = f.read()
            with open(out_path, "w") as f:
                f.write("engine: 5.18.0\n" + text)

        res, _ = self.go(with_engine)
        self.assertEqual(self.saved()["engine"], "5.18.0")
        self.assertIn("(engine 5.18.0)", dr.format_line("v1", "census", res))
        return res

    def test_engine_with_result_json(self):
        self.assertEqual(self.engine_run({"ok": True, "engine": "5.18.0"})["outcome"], "ok")

    def test_engine_without_result_json(self):
        self.assertEqual(self.engine_run(None)["outcome"], "unbootable")

    def test_engine_when_the_runner_does_not_finish(self):
        def stop(error):
            def run(cmd, env, cwd, timeout, out_path):
                with open(out_path, "w") as f:
                    f.write("engine: 5.18.0\n")
                raise error
            return run

        self.go(stop(subprocess.TimeoutExpired("run.sh", 1)))
        self.assertEqual(self.saved()["engine"], "5.18.0")
        with self.assertRaises(KeyboardInterrupt):
            self.go(stop(KeyboardInterrupt()))
        self.assertEqual((self.saved()["outcome"], self.saved()["engine"]), ("interrupted", "5.18.0"))

    def test_engine_is_unknown_when_the_runner_never_ran(self):
        res, _ = self.go(FakeExec({"ok": True}), FakeGit(add_rc=128))
        self.assertEqual(self.saved()["engine"], "unknown")
        self.assertIn("(engine unknown)", dr.format_line("v1", "census", res))

    def test_outcome_json_omits_empty_kind_and_reason(self):
        res, _ = self.go(FakeExec({"ok": True}))
        self.assertNotIn("kind", self.saved())
        self.assertNotIn("reason", self.saved())
        self.assertEqual((res["kind"], res["reason"]), ("", ""))  # devkit_fixture indexes these

    def test_outcome_json_keeps_set_kind_and_reason(self):
        self.go(FakeExec({"ok": False}))
        self.assertEqual(self.saved()["kind"], "checks")
        self.assertTrue(self.saved()["reason"])

    def test_outcome_json_omits_only_the_empty_field(self):
        self.go(FakeExec({"ok": True}), FakeGit(add_rc=128))
        self.assertNotIn("kind", self.saved())
        self.assertIn("cannot check out", self.saved()["reason"])


class UncommittedTest(unittest.TestCase):
    def check(self, head, status, commit="abc"):
        def git_fn(repo, *argv):
            return (0, head + "\n") if argv[0] == "rev-parse" else (0, status)
        return dr.has_uncommitted("/g", commit, git_fn)

    def test_only_the_checked_out_commit_with_changes(self):
        self.assertTrue(self.check("abc", " M f\n"))
        self.assertTrue(self.check("abc", "?? new\n"))
        self.assertFalse(self.check("abc", ""))
        self.assertFalse(self.check("abc", "warning: x\n"))
        self.assertFalse(self.check("def", " M f\n"))


class RunTxtTest(Base):
    def lines(self):
        with open(os.path.join(self.out, "v1.census.run.txt"), encoding="utf-8") as f:
            return dict(ln.split(": ", 1) for ln in f.read().splitlines())

    def test_paths_point_at_the_copies(self):
        self.go(FakeExec(result={"ok": True, "errors": []}))
        got = self.lines()
        for key, suffix in (("result", "result.json"), ("log", "log.txt"), ("console", "console.txt")):
            self.assertEqual(got[key], os.path.join(self.out, "v1.census." + suffix))
            self.assertTrue(os.path.isfile(got[key]))
        self.assertEqual(got["exit status"], "0")

    def test_missing_result_has_no_path(self):
        self.go(FakeExec(status="1"))
        self.assertEqual(self.lines()["result"], "MISSING")

    def test_uncopied_file_lines_are_dropped(self):
        os.makedirs(self.out)
        src = os.path.join(self.tmp.name, "run.txt")
        with open(src, "w", encoding="utf-8") as f:
            f.write("label: t\nlog: /gone/debug.txt\nexit status: 1\n")
        dr.write_run_txt(src, self.out, "v1.census", [])
        self.assertEqual(self.lines(), {"label": "t", "exit status": "1"})


class StaleOutputTest(Base):
    def seed(self):
        self.go(FakeExec({"ok": True}, files={"registry_x.json": "{}"}))
        for name in ("v1.census.result.json", "v1.census.files"):
            self.assertTrue(os.path.exists(os.path.join(self.out, name)), name)

    def left(self):
        return sorted(os.listdir(self.out))

    def test_crash_drops_old_result_and_files(self):
        self.seed()
        self.go(FakeExec(None, status="1"))
        self.assertEqual(self.left(), ["v1.census." + s for s in
                                       ("console.txt", "log.txt", "outcome.json", "run.txt")])

    def test_runner_timeout_drops_everything_old(self):
        self.seed()
        self.go(FakeExec(raises=subprocess.TimeoutExpired("run.sh", 1)))
        self.assertEqual(self.left(), ["v1.census.outcome.json"])

    def test_other_runs_are_kept(self):
        os.makedirs(self.out)
        others = ["v1.census2.result.json", "v1.census.extra.result.json", "v2.census.result.json"]
        for name in others:
            open(os.path.join(self.out, name), "w").close()
        self.go(FakeExec({"ok": True}))
        self.assertLessEqual(set(others), set(self.left()))


class DefaultOutDirTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        patch = mock.patch.object(tempfile, "gettempdir", return_value="/t")
        patch.start()
        self.addCleanup(patch.stop)

    def game(self, folder, conf=None):
        path = os.path.join(self.tmp, folder)
        os.makedirs(path)
        if conf is not None:
            with open(os.path.join(path, "game.conf"), "w") as f:
                f.write(conf)
        return path

    def test_each_game_gets_its_own_folder(self):
        for folder, conf, want in (("a", "name = alpha\n", "alpha"), ("b", "name = beta\n", "beta"),
                                   ("no conf", None, "no_conf"), ("c", "name = ..\n", "_"),
                                   ("d", "name = x/y\n", "x_y")):
            with self.subTest(folder=folder):
                self.assertEqual(dr.default_out_dir(self.game(folder, conf)), os.path.join("/t", "devkit_out", want))


class RunShMarkerTest(unittest.TestCase):
    """The real run.sh, stopped before it can launch anything."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.game = os.path.join(self.tmp.name, "game")
        os.makedirs(os.path.join(self.game, "mods"))
        open(os.path.join(self.game, "game.conf"), "w").close()
        # /bin/false is not portable: macOS has it in /usr/bin.
        self.broken = os.path.join(self.tmp.name, "broken_server")
        script(self.broken, "exit 1\n")

    def run_sh(self, *args, binary=None):
        env = dict(os.environ, TMPDIR=self.tmp.name)
        env.pop("LUANTI_BIN", None)
        if binary:
            env["LUANTI_BIN"] = binary
        p = subprocess.run([os.path.join(TOOLS, "headless", "run.sh"), "--bare", *args], env=env,
                           capture_output=True, text=True, timeout=60)
        return p.returncode, p.stdout + p.stderr

    def test_missing_binary_prints_the_marker(self):
        rc, out = self.run_sh(self.game, "-", "boot", "20", binary=os.path.join(self.tmp.name, "nope"))
        self.assertEqual(rc, 2)
        self.assertIn("run.sh: tool error: Luanti server binary missing", out)
        self.assertEqual(ro_classify(out)["outcome"], "error")

    def test_unstartable_binary_prints_the_marker(self):
        rc, out = self.run_sh(self.game, "-", "boot", "20", binary=self.broken)
        self.assertEqual(rc, 2)
        self.assertIn("run.sh: tool error: server does not start: " + self.broken, out)
        self.assertEqual(ro_classify(out)["kind"], "tool")

    def test_engine_is_reported_even_when_the_run_is_refused(self):
        fake = os.path.join(self.tmp.name, "server")
        script(fake, "echo 'Luanti 5.17.0 (Linux)'\necho 'Using LuaJIT 2'\n")
        for args in ((self.game, "-", "no_such_suite"), (self.tmp.name,), ("--nope",)):
            rc, out = self.run_sh(*args, binary=fake)
            self.assertEqual(rc, 2)
            row = ro_classify(out)
            self.assertEqual((row["kind"], row["engine"]), ("setup", "5.17.0"), out)
        rc, out = self.run_sh(self.game, "-", "boot", "20", binary=self.broken)
        self.assertEqual(ro_classify(out)["engine"], "unknown")

    def test_frozen_release_world_warns(self):
        fake = os.path.join(self.tmp.name, "server")
        script(fake, "exit 0\n")
        world = os.path.join(self.tmp.name, "world")
        os.makedirs(os.path.join(world, "worldmods", "showcase"))
        for name in ("world.mt", os.path.join("worldmods", "showcase", "freeze.lua")):
            open(os.path.join(world, name), "w").close()
        db = sqlite3.connect(os.path.join(world, "mod_storage.sqlite"))
        self.addCleanup(db.close)
        db.execute("create table entries (modname text, key blob, value blob)")
        db.execute("insert into entries values ('showcase', ?, ?)", (b"frozen", b"1"))
        db.commit()
        for value, frozen in ((b"1", True), (b"0", False)):
            db.execute("update entries set value = ?", (value,))
            db.commit()
            _, out = self.run_sh(self.game, world, "boot", "20", binary=fake)
            self.assertEqual("warning: this world is frozen" in out, frozen, out)

    def test_bad_arguments_print_no_marker(self):
        rc, out = self.run_sh(self.game, "-", "no_such_suite", "20", binary=self.broken)
        self.assertEqual(rc, 2)
        self.assertNotIn("tool error", out)
        self.assertEqual(ro_classify(out)["kind"], "setup")


def ro_classify(text):
    return dr.run_outcome.classify_run(text)


class CleanupTest(Base):
    def assert_clean(self, ex, git):
        self.assertFalse(os.path.exists(ex.base), "temp dir leaked")
        verbs = git.verbs()
        self.assertIn("worktree add", verbs)
        self.assertLess(verbs.index("worktree add"), verbs.index("worktree remove"))
        self.assertEqual(verbs[-1], "worktree prune")

    def test_success(self):
        ex, git = FakeExec({"ok": True}), FakeGit()
        self.go(ex, git)
        self.assert_clean(ex, git)

    def test_runner_timeout(self):
        ex, git = FakeExec(raises=subprocess.TimeoutExpired("run.sh", 1)), FakeGit()
        res, _ = self.go(ex, git)
        self.assertEqual(res["outcome"], "error")
        self.assertIn("runner exceeded", res["reason"])
        self.assert_clean(ex, git)

    def test_unexpected_exception(self):
        ex, git = FakeExec(raises=RuntimeError("boom")), FakeGit()
        with self.assertRaises(RuntimeError):
            self.go(ex, git)
        self.assert_clean(ex, git)

    def test_interrupt(self):
        ex, git = FakeExec(raises=KeyboardInterrupt()), FakeGit()
        with self.assertRaises(KeyboardInterrupt):
            self.go(ex, git)
        self.assert_clean(ex, git)
        with open(os.path.join(self.out, "v1.census.outcome.json")) as f:
            self.assertEqual(json.load(f)["outcome"], "interrupted")

    def test_main_interrupt_exit(self):
        ex, git = FakeExec(raises=KeyboardInterrupt()), FakeGit()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc = dr.main(["--out", self.out, "v1", "census"], game_repo=self.game_repo, git_fn=git,
                         exec_fn=ex, env={}, project=self.project)
        self.assertEqual(rc, dr.EXIT["interrupted"])
        self.assert_clean(ex, git)

    def test_main_real_sigint_with_inherited_ignore(self):
        ex, git = FakeExec({"ok": True}), FakeGit()
        def runner(cmd, env, cwd, timeout, out):
            ex.base = env["TMPDIR"]
            os.kill(os.getpid(), signal.SIGINT)
            time.sleep(2)  # the handler raises before this ends
        old = signal.signal(signal.SIGINT, signal.SIG_IGN)
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                rc = dr.main(["--out", self.out, "v1", "census"], game_repo=self.game_repo, git_fn=git,
                             exec_fn=runner, env={}, project=self.project)
            self.assertEqual(signal.getsignal(signal.SIGINT), signal.SIG_IGN)
        finally:
            signal.signal(signal.SIGINT, old)
        self.assertEqual(rc, dr.EXIT["interrupted"])
        self.assert_clean(ex, git)


class SweepStaleTest(unittest.TestCase):
    """Real git: a run killed outright leaves a worktree that the next run drops."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        for argv in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit",
                                      "-qm", "x", "--allow-empty"]):
            self.assertEqual(dr.git(self.repo, *argv)[0], 0)

    def add(self, name, pid):
        base = os.path.join(self.tmp, name)
        os.makedirs(base)
        if pid is not None:
            with open(os.path.join(base, dr.OWNER_FILE), "w") as f:
                f.write("%d\n" % pid)
        game = os.path.join(base, "game")
        self.assertEqual(dr.git(self.repo, "worktree", "add", "-q", "--detach", game)[0], 0)
        return game

    def test_sweeps_the_games_layout(self):
        child = subprocess.Popen([sys.executable, "-c", ""])
        child.wait()
        base = os.path.join(self.tmp, "devkit_run.new")
        os.makedirs(base)
        with open(os.path.join(base, dr.OWNER_FILE), "w") as f:
            f.write("%d\n" % child.pid)
        game = dr.checkout_path(base)
        self.assertEqual(dr.git(self.repo, "worktree", "add", "-q", "--detach", game)[0], 0)
        self.assertEqual([os.path.realpath(p) for p in dr.sweep_stale(self.repo)], [os.path.realpath(game)])
        self.assertFalse(os.path.exists(base))

    def test_only_dead_owners_are_swept(self):
        child = subprocess.Popen([sys.executable, "-c", ""])
        child.wait()
        dead = self.add("devkit_run.dead", child.pid)
        live = self.add("devkit_run.live", os.getpid())
        unmarked = self.add("devkit_run.unmarked", None)
        other = self.add("mine", child.pid)
        removed = dr.sweep_stale(self.repo)
        self.assertEqual([os.path.realpath(p) for p in removed], [os.path.realpath(dead)])
        self.assertFalse(os.path.exists(os.path.dirname(dead)))
        for kept in (live, unmarked, other):
            self.assertTrue(os.path.isdir(kept), kept)

    @unittest.skipUnless(hasattr(signal, "SIGHUP"), "no SIGHUP")
    def test_hangup_is_handled_unless_ignored(self):
        old = signal.signal(signal.SIGHUP, signal.SIG_DFL)
        self.addCleanup(signal.signal, signal.SIGHUP, old)
        restore = dr.install_handlers()
        self.assertEqual(signal.getsignal(signal.SIGHUP), dr._term)
        restore()
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        restore = dr.install_handlers()
        self.assertEqual(signal.getsignal(signal.SIGHUP), signal.SIG_IGN)
        restore()


class InjectionTest(Base):
    def test_runner_warnings_reach_the_result(self):
        ex = FakeExec(raw="run.sh: warning: this world is frozen\n")
        res, _ = self.go(ex)
        self.assertEqual(res["warnings"], ["warning: this world is frozen"])

    def test_passthrough_args_and_conf(self):
        ex = FakeExec({"ok": True})
        ex.env = None
        res = dr.run(self.game_repo, "v1", "census", ["a", "--b", "c"], 60, self.out, git_fn=FakeGit(), exec_fn=ex,
                     env={"DEVKIT_HEADLESS_CONF": "x = 1"}, project=self.project)
        self.assertEqual(res["outcome"], "ok")
        self.assertEqual(ex.env["DEVKIT_HEADLESS_CONF"].splitlines(), ["x = 1", "devkit_selftest_args = a --b c"])
        self.assertEqual(ex.cmd[-4:], [dr.checkout_path(ex.base), "-", "census", "60"])
        self.assertEqual(ex.timeout, 60 + dr.RUNNER_SLACK)

    def test_no_args_no_conf(self):
        ex = FakeExec({"ok": True})
        self.go(ex)
        self.assertNotIn("DEVKIT_HEADLESS_CONF", ex.env)
        self.assertNotIn("--suites-dir", ex.cmd)

    def test_devkit_suite_merged_with_project_suites(self):
        seen = {}

        def look(ex):
            d = ex.cmd[ex.cmd.index("--suites-dir") + 1]
            seen["files"] = set(os.listdir(d))

        self.go(FakeExec({"ok": True}, on_call=look), suite="devkit_probe")
        self.assertTrue({"census.lua", "devkit_probe.lua", "node_grid.lua"} <= seen["files"])


# Start a child in its own session, as macOS has no setsid command.
REGROUP = """import subprocess, sys
p = subprocess.Popen(["sleep", "60"], start_new_session=True)
with open(sys.argv[1], "w") as f:
    f.write(str(p.pid))
p.wait()
"""


class RealRunnerTest(unittest.TestCase):
    """Real processes: the tree dies even when a child leaves the process group."""

    def _alive(self, pid):
        # Ask ps, not /proc: without /proc every pid would look dead.
        stat = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)],
                              capture_output=True, text=True).stdout.strip()
        return bool(stat) and not stat.startswith("Z")  # zombies are dead

    def test_alive_sees_a_live_process(self):
        self.assertTrue(self._alive(os.getpid()))

    def test_timeout_kills_regrouped_child(self):
        with tempfile.TemporaryDirectory() as d:
            pidf = os.path.join(d, "pid")
            cmd = [sys.executable, "-c", REGROUP, pidf]
            with self.assertRaises(subprocess.TimeoutExpired):
                dr.exec_runner(cmd, dict(os.environ), d, 2, os.path.join(d, "out"))
            with open(pidf) as f:
                pid = int(f.read())
            time.sleep(0.3)
            self.assertFalse(self._alive(pid), "child leaked")

    def test_interrupt_kills_tree(self):
        with tempfile.TemporaryDirectory() as d:
            pidf = os.path.join(d, "pid")
            cmd = ["sh", "-c", "timeout 60 sh -c 'echo $$ > %s; sleep 60' & wait" % pidf]
            def boom(signum, frame):
                raise KeyboardInterrupt
            old = signal.signal(signal.SIGALRM, boom)
            signal.alarm(1)
            try:
                with self.assertRaises(KeyboardInterrupt):
                    dr.exec_runner(cmd, dict(os.environ), d, 30, os.path.join(d, "out"))
            finally:
                signal.alarm(0)
                signal.signal(signal.SIGALRM, old)
            with open(pidf) as f:
                pid = int(f.read())
            time.sleep(0.3)
            self.assertFalse(self._alive(pid), "child leaked")



class SignalHandlerTest(unittest.TestCase):
    def test_installs_sigint_and_sigterm_and_restores(self):
        sigs = (signal.SIGINT, signal.SIGTERM)
        before = [signal.getsignal(s) for s in sigs]
        restore = dr.install_handlers()
        try:
            for s in sigs:
                self.assertIs(signal.getsignal(s), dr._term)
        finally:
            restore()
        self.assertEqual([signal.getsignal(s) for s in sigs], before)

    def test_replaces_inherited_sig_ign(self):
        old = signal.signal(signal.SIGINT, signal.SIG_IGN)
        try:
            restore = dr.install_handlers()
            self.assertIs(signal.getsignal(signal.SIGINT), dr._term)
            restore()
            self.assertEqual(signal.getsignal(signal.SIGINT), signal.SIG_IGN)
        finally:
            signal.signal(signal.SIGINT, old)


def script(path, body):
    with open(path, "w", encoding="utf-8") as f:
        f.write("#!/bin/sh\n" + body)
    os.chmod(path, 0o755)


class NoProcTest(unittest.TestCase):
    """Without /proc (macOS) the process tree comes from `ps`."""

    def with_ps(self, body):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        if body is not None:
            script(os.path.join(d.name, "ps"), body)
        for patch in (mock.patch.object(dr, "PROC", os.path.join(d.name, "noproc")),
                      mock.patch.dict(os.environ, {"PATH": d.name})):
            patch.start()
            self.addCleanup(patch.stop)

    def test_descendants_from_ps(self):
        self.with_ps("[ \"$*\" = '-A -o pid=,ppid=' ] || exit 1\n"
                     "printf '  10     1\\n  11    10\\n  12    11\\n  13     1\\njunk\\n'\n")
        self.assertEqual(sorted(dr.descendants(10)), [10, 11, 12])

    def test_missing_or_failing_ps_keeps_the_game_repo(self):
        for body in (None, "exit 1\n"):
            self.with_ps(body)
            self.assertEqual(dr.descendants(10), [10])


class BinaryModeTest(unittest.TestCase):
    """run.sh with a fake binary: client builds get --server."""

    def run_sh(self, help_text, port=None):
        with tempfile.TemporaryDirectory() as d:
            game = os.path.join(d, "game")
            os.makedirs(os.path.join(game, "mods"))
            open(os.path.join(game, "game.conf"), "w").close()
            fake, argv = os.path.join(d, "luanti"), os.path.join(d, "argv")
            script(fake, 'case $1 in\n--version) ;;\n--help) echo "%s" ;;\n*) echo "$@" > "%s" ;;\nesac\n'
                   % (help_text, argv))
            env = dict(os.environ, LUANTI_BIN=fake, TMPDIR=d)
            env.pop("DEVKIT_HEADLESS_PORT", None)
            if port is not None:
                env["DEVKIT_HEADLESS_PORT"] = port
            p = subprocess.run([os.path.join(TOOLS, "headless", "run.sh"), "--bare", game],
                               env=env, universal_newlines=True,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("binary: " + fake, p.stderr)
            with open(argv) as f:
                return f.read().split(), p.stderr

    def test_client_build_gets_server_flag(self):
        argv, err = self.run_sh("  --server              Run dedicated server")
        self.assertEqual(argv[0], "--server")
        self.assertIn("client build", err)

    def test_server_build_does_not(self):
        argv, err = self.run_sh("  --port <value>        Set network port")
        self.assertNotIn("--server", argv)
        self.assertIn("server build", err)


class PortTest(unittest.TestCase):
    def port(self, value=None):
        argv, _ = BinaryModeTest.run_sh(self, "", value)
        return int(argv[argv.index("--port") + 1])

    def test_unset_or_empty_picks_a_usable_port(self):
        for value in (None, ""):
            port = self.port(value)
            self.assertNotEqual(port, 30919)
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.bind(("", port))

    def test_explicit_port_is_passed_through_even_when_busy(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.bind(("", 0))
            busy = s.getsockname()[1]
            self.assertEqual(self.port(str(busy)), busy)

    def test_picker_skips_a_held_port(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.bind(("", free_port.free_udp_port()))
            self.assertNotEqual(free_port.free_udp_port(), s.getsockname()[1])


class LogPathTest(Base):
    def main_output(self, ex):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            dr.main(["--out", self.out, "v1", "census"], game_repo=self.game_repo, git_fn=FakeGit(), exec_fn=ex,
                    env={}, project=self.project)
        return buf.getvalue()

    def test_printed_only_when_not_ok(self):
        line = "log: " + os.path.join(self.out, "v1.census.log.txt")
        self.assertIn(line, self.main_output(FakeExec(None, status="1")))
        self.assertNotIn(line, self.main_output(FakeExec({"ok": True})))


def write_suite(game_repo, name, header):
    d = os.path.join(game_repo, "suites")
    with open(os.path.join(d, name + ".lua"), "w") as f:
        f.write(header + "\nreturn function() end\n")


class WorldFilesTest(Base):
    def test_copies_suite_output_and_skips_inputs(self):
        files = {"registry_v1.json": "{}", "fixture_manifest.json": "{}", "world.mt": "x", "map.sqlite": "x",
                 "map.sqlite-journal": "x", "dump.lua": "x", "adapter.lua": "x", "node_grid.lua": "x",
                 "fixture_names.json": "x", "env_meta.txt": "x", "force_loaded.txt": "x"}
        res, _ = self.go(FakeExec({"ok": True}, files=files))
        self.assertEqual(res["world_files"], ["fixture_manifest.json", "registry_v1.json"])
        d = os.path.join(self.out, "v1.census.files")
        self.assertEqual(sorted(os.listdir(d)), res["world_files"])

    def test_hides_mod_state_but_not_suite_output(self):
        state = ("luaentities", "playereffects.mt", "sbz_area_containers_areastore", "sbz_area_containers_data",
                 "stube_data", "areas.dat", "homes", "sbz_ui_home.home", "mod_travelnet.data")
        output = ["fixture_manifest.json", "node_grid_positions.txt", "registry_data.json",
                  "world_grid_nodes.txt", "world_grid_summary.json", "world_reopen_summary.json"]
        with open(os.path.join(self.game_repo, "game.conf"), "w") as f:
            f.write("name = skyblock_zero\n")  # its profile hides sbz_ui_home.home
        res, _ = self.go(FakeExec({"ok": True}, files=dict.fromkeys(state + tuple(output), "x")))
        self.assertEqual(res["world_files"], output)

    def test_no_files_no_dir(self):
        res, _ = self.go(FakeExec({"ok": True}, files={"world.mt": "x"}))
        self.assertEqual(res["world_files"], [])
        self.assertFalse(os.path.exists(os.path.join(self.out, "v1.census.files")))

    def test_unchanged_files_of_from_world_are_inputs(self):
        start = os.path.join(self.tmp.name, "start")
        os.makedirs(start)
        for n, t in (("world.mt", "x"), ("same.json", "a"), ("changed.json", "old")):
            with open(os.path.join(start, n), "w") as f:
                f.write(t)
        files = {"same.json": "a", "changed.json": "new", "fresh.json": "n"}
        res = dr.run(self.game_repo, "v1", "census", (), 60, self.out, git_fn=FakeGit(),
                     exec_fn=FakeExec({"ok": True}, files=files), env={}, project=self.project, from_world=start)
        self.assertEqual(res["world_files"], ["changed.json", "fresh.json"])

    def test_stale_files_dir_is_replaced(self):
        old = os.path.join(self.out, "v1.census.files")
        os.makedirs(old)
        open(os.path.join(old, "stale.json"), "w").close()
        self.go(FakeExec({"ok": True}, files={"a.json": "1"}))
        self.assertEqual(os.listdir(old), ["a.json"])


class SuiteInfoTest(Base):
    def test_summary_and_needs(self):
        write_suite(self.game_repo, "fx", "-- Suite fx: build a thing. Second sentence.\n--\n-- More.\n"
                    "-- needs: world-file a.json; run: devkit fixture {ref}\n"
                    "-- needs: setting k_key\n")
        info = dr.suite_info(os.path.join(self.game_repo, "suites", "fx.lua"))
        self.assertEqual(info["summary"], "build a thing")
        self.assertEqual(info["needs"], [("world-file", "a.json", "devkit fixture {ref}"),
                                         ("setting", "k_key", "")])

    def test_question_header_and_no_header(self):
        write_suite(self.game_repo, "q", "-- Suite q (HEAD): which things work? Needs more.")
        write_suite(self.game_repo, "bare", "local x = 1")
        self.assertEqual(dr.suite_info(os.path.join(self.game_repo, "suites", "q.lua"))["summary"], "which things work?")
        self.assertEqual(dr.suite_info(os.path.join(self.game_repo, "suites", "bare.lua")), {"summary": "", "needs": []})

    def test_real_suites_declare_their_inputs(self):
        found = dr.suite_dirs(paths.load(game_repo=TOOLS))
        visual = os.path.join(TOOLS, "games", "skyblock_zero", "util_headless", "suites", "visual.lua")
        self.assertTrue(dr.suite_info(visual)["needs"])
        for name in ("fixture_build", "fixture_verify", "load", "world_reopen"):
            needs = dr.suite_info(os.path.join(found[name], name + ".lua"))["needs"]
            self.assertTrue(needs, name)
        for name in ("boot", "dump", "census"):
            self.assertEqual(dr.suite_info(os.path.join(found[name], name + ".lua"))["needs"], [], name)

    def test_suites_path_adds_suites_but_the_project_wins(self):
        extra = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, extra, True)
        for name in ("from_path", "fx"):
            with open(os.path.join(extra, name + ".lua"), "w", encoding="utf-8") as f:
                f.write("return true\n")
        write_suite(self.game_repo, "fx", "-- Suite fx: the project's.")
        write_suite(self.game_repo, "fixture_data", "return {}")
        found = dr.suite_dirs(self.project, {"DEVKIT_SUITES_PATH": extra})
        self.assertEqual(found["from_path"], extra)
        self.assertEqual(found["fx"], self.project.headless_suites)
        self.assertNotIn("fixture_data", found)

    def test_generic_suites_ship_with_the_devkit(self):
        found = dr.suite_dirs(self.project)
        for name in ("world_grid", "world_reopen", "devkit_probe"):
            self.assertEqual(found[name], dr.DEVKIT_SUITES, name)

    def listing(self, argv, game_repo=None, project=None):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(dr.suites_main(argv, game_repo=game_repo or self.game_repo,
                                            project=project or self.project), 0)
        return buf.getvalue()

    def test_suites_command_hides_world_file_needs(self):
        write_suite(self.game_repo, "fx", "-- Suite fx: build a thing.\n-- needs: world-file a.json")
        write_suite(self.game_repo, "st", "-- Suite st: x.\n-- needs: setting k_key")
        out = self.listing([])
        self.assertNotIn("fx", out)
        self.assertNotIn("a.json", out)
        self.assertIn("needs: setting k_key", out)
        out = self.listing(["--all"])
        self.assertIn("fx", out)
        self.assertIn("needs: a.json in --from-world DIR", out)
        with contextlib.redirect_stderr(io.StringIO()):
            for argv in (["x"], ["--all", "x"]):
                self.assertEqual(dr.suites_main(argv, game_repo=self.game_repo), dr.EXIT["usage"])

    def test_real_suites_hidden_by_default(self):
        project = paths.Project(self.game_repo, None, {"headless_suites": "none"})

        def names(argv):
            return {ln.split()[0] for ln in self.listing(argv, project=project).splitlines()
                    if not ln.startswith(" ")}

        self.assertEqual(names(["--all"]) - names([]),
                         {"fixture_build", "fixture_verify", "load", "world_reopen",
                          # Migration suites with needs.
                          "boot_ported", "migrate_status"})

    def test_run_accepts_a_hidden_suite(self):
        write_suite(self.game_repo, "fx", "-- Suite fx: x.\n-- needs: world-file a.json")
        start = os.path.join(self.game_repo, "start")
        os.makedirs(start)
        for name in ("world.mt", "a.json"):
            open(os.path.join(start, name), "w").close()
        ex = FakeExec()
        dr.run(self.game_repo, "v1", "fx", git_fn=FakeGit(), exec_fn=ex, out_dir=self.out,
               env={}, project=self.project, from_world=start)
        self.assertIn("fx", ex.cmd)


class ModNeedsTest(Base):
    def setUp(self):
        super().setUp()
        write_suite(self.game_repo, "fx", "-- Suite fx: x.\n-- needs: mod helper")

    def listed(self, *argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            dr.suites_main(list(argv), game_repo=self.game_repo, project=self.project)
        return [ln.split()[0] for ln in buf.getvalue().splitlines() if not ln.startswith(" ")]

    def test_suites_hidden_without_the_mod(self):
        self.assertNotIn("fx", self.listed())
        self.assertIn("fx", self.listed("--all"))

    def test_suites_listed_with_the_mod(self):
        mod = os.path.join(self.game_repo, "mods", "pack", "helper")
        os.makedirs(mod)
        open(os.path.join(mod, "init.lua"), "w").close()
        self.assertIn("fx", self.listed())

    def test_run_refused_when_ref_lacks_the_mod(self):
        with self.assertRaisesRegex(dr.UsageError, "needs mod helper, which v1"):
            self.go(FakeExec(), suite="fx")


class NeedsTest(Base):
    def setUp(self):
        super().setUp()
        write_suite(self.game_repo, "fx", "-- Suite fx: x.\n-- needs: world-file a.json; run: devkit fixture {ref}\n"
                    "-- needs: setting my_key; run: set my_key for {ref}")

    def test_unmet_fails_before_any_git_call(self):
        git = FakeGit()
        with self.assertRaises(dr.UsageError) as cm:
            self.go(FakeExec(), git, suite="fx")
        msg = str(cm.exception)
        self.assertIn("a.json", msg)
        self.assertIn("supply it: devkit fixture v1", msg)
        self.assertEqual(git.calls, [])

    def test_main_exit_64_prints_command(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = dr.main(["v1", "fx"], game_repo=self.game_repo, env={}, project=self.project)
        self.assertEqual(code, dr.EXIT["usage"])
        self.assertIn("supply it: devkit fixture v1", err.getvalue())

    def test_world_without_the_file_is_unmet(self):
        start = os.path.join(self.tmp.name, "w")
        os.makedirs(start)
        with self.assertRaisesRegex(dr.UsageError, "no a.json in"):
            dr.check_needs("fx", os.path.join(self.game_repo, "suites", "fx.lua"), "v1", start, {})

    def test_met_needs_pass(self):
        start = os.path.join(self.tmp.name, "w")
        os.makedirs(start)
        open(os.path.join(start, "a.json"), "w").close()
        env = {"DEVKIT_HEADLESS_CONF": "x = 1\nmy_key = 2"}
        dr.check_needs("fx", os.path.join(self.game_repo, "suites", "fx.lua"), "v1", start, env)

    def test_missing_setting_is_unmet(self):
        start = os.path.join(self.tmp.name, "w")
        os.makedirs(start)
        open(os.path.join(start, "a.json"), "w").close()
        with self.assertRaisesRegex(dr.UsageError, "my_key is not set"):
            dr.check_needs("fx", os.path.join(self.game_repo, "suites", "fx.lua"), "v1", start, {})


class KeepWorldTest(unittest.TestCase):
    def test_copies_data_files_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            world = os.path.join(tmp, "run", "world")
            os.makedirs(os.path.join(world, "worldmods"))
            for name in ("world.mt", "map.sqlite", "debug.txt", "world_grid_summary.json"):
                with open(os.path.join(world, name), "w", encoding="utf-8") as f:
                    f.write(name)
            keep = os.path.join(tmp, "keep")
            dest = dr.keep_world_files({"run dir": os.path.join(tmp, "run")}, keep, "5.world_grid")
            self.assertEqual(dest, os.path.join(keep, "5.world_grid"))
            self.assertEqual(sorted(os.listdir(dest)), ["map.sqlite", "world.mt", "world_grid_summary.json"])

    def test_missing_world_returns_empty(self):
        self.assertEqual(dr.keep_world_files({}, "/nonexistent", "x"), "")

    def test_copies_the_reopen_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            world = os.path.join(tmp, "run", "world")
            os.makedirs(world)
            for name in dr.KEEP_WORLD_FILES + ("debug.txt",):
                with open(os.path.join(world, name), "w", encoding="utf-8") as f:
                    f.write(name)
            dest = dr.keep_world_files({"run dir": os.path.join(tmp, "run")}, os.path.join(tmp, "k"), "5.w")
            self.assertEqual(sorted(os.listdir(dest)), sorted(dr.KEEP_WORLD_FILES))

    def test_from_world_needs_a_world(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(dr.UsageError, "no world.mt"):
                dr.parse_args(["--from-world", tmp, "5", "world_reopen"])
            with open(os.path.join(tmp, "world.mt"), "w", encoding="utf-8") as f:
                f.write("gameid = x\n")
            args = dr.parse_args(["--from-world", tmp, "5", "world_reopen"])
            self.assertEqual((args.from_world, args.suite), (tmp, "world_reopen"))

    def test_cli_accepts_the_flag(self):
        args = dr.parse_args(["--keep-world", "/tmp/k", "5", "world_grid"])
        self.assertEqual((args.keep_world, args.ref, args.suite), ("/tmp/k", "5", "world_grid"))


if __name__ == "__main__":
    unittest.main()
