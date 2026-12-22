"""Run: python3 tests/test_devkit_probe.py"""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "headless"))
import devkit_probe as dp  # noqa: E402

GOOD = {name: {"ok": True} for name in dp.SECTIONS}


class ClassifyTest(unittest.TestCase):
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
        if result is None:
            lines.append("result: MISSING")
        else:
            lines.append("result: " + self.write("result.json", json.dumps(result)))
        lines.append("exit status: " + status)
        return "\n".join(lines)

    def test_ok(self):
        row = dp.classify("49", self.run_text({"results": dict(GOOD, api={"missing": []}), "engine": "5.18.0"}))
        self.assertEqual(row["outcome"], "ok")
        self.assertTrue(row["boots"])
        self.assertEqual(row["reason"], "")

    def test_unsupported_section_failure(self):
        res = dict(GOOD, swap={"ok": False, "reason": "did not stick"})
        row = dp.classify("7", self.run_text({"results": res}))
        self.assertEqual(row["outcome"], "unsupported")
        self.assertIn("swap: did not stick", row["reason"])
        self.assertEqual(dp.cell(row, "swap"), "FAIL")
        self.assertEqual(dp.cell(row, "grid"), "ok")

    def test_unsupported_missing_section(self):
        res = {k: v for k, v in GOOD.items() if k != "emerge"}
        row = dp.classify("7", self.run_text({"results": res}))
        self.assertEqual(row["outcome"], "unsupported")
        self.assertIn("emerge: no result", row["reason"])

    def test_unsupported_suite_errors(self):
        row = dp.classify("7", self.run_text({"results": {}, "errors": ["boom"]}))
        self.assertEqual(row["outcome"], "unsupported")
        self.assertIn("boom", row["reason"])

    def test_suite_errors_are_short_and_counted(self):
        errors = ["/tmp/r/world/a.lua:1: x\nstack traceback:", "y", "z"]
        text = "run dir: /tmp/r\n" + self.run_text({"results": {}, "errors": errors})
        self.assertEqual(dp.classify("7", text)["reason"],
                         "probe suite failed: world/a.lua:1: x; y (+1 more)")

    def test_unbootable_missing_deps(self):
        log = "ERROR[Main]: Mod x:\n - copytool is missing: pipeworks\n"
        row = dp.classify("45.1", self.run_text(log=log + "unsatisfied dependencies\n", status="1"))
        self.assertEqual(row["outcome"], "unbootable")
        self.assertEqual(row["kind"], "missing_deps")
        self.assertIn("copytool needs pipeworks", row["reason"])
        self.assertFalse(row["boots"])

    def test_unbootable_hang(self):
        for status in ("124", "137"):
            row = dp.classify("9", self.run_text(status=status))
            self.assertEqual((row["outcome"], row["kind"]), ("unbootable", "hang"))

    def test_unbootable_crash(self):
        row = dp.classify("9", self.run_text(log="ERROR[Main]: Lua error in x\n", status="1"))
        self.assertEqual((row["outcome"], row["kind"]), ("unbootable", "crash"))
        self.assertIn("Lua error", row["reason"])

    def test_unbootable_crash_without_errors(self):
        row = dp.classify("9", self.run_text(status="1"))
        self.assertEqual(row["kind"], "crash")
        self.assertIn("no result file", row["reason"])

    def test_tool_error_is_error_and_records_nothing(self):
        text = "run.sh: tool error: Luanti server binary missing (set LUANTI_BIN)\n"
        row = dp.classify("49", text)
        self.assertEqual((row["outcome"], row["kind"], row["boots"]), ("error", "tool", False))
        with tempfile.TemporaryDirectory() as out:
            run = self.write("run.txt", text)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(dp.main(["classify", "--ref", "49", "--run-output", run, "--out", out]), 70)
            self.assertEqual(os.listdir(out), [])

    def test_bind_failure_is_error(self):
        log = "t: ERROR[Main]: SocketException: Failed to bind socket\n"
        row = dp.classify("49", self.run_text(None, log=log, status="1"))
        self.assertEqual((row["outcome"], row["kind"]), ("error", "bind"))

    def test_error_keeps_the_earlier_table_row(self):
        with tempfile.TemporaryDirectory() as out:
            good = self.run_text({"results": dict(GOOD, api={"missing": []}), "engine": "5.18.0"})
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(dp.main(["classify", "--ref", "49", "--run-output",
                                          self.write("a.txt", good), "--out", out]), 0)
            bad = "run.sh: tool error: x\n"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(dp.main(["classify", "--ref", "49", "--run-output",
                                          self.write("b.txt", bad), "--out", out]), 70)
            self.assertEqual([r["outcome"] for r in dp.load_rows(out)], ["ok"])

    def test_unbootable_setup(self):
        row = dp.classify("9", "cannot check out")
        self.assertEqual((row["outcome"], row["kind"]), ("unbootable", "setup"))

    def test_bad_result_json_is_not_booted(self):
        text = self.run_text(log="", status="1").replace("result: MISSING", "result: " + self.write("bad.json", "{"))
        self.assertEqual(dp.classify("9", text)["outcome"], "unbootable")


class TableTest(unittest.TestCase):
    def row(self, ref, outcome="ok", boots=True):
        return {"ref": ref, "boots": boots, "outcome": outcome, "reason": "a|b",
                "sections": {n: {"ok": True} for n in dp.SECTIONS} if boots else {}}

    def test_sort_numeric_with_head_last(self):
        refs = ["HEAD", "10", "9", "48.1", "48", "2", "45.1_hotfix_release", "45"]
        lines = dp.table([self.row(r) for r in refs]).splitlines()[2:]
        order = [ln.split("|")[1].strip() for ln in lines]
        self.assertEqual(order, ["2", "9", "10", "45", "45.1_hotfix_release", "48", "48.1", "HEAD"])

    def test_cells_and_pipe_escape(self):
        down = self.row("3", "unbootable", boots=False)
        down["kind"] = "hang"
        out = dp.table([down])
        self.assertIn("| 3 | NO | - | - | - | - | unbootable | [hang] a/b |", out)


if __name__ == "__main__":
    unittest.main()
