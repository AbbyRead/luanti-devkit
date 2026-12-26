"""Run: python3 tests/test_run_outcome.py"""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "headless"))
import run_outcome as ro  # noqa: E402


class LogCountsTest(unittest.TestCase):
    def test_counts_and_first_errors(self):
        log = "\n".join(["ok line", "  ERROR[Main]: one", "WARNING[Main]: w", "FATAL x", "Lua error: three",
                         "ERROR[Main]: four", "WARNING[Server]: w2"])
        out = ro.log_counts(log)
        self.assertEqual((out["errors"], out["warnings"]), (4, 2))
        self.assertEqual(out["first_errors"], ["ERROR[Main]: one", "FATAL x", "Lua error: three"])

    def test_long_lines_are_cut_and_empty_log_is_zero(self):
        self.assertEqual(len(ro.log_counts("ERROR[x]: " + "a" * 500)["first_errors"][0]), 200)
        self.assertEqual(ro.log_counts(""), {"errors": 0, "warnings": 0, "first_errors": []})

    def test_one_error_definition(self):
        for line in ("ERROR[Main]: x", "FATAL", "Lua error: y"):
            self.assertTrue(ro.is_error_line(line))
        self.assertFalse(ro.is_error_line("WARNING[Main]: x"))


class BootFailureTest(unittest.TestCase):
    NOISE = "ERROR[Main]: Irrlicht: driver failed\n"

    def reason(self, log, console=""):
        kind, reason = ro.boot_failure(log, console, "1")
        self.assertEqual(kind, "crash")
        return reason

    def test_fatal_lines_win_over_earlier_errors(self):
        for line, want in (("FATAL: x", "FATAL: x"), ("Lua error: y", "Lua error: y"),
                           ("ERROR[Main]: ServerError: AsyncErr: Lua: Runtime error from mod 'm' in callback f(): z",
                            "ServerError: z (mod m, f())")):
            self.assertEqual(self.reason(self.NOISE + line), want)

    def test_mod_error_reports_the_next_line(self):
        log = (self.NOISE + "t: ERROR[Main]: ModError: Failed to load and run script from /tmp/g/mods/m/init.lua:\n"
               "t: ERROR[Main]: /tmp/g/mods/m/init.lua:1: boom\n")
        self.assertEqual(self.reason(log), "ModError: mods/m/init.lua:1: boom")

    def test_console_is_searched(self):
        self.assertEqual(self.reason(self.NOISE, "FATAL: c"), "FATAL: c")

    def test_no_fatal_line_blames_no_error(self):
        self.assertEqual(self.reason(self.NOISE), "no result file was written (exit status 1)")

    def test_bind_failure_in_log_or_console(self):
        line = "2026-12-21 06:08:52: ERROR[Main]: SocketException: Failed to bind socket"
        for log, console in ((line, ""), ("", line), ("", "bind: Address already in use")):
            kind, reason = ro.boot_failure(log, console, "1")
            self.assertEqual(kind, "bind")
            self.assertIn("could not bind", reason)
        self.assertIn("SocketException: Failed to bind socket", ro.boot_failure(line, "", "1")[1])

    def test_bind_failure_wins_over_fatal_and_loses_to_missing_deps(self):
        bind = "ERROR[Main]: SocketException: Failed to bind socket\n"
        self.assertEqual(ro.boot_failure(bind + "FATAL: x", "", "1")[0], "bind")
        deps = "unsatisfied dependencies\n - a is missing: b\n"
        self.assertEqual(ro.boot_failure(bind + deps, "", "1")[0], "missing_deps")

    def test_hang_without_bind_line_stays_hang(self):
        self.assertEqual(ro.boot_failure(self.NOISE, "", "124")[0], "hang")


class EngineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def write(self, name, text):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def test_with_result_json(self):
        res = self.write("r.json", json.dumps({"ok": True, "engine": "5.18.0"}))
        text = "engine: 5.17.0\nresult: %s\nexit status: 0\n" % res
        self.assertEqual(ro.classify_run(text)["engine"], "5.17.0")
        # result.json is the fallback when the runner read no version.
        text = text.replace("5.17.0", "unknown")
        self.assertEqual(ro.classify_run(text)["engine"], "5.18.0")

    def test_without_result_json(self):
        run = self.write("run.txt", "engine: 5.18.0\nresult: MISSING (x)\nexit status: 1\n")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(ro.main(["--ref", "2", "--run-output", run, "--out", self.tmp.name]), 2)
        self.assertTrue(out.getvalue().endswith("(engine 5.18.0)\n"), out.getvalue())
        with open(os.path.join(self.tmp.name, "2.outcome.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["engine"], "5.18.0")

    def test_setup_reason_is_not_the_engine_line(self):
        row = ro.classify_run("engine: 5.18.0\nrun.sh: not a game dir: x\n")
        self.assertEqual((row["kind"], row["reason"], row["engine"]),
                         ("setup", "run.sh: not a game dir: x", "5.18.0"))
        self.assertEqual(ro.classify_run("engine: 5.18.0\n")["reason"], "setup failed")

    def test_no_engine_anywhere_is_unknown(self):
        self.assertEqual(ro.classify_run("run.sh: tool error: x\n")["engine"], "unknown")

    def test_binary_engine(self):
        for body, want in (("echo 'Luanti 5.18.0 (Linux)'\necho 'Using LuaJIT 2'", "5.18.0"),
                           ("echo 'Minetest 5.8.0 (Linux)'", "5.8.0"), ("echo what", "unknown")):
            fake = self.write("fake", "#!/bin/sh\n" + body + "\n")
            os.chmod(fake, 0o755)
            self.assertEqual(ro.binary_engine(fake), want)
        for missing in (None, os.path.join(self.tmp.name, "nope")):
            self.assertEqual(ro.binary_engine(missing), "unknown")


class ClassifyRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def write(self, name, text):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def run_text(self, result=None, log="", console="", status="0"):
        lines = ["label: t", "log: " + self.write("log.txt", log), "console: " + self.write("con.txt", console)]
        lines.append("result: MISSING" if result is None else "result: " + self.write("r.json", json.dumps(result)))
        lines.append("exit status: " + status)
        return "\n".join(lines)

    def test_ok(self):
        row = ro.classify_run(self.run_text({"ok": True, "errors": []}))
        self.assertEqual((row["outcome"], row["kind"], row["boots"]), ("ok", "", True))

    def test_devkit_failure_is_unsupported_not_unbootable(self):
        res = {"ok": False, "errors": ["devkit: cannot load node_grid.lua: boom"]}
        row = ro.classify_run(self.run_text(res))
        self.assertEqual((row["outcome"], row["kind"]), ("unsupported", "devkit"))
        self.assertIn("node_grid.lua", row["reason"])
        self.assertTrue(row["boots"])

    def test_missing_data(self):
        row = ro.classify_run(self.run_text({"ok": False, "errors": ["missing data: no dump lib"]}))
        self.assertEqual((row["outcome"], row["kind"]), ("unsupported", "missing_data"))

    def test_untagged_error_is_suite(self):
        row = ro.classify_run(self.run_text({"ok": False, "errors": ["timeout"]}))
        self.assertEqual((row["outcome"], row["kind"]), ("unsupported", "suite"))

    def test_failed_check(self):
        res = {"ok": False, "errors": [], "results": {"checks": {"placed_all": False, "has_inventory_nodes": True}}}
        row = ro.classify_run(self.run_text(res))
        self.assertEqual((row["outcome"], row["kind"]), ("unsupported", "checks"))
        self.assertEqual(row["reason"], "failed checks: placed_all")

    def reason(self, result, run_dir=None):
        text = self.run_text(result)
        if run_dir:
            text = "run dir: %s\n%s" % (run_dir, text)
        return ro.classify_run(text)["reason"]

    def test_error_is_first_line_without_run_dir(self):
        run = "/tmp/devkit_run.0l4lt3kc/devkit_headless.vJSzQb"
        tail = "...kit_headless.vJSzQb/world/suites_extra/s.lua:59: boom"
        for err in (run + "/world/suites_extra/s.lua:59: boom", tail):
            res = {"ok": False, "errors": [err + "\nstack traceback:\n\t" + tail]}
            self.assertEqual(self.reason(res, run), "world/suites_extra/s.lua:59: boom")

    def test_foreign_short_paths_are_kept(self):
        for text in ("...other/world/a.lua:1: x", "wait...", ".../mods/a.lua:2: y"):
            self.assertEqual(ro.strip_run_dir(text, "/tmp/r/devkit_headless.ab"), text)

    def test_errors_beyond_two_are_counted(self):
        res = {"ok": False, "errors": ["e%d" % i for i in range(9)]}
        self.assertEqual(self.reason(res), "e0; e1 (+7 more)")
        res["errors"] = ["e0", "e1"]
        self.assertEqual(self.reason(res), "e0; e1")

    def test_long_error_keeps_its_more_note(self):
        res = {"ok": False, "errors": ["a" * 300 + " (+9 more)"]}
        out = self.reason(res)
        self.assertEqual(len(out), 160)
        self.assertTrue(out.endswith("a (+9 more)"))

    def test_missing_deps_beyond_two_are_counted(self):
        log = "unsatisfied dependencies\n" + "".join(" - m%d is missing: x\n" % i for i in range(5))
        self.assertEqual(ro.boot_failure(log, "", "1")[1],
                         "unsatisfied dependencies: m0 needs x; m1 needs x (+3 more)")

    def test_false_without_checks(self):
        for results in (None, {}, {"checked": 0}, {"checks": None}):
            res = {"ok": False, "errors": [], "results": results}
            self.assertEqual(self.reason(res), "suite returned false without a checks table")

    def test_missing_deps(self):
        log = "ERROR: unsatisfied dependencies\n - a is missing: b, c\n"
        row = ro.classify_run(self.run_text(None, log=log, status="1"))
        self.assertEqual((row["outcome"], row["kind"]), ("unbootable", "missing_deps"))

    def test_hang(self):
        row = ro.classify_run(self.run_text(None, status="124"))
        self.assertEqual((row["outcome"], row["kind"]), ("unbootable", "hang"))

    def test_setup_without_exit_status(self):
        row = ro.classify_run("cannot create world")
        self.assertEqual((row["outcome"], row["kind"]), ("unbootable", "setup"))

    def test_tool_error_marker_is_error(self):
        text = "run.sh: binary: /x (server build)\nrun.sh: tool error: server does not start: /bin/false\n"
        row = ro.classify_run(text)
        self.assertEqual((row["outcome"], row["kind"], row["boots"]), ("error", "tool", False))
        self.assertEqual(row["reason"], "server does not start: /bin/false")

    def test_missing_libs_marker_is_error(self):
        row = ro.classify_run("run.sh: tool error: server cannot start, missing libs: libjsoncpp.so.25 => not found\n")
        self.assertEqual((row["outcome"], row["kind"]), ("error", "tool"))
        self.assertIn("libjsoncpp", row["reason"])

    def test_plain_die_is_still_setup(self):
        row = ro.classify_run("run.sh: no such suite: nope\n")
        self.assertEqual((row["outcome"], row["kind"]), ("unbootable", "setup"))

    def test_bind_failure_is_error_not_crash(self):
        log = "t: ERROR[Main]: SocketException: Failed to bind socket\n"
        for kw in ({"log": log}, {"console": log}):
            row = ro.classify_run(self.run_text(None, status="1", **kw))
            self.assertEqual((row["outcome"], row["kind"]), ("error", "bind"))
            self.assertFalse(row["boots"])

    def test_bind_line_is_ignored_when_the_suite_ran(self):
        log = "ERROR[Main]: SocketException: Failed to bind socket\n"
        row = ro.classify_run(self.run_text({"ok": True, "errors": []}, log=log))
        self.assertEqual(row["outcome"], "ok")

    def test_real_crash_and_deps_and_hang_are_unchanged(self):
        row = ro.classify_run(self.run_text(None, log="FATAL: boom", status="1"))
        self.assertEqual((row["outcome"], row["kind"]), ("unbootable", "crash"))
        row = ro.classify_run(self.run_text(None, log="unsatisfied dependencies\n - a is missing: b", status="1"))
        self.assertEqual((row["outcome"], row["kind"]), ("unbootable", "missing_deps"))
        row = ro.classify_run(self.run_text(None, status="137"))
        self.assertEqual((row["outcome"], row["kind"]), ("unbootable", "hang"))

    def test_unreadable_result_is_unbootable(self):
        text = self.run_text(None, status="1").replace("result: MISSING", "result: " + self.write("bad.json", "{"))
        self.assertEqual(ro.classify_run(text)["outcome"], "unbootable")


class ShutdownVerdictTest(unittest.TestCase):
    """A passing result file does not outvote a server that failed afterwards."""

    setUp, write, run_text = ClassifyRunTest.setUp, ClassifyRunTest.write, ClassifyRunTest.run_text
    PASSED = {"ok": True, "errors": []}
    DONE = ("t: ACTION[Main]: [devkit_selftest] boot ok\n"
            "t: ACTION[Main]: Server: Shutting down\n")
    ASYNC = "ServerError: AsyncErr: Lua: boom in environment_OnGenerated"

    def row(self, status="0", after="", before="", result=None, **kw):
        log = before + self.DONE + after
        return ro.classify_run(self.run_text(result or self.PASSED, log=log, status=status, **kw))

    def test_exit_1_names_the_server_error(self):
        early = "t: ERROR[Main]: Lua error: caught and harmless\n"
        row = self.row("1", "t: ERROR[Main]: %s\nt: ERROR[Main]: stack traceback:\n" % self.ASYNC, early)
        self.assertEqual((row["outcome"], row["kind"], row["boots"]), ("unsupported", "crash", True))
        self.assertIn("boom in environment_OnGenerated", row["reason"])
        self.assertIn("ServerError", row["reason"])
        self.assertIn("exit status 1", row["reason"])
        self.assertNotIn("harmless", row["reason"])

    def test_exit_without_an_error_line(self):
        row = self.row("139")
        self.assertEqual((row["outcome"], row["kind"]), ("unsupported", "crash"))
        self.assertIn("exit status 139", row["reason"])

    def test_killed_by_timeout_is_a_hang(self):
        for status in ("124", "137"):
            row = self.row(status)
            self.assertEqual((row["outcome"], row["kind"]), ("unsupported", "hang"))
            self.assertIn("status %s" % status, row["reason"])

    def test_fatal_shutdown_lines_fail_even_with_exit_0(self):
        for line in ("Server: new AsyncErr during shutdown: Lua: boom",
                     "ModError while shutting down: boom"):
            for where in ({"after": "t: ERROR[Main]: %s\n" % line}, {"console": "t: ERROR[Main]: %s\n" % line}):
                row = self.row(**where)
                self.assertEqual((row["outcome"], row["kind"]), ("unsupported", "crash"), line)
                self.assertIn("boom", row["reason"])

    def test_error_lines_alone_stay_ok(self):
        row = self.row(after="t: ERROR[Main]: Lua error: harmless\nt: ERROR[Server]: ServerError: said a mod\n")
        self.assertEqual(row["outcome"], "ok")

    def test_suite_verdict_wins_over_the_exit_status(self):
        row = self.row("1", result={"ok": False, "errors": ["devkit: broken"]})
        self.assertEqual((row["outcome"], row["kind"], row["reason"]), ("unsupported", "devkit", "devkit: broken"))


class ReadableReasonTest(unittest.TestCase):
    """The message leads; the timestamp, level and error wrappers do not."""
    MSG = "Item definition table was reused between registrations. This is unsupported and broken: stairs:slab_shale"

    def test_runtime_error_leads_with_the_message(self):
        line = ("2026-12-26 02:48:50: ERROR[Main]: ModError: Runtime error from mod 'animalia' in callback "
                "on_mods_loaded(): /home/u/luanti-dev/bin/../builtin/game/register.lua:263: " + self.MSG)
        self.assertEqual(ro.fatal_reason(line), self.MSG + " (mod animalia, on_mods_loaded())")

    def test_server_error_keeps_its_name(self):
        line = ("2026-12-26 03:28:35: ERROR[Main]: ServerError: AsyncErr: Lua: Runtime error from mod 'everness' "
                "in callback environment_OnGenerated(): ...55f4/src/bin/../builtin/common/misc_helpers.lua:281: "
                "bad argument #1 to 'ipairs'")
        self.assertEqual(ro.fatal_reason(line),
                         "ServerError: bad argument #1 to 'ipairs' (mod everness, environment_OnGenerated())")

    def test_a_location_in_a_mod_is_kept_behind_the_message(self):
        line = ("ERROR[Main]: ModError: Runtime error from mod 'a' in callback f(): "
                "/tmp/r/games/game/mods/a/init.lua:3: boom")
        self.assertEqual(ro.fatal_reason(line), "boom (mod a, f() at mods/a/init.lua:3)")

    def test_other_lines_lose_only_the_prefix(self):
        for line, want in (("2026-12-26 02:48:50: ERROR[Main]: ServerError: disk full", "ServerError: disk full"),
                           ("2026-12-26 02:48:50: FATAL: see x.lua:1: y", "FATAL: see x.lua:1: y")):
            self.assertEqual(ro.clean_error(line), want)


class CliTest(unittest.TestCase):
    def test_exit_status_and_file(self):
        with tempfile.TemporaryDirectory() as d:
            res = os.path.join(d, "r.json")
            with open(res, "w", encoding="utf-8") as f:
                json.dump({"ok": False, "errors": ["devkit: x"]}, f)
            run = os.path.join(d, "run.txt")
            with open(run, "w", encoding="utf-8") as f:
                f.write("label: t\nresult: %s\nexit status: 0\n" % res)
            with contextlib.redirect_stdout(io.StringIO()):
                code = ro.main(["--ref", "2", "--run-output", run, "--out", d])
            self.assertEqual(code, 1)
            with open(os.path.join(d, "2.outcome.json"), encoding="utf-8") as f:
                data = json.load(f)
            self.assertEqual((data["outcome"], data["kind"], data["ref"]), ("unsupported", "devkit", "2"))
            self.assertNotIn("result", data)

    def test_ok_file_omits_kind_and_reason(self):
        with tempfile.TemporaryDirectory() as d:
            res = os.path.join(d, "r.json")
            with open(res, "w", encoding="utf-8") as f:
                json.dump({"ok": True}, f)
            run = os.path.join(d, "run.txt")
            with open(run, "w", encoding="utf-8") as f:
                f.write("label: t\nresult: %s\nexit status: 0\n" % res)
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(ro.main(["--ref", "2", "--run-output", run, "--out", d]), 0)
            self.assertEqual(out.getvalue(), "2: ok - suite passed (engine unknown)\n")
            with open(os.path.join(d, "2.outcome.json"), encoding="utf-8") as f:
                data = json.load(f)
            self.assertEqual(data["outcome"], "ok")
            self.assertNotIn("kind", data)
            self.assertNotIn("reason", data)

    def test_outcome_doc_drops_null_and_keeps_other_empties(self):
        row = {"outcome": "ok", "kind": None, "reason": "", "files": [], "boots": False}
        self.assertEqual(ro.outcome_doc(row), {"outcome": "ok", "files": [], "boots": False})

    def test_error_exits_70_and_writes_outcome(self):
        self.assertEqual(ro.EXIT["error"], 70)
        with tempfile.TemporaryDirectory() as d:
            run = os.path.join(d, "run.txt")
            with open(run, "w", encoding="utf-8") as f:
                f.write("run.sh: tool error: Luanti server binary missing (set LUANTI_BIN)\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ro.main(["--ref", "2", "--run-output", run, "--out", d]), 70)
            with open(os.path.join(d, "2.outcome.json"), encoding="utf-8") as f:
                data = json.load(f)
            self.assertEqual((data["outcome"], data["kind"]), ("error", "tool"))


if __name__ == "__main__":
    unittest.main()
