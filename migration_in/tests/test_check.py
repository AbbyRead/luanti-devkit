"""check.sh: step order, stop on first failure, exit code, --strict, --no-lua.

A spy stands in for python3 (env PYTHON) and busted (env BUSTED): it logs its
arguments and fails when a script name listed in SPY_FAIL appears in them.
Run: python3 mods/migrate/tools/tests/test_check.py
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(HERE)
SCRIPT = os.path.join(TOOLS_DIR, "check.sh")
SPY = """#!/bin/sh
case "$1" in
  *dumplib.py|*paths.py|*external_devkit.py) exec python3 "$@" ;;
esac
echo "$*" >> "$SPY_LOG"
case "$*" in *history_names.py*) [ -n "$SPY_UNCOVERED" ] && { echo "## UNCOVERED (1)"; echo "| x |"; exit 1; } ;; esac
for k in $SPY_FAIL; do
  case "$*" in *"$k"*) echo "boom in $k"; exit 7 ;; esac
done
exit 0
"""


def write_dump(folder, label):
    path = os.path.join(folder, "registry_%s.json" % label)
    with open(path, "w") as f:
        json.dump({"meta": {"label": label}, "nodes": {}, "lbms": [], "aliases": {}}, f)


@unittest.skipUnless(shutil.which("bash"), "needs bash")
class CheckTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name
        self.dumps = os.path.join(self.dir, "dumps")
        os.makedirs(self.dumps)
        write_dump(self.dumps, "1")
        write_dump(self.dumps, "HEAD")
        self.spy = os.path.join(self.dir, "spy.sh")
        with open(self.spy, "w") as f:
            f.write(SPY)
        os.chmod(self.spy, 0o755)
        self.log = os.path.join(self.dir, "spy.log")

    def run_script(self, *args, fail="", uncovered=""):
        env = dict(os.environ, PYTHON=self.spy, BUSTED=self.spy, SPY_LOG=self.log, SPY_FAIL=fail, SPY_UNCOVERED=uncovered, TMPDIR=self.dir)
        res = subprocess.run(["bash", SCRIPT, "-d", self.dumps] + list(args), capture_output=True, text=True, env=env, cwd=self.dir)
        calls = []
        if os.path.exists(self.log):
            with open(self.log) as f:
                calls = f.read().splitlines()
        return res, calls

    def test_all_pass_in_fixed_order(self):
        res, calls = self.run_script()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        order = ["manifest.py", "--ledger", "registry_diff.py", "history_names.py", "index --check", "unittest", "", "report_freshness.py"]
        self.assertEqual(len(calls), 8)
        for call, key in zip(calls, order):
            self.assertIn(key, call)
        self.assertIn("All migration checks passed.", res.stdout)

    def test_manifest_gets_old_and_new_dumps(self):
        _, calls = self.run_script()
        self.assertIn("--old", calls[0])
        self.assertIn("--new", calls[0])
        self.assertLess(calls[0].index("registry_1"), calls[0].index("registry_HEAD"))

    def test_stops_at_first_failure_and_propagates_code(self):
        res, calls = self.run_script(fail="registry_diff.py unittest")
        self.assertEqual(res.returncode, 7)
        self.assertEqual(len(calls), 3)
        self.assertIn("[3/8] registry_coverage FAILED (exit 7)", res.stdout)
        self.assertIn("boom in registry_diff.py", res.stdout)
        self.assertIn("rerun:", res.stdout)
        self.assertNotIn("python_tests", res.stdout)

    def test_history_uncovered_is_info_unless_strict(self):
        res, calls = self.run_script(uncovered="1")
        self.assertEqual(res.returncode, 0)
        self.assertIn("(info; --strict fails)", res.stdout)
        res, calls = self.run_script("--strict", uncovered="1")
        self.assertEqual(res.returncode, 1)
        self.assertIn("[4/8] history_coverage FAILED", res.stdout)
        self.assertIn("## UNCOVERED", res.stdout)

    def test_report_stamps_warn_only_unless_strict(self):
        _, calls = self.run_script()
        self.assertIn("report_freshness.py --warn-only", calls[-1])
        _, calls = self.run_script("--strict")
        self.assertIn("report_freshness.py", calls[-1])
        self.assertNotIn("--warn-only", calls[-1])

    def test_stale_reports_fail_with_the_tool_exit_code(self):
        res, _ = self.run_script("--strict", fail="report_freshness.py")
        self.assertEqual(res.returncode, 7)
        self.assertIn("[8/8] report_stamps FAILED (exit 7)", res.stdout)

    def test_no_lua_skips_busted(self):
        res, calls = self.run_script("--no-lua")
        self.assertEqual(res.returncode, 0)
        self.assertIn("skipped (--no-lua)", res.stdout)
        self.assertEqual(len(calls), 7)

    def test_missing_busted_is_a_failure(self):
        env = dict(os.environ, PYTHON=self.spy, BUSTED="no_such_busted_xyz", SPY_LOG=self.log, SPY_FAIL="", SPY_UNCOVERED="", TMPDIR=self.dir)
        res = subprocess.run(["bash", SCRIPT, "-d", self.dumps], capture_output=True, text=True, env=env, cwd=self.dir)
        self.assertEqual(res.returncode, 2)
        self.assertIn("not found", res.stdout)

    def fake_devkit(self):
        """A devkit whose runner stops before launching."""
        d = os.path.join(self.dir, "devkit")
        os.makedirs(os.path.join(d, "headless"))
        for name, text in (("devkit.py", ""), ("headless/run.sh", "exit 2\n")):
            with open(os.path.join(d, name), "w") as f:
                f.write(text)
        return d

    def test_engine_without_devkit_stops_before_step_1(self):
        with mock.patch.dict(os.environ, {"MIGRATE_DEVKIT": os.path.join(self.dir, "none")}):
            res, calls = self.run_script("--engine")
        self.assertEqual(res.returncode, 2)
        self.assertEqual((res.stdout, calls), ("", []))
        self.assertTrue(res.stderr.startswith("check.sh --engine: tool error: needs devkit."), res.stderr)
        self.assertEqual(res.stderr.count("tool error"), 1)

    def test_engine_adds_step_9_and_stops_on_setup_failure(self):
        with mock.patch.dict(os.environ, {"MIGRATE_DEVKIT": self.fake_devkit()}):
            res, _ = self.run_script("--no-lua", "--engine")
        self.assertIn("[1/9] manifest", res.stdout)
        self.assertIn("[9/9] boot_ported FAILED (exit 2)", res.stdout)
        self.assertEqual(res.returncode, 2)

    def test_default_run_has_no_engine_step(self):
        res, _ = self.run_script("--no-lua")
        self.assertNotIn("boot_ported", res.stdout)

    def test_bad_option_exits_2(self):
        res, _ = self.run_script("--nope")
        self.assertEqual(res.returncode, 2)


if __name__ == "__main__":
    unittest.main()
