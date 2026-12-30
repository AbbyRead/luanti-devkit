"""A server that fails after the suite passed must not pass, fresh or recorded."""

import os
import subprocess
import sys
import tempfile
import unittest

TOOLS = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, TOOLS)
sys.path.insert(0, os.path.join(TOOLS, "headless"))
import devkit_fixture as df  # noqa: E402
import paths  # noqa: E402
import run_outcome as ro  # noqa: E402
import world_scan as ws  # noqa: E402

# Passes every suite, then exits with $FAKE_STATUS when the suite is $FAKE_FAIL.
FAKE_SERVER = r'''#!/usr/bin/env python3
import os, re, sys
args = sys.argv[1:]
if "--version" in args:
    print("Luanti 9.9.9 (Linux)")
    sys.exit(0)
if "--help" in args:
    sys.exit(0)
def opt(name):
    return args[args.index(name) + 1]
world = opt("--world")
with open(opt("--config")) as f:
    suite = re.search(r"^devkit_selftest_suite = (\w+)$", f.read(), re.M).group(1)
with open(os.path.join(world, "selftest_%s.json" % suite), "w") as f:
    f.write('{"suite": "%s", "ok": true, "results": {}, "errors": [], "engine": "9.9.9"}' % suite)
open(os.path.join(world, "fixture_manifest.json"), "w").close()
failing = os.environ.get("FAKE_FAIL") == suite
with open(opt("--logfile"), "w") as f:
    f.write("t: ACTION[Main]: [devkit_selftest] %s ok\n" % suite)
    if failing:
        f.write("t: ERROR[Main]: ServerError: AsyncErr: boom\n")
sys.exit(int(os.environ.get("FAKE_STATUS", "1")) if failing else 0)
'''


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


class FixtureShTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.game = os.path.join(self.tmp, "game")
        write(os.path.join(self.game, "game.conf"), "name = g\n")
        os.makedirs(os.path.join(self.game, "mods"))
        self.fake = write(os.path.join(self.tmp, "fake"), FAKE_SERVER)
        os.chmod(self.fake, 0o755)

    def fixture(self, fail=""):
        env = dict(os.environ, LUANTI_BIN=self.fake, FAKE_FAIL=fail, TMPDIR=self.tmp,
                   DEVKIT_GAME_REPO=self.game, DEVKIT_FIXTURE_NAMES=write(os.path.join(self.tmp, "n.json"), "{}"))
        p = subprocess.run([df.FIXTURE_SH, "v1", self.game, os.path.join(self.tmp, "out")], env=env,
                           capture_output=True, text=True, timeout=120)
        return p.returncode, p.stdout + p.stderr

    def test_clean_exit_passes(self):
        code, out = self.fixture()
        self.assertEqual(code, 0, out)

    def test_server_failure_fails_that_step(self):
        for step, other in (("build", "verify"), ("verify", "build")):
            code, out = self.fixture("fixture_" + step)
            self.assertEqual(code, 1, out)
            self.assertIn("\n%s: failed\n" % step, out)
            self.assertIn("\n%s: ok\n" % other, out)
            self.assertRegex(out, r"(?m)^fixture\.sh: %s .*ServerError: AsyncErr: boom" % step)


class RecordedPassTest(unittest.TestCase):
    """Records made under older verdict rules may be false passes."""

    def test_rules_change_the_cache_key(self):
        with tempfile.TemporaryDirectory() as d:
            project = paths.load(game_repo=d)
            before = df.suite_hash(project, {})
            self.addCleanup(setattr, ro, "RULES", ro.RULES)
            df.dr.run_outcome.RULES = ro.RULES + 1
            self.assertNotEqual(df.suite_hash(project, {}), before)

    def test_scan_reruns_old_passes_only(self):
        base = {"settle": 2, "scope": "accessible", "run_id": "g", "grid_run_id": "g"}
        recs = {"1": dict(base, outcome="ok"), "2": dict(base, outcome="ok", rules=ro.RULES),
                "3": dict(base, outcome="unbootable")}
        self.assertEqual(ws.pending(["1", "2", "3"], recs), ["1"])
        grid = {t: dict(base, outcome="ok", rules=ro.RULES) for t in ("1", "2")}
        self.assertEqual(ws.pending_reopen(["1", "2"], grid, recs)[0], ["1"])

    def test_new_scan_records_carry_the_rules(self):
        rec = ws.build_record("v1", {"outcome": "unsupported", "commit": "c"})
        self.assertEqual(rec["rules"], ro.RULES)


if __name__ == "__main__":
    unittest.main()
