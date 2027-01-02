#!/usr/bin/env python3
"""Lost crafting recipes in the registry_diff.py report."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import registry_diff  # noqa: E402

AB = "core:normal: m:a + m:b -> m:out"
BA = "core:normal: m:b + m:a -> m:out"


def dump(recipes, crafts=(), schema=3, label="old"):
    """A dump whose items are the keys of RECIPES, with their made_by lines."""
    nodes = {n: {"made_by": list(r)} if r else {} for n, r in recipes.items()}
    out = {"_label": label, "meta": {"schema": schema}, "nodes": nodes, "aliases": {}}
    if crafts is not None:
        out["crafts"] = list(crafts)
    return out


def craft(output, items, outputs=1):
    return {"type": "saw", "items": items, "output": output, "outputs": outputs}


def report(old, new, max_changed=0):
    new["_label"] = "new"
    text = registry_diff.render_pair(registry_diff.diff_pair(old, new, False, []), max_changed)
    return text.split("## Crafts\n")[1].split("## Migrate")[0]


def rows(text):
    return [x for x in text.splitlines() if x.startswith("- ")]


class RecipeDiffTest(unittest.TestCase):
    def test_lost_lines_and_names_with_none(self):
        old = dump({"m:out": [AB, BA], "m:z": ["core:cooking: m:a -> m:z"], "m:same": [AB]})
        out = report(old, dump({"m:out": [AB], "m:z": [], "m:same": [AB]}))
        self.assertIn("2 names, 1 with no recipe left.", out)
        self.assertEqual(rows(out), [
            "- `m:z` (**no recipe left**): `core:cooking: m:a -> m:z`",
            "- `m:out` (1 left): `%s`" % BA,
        ])

    def test_nothing_lost(self):
        out = report(dump({"m:out": [AB]}), dump({"m:out": [BA, AB]}))
        self.assertIn("Recipes: no recipe lines lost of names registered in both dumps.", out)
        self.assertEqual(rows(out), [])

    def test_removed_name_is_not_repeated(self):
        out = report(dump({"m:out": [AB]}), dump({}))
        self.assertNotIn("m:out", out)

    def test_not_compared_without_made_by_data(self):
        for old, new, named in ((1, 3, "old"), (3, 1, "new"), (1, 1, "old, new")):
            out = report(dump({"m:out": [AB]}, schema=old), dump({"m:out": []}, schema=new))
            self.assertIn("Recipes not compared: no `made_by` data in %s (" % named, out)
            self.assertNotIn("lost", out)
            self.assertEqual(rows(out), [])

    def test_ui_recipes_need_schema_3_in_both(self):
        ui = "ui:ele_fab: m:a -> m:out"
        out = report(dump({"m:out": [ui]}), dump({"m:out": []}, schema=2))
        self.assertIn("(`ui:`) recipes not compared: new older than dump schema 3.", out)
        self.assertEqual(rows(out), [])
        out = report(dump({"m:out": [ui]}), dump({"m:out": []}))
        self.assertEqual(rows(out), ["- `m:out` (**no recipe left**): `%s`" % ui])
        # A `ui:` line in the newer dump still makes the name.
        out = report(dump({"m:out": [AB]}, schema=2), dump({"m:out": [ui]}))
        self.assertEqual(rows(out), ["- `m:out` (1 left): `%s`" % AB])

    def test_guide_world_entries_are_not_recipes(self):
        lines = ["ui:digging: m:ore -> m:out", "ui:mapgen_ore: m:stone -> m:out"]
        self.assertEqual(rows(report(dump({"m:out": lines}), dump({"m:out": []}))), [])

    def test_machine_craft_is_listed_once(self):
        line = "saw: m:a -> m:out"
        old = dump({"m:out": [line, AB]}, [craft("m:out", ["m:a"])])
        out = report(old, dump({"m:out": []}))
        self.assertIn("1 removed", out)
        self.assertNotIn(line, out)
        self.assertEqual(rows(out)[1], "- `m:out` (**no recipe left**): `%s`; 1 machine craft listed above" % AB)

    def test_name_with_only_machine_crafts_is_marked(self):
        old = dump({"m:out": []}, [craft("m:out 4", ["m:a"])])
        out = report(old, dump({"m:out": []}))
        self.assertIn("- `m:out` (**no recipe left**)", out)
        # The machine craft list alone shows a loss that leaves another recipe.
        out = report(old, dump({"m:out": [AB]}))
        self.assertIn("Recipes: no recipe lines lost", out)

    def test_machine_craft_still_there_is_not_lost(self):
        # The newer adapter may leave it out of made_by.
        crafts = [craft("m:out", ["m:a"])]
        out = report(dump({"m:out": [AB]}, crafts), dump({"m:out": []}, crafts))
        self.assertEqual(rows(out), ["- `m:out` (1 left): `%s`" % AB])

    def test_lost_second_output_is_listed(self):
        # `crafts` keeps only the first output, so it cannot show this loss.
        line = "saw: m:a -> m:out + m:dust"
        old = dump({"m:out": [line], "m:dust": [line]}, [craft("m:out", ["m:a"], 2)])
        new = dump({"m:out": ["saw: m:a -> m:out + m:chip"], "m:dust": []}, [craft("m:out", ["m:a"], 2)])
        self.assertIn("- `m:dust` (**no recipe left**): `%s`" % line, rows(report(old, new)))

    def test_without_crafts_list_machine_lines_are_listed(self):
        line = "saw: m:a -> m:out"
        out = report(dump({"m:out": [line]}, [craft("m:out", ["m:a"])]), dump({"m:out": []}, None))
        self.assertIn("Not compared: no `crafts` list in new", out)
        self.assertEqual(rows(out), ["- `m:out` (**no recipe left**): `%s`" % line])

    def test_max_changed_keeps_the_count(self):
        names = {"m:%d" % i: ["core:normal: m:a -> m:%d" % i] for i in range(3)}
        out = report(dump(names), dump({n: [] for n in names}), max_changed=1)
        self.assertIn("3 names, 3 with no recipe left.", out)
        self.assertIn("- ... 2 more (use --max-changed 0 for all)", out)

    def test_exit_code_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            files = []
            for label, recipes in (("1", [AB]), ("2", [])):
                files.append(os.path.join(tmp, "registry_%s.json" % label))
                with open(files[-1], "w", encoding="utf-8") as f:
                    json.dump(dump({"m:out": recipes}, label=label), f)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = registry_diff.main(files + ["--game-repo", tmp])
        self.assertEqual(code, 0)
        self.assertIn("**no recipe left**", out.getvalue())


if __name__ == "__main__":
    unittest.main()
