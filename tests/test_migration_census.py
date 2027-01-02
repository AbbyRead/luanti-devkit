"""`devkit migration census`, on a small game repo and a hand-written suite result.

Run: python3 tests/test_migration_census.py
"""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "migration"))
import migration  # noqa: E402
from migration import census  # noqa: E402

MOD = """core.register_node("m:box", {
    on_construct = function(pos)
        inv:set_size("main", 1)
    end,
})
core.register_lbm({
    name = "m:fix",
    action = function(pos)
        inv:set_size("main", 1)
    end,
})
"""


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def suite_result(**kw):
    results = {
        "with_inventory": [{"name": "m:box", "lists": {"main": 1}, "accessible": True, "groups": ["holds"]}],
        "lbm_matches": {"m:fix": ["m:old"]},
        "counts": {"late_lists": 0, "on_construct_errors": 0, "swapped": 0},
        "accessible": 1, "placeable": 1, "unplaceable": 0, "extra_placeable": 0,
        "placed": 1, "occupied": 0, "settle_seconds": 1,
    }
    results.update(kw)
    return {"suite": "census", "label": "t", "engine": "5", "results": results}


class Game(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.repo = os.path.join(tmp.name, "game")
        self.result = os.path.join(tmp.name, "result.json")
        write(os.path.join(self.repo, "game.conf"), "name = census_test_game\n")
        self.mod("init.lua", MOD)
        write(self.result, json.dumps(suite_result()))

    def mod(self, name, text):
        write(os.path.join(self.repo, "mods", "m", name), text)

    def config(self, **data):
        write(os.path.join(self.repo, "migration", "census.json"), json.dumps(data))

    def run_census(self):
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        subprocess.run(["git", "-C", self.repo, "add", "-A"], check=True)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = census.main([self.result], game_repo=self.repo)
            except SystemExit as e:
                rc = e.code
        return rc, err.getvalue()

    def report(self, ext):
        with open(os.path.join(self.repo, "migration", "reports", "inventory_nodes." + ext), encoding="utf-8") as f:
            return json.load(f) if ext == "json" else f.read()

    def test_registered(self):
        self.assertIn("census", migration.COMMANDS)

    def test_no_census_file(self):
        self.assertEqual(self.run_census(), (0, ""))
        self.assertEqual(self.report("json")["tag_proposal"], {"m:box": "on_construct", "m:old": "lazy: LBM m:fix"})
        self.assertNotIn("## Tag list", self.report("md"))

    def test_group_and_group_file(self):
        write(os.path.join(self.repo, "mods", "m", "list.lua"), 'return { "m:box", "m:gone" }\n')
        self.config(group="holds", group_file="mods/m/list.lua", notes=["A game note."])
        self.assertEqual(self.run_census(), (0, ""))
        self.assertEqual(self.report("json")["group_file"], {"count": 2, "missing": ["m:old"], "extra": ["m:gone"]})
        md = self.report("md")
        self.assertIn("in group `holds`: 1 of 1.", md)
        self.assertIn("A game note.", md)

    def test_every_unclassified_call_is_listed(self):
        self.mod("a.lua", 'inv:set_size("main", 1)\n')
        self.mod("b.lua", 'inv:set_size("main", 2)\n')
        rc, err = self.run_census()
        self.assertEqual(rc, 2)
        self.assertIn("mods/m/a.lua:1", err)
        self.assertIn("mods/m/b.lua:1", err)

    def test_override_and_fake_mod(self):
        self.mod("a.lua", 'inv:set_size("main", 1)\n')
        self.config(overrides=[{"at": "mods/m/a.lua:1", "kind": "detached", "contains": "main"}])
        self.assertEqual(self.run_census(), (0, ""))
        self.assertEqual(self.report("json")["set_size"]["summary"]["detached"], 1)
        self.config(fake_mods=["m"])
        self.assertEqual(self.run_census(), (0, ""))
        self.assertEqual(self.report("json")["set_size"]["summary"]["fake"], 3)

    def test_stale_override(self):
        self.config(overrides=[{"at": "mods/m/gone.lua:1", "kind": "node", "contains": "x"}])
        rc, err = self.run_census()
        self.assertEqual(rc, 2)
        self.assertIn("gone.lua:1", err)

    def test_bad_input(self):
        for data in ({"frob": 1}, {"overrides": [{"at": "x", "kind": "node", "contains": "y"}]},
                     {"overrides": [{"at": "x:1", "kind": "frob", "contains": "y"}]}):
            self.config(**data)
            self.assertEqual(self.run_census()[0], 2, data)
        self.config()
        write(self.result, '{"suite": "boot"}')
        rc, err = self.run_census()
        self.assertEqual(rc, 2)
        self.assertIn("not a census result", err)


if __name__ == "__main__":
    unittest.main()
