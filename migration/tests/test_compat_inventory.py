"""Run: python3 migration/tests/test_compat_inventory.py"""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import compat_inventory  # noqa: E402

REPO = os.path.join(HERE, "compat_repo")
OLD = os.path.join(HERE, "compat_dump_old.json")
NEW = os.path.join(HERE, "compat_dump_new.json")


def run(*args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = compat_inventory.main(list(args))
    return code, buf.getvalue()


def section(out, title):
    body = out.split("## " + title, 1)[1]
    return body.split("\n## ", 1)[0]


def row(sec, name):
    for line in sec.splitlines():
        if line.startswith("| %s |" % name):
            return line
    raise AssertionError("no row for %s" % name)


class MaskTest(unittest.TestCase):
    def test_masks_comments_and_strings(self):
        text = 'a = "x:y" -- set_string\nb = [[long\nstr]] --[[ block\nremove() ]] c'
        m = compat_inventory.mask_lua(text)
        self.assertEqual(len(m), len(text))
        self.assertNotIn("set_string", m)
        self.assertNotIn("remove", m)
        self.assertNotIn("long", m)
        self.assertEqual(m.count("\n"), text.count("\n"))

    def test_function_end_nests(self):
        m = compat_inventory.mask_lua("function() if a then for i=1,2 do x() end end end y()")
        end = compat_inventory.function_end(m, 0)
        self.assertEqual(m[end:].strip(), "y()")

    def test_split_ignores_commas_in_blocks(self):
        m = compat_inventory.mask_lua("a = function() local x, y = 1, 2 end, b = {1, 2}")
        spans = compat_inventory.split_top(m, 0, len(m))
        self.assertEqual(len(spans), 2)


class TwoDumpsTest(unittest.TestCase):
    def setUp(self):
        self.code, self.out = run(OLD, NEW, "--game-repo", REPO)
        self.lbms = section(self.out, "LBMs")
        self.ents = section(self.out, "Stub and legacy-namespace entities")

    def test_exit_and_summary(self):
        self.assertEqual(self.code, 1)
        self.assertIn("Summary: LBMs 12 (every load 4, once 8)", self.out)

    def test_idempotence(self):
        self.assertIn("yes (absolute writes: swap_node)", row(self.lbms, "m:fix_state"))
        self.assertIn("no (not repeatable: add_item)", row(self.lbms, "m:give_items"))
        self.assertIn("no (not repeatable: get_int)", row(self.lbms, "m:fix_ghost"))
        self.assertIn("unclear (spawns an entity", row(self.lbms, "m:respawn_entity"))
        self.assertIn("set_string via reset_meta", row(self.lbms, "m:with_helper"))

    def test_comment_and_const_name(self):
        self.assertIn("unclear (no writes seen)", row(self.lbms, "m:const_lbm"))

    def test_once_legacy(self):
        self.assertIn("ONCE-LEGACY (targets existed in old)", row(self.lbms, "m:fix_state"))
        self.assertNotIn("ONCE", row(self.lbms, "m:fix_brand_new"))
        self.assertNotIn("ONCE", row(self.lbms, "m:give_items").split("| true |")[1].split("EVERYLOAD")[0])

    def test_every_load_nonidem(self):
        self.assertIn("EVERYLOAD-NONIDEM", row(self.lbms, "m:give_items"))
        self.assertNotIn("EVERYLOAD", row(self.lbms, "m:with_helper"))

    def test_target_unregistered(self):
        self.assertIn("TARGET-UNREGISTERED m:retired_node (aliased)", row(self.lbms, "m:fix_retired"))
        self.assertIn("TARGET-UNREGISTERED m:ghost (missing)", row(self.lbms, "m:fix_ghost"))
        self.assertIn("group:giver (matches nothing)", row(self.lbms, "m:give_items"))

    def test_unmatched_dump_lbm(self):
        self.assertIn("unknown (no literal register_lbm)", row(self.lbms, "m:loop_a"))

    def test_test_dirs_skipped(self):
        self.assertNotIn("m:test_only", self.out)

    def test_renames(self):
        s = section(self.out, "LBM names that changed between dumps")
        self.assertIn("| m:convert_v1 | m:convert_v2 | same targets |", s)
        self.assertIn("| m:fix_a | m:fix_a2 | targets overlap |", s)
        self.assertIn("RENAMED from m:convert_v1", row(self.lbms, "m:convert_v2"))
        self.assertIn("| m:obsolete_cleanup |", s.split("Removed with no matching")[1])
        self.assertNotIn("RENAMED", row(self.lbms, "m:const_lbm"))

    def test_stub_flags(self):
        self.assertTrue(row(self.ents, "m:stub_clean").endswith("| - |"))
        self.assertTrue(row(self.ents, "old:converter").endswith("| - |"))
        sloppy = row(self.ents, "m:stub_sloppy")
        self.assertIn("physical!=false (true)", sloppy)
        self.assertIn("pointable!=false (not a literal", sloppy)
        self.assertIn("is_visible!=false (unset", sloppy)
        unset = row(self.ents, "m:const_stub")
        self.assertIn("pointable!=false (unset", unset)
        self.assertNotIn("physical!=false", unset)

    def test_stub_detection_paths(self):
        self.assertIn("callbacks shrank between dumps", row(self.ents, "m:shrunk"))
        self.assertIn("PROPS-UNKNOWN", row(self.ents, "m:shrunk"))
        self.assertIn("possible stub", row(self.ents, "m:quiet_ghost"))
        self.assertIn("registered in another mod's namespace", row(self.ents, "old:converter"))

    def test_conditional_remove_is_not_a_stub(self):
        self.assertNotIn("| m:thing |", self.ents)

    def test_full_copy(self):
        r = row(self.ents, "old:full")
        self.assertIn("FULL-COPY", r)
        self.assertIn("legacy-namespace entity", r)

    def test_non_literal_entity_name(self):
        s = section(self.out, "Source not matched to a dump entry")
        self.assertIn("`register_entity` at mods/m_ent/init.lua", s)
        self.assertIn("`register_lbm` at mods/m_lbm/init.lua", s)

    def test_joins(self):
        s = section(self.out, "on_joinplayer sweeps")
        self.assertIn("set_name, set_stack via migrate", s)
        self.assertIn("no (not repeatable: add_item, remove_item)", s)
        self.assertIn("player meta migration (looks like)", s)
        self.assertEqual(s.count("inventory sweep"), 2)
        self.assertIn("2 other on_joinplayer handlers", s)


class OtherModesTest(unittest.TestCase):
    def test_one_dump_marks_once_lbms(self):
        _, out = run(NEW, "--game-repo", REPO)
        lbms = section(out, "LBMs")
        self.assertIn("ONCE?", row(lbms, "m:fix_state"))
        self.assertNotIn("ONCE?", row(lbms, "m:give_items"))
        self.assertIn("Needs two or more dumps", section(out, "LBM names that changed between dumps"))

    def test_static_mode(self):
        code, out = run("--game-repo", REPO)
        self.assertEqual(code, 1)
        self.assertIn("Dumps: none", out)
        self.assertIn("| m:fix_state | m_lbm |", section(out, "LBMs"))
        self.assertIn("| m:stub_clean | stub |", section(out, "Stub and legacy-namespace entities"))

    def test_include_tests(self):
        _, out = run("--game-repo", REPO, "--include-tests")
        self.assertIn("m:test_only", out)

    def test_strict_physical(self):
        _, out = run(OLD, NEW, "--game-repo", REPO, "--strict-physical")
        self.assertIn("physical!=false (unset", row(section(out, "Stub and legacy-namespace entities"), "m:const_stub"))

    def test_bad_input(self):
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stderr(io.StringIO()):
                run(os.path.join(HERE, "nope.json"), "--game-repo", REPO)
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stderr(io.StringIO()):
                run("--game-repo", HERE)


def lbm(name, targets, every=False, mod="m"):
    return {"name": name, "modname": mod, "nodenames": list(targets), "run_at_every_load": every}


def dump(label, nodes=(), lbms=(), entities=None, aliases=None, game_version=1, **extra):
    d = {
        "meta": {"label": label, "game_version": game_version},
        "nodes": {n: {"description": "X", "groups": {}, "modname": "m"} for n in nodes},
        "lbms": list(lbms),
        "entities": entities or {},
        "aliases": aliases or {},
    }
    d.update(extra)
    return d


class TmpCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.game_repo = self._tmp.name
        self.addCleanup(self._tmp.cleanup)
        os.makedirs(os.path.join(self.game_repo, "mods", "m"))

    def put(self, d, name=None):
        path = os.path.join(self.game_repo, name or "registry_%s.json" % d["meta"]["label"])
        with open(path, "w") as f:
            json.dump(d, f)
        return path

    def manifest(self, body, gate=None):
        with open(os.path.join(self.game_repo, "mods", "m", "migrations.lua"), "w") as f:
            f.write("return { schema = 2,%s migrations = { %s } }\n" % (' when_setting = "%s",' % gate if gate else "", body))

    def inv(self, *args):
        return run(*args, "--game-repo", self.game_repo)


class LabelOrderTest(TmpCase):
    def test_identified_and_ordered_by_label(self):
        # 2 reports game_version 1 like tag 1 does: only the label can tell them apart.
        paths = [self.put(dump(l, game_version=gv)) for l, gv in (("2.1", 2.1), ("1", 1), ("2", 1), ("HEAD", 49))]
        _, out = self.inv(*paths)
        self.assertIn("Dumps (oldest first, last = current): 1, 2, 2.1, HEAD.", out)
        self.assertNotIn("game_version", out)

    def test_directory_and_keep_order(self):
        for l in ("3", "1", "2"):
            self.put(dump(l))
        _, out = self.inv(self.game_repo)
        self.assertIn("1, 2, 3.", out)
        p = lambda l: os.path.join(self.game_repo, "registry_%s.json" % l)
        _, out = self.inv(p("3"), p("1"), "--keep-order")
        self.assertIn("3, 1.", out)
        self.assertIn("Dump order kept as given (--keep-order)", out)

    def test_fixture_labels_keep_cli_order(self):
        _, out = run(NEW, OLD, "--game-repo", REPO)
        self.assertIn("Dumps (oldest first, last = current): new, old.", out)
        self.assertIn("Dump order kept as given (non-versioned label", out)

    def test_once_legacy_names_every_older_label(self):
        # `m:fix` arrives in 3. Its target existed in 1 and 2, not in 2.1 (an older tag, not a neighbour).
        paths = [
            self.put(dump("1", ["m:t"])),
            self.put(dump("2", ["m:t"])),
            self.put(dump("2.1", ["m:u"])),
            self.put(dump("3", ["m:t", "m:u"], [lbm("m:fix", ["m:t"]), lbm("m:fresh", ["m:v"]), lbm("m:every", ["m:t"], every=True)])),
        ]
        _, out = self.inv(*paths)
        lbms = section(out, "LBMs")
        self.assertIn("ONCE-LEGACY (targets existed in 1, 2)", row(lbms, "m:fix"))
        self.assertNotIn("ONCE", row(lbms, "m:fresh"))
        self.assertNotIn("ONCE", row(lbms, "m:every"))


class LbmPairsTest(TmpCase):
    def changes(self, dumps):
        _, out = self.inv(*[self.put(d) for d in dumps])
        return section(out, "LBM names that changed between dumps"), out

    def test_rename_in_a_middle_pair(self):
        sec, out = self.changes([
            dump("1", ["m:t"], [lbm("m:convert_v1", ["m:t"])]),
            dump("2", ["m:t"], [lbm("m:convert_v1", ["m:t"])]),
            dump("3", ["m:t"], [lbm("m:convert_v2", ["m:t"])]),
            dump("HEAD", ["m:t"], [lbm("m:convert_v2", ["m:t"])]),
        ])
        self.assertIn("| m:convert_v1 | m:convert_v2 | same targets | 2 -> 3; 1 -> HEAD |", sec)
        self.assertIn("RENAMED from m:convert_v1", row(section(out, "LBMs"), "m:convert_v2"))

    def test_lbm_that_lived_only_in_a_middle_dump_is_a_removal(self):
        sec, _ = self.changes([
            dump("1", ["m:t"]),
            dump("2", ["m:t"], [lbm("m:middle_only", ["m:t"])]),
            dump("3", ["m:t"]),
        ])
        self.assertIn("| m:middle_only | m:t | 2 -> 3 |", sec)  # 1 -> 3 cannot see it

    def test_removal_is_not_repeated_by_the_ends_pair(self):
        sec, _ = self.changes([
            dump("1", ["m:t"], [lbm("m:old_fix", ["m:t"])]),
            dump("2", ["m:t"]),
            dump("3", ["m:t"]),
        ])
        removed = sec.split("Removed with no matching")[1]
        self.assertEqual(removed.count("m:old_fix"), 1)
        self.assertIn("| m:old_fix | m:t | 1 -> 2 |", removed)

    def test_readded_lbm_is_listed_and_flagged(self):
        sec, out = self.changes([
            dump("1", ["m:t"], [lbm("m:fix", ["m:t"])]),
            dump("2", ["m:t"]),
            dump("3", ["m:t"], [lbm("m:fix", ["m:t"])]),
        ])
        self.assertIn("registered again under the same name", sec)
        self.assertIn("| m:fix | 2 | 3 |", sec)
        flags = row(section(out, "LBMs"), "m:fix")
        self.assertIn("READDED (missing in 2, back in 3", flags)
        self.assertIn("LBMs re-added 1", out)
        self.assertNotIn("No renamed, removed or re-added", sec)

    def test_lbm_present_throughout_is_not_readded(self):
        sec, out = self.changes([
            dump("1", ["m:t"], [lbm("m:fix", ["m:t"])]),
            dump("2", ["m:t"], [lbm("m:fix", ["m:t"])]),
            dump("3", ["m:t"], [lbm("m:fix", ["m:t"])]),
        ])
        self.assertIn("No renamed, removed or re-added LBMs.", sec)
        self.assertIn("LBMs re-added 0", out)

    def test_new_lbm_in_the_last_dump_is_not_readded(self):
        sec, _ = self.changes([
            dump("1", ["m:t"]),
            dump("2", ["m:t"]),
            dump("3", ["m:t"], [lbm("m:fresh", ["m:t"])]),
        ])
        self.assertNotIn("registered again", sec)

    def test_rename_only_the_ends_pair_sees(self):
        # Gone in 2, a similar one appears in 3: no consecutive pair pairs them, 1 -> 3 does.
        sec, _ = self.changes([
            dump("1", ["m:t"], [lbm("m:convert_v1", ["m:t"])]),
            dump("2", ["m:t"]),
            dump("3", ["m:t"], [lbm("m:convert_v2", ["m:t"])]),
        ])
        self.assertIn("| m:convert_v1 | m:convert_v2 | same targets | 1 -> 3 |", sec)
        self.assertNotIn("Removed with no matching", sec)

    def test_two_dumps_are_one_pair(self):
        sec, _ = self.changes([
            dump("1", ["m:t"], [lbm("m:gone", ["m:t"])]),
            dump("2", ["m:t"]),
        ])
        self.assertEqual(sec.count("1 -> 2"), 1)


class DumpPropertiesTest(TmpCase):
    def ents(self, **overrides):
        """NEW fixture with extra dump fields on some entities."""
        with open(NEW) as f:
            d = json.load(f)
        for name, props in overrides.items():
            d["entities"][name].update(props)
        d["meta"]["label"] = "new"
        path = self.put(d, "new.json")
        _, out = run(OLD, path, "--game-repo", REPO)
        return section(out, "Stub and legacy-namespace entities")

    ALL_FALSE = {"physical": False, "pointable": False, "is_visible": False}

    def test_dump_beats_source(self):
        # Source says physical=true, pointable=<expr>, is_visible unset: all flagged. The dump says all false.
        sec = self.ents(**{"m:stub_sloppy": self.ALL_FALSE})
        r = row(sec, "m:stub_sloppy")
        self.assertIn("physical=false pointable=false is_visible=false (dump)", r)
        self.assertTrue(r.endswith("| - |"))

    def test_dump_value_is_flagged(self):
        # Source says the clean stub is invisible and not pointable; the registered values say otherwise.
        r = row(self.ents(**{"m:stub_clean": {"physical": False, "pointable": True, "is_visible": True}}), "m:stub_clean")
        self.assertIn("pointable!=false (true)", r)
        self.assertIn("is_visible!=false (true)", r)
        self.assertNotIn("physical!=false", r)

    def test_dump_fills_props_unknown(self):
        sec = self.ents(**{"m:shrunk": self.ALL_FALSE})
        r = row(sec, "m:shrunk")
        self.assertNotIn("PROPS-UNKNOWN", r)
        self.assertIn("(dump)", r)

    def test_older_dump_falls_back_to_source(self):
        sec = self.ents()  # no property fields in the dump
        self.assertNotIn("(dump)", row(sec, "m:stub_sloppy"))
        self.assertIn("pointable!=false (not a literal", row(sec, "m:stub_sloppy"))
        self.assertIn("PROPS-UNKNOWN", row(sec, "m:shrunk"))


MIG_DROP = '{ since = 3, swap = { "m:gone" }, gone = "dev tool", decided = "2026-12-11" }'


def migrate(**kw):
    d = {
        "present": True, "alias_owner": {"m:old": "unmanaged"}, "counts": {"entries": 1, "errors": 0, "warnings": 0},
        "entries": [{"label": "m/dropped m:gone", "kind": "dropped", "mod": "m", "source": "m/migrations.lua", "since": 3, "from": []}],
        "dropped": [{"name": "m:gone", "label": "m/dropped m:gone", "decided": "2026-12-11", "reason": "dev tool"}],
        "gates": [], "findings": [],
    }
    d.update(kw)
    return d


class MigrateSectionTest(TmpCase):
    def check(self, d, *args):
        code, out = self.inv(self.put(d), *args)
        return code, section(out, "Dump migrate section"), out

    def head(self, **kw):
        return dump("HEAD", ["m:a"], aliases={"m:old": "m:a"}, migrate=migrate(**kw))

    def test_consistent_section(self):
        self.manifest(MIG_DROP)
        code, sec, out = self.check(self.head())
        self.assertEqual(code, 0)
        self.assertIn("Dump `migrate` section (HEAD): 1 entries (dropped 1), 1 dropped names, 0 of 1 aliases owned", sec)
        self.assertNotIn("FLAG", sec)
        self.assertIn("| manifest entries in dump | all 1 active manifest entries are in the dump |", sec)
        self.assertIn("| dropped names vs manifests | the same 1 names |", sec)
        self.assertIn("migrate checks flagged 0", out)

    def test_pre_6l_dump_and_no_migrate(self):
        _, sec, _ = self.check(dump("HEAD", ["m:a"]))
        self.assertIn("no `migrate` section (older dump)", sec)
        _, sec, _ = self.check(dump("HEAD", ["m:a"], migrate={"present": False}))
        self.assertIn("migrate was not loaded", sec)

    def test_alias_owner_flags(self):
        self.manifest(MIG_DROP)
        d = self.head(alias_owner={"m:old": "m/nope", "m:stale": "unmanaged"})
        d["aliases"]["m:unowned"] = "m:a"
        code, sec, out = self.check(d)
        self.assertEqual(code, 1)
        self.assertIn("FLAG ALIAS-OWNER-UNKNOWN-ENTRY (owner without entry: m/nope)", sec)
        self.assertIn("FLAG ALIAS-OWNER-MISSING (1 alias(es) without alias_owner: m:unowned)", sec)
        self.assertIn("FLAG ALIAS-OWNER-STALE (1 owner row(s) for a name that is not an alias: m:stale)", sec)
        self.assertIn("migrate checks flagged 3", out)

    def test_dropped_name_still_registered_and_errors(self):
        self.manifest(MIG_DROP)
        d = self.head(counts={"entries": 2, "errors": 3, "warnings": 0})
        d["nodes"]["m:gone"] = {"description": "X", "groups": {}, "modname": "m"}
        _, sec, _ = self.check(d)
        self.assertIn("FLAG DROPPED-STILL-PRESENT (still registered or aliased: m:gone)", sec)
        self.assertIn("FLAG MIGRATE-ERRORS (3 error(s) reported by the game at load)", sec)
        self.assertIn("FLAG MIGRATE-COUNT (counts.entries 2 but 1 listed)", sec)

    def test_manifest_cross_check(self):
        self.manifest(MIG_DROP)
        d = self.head(entries=[], dropped=[{"name": "m:other", "label": "m/dropped m:other", "decided": "x", "reason": "r"}],
                      counts={"entries": 0, "errors": 0, "warnings": 0})
        _, sec, _ = self.check(d)
        self.assertIn("FLAG MIGRATE-ENTRY-MISSING (in the repo's manifests but not in the dump (stale dump?): m/dropped m:gone)", sec)
        self.assertIn("FLAG MIGRATE-DROPPED-MISMATCH", sec)
        self.assertIn("m:gone (manifest only)", sec)
        self.assertIn("m:other (dump only)", sec)

    def test_dump_entry_without_manifest(self):
        self.manifest(MIG_DROP)
        extra = {"label": "m/m:x", "kind": "rename_node", "source": "m/migrations.lua", "from": ["m:x"]}
        code_entry = {"label": "m/m:y", "kind": "rename_node", "source": "code:m", "from": ["m:y"]}
        d = self.head()
        d["migrate"]["entries"] += [extra, code_entry]
        d["migrate"]["counts"]["entries"] = 3
        _, sec, _ = self.check(d)
        self.assertIn("FLAG MIGRATE-ENTRY-UNKNOWN (in the dump but not in the repo's manifests: m/m:x)", sec)
        self.assertNotIn("m:code", sec.split("FLAG MIGRATE-ENTRY-UNKNOWN")[1])  # code: entries have no manifest

    def test_gates_come_from_the_dump(self):
        # A gated manifest is expected in the dump only when the dump says the gate was on.
        self.manifest(MIG_DROP, gate="example_gate")
        gate = lambda on: [{"mod": "m", "on": on, "setting": "example_gate", "source": "m/migrations.lua", "count": 1}]
        off = self.head(entries=[], dropped=[], gates=gate(False), counts={"entries": 0, "errors": 0, "warnings": 0})
        _, sec, _ = self.check(off)
        self.assertNotIn("FLAG", sec)
        on = self.head(entries=[], dropped=[], gates=gate(True), counts={"entries": 0, "errors": 0, "warnings": 0})
        _, sec, _ = self.check(on)
        self.assertIn("FLAG MIGRATE-ENTRY-MISSING", sec)

    def test_no_manifests_skips_the_cross_check(self):
        self.manifest(MIG_DROP)
        d = self.head(entries=[], dropped=[], counts={"entries": 0, "errors": 0, "warnings": 0})
        code, sec, _ = self.check(d, "--no-manifests")
        self.assertIn("| manifest cross-check | skipped (--no-manifests) |", sec)
        self.assertNotIn("FLAG", sec)
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
