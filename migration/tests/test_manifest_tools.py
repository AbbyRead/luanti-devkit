"""manifest.py --scaffold, --import, --ledger and the guard grammar.

Run: python3 migration/tests/test_manifest_tools.py
"""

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
import history_names  # noqa: E402
import hostgame  # noqa: E402
import layout  # noqa: E402
import manifest  # noqa: E402
import paths  # noqa: E402


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = manifest.main(argv)
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 2
            err.write(str(e.code))
    return code, out.getvalue(), err.getvalue()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def node(mod):
    return {"modname": mod, "groups": {}}


def mk_dump(label="HEAD", version=49):
    return {
        "meta": {"label": label, "game_version": version},
        "nodes": {"m:new_node": node("m"), "m:other": node("m"), "air": node("*builtin*")},
        "craftitems": {"m:new_item": node("m")},
        "tools": {}, "other_items": {},
        "entities": {"old:mob": {"modname": "m"}, "m:own": {"modname": "m"}, "__builtin:item": {"modname": "*builtin*"}},
        "pipeworks_entities": {},
        "aliases": {
            "old:node": "m:new_node",
            "old:item": "m:new_item",
            "old:looped_a": "m:other",
            "old:looped_b": "m:other",
            "old:hop": "old:node",  # chain: two hops to m:new_node
            "old:ghost": "m:nowhere",
            "CraftItem": "",
        },
        "lbms": [
            {"modname": "m", "name": "m:fix_nodes", "nodenames": ["m:new_node"], "run_at_every_load": False},
            {"modname": "m", "name": ":deep:three:parts", "nodenames": ["m:other"], "run_at_every_load": False},
            {"modname": "m", "name": "migrate:m_x_v1", "nodenames": [], "run_at_every_load": False},
            {"modname": "z", "name": "z:other_mod", "nodenames": [], "run_at_every_load": False},
        ],
    }


def snap(label, aliases=(), entities=None, lbms=(), full=True):
    return history_names.Snapshot(label, "", {}, entities or {}, {a: "x" for a in aliases}, full, lbms)


INIT = """\
-- core.register_alias("old:commented", "m:new_node")
core.register_alias("old:node", "m:new_node")
core.register_alias(":old:item", 'm:new_item')
core.register_alias_force("old:hop", "m:new_node")
local s = "-- not a comment"; core.register_alias("old:ghost", "m:nowhere")
for _, n in ipairs({ "a", "b" }) do core.register_alias("old:" .. n, "m:other") end
core.register_entity(":old:mob", {})
core.register_lbm({ name = "m:fix_nodes" })
"""


class Repo:
    def __init__(self, case):
        self.dir = tempfile.mkdtemp()
        case.addCleanup(shutil.rmtree, self.dir, True)
        write(os.path.join(self.dir, "mods", "m", "mod.conf"), "name = m\n")
        write(os.path.join(self.dir, "mods", "m", "init.lua"), INIT)
        write(os.path.join(self.dir, "mods", "m", "spec", "x_spec.lua"), 'core.register_alias("spec:x", "m:other")\n')


class GuardTest(unittest.TestCase):
    def check(self, guard):
        return manifest._guard(guard)

    def test_one_key_is_fine(self):
        self.assertIsNone(self.check({"meta_missing": "k"}))
        self.assertIsNone(self.check({"meta_present": "k"}))

    def test_rejects_the_rest(self):
        self.assertIn("exactly one", self.check({"meta_missing": "a", "meta_present": "b"}))
        self.assertIn("unknown guard", self.check({"wear_below": "1"}))
        self.assertIn("non-empty", self.check({}))
        self.assertIn("non-empty string", self.check({"meta_missing": ""}))
        self.assertIn("non-empty string", self.check({"meta_missing": 5}))
        self.assertIn("non-empty table", self.check("meta_missing"))

    def test_in_a_manifest(self):
        text = 'return { schema = 2, migrations = { { as = "item", since = 1, swap = "m:a", convert = "c", guard = %s } } }'
        self.assertEqual(manifest.load_manifest(text % '{ meta_present = "k" }', "m", "x").errors, [])
        both = manifest.load_manifest(text % '{ meta_present = "k", meta_missing = "j" }', "m", "x")
        self.assertEqual([e[1] for e in both.errors], ["schema"])


