"""Run: python3 migration/tests/test_probe_report.py"""

import contextlib
import io
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import probe_report  # noqa: E402


def run(observations):
    return {"x": {"suite": "probe", "engine": "5.18.0", "results": {"observations": observations}}}


def full(**overrides):
    """One passing observation per required key, with overrides by key."""
    obs = []
    for probe, keys in probe_report.REQUIRED.items():
        for key in keys:
            obs.append({"probe": probe, "key": key, "ok": overrides.get(key, True), "evidence": "e"})
    return obs


def verdicts_of(observations, extra_runs=None):
    runs = run(observations)
    runs.update(extra_runs or {})
    return probe_report.verdicts(runs, probe_report.observations(runs))


class VerdictTest(unittest.TestCase):
    def test_all_pass(self):
        v = verdicts_of(full())
        self.assertTrue(all(ok is True for ok, _ in v.values()))

    def test_false_wins(self):
        v = verdicts_of(full(p5_map_load=False, p5_inventory_stack=None))
        self.assertIs(v[5][0], False)
        self.assertEqual(v[5][1], ["p5_map_load"])
        self.assertIs(v[1][0], True)

    def test_nil_is_unknown(self):
        v = verdicts_of(full(p3_alias_lbm_fires=None))
        self.assertIs(v[3][0], None)
        self.assertIn("not exercised: p3_alias_lbm_fires", v[3][1])

    def test_missing_key_is_unknown(self):
        obs = [o for o in full() if o["key"] != "p7_group_lbm_fires"]
        v = verdicts_of(obs)
        self.assertIs(v[7][0], None)
        self.assertEqual(v[7][1], ["missing p7_group_lbm_fires"])

    def test_no_observations_is_unknown(self):
        v = verdicts_of([])
        self.assertTrue(all(ok is None for ok, _ in v.values()))

    def test_replay_run_without_its_observation_is_unknown(self):
        replay = {"replay_3": {"suite": "probe", "results": {"observations": []}}}
        v = verdicts_of(full(), replay)
        for probe in (2, 3, 6):
            self.assertIs(v[probe][0], None)
        self.assertIn("missing p2_replay_3", v[2][1])


    def test_release_without_the_node_needs_another_that_passes(self):
        def replay(tag, ok):
            obs = [{"probe": p, "key": "p%d_replay_%s" % (p, tag), "ok": ok, "evidence": "e"} for p in (2, 3, 6)]
            return {"replay_" + tag: {"suite": "probe", "results": {"observations": obs}}}

        self.assertIs(verdicts_of(full(), replay("1", None))[3][0], None)
        v = verdicts_of(full(), dict(replay("1", None), **replay("2", True)))
        self.assertIs(v[3][0], True)


class NotCheckedTest(unittest.TestCase):
    def test_skipped_runs_are_unknown_and_say_why(self):
        import json
        import tempfile

        keys = ["p12_with_migrate_ok", "p12_duplicate_manifest"]
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "skipped.json")
            self.assertEqual(probe_report.main(["--skip-result", out, "12", "no mod"] + keys), 0)
            with open(out, encoding="utf-8") as f:
                runs = {"skipped": json.load(f)}
        obs = probe_report.observations(runs)
        verdict = probe_report.verdicts(runs, obs)
        self.assertIs(verdict[12][0], None)
        lines = probe_report.not_checked(obs, verdict)
        self.assertIn("probe 12: p12_with_migrate_ok, p12_duplicate_manifest: no mod", lines)

    def test_run_with_errors_exits_1(self):
        import json
        import tempfile

        data = run(full())["x"]
        data["errors"] = ["boom\ntraceback"]
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "replay_1.json"), "w", encoding="utf-8") as f:
                json.dump(data, f)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(probe_report.main([d, "--out", os.path.join(d, "out.md")]), 1)
        self.assertIn("run failed: replay_1: boom", out.getvalue())

    def test_nothing_to_list_when_all_observed(self):
        obs = probe_report.observations(run(full()))
        self.assertEqual(probe_report.not_checked(obs, probe_report.verdicts(run(full()), obs)), [])


class RenderTest(unittest.TestCase):
    def test_report_is_ascii_and_lists_every_probe(self):
        runs = run(full(p5_map_load=False))
        obs = probe_report.observations(runs)
        text = probe_report.render(runs, obs, probe_report.verdicts(runs, obs), "lbl")
        text.encode("ascii")
        for probe in probe_report.PROBES:
            self.assertIn("| %d |" % probe, text)
        self.assertIn("FAIL `p5_map_load` (x)", text)

    def test_missing_results_exit_2(self):
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(probe_report.main([d, "--out", os.path.join(d, "out.md")]), 2)


if __name__ == "__main__":
    unittest.main()
