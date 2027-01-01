"""registry_diff.py with three or more dumps, aliases, newer fields. Run: python3 migration/tests/test_registry_diff_multi.py"""

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import registry_diff  # noqa: E402


def node(**kw):
    d = {"description": "X", "groups": {}, "modname": "m", "player_accessible": True}
    d.update(kw)
    return d


def dump(label, nodes=(), aliases=None, entities=None, lbms=(), game_version=1, **extra):
    d = {
        "meta": {"label": label, "game_version": game_version},
        "nodes": {n: node() for n in nodes},
        "aliases": aliases or {},
        "entities": {e: {"callbacks": ["on_activate", "on_step"], "modname": "m"} for e in (entities or ())},
        "lbms": list(lbms),
    }
    d.update(extra)
    return d


DROP_ALIAS = '{ since = 3, swap = { "m:dropped_alias", "m:only_mid", "m:ent_mid" }, gone = "gone on purpose", decided = "2026-12-11" }'


class MultiTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.game_repo = self._tmp.name
        self.dumps = os.path.join(self.game_repo, "dumps")
        os.makedirs(self.dumps)
        self.addCleanup(self._tmp.cleanup)

    def put(self, d, name=None):
        path = os.path.join(self.dumps, name or "registry_%s.json" % d["meta"]["label"])
        with open(path, "w") as f:
            json.dump(d, f)
        return path

    def manifest(self, body):
        path = os.path.join(self.game_repo, "mods", "m")
        os.makedirs(path, exist_ok=True)
        with open(os.path.join(path, "migrations.lua"), "w") as f:
            f.write("return { schema = 2, migrations = { %s } }\n" % body)

    def run_diff(self, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = registry_diff.main([*args, "--game-repo", self.game_repo])
        return code, buf.getvalue()

    def history(self, lost_all=True):
        """Four dumps 1, 2, 2.1, 3 that exercise each case of the multi-pair report."""
        stay = ["m:stay"]
        self.put(dump("1", stay + ["m:back", "m:viaalias"] + (["m:lost_all"] if lost_all else []),
                      aliases={"m:dropped_alias": "m:stay"}))
        self.put(dump("2", stay + ["m:only_mid", "m:viaalias"] + (["m:lost_all"] if lost_all else []),
                      aliases={"m:dropped_alias": "m:stay"}, entities=["m:ent_mid"]))
        self.put(dump("2.1", stay + ["m:only_mid", "m:viaalias"], entities=["m:ent_mid"]))
        self.put(dump("3", stay + ["m:back"], aliases={"m:viaalias": "m:stay"}))

    def test_schema_3_fields_are_not_changes_against_schema_2(self):
        old = dump("1", ["m:a"])
        new = dump("2", ["m:a"])
        new["meta"]["schema"] = 3
        new["nodes"]["m:a"].update(light_source=14, drop="m:a", callbacks=["on_use"], node_box={"type": "fixed"},
                                   made_by=["ui:punching: m:a -> m:a 2"])
        for pair in ((old, new), (new, old)):
            files = [self.put(d, "registry_%d.json" % i) for i, d in enumerate(pair)]
            code, out = self.run_diff(*files, "--keep-order")
            self.assertEqual(code, 0, out)
            self.assertNotIn("m:a", out)

    # ---------------------------------------------------------------- planning

    def test_order_by_label_and_pairs(self):
        self.history()
        # Given in a scrambled order; labels, not file names or game_version, decide.
        files = [os.path.join(self.dumps, "registry_%s.json" % l) for l in ("3", "2.1", "1", "2")]
        code, out = self.run_diff(*files)
        self.assertEqual(out.splitlines()[0], "# Registry diff: 1 -> 2 -> 2.1 -> 3")
        heads = [l for l in out.splitlines() if l.startswith("## Pair (")]
        self.assertEqual(heads, ["## Pair (ends): 1 -> 3", "## Pair (consecutive): 1 -> 2",
                                 "## Pair (consecutive): 2 -> 2.1", "## Pair (consecutive): 2.1 -> 3"])
        self.assertNotIn("game_version", out)

    def test_directory_input(self):
        self.history()
        code, out = self.run_diff(self.dumps)
        self.assertIn("# Registry diff: 1 -> 2 -> 2.1 -> 3", out)

    def test_pairs_modes(self):
        self.history()
        _, out = self.run_diff(self.dumps, "--pairs", "ends")
        self.assertEqual([l for l in out.splitlines() if l.startswith("## Pair (")], ["## Pair (ends): 1 -> 3"])
        code, out = self.run_diff(self.dumps, "--pairs", "consecutive")
        self.assertEqual(len([l for l in out.splitlines() if l.startswith("## Pair (")]), 3)
        self.assertIn("Not computed", out)
        self.assertEqual(code, 1)  # m:only_mid is still UNCOVERED against the newest dump

    def test_keep_order_and_non_versioned_labels(self):
        for label, nodes in (("zeta", ["m:a", "m:b"]), ("alpha", ["m:a"]), ("mid", ["m:a"])):
            self.put(dump(label, nodes))
        _, out = self.run_diff(self.dumps)
        # Not versions: the directory listing order (alphabetical file names) is kept, no sorting by label.
        self.assertIn("Dump order kept as given (non-versioned label", out)
        self.put(dump("1", ["m:a"]), "a.json")
        self.put(dump("2", ["m:a"]), "b.json")
        self.put(dump("3", ["m:a"]), "c.json")
        _, out = self.run_diff(os.path.join(self.dumps, "c.json"), os.path.join(self.dumps, "a.json"),
                               os.path.join(self.dumps, "b.json"), "--keep-order")
        self.assertEqual(out.splitlines()[0], "# Registry diff: 3 -> 1 -> 2")
        self.assertIn("--keep-order", out)

    # --------------------------------------------------------------- coverage

    def only_consecutive(self, out):
        return out.split("## UNCOVERED only in consecutive pairs")[1].split("\n## Pair")[0]

    def test_uncovered_only_in_consecutive_pairs(self):
        self.history()
        code, out = self.run_diff(self.dumps)
        sec = self.only_consecutive(out)
        # lived only in dumps 2 and 2.1: invisible to 1 -> 3
        self.assertIn("| 2.1 -> 3 | `m:only_mid` | node |", sec)
        # an entity of the middle dumps
        self.assertIn("| 2.1 -> 3 | `m:ent_mid` | entity |", sec)
        # gone in 2, back in 3: covered by the newest dump
        self.assertIn("| 1 -> 2 | `m:back` | node | no alias, no LBM | registered: registered in 3 |", sec)
        # UNCOVERED in the ends pair too: not "only" in consecutive pairs
        self.assertNotIn("m:lost_all", sec)
        ends = out.split("## Pair (ends): 1 -> 3")[1].split("\n## Pair")[0]
        self.assertIn("| UNCOVERED | `m:lost_all` | node |", ends)
        self.assertEqual(code, 1)

    def test_alias_dropped_between_dumps(self):
        self.history(lost_all=False)
        code, out = self.run_diff(self.dumps)
        pair = out.split("## Pair (consecutive): 2 -> 2.1")[1].split("\n## Pair")[0]
        self.assertIn("| UNCOVERED | `m:dropped_alias` | alias | alias dropped (was -> m:stay), no alias, no LBM |", pair)
        # an alias that is still an alias, or whose name is registered again, is not a drop
        self.assertNotIn("`m:viaalias` | alias", out)

    def test_manifests_apply_only_to_pairs_ending_at_newest(self):
        self.history(lost_all=False)
        self.manifest(DROP_ALIAS)
        code, out = self.run_diff(self.dumps)
        mid = out.split("## Pair (consecutive): 2 -> 2.1")[1].split("\n## Pair")[0]
        self.assertIn("| UNCOVERED | `m:dropped_alias` | alias |", mid)  # no manifest for a pair that ends earlier
        ends = out.split("## Pair (ends): 1 -> 3")[1].split("\n## Pair")[0]
        self.assertIn("| dropped | `m:dropped_alias` | alias | m/dropped m:dropped_alias at mods/m/migrations.lua:", ends)
        sec = self.only_consecutive(out)
        self.assertIn("| 2 -> 2.1 | `m:dropped_alias` | alias |", sec)
        self.assertIn("dropped: m/dropped m:dropped_alias at mods/m/migrations.lua", sec)
        # Every name that vanished in a middle pair is dropped, registered or aliased against the newest dump.
        self.assertEqual(code, 0)
        self.assertIn("still UNCOVERED against 3: 0", out)

    def test_exit_code_without_manifests(self):
        self.history(lost_all=False)
        code, out = self.run_diff(self.dumps, "--no-manifests")
        self.assertEqual(code, 1)
        self.assertIn("**UNCOVERED**", out)
        self.assertNotIn("still UNCOVERED against 3: 0", out)

    def test_two_dumps_keep_the_single_report(self):
        a = self.put(dump("1", ["m:a", "m:b"], aliases={"m:gone_alias": "m:a"}))
        b = self.put(dump("2", ["m:a"], aliases={"m:b": "m:a"}))
        code, out = self.run_diff(a, b)
        self.assertEqual(out.splitlines()[0], "# Registry diff: 1 -> 2")
        self.assertNotIn("## Pairs", out)
        self.assertIn("### " if False else "## Removed or stubbed names", out)
        self.assertIn("| aliased | `m:b` | node | -> m:a, target exists |", out)
        self.assertIn("| UNCOVERED | `m:gone_alias` | alias |", out)
        self.assertEqual(code, 1)

    def test_builtin_alias_names_are_not_dropped_aliases(self):
        a = self.put(dump("1", ["m:a"], aliases={"CraftItem": "", "m:x": "m:a"}))
        b = self.put(dump("2", ["m:a"], aliases={"m:x": "m:a"}))
        code, out = self.run_diff(a, b)
        self.assertEqual(code, 0)
        self.assertNotIn("CraftItem", out)

    def test_dropped_from_dump_migrate_section(self):
        a = self.put(dump("1", ["m:a", "m:gone"]))
        migrate = {"present": True, "dropped": [{"name": "m:gone", "label": "m/dropped m:gone", "decided": "2026-12-11", "reason": "dev tool"}]}
        b = self.put(dump("2", ["m:a"], migrate=migrate))
        code, out = self.run_diff(a, b, "--no-manifests")
        self.assertEqual(code, 0)
        self.assertIn("| dropped | `m:gone` | node | m/dropped m:gone (in dump, decided 2026-12-11): dev tool |", out)

    # ------------------------------------------------------------ newer fields

    def test_stack_max_needs_both_dumps(self):
        old = dump("1", ["m:a", "m:b"])
        new = dump("2", ["m:a", "m:b"])
        new["nodes"]["m:a"]["stack_max"] = 99  # old dump predates the field: silent
        old["nodes"]["m:b"]["stack_max"] = 99
        new["nodes"]["m:b"]["stack_max"] = 64
        a, b = self.put(old), self.put(new)
        _, out = self.run_diff(a, b)
        changed = out.split("## Changed")[1]
        self.assertNotIn("`m:a`", changed)
        self.assertIn("`m:b`: stack_max:99->64", changed)

    def test_entity_flags_and_initial_properties(self):
        def ent(**kw):
            d = {"callbacks": ["on_activate", "on_step"], "modname": "m"}
            d.update(kw)
            return d

        old = dump("1", entities=())
        new = dump("2", entities=())
        old["entities"] = {"m:both": ent(physical=True, pointable=True, is_visible=True, visual="sprite",
                                         initial_properties={"visual": "sprite", "textures": ["a.png"], "hp_max": 1}),
                           "m:pre6l": ent()}
        new["entities"] = {"m:both": ent(physical=False, pointable=True, is_visible=False, visual="cube",
                                         initial_properties={"visual": "cube", "textures": ["b.png"], "glow": 5}),
                           "m:pre6l": ent(physical=False, initial_properties={"visual": "cube"})}
        a, b = self.put(old), self.put(new)
        _, out = self.run_diff(a, b)
        line = [l for l in out.splitlines() if l.startswith("- `m:both`")][0]
        for note in ("physical:true->false", "is_visible:true->false", "visual:\"sprite\"->\"cube\"",
                     "ip.visual:\"sprite\"->\"cube\"", "ip.textures:[\"a.png\"]->[\"b.png\"]", "-ip.hp_max", "+ip.glow=5"):
            self.assertIn(note, line)
        self.assertNotIn("pointable", line)
        self.assertNotIn("m:pre6l", out.split("## Changed")[1])  # the old dump has no such fields

    def test_crafts_section(self):
        c = lambda items, out, t="alloying", n=1: {"type": t, "items": items, "output": out, "outputs": n}
        old = dump("1", ["m:a"], crafts=[c(["m:a", "m:b"], "m:x"), c(["m:a"], "m:y"), c(["m:a"], "m:z")])
        new = dump("2", ["m:a"], crafts=[c(["m:a", "m:c"], "m:x"), c(["m:a"], "m:y"), c(["m:a"], "m:w", n=2)])
        a, b = self.put(old), self.put(new)
        _, out = self.run_diff(a, b)
        sec = out.split("## Crafts")[1].split("\n## ")[0]
        self.assertIn("Machine crafts: 1 added, 1 removed, 1 changed.", sec)
        self.assertIn("- `m:x` (alloying) changed: -[m:a, m:b]; +[m:a, m:c]", sec)
        self.assertIn("- `m:z` (alloying) removed: -[m:a]", sec)
        self.assertIn("- `m:w` (alloying) added: +[m:a] x2 outputs", sec)
        self.assertNotIn("`m:y`", sec)

    def test_no_crafts_section_before_6l(self):
        a, b = self.put(dump("1", ["m:a"])), self.put(dump("2", ["m:a"], crafts=[{"type": "t", "items": [], "output": "m:a", "outputs": 1}]))
        _, out = self.run_diff(a, b)
        sec = out.split("## Crafts")[1].split("\n## ")[0]
        self.assertIn("Not compared: no `crafts` list in 1 ", sec)
        self.assertNotIn("Machine crafts", sec)
        same = self.put(dump("3", ["m:a"], crafts=[{"type": "t", "items": [], "output": "m:a", "outputs": 1}]), "c3.json")
        _, out = self.run_diff(b, same)
        self.assertIn("No machine craft differences.", out)

    def test_migrate_section(self):
        def migrate(owner, entries, dropped=()):
            return {"present": True, "alias_owner": {"m:old": owner}, "entries": entries,
                    "dropped": [{"name": n, "reason": "r", "label": "m/dropped m:gone", "decided": "x"} for n in dropped],
                    "counts": {"entries": len(entries), "errors": 0}}

        e1 = {"label": "m/m:old", "kind": "rename_node", "since": 3, "outcome": "alias", "from": ["m:old"]}
        e2 = {"label": "m/dropped m:gone", "kind": "dropped", "since": 48, "outcome": "dropped", "from": []}
        old = dump("1", ["m:a"], migrate=migrate("unmanaged", [e1]))
        new = dump("2", ["m:a"], migrate=migrate("m/m:old", [dict(e1, since=48), e2], dropped=["m:gone"]))
        a, b = self.put(old), self.put(new)
        _, out = self.run_diff(a, b)
        sec = out.split("## Migrate section")[1]
        self.assertIn("- alias owner `m:old`: unmanaged -> m/m:old", sec)
        self.assertIn("- entry `m/m:old` changed: since:3->48", sec)
        self.assertIn("- entry `m/dropped m:gone` added (dropped, since 48)", sec)
        self.assertIn("- dropped name `m:gone` added (r)", sec)
        # appears from nothing
        c = self.put(dump("0", ["m:a"], migrate={"present": False}), "c.json")
        _, out = self.run_diff(c, b)
        self.assertIn("migrate appears: 2 entries (dropped 1, rename_node 1), 1 dropped names, 1 of 1 aliases owned", out)
        self.assertIn("the older dump has none, so nothing else is compared", out)
        # neither has the section: a clear note
        _, out = self.run_diff(self.put(dump("1", ["m:a"]), "d.json"), self.put(dump("2", ["m:a"]), "e.json"))
        self.assertIn("Not compared: neither dump has a live `migrate` section", out.split("## Migrate section")[1])
        # same section twice: nothing changed
        _, out = self.run_diff(b, self.put(dict(new, meta={"label": "3", "game_version": 1}), "f.json"))
        self.assertIn("No change in alias owners, entries or dropped names.", out)

    def test_migrate_alias_added_and_removed(self):
        def migrate(owners):
            return {"present": True, "alias_owner": owners, "entries": [], "dropped": [], "counts": {"entries": 0, "errors": 0}}

        old = dump("1", ["m:a"], migrate=migrate({"m:kept": "unmanaged", "m:gone": "m/m:old"}))
        new = dump("2", ["m:a"], migrate=migrate({"m:kept": "unmanaged", "m:fresh": "m/dropped m:gone"}))
        _, out = self.run_diff(self.put(old), self.put(new))
        sec = out.split("## Migrate section")[1]
        self.assertIn("- alias added `m:fresh` (owner m/dropped m:gone)", sec)
        self.assertIn("- alias removed `m:gone` (owner was m/m:old)", sec)
        self.assertNotIn("m:kept", sec)

    def test_owner_note_on_aliased_names(self):
        migrate = {"present": True, "alias_owner": {"m:owned": "m/m:old", "m:free": "unmanaged", "m:empty": "m/dropped m:gone"},
               "entries": [], "dropped": [], "counts": {"entries": 0, "errors": 0}}
        old = dump("1", ["m:owned", "m:free", "m:empty", "m:target"])
        new = dump("2", ["m:target"], aliases={"m:owned": "m:target", "m:free": "m:target", "m:empty": ""}, migrate=migrate)
        _, out = self.run_diff(self.put(old), self.put(new))
        rows = {l.split("`")[1]: l for l in out.splitlines() if l.startswith("| aliased |")}
        self.assertIn("target exists [owner m/m:old]", rows["m:owned"])
        self.assertIn("(empty target) [owner m/dropped m:gone]", rows["m:empty"])
        self.assertNotIn("owner", rows["m:free"])
        # no migrate section in NEW: no note
        _, out = self.run_diff(self.put(old, "a.json"), self.put(dict(new, migrate=None), "b.json"))
        self.assertNotIn("[owner", out)

    def test_stub_entity_shows_new_flags_when_present(self):
        cbs = ["on_activate", "on_step", "on_punch"]
        old = dump("1", ["m:a"])
        old["entities"] = {"m:e": {"callbacks": cbs, "modname": "m"}, "m:f": {"callbacks": cbs, "modname": "m"}}
        new = dump("2", ["m:a"])
        new["entities"] = {
            "m:e": {"callbacks": ["on_activate"], "modname": "m", "physical": False, "pointable": False, "is_visible": True},
            "m:f": {"callbacks": ["on_activate"], "modname": "m"},
        }
        _, out = self.run_diff(self.put(old), self.put(new))
        rows = {l.split("`")[1]: l for l in out.splitlines() if l.startswith("| stubbed entity |")}
        self.assertIn("callbacks now: on_activate; props: physical=false pointable=false is_visible=true |", rows["m:e"])
        self.assertTrue(rows["m:f"].rstrip().endswith("callbacks now: on_activate |"))

    # ------------------------------------------------------------ bad input

    def test_needs_two_dumps(self):
        a = self.put(dump("1", ["m:a"]))
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as ctx:
            self.run_diff(a)
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn("need at least two dumps", err.getvalue())

    def test_duplicate_labels_with_unresolvable_file_names(self):
        paths = [self.put(dump("dev", ["m:a"]), "%s.json" % n) for n in "ab"]
        os.makedirs(os.path.join(self.dumps, "sub"))
        other = os.path.join(self.dumps, "sub", "a.json")
        shutil.copy(paths[0], other)
        paths = [paths[0], paths[1], other]
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as ctx:
            self.run_diff(*paths)
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn("appears twice", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())


if __name__ == "__main__":
    unittest.main()