class ScaffoldTest(unittest.TestCase):
    def test_is_valid_and_empty(self):
        mf = manifest.load_manifest(manifest.scaffold(), "m", "mods/m/migrations.lua")
        self.assertEqual(mf.errors, [])
        self.assertEqual(mf.entries, [])

    def test_example_entries_are_valid_when_uncommented(self):
        text = manifest.scaffold()
        examples = text.split("-- Examples", 1)[1].split("return {", 1)[0].splitlines()[1:]
        body = "\n".join(ln[3:] for ln in examples if ln.startswith("-- "))
        mf = manifest.load_manifest("return { schema = 2, migrations = { %s } }" % body, "example_mod", "x")
        self.assertEqual(mf.errors, [])
        self.assertEqual(sorted(e.kind for e in mf.entries), ["adopt", "convert_item", "dropped", "rename_item", "rename_node", "replace_entity", "retire"])

    def test_cli(self):
        code, out, _ = run(["--scaffold"])
        self.assertEqual((code, out), (0, manifest.scaffold()))
        path = os.path.join(tempfile.mkdtemp(), "migrations.lua")
        self.addCleanup(shutil.rmtree, os.path.dirname(path), True)
        self.assertEqual(run(["--scaffold", "--out", path])[0], 0)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), manifest.scaffold())
        code, _, err = run(["--scaffold", "--out", path])
        self.assertNotEqual(code, 0)
        self.assertIn("--force", err)
        self.assertEqual(run(["--scaffold", "--out", path, "--force"])[0], 0)


