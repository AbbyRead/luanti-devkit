"""Skyblock Zero placement.py: judging place_check results (no engine).

Run: python3 migration/tests/test_placement.py
"""

import os
import sys
import tempfile
import unittest

DEVKIT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(DEVKIT, "games", "skyblock_zero", "util_headless"))
import placement  # noqa: E402

POS = placement.positions()
PLACED = {"meteorite_valid": "sbz_meteorites:meteorite", "chest": "stairs:leveled_tool"}


def stack(slot, name, count=1, meta=""):
    return {"list": "main", "slot": slot, "name": name, "count": count, "meta": meta}


def good():
    stacks = [stack(i, placement.TOOL, meta=f"kept by placement {i}") for i in (1, 2, 3)]
    stacks.append(stack(4, "sbz_resources:matter_blob", 5))
    rock = {"name": placement.ASTEROID, "pos": POS["valid"], "data": "matter_blob"}
    return {"entities": [rock], "stacks": stacks, "nodes": {}}


def judge(res, **kw):
    return placement.expect(placement.snapshot(res), PLACED, POS, **kw)


class ExpectTest(unittest.TestCase):
    def test_positions_come_from_the_suite_data(self):
        self.assertLessEqual({"valid", "garbage", "attractor", "orphan", "chest"}, set(POS))

    def test_converted_world_passes(self):
        self.assertEqual(judge(good()), [])

    def test_registered_but_unconverted_entity_fails(self):
        res = good()
        res["entities"][0]["name"] = "sbz_meteorites:meteorite"
        self.assertEqual(len(judge(res)), 2)

    def test_lost_stack_and_lost_meta_fail(self):
        for edit in (lambda s: s.pop(0), lambda s: s[0].update(meta="")):
            res = good()
            edit(res["stacks"])
            self.assertEqual(len(judge(res)), 1)

    def test_aged_world_drops_the_meteorite(self):
        self.assertEqual(len(judge(good(), aged=True)), 1)

    def test_reload_reports_a_duplicate(self):
        a, b = good(), good()
        b["entities"] *= 2
        out = placement.changes(placement.snapshot(a), placement.snapshot(b))
        self.assertIn("gained [('sbz_asteroids:asteroid'", out[0])


class AgeTest(unittest.TestCase):
    def test_game_time_advances_in_the_copy_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "a")
            os.mkdir(src)
            with open(os.path.join(src, "env_meta.txt"), "w") as f:
                f.write("game_time = 3\ntime_of_day = 0\n")
            dst = placement.age_world(src, os.path.join(tmp, "b"), 1000)
            with open(os.path.join(dst, "env_meta.txt")) as f:
                self.assertIn("game_time = 1003\n", f.read())
            with open(os.path.join(src, "env_meta.txt")) as f:
                self.assertIn("game_time = 3\n", f.read())


if __name__ == "__main__":
    unittest.main()
