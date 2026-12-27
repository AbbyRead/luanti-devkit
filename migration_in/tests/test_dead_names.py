#!/usr/bin/env python3
"""Tests for dead_names.py: states at HEAD, alias flags, exclusions, outputs.

Run: python3 mods/migrate/tools/tests/test_dead_names.py
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(HERE)
SCRIPT = os.path.join(TOOLS_DIR, "dead_names.py")


def dump(label, nodes=(), entities=(), aliases=None, lbms=(), legacy=(), dropped=(), groups=None):
    def node(n):
        g = dict((groups or {}).get(n, {}))
        if n in legacy:
            g["legacy"] = 1
        return {"description": "", "groups": g, "modname": n.split(":")[0], "player_accessible": True}

    return {
        "meta": {"label": label, "tag": label, "commit": "c" * 40, "engine": "5.18.0", "mods": ["a"]},
        "nodes": {n: node(n) for n in nodes},
        "craftitems": {},
        "tools": {},
        "other_items": {"air": {"modname": "*builtin*", "groups": {}}},
        "entities": {n: {"callbacks": [], "modname": n.split(":")[0]} for n in entities},
        "pipeworks_entities": {},
        "aliases": aliases or {"CraftItem": ""},
        "lbms": [{"name": "l", "modname": "m", "nodenames": list(lbms), "run_at_every_load": False}],
        "abms": [],
        "migrate": {"dropped": [{"id": "d", "name": n, "reason": "r"} for n in dropped]},
    }


ALL = [
    "m:keep", "m:retired", "m:renamed", "m:chain_a", "m:chain_b", "m:loop_a", "m:loop_b",
    "m:missing_t", "m:empty_t", "m:lbm", "m:grp", "m:conv", "m:dead", "m:drop_rt", "m:drop_mf",
    "m:gated", "m:gone_late", "sbz_devtools:tool", "m:new",
]


class DeadNames(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dumps = os.path.join(self.tmp.name, "dumps")
        self.out = os.path.join(self.tmp.name, "out")
        os.makedirs(self.dumps)
        for mod, gate, body in (
            ("m", "", 'migrations = { { since = 1, swap = { "m:drop_mf" }, gone = "x", decided = "2026-12-11" },'
             ' { as = "item", since = 1, swap = { "m:conv" }, convert = "c" },'
             ' { swap = "m:ent_stub", to = "m:ent_new", as = "entity", since = 1 } }'),
            ("g", 'when_setting = "x", ', 'migrations = { { swap = "m:gated", to = "m:keep", as = "node", since = 1 } }'),
        ):
            os.makedirs(os.path.join(self.tmp.name, "mods", mod))
            with open(os.path.join(self.tmp.name, "mods", mod, "migrations.lua"), "w") as f:
                f.write("return { schema = 2, %s%s }" % (gate, body))
        self.write("registry_1.json", dump("1", nodes=ALL, entities=["m:ent_stub", "m:ent_gone", "m:ent_ok"]))
        self.write("registry_2.json", dump("2", nodes=["m:keep", "m:new", "m:retired", "m:gone_late"], entities=["m:ent_stub", "m:ent_ok"]))
        self.head = self.write(
            "registry_HEAD.json",
            dump(
                "HEAD",
                nodes=["m:keep", "m:new", "m:retired"],
                entities=["m:ent_stub", "m:ent_ok"],
                aliases={
                    "CraftItem": "",
                    "m:renamed": "m:new",
                    "m:chain_a": "m:chain_b",
                    "m:chain_b": "m:new",
                    "m:loop_a": "m:loop_b",
                    "m:loop_b": "m:loop_a",
                    "m:missing_t": "m:nowhere",
                    "m:empty_t": "",
                },
                lbms=["m:lbm", "group:g1"],
                legacy=["m:retired"],
                dropped=["m:drop_rt"],
                groups={"m:grp": {"g1": 1}},
            ),
        )

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, data):
        path = os.path.join(self.dumps, name)
        with open(path, "w") as f:
            json.dump(data, f)
        return path

    def run_script(self, *extra):
        return subprocess.run(
            [sys.executable, SCRIPT, "--dumps", self.dumps, "--root", self.tmp.name, "--out-dir", self.out, *extra],
            capture_output=True,
            text=True,
        )

    def result(self, *extra):
        res = self.run_script(*extra)
        self.assertEqual(res.returncode, 0, res.stderr)
        with open(os.path.join(self.out, "dead_names.json")) as f:
            data = json.load(f)
        return data, {(r["ns"], r["name"]): r for r in data["names"]}

    def test_states(self):
        _, by = self.result()
        st = lambda n, ns="item": by[(ns, n)]["state"]  # noqa: E731
        self.assertEqual(st("m:keep"), "registered")
        self.assertEqual(st("m:retired"), "retired")
        self.assertEqual(st("m:ent_stub", "entity"), "stub")
        self.assertEqual(st("m:ent_ok", "entity"), "registered")
        self.assertEqual(st("m:ent_gone", "entity"), "NONE")
        self.assertEqual(st("m:drop_rt"), "dropped")
        self.assertEqual(st("m:drop_mf"), "dropped")
        self.assertEqual(st("m:renamed"), "alias")
        self.assertEqual(st("m:lbm"), "converter")
        self.assertEqual(st("m:conv"), "converter")
        self.assertEqual(st("m:grp"), "NONE")  # group LBMs never match unknown nodes
        self.assertEqual(st("m:dead"), "NONE")
        self.assertEqual(st("m:gone_late"), "NONE")
        self.assertNotIn(("item", "CraftItem"), by)

    def test_alias_flags(self):
        data, by = self.result()
        flags = lambda n: by[("item", n)]["flags"]  # noqa: E731
        self.assertEqual(flags("m:renamed"), [])
        self.assertEqual(flags("m:chain_a"), ["chain"])
        self.assertEqual(flags("m:chain_b"), [])
        self.assertEqual(flags("m:loop_a"), ["loop"])
        self.assertEqual(flags("m:missing_t"), ["target_missing"])
        self.assertEqual(flags("m:empty_t"), ["empty_target"])
        self.assertEqual(sorted(r["name"] for r in data["flagged_aliases"]), ["m:chain_a", "m:empty_t", "m:loop_a", "m:loop_b", "m:missing_t"])

    def test_gated_and_dev(self):
        data, by = self.result()
        self.assertIn("gated", by[("item", "m:gated")]["flags"])
        self.assertNotIn("gated", by[("item", "m:dead")]["flags"])
        self.assertNotIn(("item", "sbz_devtools:tool"), by)
        self.assertEqual(data["excluded_dev"], ["sbz_devtools:tool"])
        data, by = self.result("--dev-mods", "")
        self.assertEqual(by[("item", "sbz_devtools:tool")]["state"], "NONE")
        _, by = self.result("--gates-on")
        self.assertEqual(by[("item", "m:gated")]["state"], "NONE")  # state comes from the dump, not from manifests

    def test_ranges_and_outputs(self):
        data, by = self.result()
        row = by[("item", "m:gone_late")]
        self.assertEqual((row["first"], row["last"], row["mod"], row["kind"]), ("1", "2", "m", "node"))
        self.assertEqual(sum(data["summary"]["states"].values()), data["summary"]["names"])
        self.assertEqual(data["summary"]["dead"], len(data["dead"]))
        with open(os.path.join(self.out, "dead_names.md")) as f:
            md = f.read()
        self.assertIn("| `m:gone_late` | node | 1..2 | m |", md)
        self.assertIn("## Flagged aliases (5)", md)

    def test_head_override_and_strict(self):
        fresh = os.path.join(self.tmp.name, "fresh.json")
        with open(fresh, "w") as f:
            json.dump(dump("HEAD", nodes=ALL), f)
        data, by = self.result("--head", fresh)
        self.assertEqual(by[("item", "m:dead")]["state"], "registered")
        self.assertEqual(self.run_script("--strict").returncode, 1)
        bad = os.path.join(self.tmp.name, "bad.json")
        with open(bad, "w") as f:
            json.dump(dump("old", nodes=ALL), f)
        res = self.run_script("--head", bad)
        self.assertEqual(res.returncode, 2)
        self.assertNotIn("Traceback", res.stderr)

    def test_bad_input(self):
        res = subprocess.run([sys.executable, SCRIPT, "--dumps", os.path.join(self.tmp.name, "nope")], capture_output=True, text=True)
        self.assertEqual(res.returncode, 2)
        self.assertNotIn("Traceback", res.stderr)


if __name__ == "__main__":
    unittest.main()
