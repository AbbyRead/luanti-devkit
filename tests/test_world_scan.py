"""Run: python3 tests/test_world_scan.py"""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "headless"))
import world_scan as ws  # noqa: E402


def summary(**kw):
    s = {
        "format": 2, "outcome": "ok", "accessible": 3, "placed": 3, "occupied": 0,
        "skipped_count": 0, "skipped": None, "construct_error_count": 0, "construct_errors": None,
        "vanished_count": 0, "vanished": None, "accessibility_rule": "adapter: x", "engine": "5.18.0",
        "settle": 2, "scope": "accessible", "late_error_count": 0, "late_errors": None,
        "late_meta_count": 0, "late_meta": None,
    }
    s.update(kw)
    return s


def reopen_summary(**kw):
    s = {"format": 2, "expected": 3, "persisted": 3, "changed": 0, "missing": 0, "positions_file_count": 3,
         "grid_placed": 3, "changed_list": None, "missing_list": None}
    s.update(kw)
    return s


LOG = "x\nERROR[Server]: boom\nWARNING[Server]: hm\nLua error: bad\nWARNING[Server]: again\n"


class SummaryTest(unittest.TestCase):
    def test_null_lists_become_empty(self):
        out = ws.parse_summary(summary())
        for key in ws.LIST_KEYS:
            self.assertEqual(out[key], [], key)

    def test_rejects_bad_shapes(self):
        for bad in (None, [], summary(format=1), summary(placed="3"), summary(placed=True),
                    summary(skipped="x"), summary(scope="nope"), summary(settle=None),
                    summary(late_errors="x")):
            with self.assertRaises(ValueError, msg=repr(bad)):
                ws.parse_summary(bad)

    def test_reopen_summary(self):
        out = ws.parse_reopen(reopen_summary())
        self.assertEqual((out["changed_list"], out["missing_list"]), ([], []))
        for bad in (None, reopen_summary(format=1), reopen_summary(persisted="3"), reopen_summary(missing_list=5)):
            with self.assertRaises(ValueError, msg=repr(bad)):
                ws.parse_reopen(bad)
        self.assertEqual(ws.parse_summary_for("reopen", reopen_summary())["expected"], 3)
        self.assertEqual(ws.parse_summary_for("grid", summary())["scope"], "accessible")

    def test_settle_arg_range(self):
        self.assertEqual(ws.settle_arg("0"), 0)
        self.assertEqual(ws.settle_arg("30"), 30)
        for bad in ("31", "-1"):
            with self.assertRaises(ws.argparse.ArgumentTypeError):
                ws.settle_arg(bad)
        with self.assertRaises(ValueError):
            ws.settle_arg("x")


class RecordTest(unittest.TestCase):
    def test_shims_are_stored_normalized(self):
        rec = ws.build_record("5", {"outcome": "ok", "compat": " b,a ,a,"}, ws.parse_summary(summary()))
        self.assertEqual(rec["compat"], ["a", "b"])
        # No shims is an empty list, so it differs from a record without the field.
        rec = ws.build_record("5", {"outcome": "unbootable", "kind": "hang"})
        self.assertEqual(rec["compat"], [])

    def test_outcome_mapping(self):
        s = ws.parse_summary(summary())
        rec = ws.build_record("5", {"outcome": "ok", "commit": "abc"}, s, 1.234)
        self.assertEqual((rec["outcome"], rec["kind"], rec["seconds"]), ("ok", "", 1.2))
        # A ref that does not boot has no summary; the record still names the engine.
        rec = ws.build_record("9", {"outcome": "unbootable", "kind": "crash", "engine": "5.18.0"})
        self.assertEqual(rec["engine"], "5.18.0")
        self.assertEqual(ws.first_engine({"9": rec}), "5.18.0")
        rec = ws.build_record("9", {"outcome": "missing_deps", "kind": "missing_deps", "reason": "needs x"})
        self.assertEqual((rec["outcome"], rec["kind"]), ("unbootable", "missing_deps"))
        rec = ws.build_record("9", {"outcome": "missing_data", "kind": "missing_data", "reason": "r"})
        self.assertEqual((rec["outcome"], rec["kind"]), ("unsupported", "missing_data"))
        rec = ws.build_record("9", {"outcome": "unbootable", "kind": "hang", "reason": "r"})
        self.assertEqual((rec["outcome"], rec["kind"]), ("unbootable", "hang"))

    def test_tool_errors_make_no_record(self):
        for outcome in ("error", "interrupted", "usage"):
            self.assertIsNone(ws.build_record("5", {"outcome": outcome}))

    def test_ok_without_summary_is_unsupported(self):
        rec = ws.build_record("5", {"outcome": "ok"}, None)
        self.assertEqual((rec["outcome"], rec["kind"]), ("unsupported", "suite"))

    def test_reason_is_capped_single_line(self):
        rec = ws.build_record("5", {"outcome": "unsupported", "kind": "devkit", "reason": "a\nb " * 200})
        self.assertLessEqual(len(rec["reason"]), ws.REASON_MAX)
        self.assertNotIn("\n", rec["reason"])

    def test_log_counts_and_settle_fields(self):
        s = ws.parse_summary(summary(settle=15, scope="all"))
        rec = ws.build_record("5", {"outcome": "ok"}, s, log=LOG, settle=2, scope="accessible")
        self.assertEqual((rec["log_errors"], rec["log_warnings"]), (2, 2))
        self.assertEqual(rec["first_errors"], ["ERROR[Server]: boom", "Lua error: bad"])
        self.assertEqual((rec["settle"], rec["scope"]), (15, "all"))  # the summary wins over the args
        rec = ws.build_record("5", {"outcome": "ok"}, ws.parse_summary(summary()), run_id=7, grid_run_id=3)
        self.assertEqual((rec["log_errors"], rec["run_id"], rec["grid_run_id"]), (0, 7, 3))
        rec = ws.build_record("9", {"outcome": "missing_deps", "reason": "x"}, log=LOG, settle=9)
        self.assertEqual((rec["settle"], rec["log_errors"]), (9, 2))  # errors stay data on any outcome


