"""legacy_tips.sh failure handling, with a stub run.sh (no engine).

Run: python3 migration/tests/test_legacy_tips_sh.py
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

MIGRATION = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEVKIT = os.path.dirname(MIGRATION)

# A run whose result file the parser rejects (or that never wrote one).
FAKE_RUN = """#!/usr/bin/env bash
run=$(mktemp -d "$TMPDIR/devkit_headless.XXXXXX")
mkdir "$run/world"
[ -z "$FAKE_RESULT" ] || echo "$FAKE_RESULT" >"$run/world/selftest_legacy_tips.json"
echo "run dir: $run"
exit "${FAKE_EXIT:-0}"
"""


class LegacyTipsShTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = self._tmp.name
        self.tools = os.path.join(base, "devkit")
        shutil.copytree(DEVKIT, self.tools, ignore=shutil.ignore_patterns(".git", "__pycache__", "games"))
        with open(os.path.join(self.tools, "headless", "run.sh"), "w") as f:
            f.write(FAKE_RUN)
        self.game = os.path.join(base, "game")
        os.makedirs(os.path.join(self.game, "mods"))
        with open(os.path.join(self.game, "game.conf"), "w") as f:
            f.write("name = fake\n")
        self.tmpdir = os.path.join(base, "tmp")
        os.mkdir(self.tmpdir)

    def tearDown(self):
        self._tmp.cleanup()

    def run_tool(self, result, status=0):
        env = dict(os.environ, TMPDIR=self.tmpdir, FAKE_RESULT=result, FAKE_EXIT=str(status), DEVKIT_GAME_REPO=self.game)
        script = os.path.join(self.tools, "migration", "headless", "legacy_tips.sh")
        return subprocess.run(["bash", script, self.game], env=env, capture_output=True, text=True, timeout=60)

    def check(self, result, needle, status=0):
        out = self.run_tool(result, status)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn(needle, out.stdout + out.stderr)
        self.assertEqual(os.listdir(self.tmpdir), [], "temp dirs left behind")

    def result(self, ok, *errors):
        return json.dumps({"suite": "legacy_tips", "ok": ok, "errors": list(errors), "results": {}, "engine": "x"})

    def test_a_failed_suite_says_why(self):
        self.check(self.result(False, "boom in suite"), "boom in suite")

    def test_a_failed_server_run_says_so(self):
        self.check("", "legacy_tips.sh:", status=1)

    def test_a_missing_result_says_so(self):
        self.check("", "PARSE FAILURE")

    def test_a_missing_report_input_is_not_success(self):
        self.check(self.result(True), "legacy_tips.sh:")


if __name__ == "__main__":
    unittest.main()
