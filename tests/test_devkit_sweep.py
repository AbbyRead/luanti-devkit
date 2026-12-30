"""`devkit sweep`: ordering, shim retry, resume and exit codes, without an engine.

Run: python3 tests/test_devkit_sweep.py
"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import devkit_run as dr  # noqa: E402
import devkit_sweep  # noqa: E402
import paths  # noqa: E402

SHIM = "reused_defs"
TAGS = ("v10.0.0", "v2.0.0", "v2.1.0", "nightly")


class Runner:
    """Stand in for devkit_run.run; outcomes[(ref, suite, shimmed)] defaults to ok."""

    def __init__(self):
        self.outcomes, self.calls, self.now, self.stop_at = {}, [], 0, None

    def __call__(self, game_repo, ref, suite, extra, timeout, out_dir, env, project):
        shimmed = bool(env.get("DEVKIT_COMPAT"))
        self.calls.append((ref, suite, shimmed))
        if self.calls[-1] == self.stop_at:
            raise KeyboardInterrupt
        self.now += 100
        outcome = self.outcomes.get(self.calls[-1], "ok")
        os.makedirs(out_dir, exist_ok=True)
        if suite == "mapgen" and outcome == "ok":
            with open(os.path.join(out_dir, dr.safe_stem(ref, suite) + ".result.json"), "w") as f:
                json.dump({"results": {"seen": {"biomes": 7}}}, f)
        reason = "" if outcome == "ok" else "%s broke%s" % (suite, " with shims" if shimmed else "")
        return {"outcome": outcome, "reason": reason, "engine": "9.9.9"}


class SweepTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.game_repo = os.path.join(self.tmp, "game")
        os.makedirs(self.game_repo)
        self.git("init", "-q")
        self.commit("one")
        for tag in TAGS:
            self.git("tag", tag)
        self.engine = os.path.join(self.tmp, "luantiserver")
        self.write_engine("echo Luanti 9.9.9")
        self.runner = Runner()

    def git(self, *args):
        subprocess.run(["git", "-C", self.game_repo, "-c", "user.name=t", "-c", "user.email=t@t"] + list(args),
                       check=True, capture_output=True)

    def commit(self, text):
        with open(os.path.join(self.game_repo, "file"), "w") as f:
            f.write(text)
        self.git("add", "file")
        self.git("commit", "-qm", text)

    def write_engine(self, body):
        with open(self.engine, "w") as f:
            f.write("#!/bin/sh\n%s\n" % body)
        os.chmod(self.engine, 0o755)

    def sweep(self, *args, **env):
        """Return (exit code, {tag: cells}, stdout, the runs made)."""
        self.runner.calls = []
        out, err = io.StringIO(), io.StringIO()
        env = dict({"PATH": os.environ["PATH"], "LUANTI_BIN": self.engine}, **env)
        project = paths.load(game_repo=self.game_repo)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = devkit_sweep.main(["--out", os.path.join(self.tmp, "out")] + list(args), game_repo=self.game_repo,
                                   run_fn=self.runner, env=env, project=project,
                                   clock=lambda: self.runner.now)
        self.err = err.getvalue()
        rows = [[c.strip() for c in ln.strip("|").split("|")] for ln in out.getvalue().splitlines()
                if ln.startswith("|")]
        return rc, {r[0]: r[1:] for r in rows[2:]}, out.getvalue(), self.runner.calls

    def test_all_version_tags_in_version_order(self):
        rc, rows, out, calls = self.sweep()
        self.assertEqual(rc, 0)
        self.assertEqual(list(rows), ["v2.0.0", "v2.1.0", "v10.0.0"])
        self.assertEqual(calls[:2], [("v2.0.0", "boot", False), ("v2.0.0", "mapgen", False)])
        self.assertEqual(rows["v2.0.0"], ["ok", "ok", "-", "7", "-"])
        self.assertIn("not version tags (ignored): nightly", self.err)
        self.assertIn("3 refs: 3 pass, 0 pass only with shims, 0 fail, 0 error, 0 pending", out)

    def test_explicit_refs_keep_their_order(self):
        _, rows, _, _ = self.sweep("v10.0.0", "v2.0.0", "v10.0.0")
        self.assertEqual(list(rows), ["v10.0.0", "v2.0.0"])

    def test_mapgen_only_after_boot_passed(self):
        self.runner.outcomes[("v2.0.0", "boot", False)] = "unbootable"
        rc, rows, _, calls = self.sweep("v2.0.0")
        self.assertEqual((rc, calls), (2, [("v2.0.0", "boot", False)]))
        self.assertEqual(rows["v2.0.0"], ["unbootable", "-", "-", "-", "boot broke"])

    def test_no_shim_run_without_opt_in_or_without_a_failure(self):
        self.sweep("--compat", SHIM, "v2.0.0")
        self.assertFalse(any(shimmed for _, _, shimmed in self.runner.calls))
        self.runner.outcomes[("v2.1.0", "boot", False)] = "unbootable"
        _, _, _, calls = self.sweep("v2.1.0")
        self.assertEqual(calls, [("v2.1.0", "boot", False)])

    def test_shim_retry_marks_the_row(self):
        self.runner.outcomes[("v2.0.0", "boot", False)] = "unbootable"
        rc, rows, out, calls = self.sweep("--compat", SHIM, "v2.0.0")
        self.assertEqual(calls, [("v2.0.0", "boot", False), ("v2.0.0", "boot", True), ("v2.0.0", "mapgen", True)])
        self.assertEqual(rows["v2.0.0"], ["ok+shim", "ok+shim", SHIM, "7", "without shims: boot broke"])
        self.assertEqual(rc, 0)
        self.assertIn("0 pass, 1 pass only with shims, 0 fail", out)
        self.assertIn("runs with help", out)

    def test_shim_for_mapgen_leaves_the_plain_boot_unmarked(self):
        self.runner.outcomes[("v2.0.0", "mapgen", False)] = "unsupported"
        _, rows, _, _ = self.sweep("--compat", SHIM, "v2.0.0")
        self.assertEqual(rows["v2.0.0"][:3], ["ok", "ok+shim", SHIM])

    def test_shim_that_does_not_help(self):
        for shimmed in (False, True):
            self.runner.outcomes[("v2.0.0", "boot", shimmed)] = "unbootable"
        rc, rows, _, _ = self.sweep("--compat", SHIM, "v2.0.0")
        self.assertEqual(rc, 2)
        self.assertEqual(rows["v2.0.0"], ["unbootable", "-", "-", "-", "boot broke (shims did not help)"])

    def test_shim_boot_that_reaches_a_failing_mapgen(self):
        self.runner.outcomes[("v2.0.0", "boot", False)] = "unbootable"
        self.runner.outcomes[("v2.0.0", "mapgen", True)] = "unsupported"
        rc, rows, out, _ = self.sweep("--compat", SHIM, "v2.0.0")
        self.assertEqual(rows["v2.0.0"][:3], ["ok+shim", "unsupported+shim", SHIM])
        self.assertEqual(rc, 1)
        self.assertIn("1 fail", out)

    def test_environment_shims_are_retried_too_and_can_be_turned_off(self):
        self.runner.outcomes[("v2.0.0", "boot", False)] = "unbootable"
        _, _, _, calls = self.sweep("v2.0.0", DEVKIT_COMPAT=SHIM)
        self.assertEqual(calls[0], ("v2.0.0", "boot", False))
        self.assertTrue(calls[1][2])
        _, _, _, calls = self.sweep("--force", "--compat", "", "v2.0.0", DEVKIT_COMPAT=SHIM)
        self.assertEqual(calls, [("v2.0.0", "boot", False)])

    def test_tool_error_is_shown_not_recorded_and_not_retried(self):
        self.runner.outcomes[("v2.0.0", "boot", False)] = "error"
        rc, rows, out, calls = self.sweep("--compat", SHIM, "v2.0.0", "v2.1.0")
        self.assertEqual(rc, 70)
        self.assertEqual(rows["v2.0.0"][:3], ["error", "-", "-"])
        self.assertEqual(rows["v2.1.0"][:2], ["ok", "ok"])
        self.assertNotIn(("v2.0.0", "boot", True), calls)
        self.assertIn("devkit fetch --game-repo %s --all" % self.game_repo, out)
        _, _, _, calls = self.sweep("v2.0.0", "v2.1.0")
        self.assertEqual(calls, [("v2.0.0", "boot", False)])

    def test_tool_error_in_the_shim_retry(self):
        self.runner.outcomes[("v2.0.0", "boot", False)] = "unbootable"
        self.runner.outcomes[("v2.0.0", "boot", True)] = "error"
        rc, rows, out, _ = self.sweep("--compat", SHIM, "v2.0.0")
        self.assertEqual(rc, 70)
        self.assertTrue(rows["v2.0.0"][4].startswith("shim retry error:"))
        self.assertIn("1 error", out)

    def test_reason_drops_folders_and_keeps_the_shim_note(self):
        text = "ModError: /opt/luanti/bin/../builtin/game/register.lua:263: " + "x" * 200
        row, _ = devkit_sweep.make_row("t", {"boot": {"outcome": "unbootable", "reason": text}},
                                       {"boot": {"outcome": "unbootable", "reason": text}}, [SHIM])
        self.assertTrue(row[5].startswith("ModError: builtin/game/register.lua:263: "))
        self.assertTrue(row[5].endswith("... (shims did not help)"))
        self.assertEqual(len(row[5]), devkit_sweep.REASON_MAX)

    def test_budget_leaves_runs_and_a_rerun_continues(self):
        rc, rows, out, calls = self.sweep("--budget", "250")
        self.assertEqual((rc, len(calls)), (1, 3))
        self.assertEqual(rows["v2.1.0"][:2], ["ok", "pending"])
        self.assertEqual(rows["v10.0.0"][:2], ["pending", "pending"])
        self.assertIn("2 pending", out)
        rc, rows, _, calls = self.sweep("--budget", "1000")
        self.assertEqual((rc, len(calls)), (0, 3))
        self.assertEqual(rows["v10.0.0"][:2], ["ok", "ok"])
        _, rows, _, calls = self.sweep()
        self.assertEqual(calls, [])
        self.assertEqual(rows["v2.0.0"][3], "7")

    def test_force_runs_again(self):
        self.sweep("v2.0.0")
        _, _, _, calls = self.sweep("--force", "v2.0.0")
        self.assertEqual(len(calls), 2)

    def test_record_is_dropped_when_commit_engine_shim_or_timeout_differ(self):
        self.runner.outcomes[("v2.0.0", "boot", False)] = "unbootable"
        args = ("--compat", SHIM, "v2.0.0")
        self.sweep(*args)
        self.assertEqual(self.sweep(*args)[3], [])

        with mock.patch.object(devkit_sweep, "shim_bytes", lambda names: b"edited" if names else b""):
            self.assertEqual(self.sweep(*args)[3], [("v2.0.0", "boot", True), ("v2.0.0", "mapgen", True)])

        self.write_engine("echo Luanti 9.9.9  # rebuilt")
        self.assertEqual(len(self.sweep(*args)[3]), 3)

        self.assertEqual(len(self.sweep("--timeout", "100", *args)[3]), 3)

        self.commit("two")
        self.git("tag", "-f", "v2.0.0")
        self.assertEqual(len(self.sweep("--timeout", "100", *args)[3]), 3)

    def test_interrupt_prints_the_table_and_resumes(self):
        self.runner.stop_at = ("v2.1.0", "mapgen", False)
        rc, rows, _, _ = self.sweep()
        self.assertEqual(rc, 130)
        self.assertEqual(rows["v2.1.0"][:2], ["ok", "pending"])
        self.assertEqual(rows["v10.0.0"][:2], ["pending", "pending"])
        self.runner.stop_at = None
        rc, _, _, calls = self.sweep()
        self.assertEqual(rc, 0)
        self.assertEqual(calls[0], ("v2.1.0", "mapgen", False))

    def test_exit_code_takes_the_worst(self):
        self.runner.outcomes.update({("v2.0.0", "mapgen", False): "unsupported",
                                     ("v2.1.0", "boot", False): "missing_deps"})
        self.assertEqual(self.sweep()[0], 4)
        self.runner.outcomes[("v10.0.0", "boot", False)] = "unbootable"
        self.assertEqual(self.sweep("--force")[0], 2)

    def test_usage_errors_run_nothing(self):
        for args in (["nope"], ["v2.0.0", "nope"], ["--compat", "nope"], ["--timeout", "5"], ["-x"]):
            rc, _, _, calls = self.sweep(*args)
            self.assertEqual((rc, calls), (64, []), args)

    def test_no_version_tags(self):
        for tag in TAGS:
            self.git("tag", "-d", tag)
        self.assertEqual(self.sweep()[0], 3)


class ReasonColumnTest(unittest.TestCase):
    def test_the_error_message_fits_beside_the_shim_hint(self):
        log = ("2026-12-26 02:48:50: ERROR[Main]: ModError: Runtime error from mod 'animalia' in callback "
               "on_mods_loaded(): /x/bin/../builtin/game/register.lua:263: Item definition table was reused "
               "between registrations. This is unsupported and broken: stairs:slab_shale")
        rec = {"outcome": "unbootable", "reason": devkit_sweep.dr.run_outcome.fatal_reason(log),
               "hint": "reused_defs"}
        row, _ = devkit_sweep.make_row("t", {"boot": rec}, {}, [])
        self.assertTrue(row[5].startswith("try --compat reused_defs; Item definition table was reused"), row[5])
        self.assertLessEqual(len(row[5]), devkit_sweep.REASON_MAX)


class OlderEngineFooterTest(unittest.TestCase):
    ENGINE = "LUANTI_BIN=$(devkit engine 5.17.0)"

    def table(self, shims=(), hint="reused_defs"):
        rec = {"outcome": "unbootable", "reason": "Item definition table was reused", "hint": hint}
        rows = [devkit_sweep.make_row(t, {"boot": rec}, {}, list(shims))[0] for t in ("a", "b")]
        return rows, devkit_sweep.footer(rows, "/game", "5.18.0")

    def test_one_line_below_the_table(self):
        rows, lines = self.table()
        self.assertEqual(len([ln for ln in lines if self.ENGINE in ln]), 1, lines)
        self.assertNotIn("devkit engine", rows[0][5])

    def test_no_hint_no_line(self):
        for kw in ({"hint": ""}, {"shims": ["reused_defs"]}):
            self.assertNotIn("devkit engine", "\n".join(self.table(**kw)[1]), kw)


if __name__ == "__main__":
    unittest.main()