class OrderTest(unittest.TestCase):
    def test_version_order(self):
        tags = ["10", "9", "1.1", "1", "1.1_hotfix_release", "2"]
        self.assertEqual(sorted(tags, key=ws.version_key),
                         ["1", "1.1", "1.1_hotfix_release", "2", "9", "10"])

    def test_ends_first(self):
        self.assertEqual(ws.order_ends(["1", "2", "3", "4", "5"]), ["1", "5", "2", "4", "3"])
        self.assertEqual(ws.order_ends([]), [])

    def test_label_marks_non_tags(self):
        self.assertEqual(ws.label("49", ["49"]), "49")
        self.assertEqual(ws.label("HEAD", ["49"]), "HEAD (not a tag)")


class PendingTest(unittest.TestCase):
    def rec(self, **kw):
        r = {"outcome": "ok", "rules": ws.run_outcome.RULES, "settle": 2, "scope": "accessible", "run_id": 1}
        r.update(kw)
        return r

    def test_settle_and_scope_must_match(self):
        recs = {"1": self.rec(), "2": self.rec(settle=15), "3": self.rec(scope="all")}
        self.assertEqual(ws.pending(["1", "2", "3"], recs, settle=2, scope="accessible"), ["2", "3"] if False else ["3", "2"])
        self.assertEqual(ws.pending(["1", "2", "3"], recs), [])
        self.assertEqual(sorted(ws.pending(["1", "2", "3"], recs, force=True)), ["1", "2", "3"])

    def test_reopen_follows_grid_run_id(self):
        grid = {"1": self.rec(run_id=10), "2": self.rec(run_id=20), "3": self.rec(outcome="unbootable"),
                "5": self.rec(run_id=30)}
        reopen = {"1": self.rec(grid_run_id=10), "2": self.rec(grid_run_id=19)}
        todo, no_world = ws.pending_reopen(["1", "2", "3", "4", "5"], grid, reopen)
        self.assertEqual(sorted(todo), ["2", "5"])  # 1 is current, 2 was regenerated
        self.assertEqual(sorted(no_world), ["3", "4"])  # unbootable or never scanned
        todo, _ = ws.pending_reopen(["1"], grid, reopen, force=True)
        self.assertEqual(todo, ["1"])


class ResumeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = self.tmp.name

    def fake_runner(self, outcomes, calls):
        """Return a runner that writes the files devkit_run would write."""
        def runner(cmd):
            suite = next(w for w in cmd if w in ws.SUITES.values())
            tag = cmd[cmd.index(suite) - 1]
            base = cmd[cmd.index("--out") + 1]
            calls.append((tag, suite, [w for w in cmd if "=" in w and not w.startswith("-")], cmd))
            res = outcomes.get(tag, {"outcome": "ok"})
            os.makedirs(base, exist_ok=True)
            stem = os.path.join(base, tag + "." + suite)
            with open(stem + ".outcome.json", "w", encoding="utf-8") as f:
                json.dump(res, f)
            with open(stem + ".log.txt", "w", encoding="utf-8") as f:
                f.write(LOG)
            if res["outcome"] == "ok":
                data = reopen_summary() if suite == ws.REOPEN_SUITE else summary(
                    settle=int(next((w[7:] for w in cmd if w.startswith("settle=")), "2")),
                    scope=next((w[6:] for w in cmd if w.startswith("scope=")), "accessible"))
                with open(stem + ".result.json", "w", encoding="utf-8") as f:
                    json.dump({"results": {"summary": data}}, f)
        return runner

    def scan(self, tags, outcomes=None, **kw):
        calls = []
        res = ws.scan(".", tags, self.out, runner=self.fake_runner(outcomes or {}, calls), log=lambda _: None, **kw)
        return res, calls

    def tags(self, calls):
        return sorted(c[0] for c in calls)

    def test_both_passes_store_their_own_shims(self):
        self.scan(["1"], {"1": {"outcome": "ok", "compat": "reused_defs"}})
        self.scan(["1"], mode="reopen")
        self.assertEqual(ws.load_records(self.out)["1"]["compat"], ["reused_defs"])
        self.assertEqual(ws.load_records(self.out, "reopen")["1"]["compat"], [])

    def test_changed_shims_need_force(self):
        self.scan(["1"])
        with mock.patch.dict(os.environ, {"DEVKIT_COMPAT": "reused_defs"}):
            self.assertEqual(self.scan(["1"])[1], [])
            self.assertEqual(self.tags(self.scan(["1"], force=True)[1]), ["1"])

    def test_resume_skips_done_tags(self):
        res, calls = self.scan(["1", "2", "3"])
        self.assertEqual(self.tags(calls), ["1", "2", "3"])
        res, calls = self.scan(["1", "2", "3", "4"])
        self.assertEqual(self.tags(calls), ["4"])
        res, calls = self.scan(["1", "2"], force=True)
        self.assertEqual(self.tags(calls), ["1", "2"])

    def test_error_outcome_is_never_recorded(self):
        bad = lambda kind: {"outcome": "error", "kind": kind, "reason": "r"}  # noqa: E731
        res, calls = self.scan(["1", "2", "3"], {"1": bad("tool"), "2": bad("bind")})
        self.assertEqual(res["done"], ["3"])
        self.assertEqual(sorted(res["errors"]), ["1", "2"])
        self.assertIn("error: r", res["errors"]["1"])
        self.assertEqual(sorted(ws.load_records(self.out)), ["3"])
        res, calls = self.scan(["1", "2", "3"])  # both are retried, "3" is not
        self.assertEqual(self.tags(calls), ["1", "2"])

    def test_reads_omitted_or_null_kind_and_reason(self):
        null = {"kind": None, "reason": None}
        res, _ = self.scan(["1", "2", "3", "4"], {
            "1": {"outcome": "ok"}, "2": dict(null, outcome="ok"),
            "3": {"outcome": "error"}, "4": dict(null, outcome="error")})
        records = ws.load_records(self.out)
        for tag in ("1", "2"):
            rec = records[tag]
            self.assertEqual((rec["outcome"], rec["kind"], rec["reason"]), ("ok", "", ""), tag)
        self.assertEqual(res["errors"], {"3": "error: ", "4": "error: "})

    def test_one_failure_does_not_stop_the_scan(self):
        res, calls = self.scan(["1", "2", "3"], {"2": {"outcome": "error", "reason": "checkout"}})
        self.assertEqual(sorted(res["done"]), ["1", "3"])
        self.assertIn("2", res["errors"])
        self.assertEqual(sorted(ws.load_records(self.out)), ["1", "3"])
        # The errored tag is retried on the next run.
        res, calls = self.scan(["1", "2", "3"])
        self.assertEqual(self.tags(calls), ["2"])

    def test_budget_leaves_the_rest(self):
        res, calls = self.scan(["1", "2", "3"], budget=-1)
        self.assertEqual((calls, res["left"]), ([], ["1", "3", "2"]))

    def test_unreadable_record_is_rerun(self):
        os.makedirs(os.path.join(self.out, "records"))
        with open(ws.record_path(self.out, "1"), "w", encoding="utf-8") as f:
            f.write("{broken")
        res, calls = self.scan(["1"])
        self.assertEqual(self.tags(calls), ["1"])

    def test_settle_is_passed_and_changing_it_reruns(self):
        res, calls = self.scan(["1"], settle=15)
        self.assertIn("settle=15", calls[0][2])
        self.assertEqual(ws.load_records(self.out)["1"]["settle"], 15)
        res, calls = self.scan(["1"], settle=15)
        self.assertEqual(calls, [])
        res, calls = self.scan(["1"], settle=5)
        self.assertEqual(self.tags(calls), ["1"])

    def test_scope_all_has_its_own_directory(self):
        self.scan(["1"])
        res, calls = self.scan(["1"], scope="all")
        self.assertIn("scope=all", calls[0][2])
        allrecs = ws.load_records(ws.work_dir(self.out, "all"))
        self.assertEqual(allrecs["1"]["scope"], "all")
        self.assertEqual(ws.load_records(self.out)["1"]["scope"], "accessible")  # not replaced
        self.assertTrue(os.path.isfile(os.path.join(self.out, "1." + ws.SUITE + ".outcome.json")))
        self.assertTrue(os.path.isfile(os.path.join(self.out, "scope_all", "1." + ws.SUITE + ".outcome.json")))

    def test_head_is_scanned_only_when_named(self):
        res, calls = self.scan(["1", "HEAD"])
        self.assertEqual(self.tags(calls), ["1", "HEAD"])
        self.assertEqual(ws.safe_name("feature/x y"), "feature_x_y")

    def test_reopen_runs_from_the_kept_world_and_resumes(self):
        self.scan(["1", "2"], {"2": {"outcome": "unbootable", "kind": "hang", "reason": "r"}})
        res, calls = self.scan(["1", "2", "3"], mode="reopen")
        self.assertEqual(self.tags(calls), ["1"])
        self.assertEqual(sorted(res["no_world"]), ["2", "3"])
        cmd = calls[0][3]
        self.assertEqual(cmd[cmd.index("--from-world") + 1], os.path.join(self.out, "worlds", "1." + ws.SUITE))
        self.assertNotIn("--keep-world", cmd)
        rec = ws.load_records(self.out, "reopen")["1"]
        self.assertEqual((rec["outcome"], rec["summary"]["persisted"]), ("ok", 3))
        self.assertEqual(rec["grid_run_id"], ws.load_records(self.out)["1"]["run_id"])
        res, calls = self.scan(["1"], mode="reopen")
        self.assertEqual(calls, [])  # same grid run: nothing to redo
        self.scan(["1"], force=True)  # new grid run
        res, calls = self.scan(["1"], mode="reopen")
        self.assertEqual(self.tags(calls), ["1"])

    def test_new_grid_run_is_seen_within_one_clock_tick(self):
        with mock.patch.object(ws.time, "time", return_value=1000.0):
            self.scan(["1"])
            self.scan(["1"], mode="reopen")
            self.scan(["1"], force=True)
            _, calls = self.scan(["1"], mode="reopen")
        self.assertEqual(self.tags(calls), ["1"])


