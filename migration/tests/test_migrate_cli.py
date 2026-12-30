"""todo, why, status, check, add and index on a small temp repo.

Run: python3 migration/tests/test_migrate_cli.py
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(HERE)
sys.path.insert(0, TOOLS_DIR)
import frontdoor  # noqa: E402
import layout  # noqa: E402
import modsrc  # noqa: E402
import manifest  # noqa: E402
import migrate_add  # noqa: E402

MANIFEST = """return {
    schema = 2,
    migrations = {
        { as = "node", since = 2, swap = "a:battery", to = "b:battery" },
    },
}
"""
GATED = """return {
    schema = 2,
    when_setting = "g_ported",
    migrations = {
        { as = "node", since = 2, swap = "a:pipe", to = "b:pipe" },
    },
}
"""


def dump(label, nodes, aliases=None):
    return {
        "meta": {"label": label, "commit": "abc12345" if label == "HEAD" else ""},
        "nodes": {n: {"description": n, "groups": {}, "modname": n.split(":")[0]} for n in nodes},
        "aliases": aliases or {},
        "lbms": [],
    }


class MigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        game_repo = self.tmp.name
        layout.write_config(game_repo)
        subprocess.run(["git", "init", "-q", game_repo], check=True)
        modsrc.install_api(game_repo)
        self.dumps = os.path.join(game_repo, "util", "migration", "dumps")
        os.makedirs(self.dumps)
        for mod, text in (("b", MANIFEST), ("g", GATED)):
            os.makedirs(os.path.join(game_repo, "mods", mod))
            self.touch("mods/%s/mod.conf" % mod, "name = %s\n" % mod)
            with open(os.path.join(game_repo, "mods", mod, "migrations.lua"), "w") as f:
                f.write(text)
        with open(os.path.join(game_repo, "settingtypes.txt"), "w") as f:
            f.write("g_ported (Ported) bool false\n")
        self.write("1", ["a:battery", "a:pipe", "a:lost", "a:solo", "a:old_alias_src"])
        self.write("2", ["a:solo"], {"a:old_alias_src": "b:thing"})
        self.write("HEAD", ["b:battery", "b:pipe", "b:thing", "c:lost"])

    def tearDown(self):
        self.tmp.cleanup()

    def touch(self, rel, text=""):
        path = os.path.join(self.tmp.name, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def read(self, rel):
        with open(os.path.join(self.tmp.name, rel)) as f:
            return f.read()

    def exists(self, rel):
        return os.path.exists(os.path.join(self.tmp.name, rel))

    def tree(self):
        """Every file under the temp repo with its text, to prove a refusal wrote nothing."""
        out = {}
        for dp, _, files in os.walk(self.tmp.name):
            if ".git" in dp.split(os.sep):
                continue
            for f in files:
                path = os.path.join(dp, f)
                with open(path) as fh:
                    out[path] = fh.read()
        return out

    def run_mig(self, *args, cwd=None):
        return subprocess.run(frontdoor.command("--game-repo", self.tmp.name, *args), capture_output=True, text=True, cwd=cwd)

    def refused(self, *args, expect, code=2):
        before = self.tree()
        res = self.run_mig("add", *args)
        self.assertEqual(res.returncode, code, res.stdout + res.stderr)
        self.assertIn(expect, res.stderr)
        self.assertEqual(self.tree(), before, "a refused add must not write")

    def write(self, label, nodes, aliases=None):
        with open(os.path.join(self.dumps, "registry_%s.json" % label), "w") as f:
            json.dump(dump(label, nodes, aliases), f)

    def write_compact(self, label, *names):
        """A names-only history dump: the name existed, but no dump holds its definition."""
        os.makedirs(os.path.join(self.dumps, "history"), exist_ok=True)
        with open(os.path.join(self.dumps, "history", "%s.json" % label), "w") as f:
            json.dump({"meta": {"label": label}, "names": [[n, "node", n.split(":")[0]] for n in names], "aliases": {}}, f)

    def migrate(self, *args):
        res = subprocess.run(frontdoor.command("--game-repo", self.tmp.name, *args), capture_output=True, text=True)
        self.assertEqual(res.stderr, "", res.stderr)
        return res

    def test_why_declared_rename(self):
        res = self.migrate("why", "a:battery")
        self.assertEqual(res.returncode, 0)
        self.assertIn("rename_node -> b:battery (since 2)", res.stdout)
        self.assertIn("YES - manifest is ungated", res.stdout)
        self.assertIn("node inventories untested", res.stdout)

    def test_why_reverse_lookup(self):
        res = self.migrate("why", "b:battery")
        self.assertIn("Old names pointing to b:battery (1)", res.stdout)
        self.assertIn("a:battery", res.stdout)

    def test_why_gated_is_inactive(self):
        res = self.migrate("why", "b:pipe")
        self.assertIn("(gated by `g_ported`)", res.stdout)
        res = self.migrate("why", "a:pipe")
        self.assertIn("NO - manifest is gated by `g_ported` (default false)", res.stdout)
        self.assertIn("ungate", res.stdout)

    def test_why_uncovered_suggests_same_base_name(self):
        res = self.migrate("why", "a:lost")
        self.assertIn("nothing: held stacks", res.stdout)
        self.assertIn("rename -> c:lost?", res.stdout)

    def test_why_unknown_name(self):
        res = self.migrate("why", "z:lost")
        self.assertEqual(res.returncode, 1)
        self.assertIn("never seen", res.stdout)
        self.assertIn("c:lost", res.stdout)

    def test_why_rejects_bad_name(self):
        res = subprocess.run(frontdoor.command("--game-repo", self.tmp.name, "why", "nocolon"), capture_output=True, text=True)
        self.assertEqual(res.returncode, 2)

    def test_todo_groups_by_mod_and_uses_old_alias_target(self):
        res = self.migrate("todo")
        self.assertEqual(res.returncode, 0)
        self.assertIn("a (", res.stdout)
        self.assertIn("a:old_alias_src", res.stdout)
        self.assertIn("rename -> b:thing (was an alias to it in tag 2)", res.stdout)
        self.assertIn("covered only by a gated manifest", res.stdout.split("a:pipe")[1].split("\n")[0])

    def test_status_counts(self):
        res = self.migrate("status")
        self.assertEqual(res.returncode, 0)
        self.assertIn("2 files, 2 entries: rename_node 2", res.stdout)
        self.assertIn("g_ported: 1 entries in g; default false", res.stdout)

    def step(self, res, name):
        return next((x for x in res.stdout.splitlines() if "] %s " % name in x), res.stdout + res.stderr)

    def test_check_no_tests(self):
        self.migrate("index")
        res = self.migrate("check", "--no-tests")
        self.assertRegex(self.step(res, "history_coverage"), r"info +UNCOVERED \d+ \(--strict fails\)")
        self.assertRegex(self.step(res, "python_tests"), r"skipped +--no-tests")
        res = self.migrate("check", "--no-tests", "--strict")
        self.assertRegex(self.step(res, "history_coverage"), r"FINDINGS +UNCOVERED")

    def test_check_gives_game_tests_this_devkit(self):
        self.touch("util/migration/tests/test_env.py", (
            "import os, unittest\n\n"
            "class T(unittest.TestCase):\n"
            "    def test_devkit(self):\n"
            "        self.assertTrue(os.path.isfile(os.path.join(os.environ['DEVKIT'], 'paths.py')))\n"))
        self.migrate("index")
        res = self.migrate("check", "--no-lua", "--keep-going")
        self.assertRegex(self.step(res, "python_tests"), r"ok +Ran 1 test")

    def test_leftovers_skips_a_name_missing_from_a_middle_dump(self):
        self.write("1", ["a:back", "a:gone"])
        self.write("2", [])
        self.write("HEAD", ["a:back"])
        self.touch("mods/b/use.lua", 'local x = "a:back"\nlocal y = "a:gone"\n')
        res = subprocess.run([sys.executable, frontdoor.ENTRY, "--game-repo", self.tmp.name, "migration", "lint", "leftovers"],
                             capture_output=True, text=True)
        self.assertIn("`a:gone`", res.stdout, res.stderr)
        self.assertNotIn("`a:back`", res.stdout)

    def test_check_fails_after_manifest_edit_without_rebake(self):
        self.migrate("index")
        self.assertEqual(self.migrate("bake", "--game-version", "3").returncode, 0)
        self.assertTrue(self.exists("mods/legacy_content/migrate_baked.lua"))
        res = self.migrate("check", "--no-tests")
        self.assertRegex(self.step(res, "bake"), r"ok +legacy_content: 2 names")
        self.touch("mods/b/migrations.lua", MANIFEST.replace("b:battery", "b:cell"))
        res = self.migrate("check", "--no-tests")
        self.assertRegex(self.step(res, "bake"), r"STALE .*run `devkit migration manifest --bake`")
        self.assertNotEqual(res.returncode, 0)
        self.migrate("bake", "--game-version", "3")
        self.assertRegex(self.step(self.migrate("check", "--no-tests"), "bake"), r"\] bake +ok")

    def test_add_rename_creates_manifest_and_computes_since(self):
        self.touch("mods/c/mod.conf", "name = c\n")
        res = self.migrate("add", "rename", "a:lost", "c:lost")
        self.assertEqual(res.returncode, 0, res.stdout)
        text = self.read("mods/c/migrations.lua")
        self.assertIn("last_seen = 1,", text)
        self.assertNotIn("since", text)
        self.assertIn('swap = "a:lost",', text)
        self.assertIn('as = "node",', text)
        self.assertIn("schema = 2,", text)
        self.assertNotIn("kind =", text)
        self.assertIn("+++ b/mods/c/migrations.lua", res.stdout)
        # The change adds no findings; the 1 warning is the fixture's own gated manifest (inert_by_gate).
        self.assertIn("0 new errors, 0 new warnings; before: 0 errors, 1 warnings", res.stdout)
        self.assertIn("devkit migration manifest --check: Findings: 0 errors, 1 warnings.", res.stdout)
        mf = manifest.load_manifest(text, "c", "mods/c/migrations.lua")
        self.assertEqual((mf.errors, [e.label for e in mf.entries]), ([], ["c/a:lost"]))

    def test_add_rename_dry_run_and_options(self):
        before = self.tree()
        res = self.migrate("add", "rename", "a:solo", "b:thing", "--since", "9", "--dry-run")
        self.assertIn("last_seen = 8,", res.stdout)
        self.assertIn("preview only", res.stdout)
        self.assertEqual(self.tree(), before)
        self.migrate("add", "rename", "a:solo", "b:thing", "--since", "9")
        mf = manifest.load_manifest(self.read("mods/b/migrations.lua"), "b", "x")
        self.assertEqual([(e.label, e.since) for e in mf.entries], [("b/a:battery", 2), ("b/a:solo", 9)])
        text = self.read("mods/b/migrations.lua")
        self.assertIn("last_seen = 8,", text)
        self.assertIn("schema = 2,", text)
        self.assertNotIn("schema = 1", text)
        self.assertIn('as = "node", ', text)
        self.assertIn('swap = "a:solo",', text)

    def test_add_rename_refusals_write_nothing(self):
        self.write("HEAD", ["b:battery", "b:pipe", "b:thing", "c:lost", "g:gated"], {"a:ali": "b:thing"})
        self.touch("mods/c/mod.conf")
        self.touch("mods/g/mod.conf")
        self.refused("rename", "a:lost", "c:nope", expect="not registered in the HEAD dump")
        self.refused("rename", "a:lost", "a:ali", expect="alias in the HEAD dump")
        self.refused("rename", "b:pipe", "b:thing", expect="still registered")
        self.refused("rename", "a:ali", "b:thing", expect="already an alias")
        self.refused("rename", "a:battery", "b:thing", expect="already declared")
        self.refused("rename", "a:pipe", "b:thing", expect="already declared")
        self.refused("rename", "a:lost", "g:gated", expect="gated by `g_ported`")
        self.refused("rename", "a:lost", "bad", expect="not a mod:name")
        self.refused("rename", "a:never", "b:thing", expect="never appears in the dumps")
        self.refused("rename", "a:lost", "c:lost", "--since", "x", expect="invalid int", code=64)

    def test_add_rename_flattens_chains(self):
        # TO already renamed away: FROM is pointed at the final name.
        self.touch("mods/b/migrations.lua", MANIFEST.replace("\n    },", '\n        { as = "node", since = 2, swap = "b:thing", to = "b:battery" },\n    },'))
        res = self.migrate("add", "rename", "a:lost", "b:thing", "--dry-run")
        self.assertIn('to = "b:battery"', res.stdout)
        self.assertIn("pointed FROM at b:battery", res.stdout)
        # An entry already points at FROM: allowed, loader flattens it.
        self.touch("mods/b/migrations.lua", MANIFEST.replace('to = "b:battery"', 'to = "a:solo"'))
        res = self.migrate("add", "rename", "a:solo", "b:thing", "--dry-run")
        self.assertIn("flattens it to", res.stdout)
        self.assertIn('to = "b:thing"', res.stdout)

    def test_add_rename_refuses_chain_to_unregistered(self):
        self.touch("mods/b/migrations.lua", MANIFEST.replace("\n    },", '\n        { as = "node", since = 2, swap = "b:thing", to = "b:gone" },\n    },'))
        self.refused("rename", "a:lost", "b:thing", expect="not registered in the HEAD dump")

    def test_add_rename_refuses_unfindable_list_end(self):
        self.touch("mods/b/migrations.lua", MANIFEST.rstrip("\n") + "\n-- trailing\n")
        self.refused("rename", "a:solo", "b:thing", expect="cannot find the end")

    def test_add_reads_every_release_dump_and_refuses_the_old_folder(self):
        self.write_full("2.1", nodes={"a:lost": {"tiles": ["new.png"], "drawtype": "normal"}})
        res = self.migrate("add", "swap", "a:lost", "--inert", "--mod", "b", "--dry-run")
        self.assertIn('"new.png"', res.stdout)
        os.makedirs(os.path.join(self.dumps, "full"))
        with open(os.path.join(self.dumps, "full", "registry_1.json"), "w") as f:
            f.write("{}")
        res = subprocess.run(frontdoor.command("--game-repo", self.tmp.name, "why", "a:lost"),
                             capture_output=True, text=True)
        self.assertEqual(res.returncode, 2, res.stdout)
        self.assertIn("old dump layout", res.stderr)

    def write_full(self, label, nodes=None, craftitems=None):
        with open(os.path.join(self.dumps, "registry_%s.json" % label), "w") as f:
            json.dump({"meta": {"label": label}, "nodes": nodes or {}, "craftitems": craftitems or {}}, f)

    def test_add_swap_inert_copies_the_look(self):
        tiles = ["x.png", {"name": "y.png", "backface_culling": True}]
        self.write_full("3", nodes={"a:lost": {
            "tiles": tiles, "drawtype": "normal", "paramtype": "none", "paramtype2": "facedir",
            "inventory_image": "", "groups": {"cracky": 1}, "description": "Lost"}})
        res = self.migrate("add", "swap", "a:lost", "--inert", "--mod", "b")
        self.assertEqual(res.returncode, 0, res.stdout)
        text = self.read("mods/b/migrations.lua")
        self.assertIn('swap = "a:lost",', text)
        self.assertIn('as = "node",', text)
        self.assertIn('tiles = { "x.png", { backface_culling = true, name = "y.png" } },', text)
        self.assertIn('paramtype2 = "facedir",', text)
        self.assertNotIn("drawtype", text)
        self.assertNotIn("description", text)
        self.assertIn("last_seen = 3,", text)
        self.assertIn("expected until the HEAD dump is regenerated", res.stdout)
        mf = manifest.load_manifest(text, "b", "mods/b/migrations.lua")
        self.assertEqual(mf.errors, [])
        self.assertEqual(mf.entries[-1].raw["visual"], {"tiles": tiles, "paramtype2": "facedir"})

    def test_add_swap_inert_uses_an_older_dump_for_the_look(self):
        self.write_full("3", nodes={"a:lost": {"tiles": ["old.png"]}})
        self.write_full("4", nodes={"a:lost": {"tiles": {}, "drawtype": "normal"}})
        res = self.migrate("add", "swap", "a:lost", "--inert", "--mod", "b", "--dry-run")
        self.assertIn('tiles = { "old.png" },', res.stdout)
        self.assertIn("look from the dump of 3", res.stdout)
        self.assertIn("last_seen = 4,", res.stdout)

    def test_add_swap_inert_item_takes_item_fields_only(self):
        self.write_full("3", craftitems={"a:solo": {"inventory_image": "s.png", "tiles": ["no.png"], "wield_image": ""}})
        res = self.migrate("add", "swap", "a:solo", "--inert", "--mod", "b")
        self.assertEqual(res.returncode, 0, res.stdout)
        text = self.read("mods/b/migrations.lua")
        self.assertIn('as = "item",', text)
        self.assertIn('inventory_image = "s.png",', text)
        self.assertNotIn("no.png", text)
        self.assertIn("last_seen = 3,", text)

    def test_add_swap_inert_without_a_dump_needs_as(self):
        self.write_compact("3", "a:names_only")
        self.refused("swap", "a:names_only", "--inert", "--mod", "b", expect="pass --as node|item")
        res = self.migrate("add", "swap", "a:names_only", "--inert", "--mod", "b", "--as", "item")
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("inert = true,", self.read("mods/b/migrations.lua"))
        self.assertIn("last_seen = 3,", self.read("mods/b/migrations.lua"))
        self.assertIn("new warning [visual_default]", res.stdout)

    def test_add_swap_inert_refusals_write_nothing(self):
        self.write_full("3", nodes={"a:lost": {"tiles": ["x.png"]}})
        self.refused("swap", "a:lost", expect="exactly one of --inert, --gone REASON or --convert ID")
        self.refused("swap", "a:lost", "--inert", expect="no mod directory")
        self.refused("swap", "a:lost", "--inert", "--mod", "g", expect="gated")
        self.refused("swap", "a:lost", "--inert", "--mod", "b", "--as", "item", expect="disagrees")
        self.refused("swap", "a:battery", "--inert", "--mod", "b", expect="already declared")
        self.refused("swap", "b:thing", "--inert", "--mod", "b", expect="still registered")
        self.refused("swap", "nope", "--inert", "--mod", "b", expect="not a mod:name")

    CODE = "return {\n    fix_wear = function(ctx) end,\n}\n"

    def test_add_swap_convert_writes_an_in_place_item_entry(self):
        self.touch("mods/b/migrations_code.lua", self.CODE)
        res = self.migrate("add", "swap", "b:thing", "--convert", "fix_wear", "--as", "item", "--since", "5",
                           "--guard-meta-missing", "wear_v2")
        self.assertEqual(res.returncode, 0, res.stdout)
        text = self.read("mods/b/migrations.lua")
        for want in ('', 'to = "b:thing",', 'as = "item",', "rev = 1,",
                     'guard = { meta_missing = "wear_v2" },', "since = 5,"):
            self.assertIn(want, text)
        mf = manifest.load_manifest(text, "b", "mods/b/migrations.lua")
        self.assertEqual(mf.errors, [])
        self.assertEqual(mf.entries[-1].kind, "convert_item")
        self.assertEqual(mf.entries[-1].raw["names"], "b:thing")

    def test_add_swap_convert_takes_rev(self):
        self.touch("mods/b/migrations_code.lua", self.CODE)
        res = self.migrate("add", "swap", "b:thing", "--convert", "fix_wear", "--as", "item", "--since", "5",
                           "--rev", "2", "--dry-run")
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn('', res.stdout)
        self.assertIn("rev = 2,", res.stdout)
        self.assertFalse("fix_wear\"\n" in self.read("mods/b/migrations.lua"))

    def test_add_swap_convert_reads_the_kind_from_a_dump(self):
        self.touch("mods/b/migrations_code.lua", self.CODE)
        self.write_full("3", nodes={"b:thing": {"tiles": ["x.png"]}})
        self.refused("swap", "b:thing", "--convert", "fix_wear", "--since", "5", expect="convert_node_unsupported")
        self.write_full("4", craftitems={"b:thing": {"inventory_image": "x.png"}})
        res = self.migrate("add", "swap", "b:thing", "--convert", "fix_wear", "--since", "5", "--dry-run")
        self.assertEqual(res.returncode, 0, res.stdout)

    def test_add_swap_convert_refusals_write_nothing(self):
        self.touch("mods/b/migrations_code.lua", self.CODE)
        ok = ("--convert", "fix_wear", "--as", "item", "--since", "5")
        self.refused("swap", "b:thing", "--convert", "fix_wear", "--since", "5", expect="pass --as item")
        self.refused("swap", "b:thing", "--convert", "fix_wear", "--as", "item", expect="--since N is required")
        self.refused("swap", "b:thing", "--convert", "fix_wear", "--as", "node", "--since", "5", expect="convert_node_unsupported")
        self.refused("swap", "b:thing", "--convert", "Bad Id", "--as", "item", "--since", "5", expect="converter id")
        self.refused("swap", "b:thing", *ok, "--rev", "0", expect="--rev must be 1 or more")
        self.refused("swap", "b:thing", *ok, "--inert", expect="exactly one")
        self.refused("swap", "b:thing", *ok, "--decided", "2026-01-01", expect="only to --gone")
        self.refused("swap", "b:thing", "--inert", "--as", "item", "--rev", "2", expect="only to --convert")
        self.refused("swap", "b:thing", *ok, "--guard-meta-missing", "a", "--guard-meta-present", "b", expect="one of --guard")
        self.write_compact("3", "a:names_only")
        self.refused("swap", "a:names_only", *ok, "--mod", "b", expect="not registered in the HEAD dump")
        self.refused("swap", "b:thing", *ok, "--mod", "g", expect="gated")
        self.refused("swap", "b:thing", *ok, "--mod", "nope", expect="no mod directory")

    def test_add_swap_convert_echoes_lint_errors(self):
        # No migrations_code.lua: the lint error shows in the refusal line.
        self.refused("swap", "b:thing", "--convert", "fix_wear", "--as", "item", "--since", "5", expect="converter_missing")
        self.touch("mods/b/migrations_code.lua", self.CODE)
        self.refused("swap", "b:thing", "--convert", "nope", "--as", "item", "--since", "5", expect="converter_missing")

    def test_add_swap_convert_refuses_a_taken_id(self):
        self.touch("mods/b/migrations_code.lua", self.CODE)
        self.touch("mods/b/migrations.lua", MANIFEST.replace("\n    },", '\n        { as = "item", swap = "b:thing", to = "b:thing", convert = "fix_wear", since = 3 },\n    },'))
        self.refused("swap", "b:thing", "--convert", "fix_wear", "--as", "item", "--since", "5", expect="already used")

    def test_add_swap_gone_writes_a_dropped_entry(self):
        self.write_full("3", nodes={"a:lost": {"tiles": ["x.png"]}})
        res = self.migrate("add", "swap", "a:lost", "--gone", "dev tool", "--decided", "2026-12-19", "--mod", "b")
        self.assertEqual(res.returncode, 0, res.stdout)
        text = self.read("mods/b/migrations.lua")
        self.assertIn('gone = "dev tool",', text)
        self.assertIn('decided = "2026-12-19",', text)
        self.assertNotIn("inert", text)
        mf = manifest.load_manifest(text, "b", "mods/b/migrations.lua")
        self.assertEqual(mf.errors, [])
        self.assertEqual(mf.entries[-1].kind, "dropped")
        self.assertEqual(mf.entries[-1].raw["since"], 4)

    def test_add_swap_gone_defaults_and_refusals(self):
        res = self.migrate("add", "swap", "a:lost", "--gone", "x", "--since", "5", "--mod", "b", "--dry-run")
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertRegex(res.stdout, r'decided = "\d{4}-\d{2}-\d{2}"')
        self.refused("swap", "a:nowhere", "--gone", "x", "--mod", "b", expect="never appears in the dumps")
        self.refused("swap", "a:lost", "--gone", " ", "--since", "5", "--mod", "b", expect="non-empty reason")
        self.refused("swap", "a:lost", "--gone", "x", "--since", "5", "--mod", "b", "--decided", "soon", expect="YYYY-MM-DD")
        self.refused("swap", "a:lost", "--gone", "x", "--since", "5", "--mod", "b", "--as", "node", expect="does not apply")
        self.refused("swap", "a:lost", "--gone", "x", "--inert", "--mod", "b", expect="exactly one")
        self.refused("swap", "a:lost", "--inert", "--decided", "2026-01-01", "--mod", "b", "--as", "item", expect="only to --gone")
        self.refused("swap", "a:battery", "--gone", "x", "--since", "5", "--mod", "b", expect="already declared")
        self.refused("swap", "b:thing", "--gone", "x", "--since", "5", "--mod", "b", expect="still registered")
        self.refused("swap", "a:lost", "--gone", "x", "--since", "5", "--mod", "g", expect="gated")

    @modsrc.needs_mod
    def test_lua_value_and_visual_keys_mirror_retire_lua(self):
        self.assertEqual(migrate_add.lua_value({"b": [1, 2.5, True], "a b": 'q"\\'}), '{ ["a b"] = "q\\"\\\\", b = { 1, 2.5, true } }')
        with self.assertRaises(migrate_add.AddError):
            migrate_add.lua_value("caf\u00e9")
        with open(os.path.join(modsrc.PATH, "retire.lua"), encoding="utf-8") as f:
            block = re.search(r"local VISUAL_KEYS = \{(.*?)\n\}", f.read(), re.S).group(1)
        self.assertEqual(re.findall(r'"(\w+)"', block), migrate_add.VISUAL_KEYS)

    def test_add_draft_previews_then_writes(self):
        before = self.tree()
        res = self.migrate("add", "draft")
        self.assertEqual(self.tree(), before)
        self.assertIn("+ a:old_alias_src -> b:thing", res.stdout)
        self.assertIn("? a:lost: needs a decision, c:lost?", res.stdout)
        self.assertIn("? a:solo: needs a decision", res.stdout)
        self.assertIn("preview only", res.stdout)
        res = self.migrate("add", "draft", "--tag", "2", "--write")
        self.assertIn("wrote: mods/b/migrations.lua", res.stdout)
        mf = manifest.load_manifest(self.read("mods/b/migrations.lua"), "b", "x")
        self.assertEqual([e.label for e in mf.entries], ["b/a:battery", "b/a:old_alias_src"])
        self.assertEqual(mf.entries[1].since, 3)
        self.assertIn("nothing to write", self.migrate("add", "draft", "--tag", "2").stdout)

    def test_add_draft_guesses_are_marked(self):
        self.touch("mods/c/mod.conf")
        res = self.migrate("add", "draft", "--tag", "1", "--guesses", "--write")
        text = self.read("mods/c/migrations.lua")
        self.assertIn("-- GUESS: same base name", text)
        self.assertNotIn("dropped", text)
        self.assertIn("a:lost -> c:lost", res.stdout)

    def test_index_writes_rows_and_goes_stale(self):
        res = self.migrate("index")
        self.assertEqual(res.returncode, 0, res.stdout)
        md = self.read("util/migration/index/MIGRATION_INDEX.md")
        self.assertIn("| `a:battery` | `b:battery` |", md)
        self.assertIn("migration-index: dump=abc12345", md)
        doc = json.loads(self.read("util/migration/index/MIGRATION_INDEX.json"))
        rows = {r["name"]: r for r in doc["rows"]}
        self.assertEqual(rows["a:battery"]["new"], "b:battery")
        self.assertTrue(rows["a:battery"]["active"])
        self.assertFalse(rows["a:pipe"]["active"])
        self.assertEqual(rows["a:pipe"]["gate"], "g_ported")
        self.assertEqual(rows["a:battery"]["outcome"], "rename_node")
        self.assertEqual(rows["a:lost"]["outcome"], "none")
        self.assertEqual(rows["a:battery"]["entry"], "b/a:battery")
        self.assertNotIn("`b:", md.split("| Entry |", 1)[1].split("|\n", 1)[1].split("\n", 1)[0].rsplit("|", 2)[1])
        self.assertEqual(self.migrate("index", "--check").returncode, 0)
        self.write("2", ["a:solo", "a:extra"], {"a:old_alias_src": "b:thing"})
        self.write("1", ["a:battery", "a:pipe", "a:lost", "a:solo", "a:old_alias_src", "a:extra"])
        stale = self.migrate("index", "--check")
        self.assertEqual(stale.returncode, 1)
        self.assertIn("stale", stale.stdout)

    def test_index_ignores_repo_head_stamp(self):
        self.migrate("index")
        path = os.path.join(self.tmp.name, "util", "migration", "index", "MIGRATION_INDEX.md")
        text = self.read("util/migration/index/MIGRATION_INDEX.md")
        with open(path, "w") as f:
            f.write(text.replace("repo=", "repo=deadbeef"))
        self.assertEqual(self.migrate("index", "--check").returncode, 0)

    def test_check_flags_stale_index(self):
        res = self.migrate("check", "--no-tests")
        self.assertRegex(self.step(res, "index"), r"STALE")
        self.assertNotEqual(res.returncode, 0)

    def test_add_draft_unknown_tag(self):
        self.refused("draft", "--tag", "99", expect="unknown tag '99'")

if __name__ == "__main__":
    unittest.main()
