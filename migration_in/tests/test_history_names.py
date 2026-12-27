#!/usr/bin/env python3
"""Tests for history_names.py and the compact/report helpers of dump_history.py."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(HERE)
sys.path.insert(0, TOOLS_DIR)
sys.path.insert(0, os.path.join(TOOLS_DIR, "..", "..", "..", "util", "migration"))
import hostgame  # noqa: E402

if not hostgame.PRESENT:
    raise unittest.SkipTest(hostgame.REASON)  # dump_history is a project script
import dump_history  # noqa: E402

SCRIPT = os.path.join(TOOLS_DIR, "history_names.py")


def item(mod, groups=None):
    return {"description": "", "groups": groups or {}, "modname": mod, "player_accessible": True}


def full(label, nodes=(), entities=(), aliases=None, lbms=()):
    return {
        "meta": {"label": label, "tag": label, "commit": "c" * 40, "game_version": 1, "engine": "5.18.0", "mods": ["a"]},
        "nodes": {n: item(n.split(":")[0]) for n in nodes},
        "craftitems": {},
        "tools": {},
        "other_items": {"": item("*builtin*"), "air": item("*builtin*")},
        "entities": {n: {"callbacks": [], "modname": n.split(":")[0]} for n in entities},
        "pipeworks_entities": {},
        "aliases": aliases or {"CraftItem": ""},
        "lbms": [{"name": "l", "modname": "m", "nodenames": list(lbms), "run_at_every_load": False}],
        "abms": [],
    }


class HistoryNames(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dumps = os.path.join(self.tmp.name, "dumps")
        os.makedirs(os.path.join(self.dumps, "history"))
        os.makedirs(os.path.join(self.tmp.name, "mods", "m"))

    def tearDown(self):
        self.tmp.cleanup()

    def write_manifest(self, text):
        with open(os.path.join(self.tmp.name, "mods", "m", "migrations.lua"), "w") as f:
            f.write(text)

    def run_script(self, *extra):
        res = subprocess.run(
            [sys.executable, SCRIPT, "--dumps", self.dumps, "--root", self.tmp.name, *extra],
            capture_output=True,
            text=True,
        )
        return res

    def history(self, label, data):
        with open(os.path.join(self.dumps, "history", label + ".json"), "w") as f:
            dump_history.write_compact(f.name, dump_history.compact(data))

    def head(self, data):
        with open(os.path.join(self.dumps, "registry_HEAD.json"), "w") as f:
            json.dump(data, f)

    def scenario(self):
        old = full(
            "1",
            nodes=["m:keep", "m:renamed", "m:gone", "m:lbm", "m:dead_alias", "m:loop", "m:kind", "m:back", "m:drop"],
            entities=["m:ent_gone", "m:ent_ok"],
            aliases={"CraftItem": "", "m:only_alias": "m:nowhere"},
        )
        self.history("1", old)
        mid = full("2", nodes=["m:keep", "m:renamed2", "m:kind", "m:ent_dummy"], entities=["m:ent_ok"])
        mid["craftitems"] = {"m:kind": item("m")}
        mid["nodes"].pop("m:kind")
        self.history("2", mid)
        self.history("3", full("3", nodes=["m:keep", "m:kind", "m:back"], entities=["m:ent_ok"]))
        self.head(
            full(
                "HEAD",
                nodes=["m:keep", "m:kind", "m:new", "m:back"],
                entities=["m:ent_ok"],
                aliases={"CraftItem": "", "m:renamed": "m:new", "m:dead_alias": "m:missing", "m:loop": "m:loop2", "m:loop2": "m:loop"},
                lbms=["m:lbm"],
            )
        )

    def test_statuses(self):
        self.scenario()
        self.write_manifest('return { schema = 2, migrations = { { since = 1, swap = { "m:drop" }, gone = "dev", decided = "2026-12-11" } } }')
        res = self.run_script()
        self.assertEqual(res.returncode, 1, res.stderr)
        out = res.stdout
        row = lambda name: next(ln for ln in out.splitlines() if ln.startswith("| `%s`" % name))
        self.assertIn("to m:new", row("m:renamed"))
        self.assertIn("alias target missing: m:missing", row("m:dead_alias"))
        self.assertIn("alias loop", row("m:loop"))
        self.assertIn("no alias, no LBM", row("m:gone"))
        self.assertIn("entity gone, no stub", row("m:ent_gone"))
        self.assertIn("| alias only |", row("m:only_alias"))
        self.assertIn("| 1 | 1 |", row("m:lbm"))  # first and last snapshot
        self.assertIn("Dropped (declared) (1)", out)
        self.assertIn("dev", row("m:drop"))
        # Builtins and `CraftItem` never appear as rows.
        self.assertNotIn("| `air`", out)
        self.assertNotIn("| `CraftItem`", out)
        self.assertIn("Class in HEAD:", out)

    def test_lbm_class(self):
        self.scenario()
        out = self.run_script().stdout
        self.assertIn("LBM only (1)", out)

    def test_gap_and_kind_change(self):
        self.scenario()
        out = self.run_script().stdout
        section = out.split("## Registered in HEAD with a kind change or a gap")[1].split("## Per snapshot")[0]
        self.assertIn("`m:kind`", section)
        self.assertIn("kind node->craftitem", section)
        self.assertIn("`m:back`", section)
        self.assertIn("present 1, 3-HEAD", section)

    def test_declared_by_manifest(self):
        self.scenario()
        self.write_manifest(
            'return { schema = 2, migrations = { { swap = "m:gone", to = "m:keep", as = "node", since = 1 } } }'
        )
        out = self.run_script().stdout
        self.assertIn("Declared by a manifest (1)", out)
        self.assertIn("rename_node m/m:gone", out)

    def test_gated_only_line(self):
        self.scenario()
        entry = '{ swap = "m:gone", to = "m:keep", as = "node", since = 1 }'
        self.write_manifest('return { schema = 2, when_setting = "s_on", migrations = { %s } }' % entry)
        self.assertIn("Covered only by gated manifests (inactive unless the gate is on): 1", self.run_script().stdout)
        self.assertNotIn("Covered only by gated", self.run_script("--gates-on").stdout)
        self.write_manifest('return { schema = 2, migrations = { %s } }' % entry)
        self.assertNotIn("Covered only by gated", self.run_script().stdout)

    def test_clean_exit_and_bad_input(self):
        self.head(full("HEAD", nodes=["m:a"]))
        self.assertEqual(self.run_script().returncode, 0)
        res = subprocess.run([sys.executable, SCRIPT, "--dumps", os.path.join(self.tmp.name, "nope")], capture_output=True, text=True)
        self.assertEqual(res.returncode, 2)
        self.assertNotIn("Traceback", res.stderr)
        os.remove(os.path.join(self.dumps, "registry_HEAD.json"))
        self.assertEqual(self.run_script().returncode, 2)


class DumpHistory(unittest.TestCase):
    def test_compact_roundtrip(self):
        data = full("5", nodes=["m:b", "m:a"], entities=["m:e"], aliases={"CraftItem": "", "m:x": "m:a"})
        c = dump_history.compact(data)
        self.assertEqual([n[0] for n in c["names"]][:2], ["", "air"])
        self.assertIn(["m:e", "entity", "m"], c["names"])
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "5.json")
            dump_history.write_compact(path, c)
            with open(path) as f:
                back = json.load(f)
        self.assertEqual(back["names"], c["names"])
        self.assertEqual(back["aliases"]["m:x"], "m:a")
        self.assertEqual(back["meta"]["label"], "5")

    def test_report_failure_rendered(self):
        rows = [
            {"label": "1", "commit": "a" * 40, "status": "ok", "counts": {"nodes": 3}, "stored": "x/1.json", "game_version": None},
            {"label": "2", "commit": "b" * 40, "status": "no result", "exit": "137", "errors": ["ERROR[Main]: boom"], "counts": {}},
        ]
        md = dump_history.render_report(rows, "5.18.0")
        self.assertIn("1 of 2 booted", md)
        self.assertIn("### 2 (bbbbbbbb)", md)
        self.assertIn("boom", md)
        self.assertIn("None.", dump_history.render_report(rows[:1], "5.18.0"))
        self.assertIn("for every label that booted", md)
        self.assertIn("normalized on write", md)
        self.assertNotIn("for every label (", md)


if __name__ == "__main__":
    unittest.main()