class GitRefsTest(unittest.TestCase):
    def test_default_refs_are_tags_and_head_only_when_named(self):
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@t")
        with tempfile.TemporaryDirectory() as d:
            for args in (("init", "-q"), ("commit", "-q", "--allow-empty", "-m", "a"), ("tag", "2"), ("tag", "10")):
                subprocess.run(["git", *args], cwd=d, env=env, check=True, capture_output=True)
            self.assertEqual(sorted(ws.git_tags(d)), ["10", "2"])
            out = os.path.join(d, "o")
            buf = io.StringIO()
            with redirect_stdout(buf):
                ws.main(["--dry-run", "--no-reopen", "--out", out], game_repo=d)
                ws.main(["--dry-run", "--no-reopen", "--out", out, "HEAD"], game_repo=d)
            self.assertEqual(buf.getvalue(), "grid 2\ngrid 10\ngrid HEAD\n")
            buf = io.StringIO()
            with redirect_stdout(buf):
                ws.main(["--dry-run", "--out", out, "--scope", "all", "--settle", "15", "2"], game_repo=d)
            self.assertEqual(buf.getvalue(), "grid 2\nreopen 2 (if grid ok)\n")
            self.assertFalse(os.path.exists(out), "a dry run writes nothing")

    def test_bad_settle_is_a_usage_error(self):
        err = io.StringIO()
        with self.assertRaises(SystemExit), redirect_stderr(err):
            ws.main(["--settle", "31"], game_repo=".")
        self.assertIn("usage: devkit scan", err.getvalue())
        self.assertIn("devkit scan: error:", err.getvalue())
        self.assertNotIn("world_scan", err.getvalue())


class DryRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = self.tmp.name
        patcher = mock.patch.object(ws, "bad_ref_text", return_value="")
        patcher.start()
        self.addCleanup(patcher.stop)

    def listed(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf), mock.patch.object(ws, "run_tag") as run_tag:
            self.assertEqual(ws.main(["--dry-run", "--out", self.out, *argv], game_repo="."), 0)
        run_tag.assert_not_called()
        return buf.getvalue().splitlines()

    def record(self, tag, mode="grid", **kw):
        rec = {"tag": tag, "outcome": "ok", "rules": ws.run_outcome.RULES, "settle": 2, "scope": "accessible", "run_id": "g" + tag}
        rec.update(kw)
        os.makedirs(os.path.join(self.out, ws.RECORD_DIRS[mode]), exist_ok=True)
        with open(ws.record_path(self.out, tag, mode), "w", encoding="utf-8") as f:
            json.dump(rec, f)

    def test_one_ref_per_line_in_scan_order(self):
        order = ["1", "HEAD", "2", "4", "3"]
        self.assertEqual(self.listed("4", "1", "HEAD", "3", "2"),
                         ["grid " + t for t in order] + ["reopen %s (if grid ok)" % t for t in order])
        self.assertEqual(os.listdir(self.out), [])

    def test_settle_defaults_like_a_real_scan(self):
        self.record("4", settle=5)
        self.assertEqual(self.listed("4"), ["grid 4", "reopen 4 (if grid ok)"])
        self.assertEqual(self.listed("--settle", "5", "4"), ["reopen 4"])

    def test_skip_rules_of_both_passes(self):
        self.record("1")  # built, not reopened
        self.record("2")  # done
        self.record("2", "reopen", grid_run_id="g2")
        self.record("3")  # world made again since the reopen
        self.record("3", "reopen", grid_run_id="old")
        self.record("4", outcome="unbootable")  # no world to reopen
        refs = ["1", "2", "3", "4"]
        self.assertEqual(self.listed(*refs), ["reopen 1", "reopen 3"])
        self.assertEqual(self.listed("--no-reopen", *refs), [])
        self.assertEqual(len(self.listed("--force", *refs)), 8)

    def test_lists_what_a_scan_then_runs(self):
        self.record("1")
        self.record("2", settle=9)
        listed = [line.replace(" (if grid ok)", "") for line in self.listed("1", "2", "3")]
        ran = []

        def run_tag(game_repo, tag, out, timeout, runner, mode, settle, scope, **kw):
            ran.append("%s %s" % (mode, tag))
            rec = ws.build_record(tag, {"outcome": "ok"}, ws.parse_summary(summary()),
                                  grid_run_id=kw.get("grid_run_id"))
            return rec, ""

        with mock.patch.object(ws, "run_tag", run_tag), redirect_stdout(io.StringIO()):
            self.assertEqual(ws.main(["--out", self.out, "1", "2", "3"], game_repo="."), 0)
        self.assertEqual(ran, listed)
        self.assertEqual(self.listed("1", "2", "3"), [])


class RemovedWordTest(unittest.TestCase):
    def test_old_words_exit_64_and_name_the_new_form(self):
        new = {"run": "`devkit scan [REF...]`", "reopen": "`devkit scan [REF...]`",
               "list": "`devkit scan --dry-run [REF...]`"}
        for word, form in new.items():
            for argv in ([word], [word, "--force", "1"], [word, "--help"], ["--force", word],
                         ["--dry-run", "1", word]):
                err = io.StringIO()
                with self.subTest(argv=argv), redirect_stderr(err), mock.patch.object(ws, "scan") as scan, \
                        mock.patch.object(ws, "bad_ref_text") as check:
                    self.assertEqual(ws.main(argv, game_repo="."), 64)
                    self.assertIn("`%s` was removed; use %s" % (word, form), err.getvalue())
                    scan.assert_not_called()
                    check.assert_not_called()