class ImportTest(unittest.TestCase):
    def setUp(self):
        self.repo = Repo(self)
        self.snaps = [snap("1"), snap("2", aliases=["old:node"], entities={"old:mob": "m"}), snap("2.1", aliases=["old:node", "old:item"]), snap("HEAD", aliases=["old:node", "old:item", "old:looped_a", "old:looped_b", "old:hop", "old:ghost"], lbms=mk_dump()["lbms"])]

    def draft(self):
        return manifest.import_mod(self.repo.dir, "m", mk_dump(), self.snaps)

    def parsed(self):
        text, counts = self.draft()
        mf = manifest.load_manifest(text, "m", "mods/m/migrations.lua")
        self.assertEqual(mf.errors, [])
        return text, counts, mf

    def test_literals_and_loops(self):
        text, counts, mf = self.parsed()
        froms = {n: e for e in mf.entries for n in e.froms()}
        self.assertEqual(set(froms), {"old:node", "old:item", "old:hop", "old:looped_a", "old:looped_b"})
        self.assertEqual(counts["literal"], 4)  # node, item, hop, ghost (the ghost stays unresolved)
        self.assertEqual(counts["dump"], 2)
        self.assertNotIn("old:commented", text)  # commented out
        self.assertNotIn("spec:x", text)  # spec files are skipped
        self.assertIn("old:looped_a: loop or helper registration", text)

    def test_kinds_since_and_targets(self):
        _, _, mf = self.parsed()
        by = {n: e for e in mf.entries for n in e.froms()}
        self.assertEqual((by["old:node"].kind, by["old:node"].since, by["old:node"].to()), ("rename_node", 2, "m:new_node"))
        self.assertEqual((by["old:item"].kind, by["old:item"].since, by["old:item"].to()), ("rename_item", 2, "m:new_item"))  # 2.1 floors to 2
        self.assertEqual(by["old:looped_a"].since, 49)  # first seen in HEAD: the dev game_version
        self.assertIs(by["old:looped_a"], by["old:looped_b"])  # grouped

    def test_draft_is_swap_schema_2(self):
        text, _, _ = self.parsed()
        self.assertIn("schema = 2,", text)
        self.assertNotIn("rename_node", text)
        self.assertNotIn("rename_item", text)
        self.assertNotIn("from = ", text)
        self.assertIn('as = "item"', text)

    def test_chains_point_at_the_final_name(self):
        text, counts, mf = self.parsed()
        hop = next(e for e in mf.entries if "old:hop" in e.froms())
        self.assertEqual(hop.to(), "m:new_node")
        self.assertEqual(counts["flattened"], 1)
        self.assertIn("chain of 2 hops flattened", text)

    def test_unresolved_names_are_comments_only(self):
        text, counts, mf = self.parsed()
        self.assertEqual(counts["unresolved"], 1)
        self.assertIn("--   old:ghost -> m:nowhere", text)
        self.assertNotIn("old:ghost", [n for e in mf.entries for n in e.froms()])

    def test_adopts(self):
        text, counts, mf = self.parsed()
        adopts = {(e.get("outcome"), e.get("names")): e for e in mf.entries if e.kind == "adopt"}
        self.assertEqual(set(adopts), {("stub", "old:mob"), ("lbm", "m:fix_nodes")})
        stub = adopts[("stub", "old:mob")]
        self.assertEqual((stub.since, stub.get("impl")), (2, "m/init.lua"))
        self.assertEqual(counts["undeclarable"], 1)  # deep:three:parts is not mod:name
        self.assertIn("--   deep:three:parts", text)
        self.assertNotIn("migrate:m_x_v1", text)  # migrate LBMs are not adopted
        self.assertNotIn("z:other_mod", text)
        self.assertNotIn("m:own", text)  # an entity in the mod's own namespace is no stub

    def test_draft_lints_clean_against_the_dump(self):
        text, _, _ = self.parsed()
        write(os.path.join(self.repo.dir, "mods", "m", "migrations.lua"), text)
        mfs = manifest.find_manifests(self.repo.dir)
        self.assertEqual(manifest.lint(mfs, self.repo.dir, new_dump=mk_dump()), [])

    def test_unknown_mod(self):
        with self.assertRaises(ValueError):
            manifest.import_mod(self.repo.dir, "nosuch", mk_dump(), self.snaps)

    def test_cli(self):
        dumps = os.path.join(self.repo.dir, "dumps")
        write(os.path.join(dumps, "registry_HEAD.json"), json.dumps(mk_dump()))
        write(os.path.join(dumps, "history", "2.json"), json.dumps({
            "meta": {"label": "2", "commit": ""}, "names": [["m:new_node", "node", "m"]], "aliases": {"old:node": "m:new_node"}}))
        code, out, err = run(["--game-repo", self.repo.dir, "--import", "m", "--dumps", dumps])
        self.assertEqual(code, 0, err)
        self.assertIn('swap = "old:node"', out)
        self.assertIn("manifest: m:", err)
        code, _, err = run(["--game-repo", self.repo.dir, "--import", "nosuch", "--dumps", dumps])
        self.assertNotEqual(code, 0)
        self.assertIn("no mod directory named 'nosuch'", err)


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self.game_repo = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.game_repo, True)
        layout.write_config(self.game_repo)
        self.path = os.path.join(self.game_repo, "util", "migration", "lbm_ledger.txt")
        os.makedirs(os.path.dirname(self.path))

    def manifests(self, *entries):
        body = ",".join('{ as = "item", since = 1, swap = "m:t_%s", convert = "%s"%s }' % (i, i, ", rev = %d" % r if r else "")
                        for i, r in entries)
        write(os.path.join(self.game_repo, "mods", "m", "migrations.lua"), "return { schema = 2, migrations = { %s } }" % body)
        return manifest.find_manifests(self.game_repo)

    def test_names(self):
        self.assertEqual(manifest.ledger_names(self.manifests(("a", None), ("b", 3))), {"migrate:m_a_v1", "migrate:m_b_v3"})

    def test_missing_file_is_an_error(self):
        code, _ = manifest.ledger_check(self.manifests(("a", None)), self.path)
        self.assertEqual(code, 2)

    def test_write_adds_and_never_removes(self):
        mfs = self.manifests(("a", None))
        self.assertEqual(manifest.ledger_write(mfs, self.path), ["migrate:m_a_v1"])
        mfs = self.manifests(("b", None))
        self.assertEqual(manifest.ledger_write(mfs, self.path), ["migrate:m_b_v1"])
        self.assertEqual(manifest.read_ledger(self.path), {"migrate:m_a_v1", "migrate:m_b_v1"})
        with open(self.path, encoding="utf-8") as f:
            self.assertTrue(f.read().startswith("# "))

    def test_check_fails_when_a_name_disappears(self):
        manifest.ledger_write(self.manifests(("a", None), ("b", None)), self.path)
        code, text = manifest.ledger_check(self.manifests(("a", None)), self.path)
        self.assertEqual(code, 1)
        self.assertIn("## Disappeared (1)", text)
        self.assertIn("migrate:m_b_v1", text)

    def test_rev_bump_is_not_a_disappearance(self):
        manifest.ledger_write(self.manifests(("a", None)), self.path)
        code, text = manifest.ledger_check(self.manifests(("a", 2)), self.path)
        self.assertEqual(code, 0)
        self.assertIn("Not yet in the ledger (1)", text)
        self.assertEqual(manifest.ledger_disappeared({"migrate:m_a_v2"}, {"migrate:m_a_v1"}), ["migrate:m_a_v2"])

    def test_unrecorded_name_is_not_a_failure(self):
        manifest.ledger_write(self.manifests(("a", None)), self.path)
        code, _ = manifest.ledger_check(self.manifests(("a", None), ("b", None)), self.path)
        self.assertEqual(code, 0)

    def test_cli(self):
        self.manifests(("a", None))
        self.assertEqual(run(["--game-repo", self.game_repo, "--ledger"])[0], 2)
        code, out, _ = run(["--game-repo", self.game_repo, "--ledger", "write"])
        self.assertEqual(code, 0)
        self.assertIn("1 names added", out)
        code, out, _ = run(["--game-repo", self.game_repo, "--ledger", "check"])
        self.assertEqual((code, "No changes." in out), (0, True))
        self.manifests()
        self.assertEqual(run(["--game-repo", self.game_repo, "--ledger"])[0], 1)

    def test_cli_refuses_a_broken_manifest(self):
        write(os.path.join(self.game_repo, "mods", "m", "migrations.lua"), "return { oops }")
        self.assertEqual(run(["--game-repo", self.game_repo, "--ledger", "write"])[0], 2)

    @hostgame.needs_host
    def test_the_committed_ledger_matches_the_repo(self):
        path = paths.load(game_repo=hostgame.GAME_REPO).lbm_ledger
        self.assertTrue(os.path.isfile(path), path)
        code, text = manifest.ledger_check(manifest.find_manifests(hostgame.GAME_REPO), path)
        self.assertEqual(code, 0, text)


if __name__ == "__main__":
    unittest.main()