class IndexTest(unittest.TestCase):
    def records(self):
        s = ws.parse_summary(summary(
            skipped_count=1, skipped=[{"name": "a:b", "reason": "r"}], settle=15, late_error_count=2,
            late_errors=["ERROR[Server]: late | x"], late_meta_count=1, late_meta=[{"name": "m:n"}],
            vanished_count=1, vanished=[{"name": "p:q", "to": "air", "early": False}]))
        return {
            "1": ws.build_record("1", {"outcome": "ok"}, s, log=LOG),
            "2": ws.build_record("2", {"outcome": "missing_deps", "reason": "needs x"}),
            "HEAD": ws.build_record("HEAD", {"outcome": "ok"}, ws.parse_summary(summary())),
        }

    def test_index_lists_skips_and_wording(self):
        recs = self.records()
        reopen = {"1": ws.build_record("1", {"outcome": "ok"}, ws.parse_reopen(reopen_summary(persisted=2, changed=1)))}
        text = ws.render_index(recs, ["1", "2", "3"], reopen=reopen)
        self.assertIn("verified headless", text)
        self.assertIn("3 refs recorded: 2 ok, 0 unsupported, 1 unbootable. 1 tags not recorded.", text)
        self.assertIn("1 worlds reopened with the same ref (1 ok).", text)
        self.assertIn("- `3`: not recorded", text)
        self.assertIn("| 1 | ok | none | 3 / 3 | 1 | 0 | 1 | 15 s | 2 | 1 | 2 / 3 (1 changed, 0 missing)"
                      " | none (older world) | 2 | 2 | adapter |", text)
        self.assertIn("| 2 | unbootable | none | - |", text)
        self.assertIn("| HEAD (not a tag) | ok |", text)
        self.assertIn("`a:b`", text)
        self.assertIn("Luanti 5.18.0", text)

    def pair(self, grid_compat, reopen_compat, grid_run_id="g"):
        """Return (grid record, reopen record); a compat of None drops the field."""
        grid = ws.build_record("1", {"outcome": "ok"}, ws.parse_summary(summary()), run_id="g")
        again = ws.build_record("1", {"outcome": "ok"}, ws.parse_reopen(reopen_summary()),
                                grid_run_id=grid_run_id)
        for rec, compat in ((grid, grid_compat), (again, reopen_compat)):
            rec["compat"] = compat
            if compat is None:
                del rec["compat"]
        return grid, again

    def test_index_shows_shims_of_both_passes(self):
        x = ["reused_defs"]
        cases = (  # grid, reopen, shim cell, reopen shim cell, listed as different
            (x, x, "reused_defs", "reused_defs", False),
            (x, [], "reused_defs", "none", True),
            ([], x, "none", "reused_defs", True),
            (["a", "b"], ["a"], "a,b", "a", True),
            (None, None, "unknown", "unknown", False),
            (None, x, "unknown", "reused_defs", False),
            ([], None, "none", "unknown", False),
        )
        for grid_compat, reopen_compat, first, second, differs in cases:
            with self.subTest(grid=grid_compat, reopen=reopen_compat):
                grid, again = self.pair(grid_compat, reopen_compat)
                text = ws.render_index({"1": grid}, ["1"], reopen={"1": again})
                self.assertIn("| 1 | ok | %s | 3 / 3 |" % first, text)
                self.assertIn("| 3 / 3 | %s | 0 | 0 |" % second, text)
                self.assertIn("Reopened with other shims than the grid run: %s." % ("1" if differs else "none known"),
                              text)

    def test_index_does_not_compare_shims_across_worlds(self):
        grid, again = self.pair(["reused_defs"], [], grid_run_id="old")
        text = ws.render_index({"1": grid}, ["1"], reopen={"1": again})
        self.assertIn("| none (older world) |", text)
        self.assertIn("than the grid run: none known.", text)

    def test_index_without_reopen_or_in_probes(self):
        grid, _ = self.pair(None, [])
        text = ws.render_index({"1": grid}, ["1"], probes={"1": grid})
        self.assertIn("| - | - | 0 | 0 |", text)  # reopened, reopen shims
        self.assertIn("| 1 | ok | unknown | 3 / 3 | 0 | 0 | 0 | - |", text)  # probe row
        failed = ws.build_record("2", {"outcome": "unbootable", "compat": "reused_defs"})
        text = ws.render_index({"1": grid}, ["1", "2"], probes={"2": failed})
        self.assertIn("| 2 | unbootable | reused_defs | - | - | - |", text)

    def test_log_error_and_late_sections(self):
        text = ws.render_index(self.records(), ["1", "2"])
        part = text[text.index("## Tags With Log Errors"):text.index("## Skipped Tags")]
        self.assertIn("- 1: 2 errors, 2 warnings; `ERROR[Server]: boom`", part)
        self.assertIn("- 1 (settle 15 s):", part)
        self.assertIn("2 new ERROR lines (first: `ERROR[Server]: late / x`)", part)
        self.assertIn("meta/inventory appeared late on `m:n`", part)
        self.assertIn("`p:q -> air (during settle)`", part)
        self.assertNotIn("HEAD (not a tag): ", part)  # no findings on the clean ref

    def test_probe_section_only_with_probes(self):
        recs = self.records()
        self.assertNotIn("Scope All Probes", ws.render_index(recs, ["1"]))
        probe = ws.build_record("1", {"outcome": "ok"}, ws.parse_summary(summary(
            scope="all", vanished_count=1, vanished=[{"name": "p:q", "to": "air", "early": True}])))
        text = ws.render_index(recs, ["1"], probes={"1": probe})
        self.assertIn("## Scope All Probes", text)
        self.assertIn("`p:q -> air (early)`", text)
        self.assertIn("cause of a vanish is recorded only where a probe shows it", text)

    def test_reopen_cell(self):
        self.assertEqual(ws.reopen_cell(None), "-")
        bad = ws.build_record("1", {"outcome": "unsupported", "kind": "suite", "reason": "r"})
        self.assertEqual(ws.reopen_cell(bad), "unsupported")
        ok = ws.build_record("1", {"outcome": "ok"}, ws.parse_reopen(reopen_summary(persisted=1, missing=2)))
        self.assertEqual(ws.reopen_cell(ok), "1 / 3 (0 changed, 2 missing)")

    def test_index_is_stamped(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "o")
            os.makedirs(os.path.join(out, "records"))
            with open(ws.record_path(out, "1"), "w", encoding="utf-8") as f:
                json.dump(self.records()["1"], f)
            text = ws.build_index(d, out)
        self.assertEqual(text.split("\n")[0], "# Per-Tag Worlds Index")
        self.assertIn("Repo HEAD:", text.split("\n")[2])


class ExitCodeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = self.tmp.name
        patcher = mock.patch.object(ws, "bad_ref_text", return_value="")
        patcher.start()
        self.addCleanup(patcher.stop)

    def call(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = ws.main([*argv, "--out", self.out], game_repo=".")
        return rc, out.getvalue(), err.getvalue()

    def test_tool_error_exits_70_after_the_remaining_refs(self):
        grid = {t: {"tag": t, "outcome": "ok", "rules": ws.run_outcome.RULES, "run_id": t, "settle": 2, "scope": "accessible"}
                for t in ("1", "2", "3")}
        for mode in ("grid", "reopen"):
            ran = []

            def run_tag(game_repo, tag, out, timeout, runner, mode, *args, **kw):
                ran.append((mode, tag))
                return None, "error: checkout"

            # In the reopen case the grid records are current, so only reopen has work.
            records = grid if mode == "reopen" else {}
            with self.subTest(mode=mode), mock.patch.object(ws, "run_tag", run_tag), \
                    mock.patch.object(ws, "load_records", lambda out, m="grid": records if m == "grid" else {}):
                rc, out, _ = self.call("1", "2", "3")
                self.assertEqual(rc, 70)
                self.assertEqual(sorted(ran), [(mode, t) for t in ("1", "2", "3")])
                self.assertIn("%s: done 0, tool errors 3, left 0" % mode, out)

    def test_failed_grid_run_is_not_reopened_from_its_old_world(self):
        old = {t: {"tag": t, "outcome": "ok", "run_id": t, "settle": 9, "scope": "accessible"} for t in ("1", "2")}
        ran = []

        def run_tag(game_repo, tag, out, timeout, runner, mode, *args, **kw):
            ran.append((mode, tag))
            if (mode, tag) == ("grid", "1"):
                return None, "error: checkout"
            return ws.build_record(tag, {"outcome": "ok"}, ws.parse_summary(summary())), ""

        records = lambda out, mode="grid": old if mode == "grid" else {}  # noqa: E731
        with mock.patch.object(ws, "run_tag", run_tag), mock.patch.object(ws, "load_records", records):
            rc, _, _ = self.call("1", "2")
        self.assertEqual(rc, 70)
        self.assertEqual(ran, [("grid", "1"), ("grid", "2"), ("reopen", "2")])

    def test_no_reopen_runs_the_grid_pass_only(self):
        rec = ws.build_record("1", {"outcome": "ok"}, ws.parse_summary(summary()))
        with mock.patch.object(ws, "run_tag", return_value=(rec, "")) as run_tag:
            rc, out, _ = self.call("--no-reopen", "1")
        self.assertEqual((rc, run_tag.call_count), (0, 1))
        self.assertNotIn("reopen", out)

    def test_budget_is_shared_by_both_passes(self):
        now = [1000.0]
        ran = []

        def run_tag(game_repo, tag, out, timeout, runner, mode, *args, **kw):
            ran.append((mode, tag))
            now[0] += 10
            rec = ws.build_record(tag, {"outcome": "ok"}, ws.parse_summary(summary()),
                                  grid_run_id=kw.get("grid_run_id"))
            return rec, ""

        with mock.patch.object(ws, "run_tag", run_tag), mock.patch.object(ws.time, "time", lambda: now[0]):
            rc, out, _ = self.call("--budget", "25", "1", "2")
            self.assertEqual((rc, ran), (0, [("grid", "1"), ("grid", "2"), ("reopen", "1")]))
            self.assertIn("reopen: done 1, tool errors 0, left 1", out)
            del ran[:]
            self.call("--budget", "25", "1", "2")
        self.assertEqual(ran, [("reopen", "2")])  # a rerun resumes

    def test_one_tool_error_among_good_refs_exits_70(self):
        rec = ws.build_record("1", {"outcome": "unbootable", "kind": "hang"})
        results = [(None, "driver timeout"), (rec, ""), (rec, "")]
        with mock.patch.object(ws, "run_tag", side_effect=results):
            rc, out, _ = self.call("1", "2", "3")
        self.assertEqual(rc, 70)
        self.assertIn("grid: done 2, tool errors 1, left 0", out)

    def test_recorded_failures_and_budget_stop_exit_0(self):
        rec = ws.build_record("1", {"outcome": "unbootable", "kind": "hang"})
        with mock.patch.object(ws, "run_tag", return_value=(rec, "")):
            self.assertEqual(self.call("1")[0], 0)
        rc, out, _ = self.call("--budget", "-1", "2")
        self.assertEqual(rc, 0)
        self.assertIn("left 1", out)

    def test_interrupt_wins_over_tool_errors(self):
        got = []

        def run_tag(game_repo, tag, *args, **kw):
            if got:
                os.kill(os.getpid(), ws.signal.SIGINT)
            got.append(tag)
            return None, "error: checkout"

        with mock.patch.object(ws, "run_tag", run_tag):
            rc, _, err = self.call("1", "2", "3")
        self.assertEqual(rc, 130)
        self.assertEqual(len(got), 2)
        self.assertIn("grid: done 0, tool errors 1, left 2", err)

    def test_timeout_range_is_checked_before_any_ref(self):
        for extra in ((), ("--dry-run",)):
            for bad in ("-1", "0", "9", "271"):
                with self.subTest(extra=extra, timeout=bad), mock.patch.object(ws, "scan") as scan:
                    rc, out, err = self.call(*extra, "--timeout", bad, "1")
                    self.assertEqual((rc, out), (64, ""))
                    self.assertEqual(err, "devkit scan: --timeout must be 10..270\n")
                    scan.assert_not_called()

    def test_timeout_bounds_are_accepted(self):
        res = {"done": [], "errors": {}, "left": [], "no_world": [], "interrupted": False}
        for good in ("10", "270"):
            with self.subTest(timeout=good), mock.patch.object(ws, "scan", return_value=res) as scan:
                self.assertEqual(self.call("--timeout", good, "1")[0], 0)
                self.assertEqual(scan.call_args[0][3], int(good))


class DefaultsTest(unittest.TestCase):
    def test_timeout_default_is_the_run_default(self):
        self.assertEqual(ws.scan_parser().parse_args([]).timeout, 200)

    def test_out_defaults_under_the_run_folder(self):
        with mock.patch.object(tempfile, "gettempdir", return_value="/t"):
            want = os.path.join(ws.devkit_run.default_out_dir("."), "scan")
            game = os.path.basename(os.getcwd())
            self.assertEqual(want, os.path.join("/t", "devkit_out", game, "scan"))
            self.assertEqual(ws.scan_out(None, "."), want)
            with mock.patch.object(ws, "build_index", return_value="") as build:
                self.assertEqual(ws.index_main([], "."), 0)
            self.assertEqual(build.call_args[0][1], want)


class UnknownRefTest(unittest.TestCase):
    HINT = "(see `git tag` / `git branch -a`)"

    def setUp(self):
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@t")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = os.path.join(self.tmp.name, "repo")
        os.mkdir(self.repo)
        for args in (("init", "-q"), ("commit", "-q", "--allow-empty", "-m", "a"), ("tag", "2")):
            subprocess.run(["git", *args], cwd=self.repo, env=env, check=True, capture_output=True)
        self.out = os.path.join(self.tmp.name, "out")

    def call(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = ws.main([*argv], game_repo=self.repo)
        return rc, out.getvalue(), err.getvalue()

    def test_scan_and_dry_run_name_the_unknown_ref_and_exit_64(self):
        for extra in ((), ("--dry-run",)):
            with self.subTest(extra=extra), mock.patch.object(ws, "scan") as scan:
                rc, out, err = self.call(*extra, "--out", self.out, "2", "nope")
                self.assertEqual(rc, 64)
                self.assertEqual(out, "")
                self.assertEqual(err, "devkit scan: unknown ref: nope %s\n" % self.HINT)
                scan.assert_not_called()

    def test_malformed_ref_is_rejected_before_git_sees_it(self):
        rc, _, err = self.call("--out", self.out, "--", "-x")
        self.assertEqual((rc, err), (64, "devkit scan: bad ref: -x\n"))

    def test_known_refs_and_the_default_tag_set_still_work(self):
        rc, out, err = self.call("--dry-run", "--no-reopen", "--out", self.out, "2", "HEAD")
        self.assertEqual((rc, out, err), (0, "grid 2\ngrid HEAD\n", ""))
        rc, out, _ = self.call("--dry-run", "--no-reopen", "--out", self.out)
        self.assertEqual((rc, out), (0, "grid 2\n"))


if __name__ == "__main__":
    unittest.main()
