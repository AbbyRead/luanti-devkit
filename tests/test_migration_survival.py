"""`devkit migration survival`, on a small game repo; dumps are written by hand.

Run: python3 tests/test_migration_survival.py
"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
DEVKIT = os.path.dirname(HERE)
sys.path.insert(0, DEVKIT)
import migration  # noqa: E402
from migration import lua_supply, survival  # noqa: E402

GIT_ENV = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")

CONFIG = {"survival": {
    "inert": {"description": ["^Deprecated"], "groups": ["legacy"]},
    "disabled": {"groups": ["off"]},
    "ignore_groups": ["ui_tab"],
    "ignore_mods": ["tools"],
    "derived": [{"match": "^(?P<base>.+)_slab$", "via": "g:saw", "how": "cut from"}],
}}

# Supply code shared by both releases.
LUA = """
local ACTIVE = "g:core" .. "_active"
-- unified_inventory.register_craft({ output = "g:commented", items = {"g:dirt"} })
--[[ unified_inventory.register_craft({ output = "g:commented" }) ]]
unified_inventory.register_craft({ output = "g:fabricated", items = {"g:dirt"} })
core.register_ore({ ore = "g:stone" })
core.register_ore({ ore = "g:bedrock" })
core.register_node("g:crate", { drop = "g:loot" })
core.register_node("g:shown", { drop = "g:rare" })
core.register_node("g:machine", {
    on_punch = function(pos) core.add_entity(pos, "g:ghost") end,
})
core.register_craftitem("g:copier", {
    on_use = function(stack) stack:set_name("g:copy") return stack end,
})
local function wake(pos) core.swap_node(pos, { name = ACTIVE }) end
for _, c in ipairs(colors) do unified_inventory.register_craft({ output = "g:dyed_" .. c }) end
core.register_entity("g:stub", { on_activate = function(self) self.object:remove() end })
core.register_entity("g:sprite", { on_activate = function(self) self.object:set_armor_groups({}) end })
local function deprecate(name)
    core.register_entity(":" .. name, { on_activate = function(self) self.object:remove() end })
end
deprecate("g:helped")
core.register_entity("g:declared", { on_activate = function(self, data) self:load(data) end })
"""

MANIFEST = """
return {
    schema = 2,
    migrations = {
        { swap = "g:dropped", since = 1, gone = "test content", decided = "2026-01-01" },
    },
}
"""

# In its own file: a computed drop makes every name in the file unknown.
TWIN = """
function twin(name) def.drop = name end
twin("g:sand")
"""

GATED = """
return {
    schema = 2,
    when_setting = "ported",
    migrations = {
        { swap = "g:declared", as = "entity", since = 1, discard = "not needed" },
    },
}
"""


def node(desc="A thing", groups=None, drawtype="normal", made_by=None, **more):
    entry = dict(more, description=desc, groups=groups or {}, drawtype=drawtype, modname="g")
    if made_by:
        entry["made_by"] = made_by
    return entry


def hidden(**more):
    groups = dict(more.pop("groups", {}), not_in_creative_inventory=1)
    return node(groups=groups, **more)


def dump(label, commit, nodes, entities=None, aliases=None, lbms=()):
    return {
        "meta": {"label": label, "tag": label, "commit": commit},
        "nodes": nodes, "craftitems": {}, "tools": {}, "other_items": {},
        "entities": {n: dict({"modname": "g", "callbacks": []}, **e) for n, e in (entities or {}).items()},
        "pipeworks_entities": {}, "aliases": aliases or {},
        "lbms": [{"name": "g:lbm", "modname": "g", "nodenames": list(lbms)}],
    }


def old_nodes():
    nodes = {n: node() for n in (
        "g:dirt", "g:stone", "g:saw", "g:saw_slab", "g:button", "g:fabricated", "g:crate", "g:machine",
        "g:shown", "g:old_name", "g:dull", "g:square", "g:lamp", "g:retired", "g:vanished",
        "g:lbm_only", "g:core", "g:dyed_red", "g:deprecated", "g:wire", "g:switched", "g:copier",
        "g:recolored", "g:dropped", "g:talker", "g:sand")}
    nodes.update({n: hidden() for n in ("g:commented", "g:rare", "g:loot", "g:secret", "g:copy", "g:core_active", "g:flag_on", "g:bedrock")})
    nodes["g:stone"]["groups"] = {"cracky": 1}
    nodes["g:dull"]["groups"] = {"attached": 1}
    nodes["g:recolored"]["groups"] = {"ui_tab": 1}
    nodes["g:lamp"]["light_source"] = 14
    nodes["g:lost"] = node(made_by=["core:normal: g:dirt -> g:lost"])
    nodes["g:saw_slab"] = hidden()
    # The dump itself lists core recipe outputs.
    for name in ("g:button", "g:saw", "g:machine", "g:copier", "g:core", "g:crate"):
        nodes[name]["made_by"] = ["core:normal: g:dirt -> " + name]
    return nodes


def head_nodes():
    nodes = old_nodes()
    del nodes["g:lost"]["made_by"]
    for gone in ("g:old_name", "g:dull", "g:square", "g:lamp", "g:retired", "g:vanished",
                 "g:lbm_only", "g:recolored", "g:dropped", "g:talker"):
        del nodes[gone]
    nodes.update({"g:new_name": node(), "g:dull_new": node(), "g:square_new": node(drawtype="nodebox"),
                  "g:lamp_new": node(light_source=0), "g:recolored_new": node(), "g:mute": node()})
    nodes["g:deprecated"]["description"] = "Deprecated thing"
    nodes["g:wire"]["groups"] = {"legacy": 1}
    nodes["g:switched"]["groups"] = {"off": 1}
    nodes["g:blank"] = hidden(desc="")
    # Blank names too, but each does something of its own: not stand-ins.
    nodes["g:sprout"] = hidden(desc="", callbacks=["on_timer"])
    nodes["g:crop"] = hidden(desc="", drop={"items": [{"items": ["g:dirt"]}]})
    return nodes


def git(repo, *args):
    return subprocess.run(["git", "-C", repo] + list(args), check=True, capture_output=True, text=True,
                          env=GIT_ENV).stdout.strip()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def call(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = survival.main(argv)
        except SystemExit as exc:
            rc = exc.code
    return rc, out.getvalue(), err.getvalue()


class Game(unittest.TestCase):
    """One run of the report over a two-release game, shared by the tests."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.tmp)
        repo = cls.repo = os.path.join(cls.tmp, "game")
        write(os.path.join(repo, "game.conf"), "name = survival_test_game\n")
        write(os.path.join(repo, "devkit_project.json"), json.dumps(CONFIG))
        mod = os.path.join(repo, "mods", "g")
        write(os.path.join(mod, "mod.conf"), "name = g\n")
        write(os.path.join(mod, "init.lua"), LUA)
        # A test-only mod that hands out everything: ignore_mods leaves it out.
        write(os.path.join(repo, "mods", "tools", "init.lua"), 'inv:add_item("main", "g:secret")\n')
        git(cls.tmp, "init", "-q", repo)
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "one")
        first = git(repo, "rev-parse", "HEAD")
        write(os.path.join(mod, "init.lua"), LUA)
        write(os.path.join(mod, "migrations.lua"), MANIFEST)
        write(os.path.join(mod, "twin.lua"), TWIN)
        write(os.path.join(repo, "mods", "h", "migrations.lua"), GATED)
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "two")
        head = git(repo, "rev-parse", "HEAD")

        entities = {n: {} for n in ("g:ghost", "g:stub", "g:sprite", "g:helped", "g:declared", "g:unspawned")}
        entities["g:talker"] = {"callbacks": ["on_punch"]}
        now = {k: v for k, v in entities.items() if k != "g:talker"}
        now["g:mute"] = {}
        aliases = {"g:old_name": "g:new_name", "g:dull": "g:dull_new", "g:square": "g:square_new",
                   "g:lamp": "g:lamp_new", "g:recolored": "g:recolored_new", "g:never": "g:new_name",
                   "g:retired": "g:nowhere", "g:talker": "g:mute"}
        dumps = os.path.join(repo, "migration", "dumps")
        write(os.path.join(dumps, "registry_1.json"), json.dumps(dump("1", first, old_nodes(), entities)))
        write(os.path.join(dumps, "registry_HEAD.json"),
              json.dumps(dump("HEAD", head, head_nodes(), now, aliases, lbms=["g:lbm_only", "g:blank", "g:sprout", "g:crop"])))

        cls.out = os.path.join(cls.tmp, "out")
        cls.rc, cls.stdout, cls.stderr = call(["--game-repo", repo, "--out-dir", cls.out])
        with open(os.path.join(cls.out, "survival.json"), encoding="utf-8") as f:
            cls.data = json.load(f)
        with open(os.path.join(cls.out, "survival.md"), encoding="utf-8") as f:
            cls.markdown = f.read()
        cls.rows = {r["name"]: dict(r, status=s) for s, rows in cls.data["statuses"].items() for r in rows}

    def check_status(self, status, **wanted):
        for short, evidence in wanted.items():
            row = self.rows["g:" + short]
            self.assertEqual(row["status"], status, (short, row["evidence"]))
            self.assertIn(evidence, row["evidence"], short)

    def reach(self, name):
        reach = self.rows["g:" + name]["reach"]
        return tuple(reach[k] and reach[k]["reach"] for k in ("held", "seen"))

    def test_runs(self):
        self.assertEqual((self.rc, self.stderr), (0, ""))
        self.assertIn("survival", migration.COMMANDS)

    # ------------------------------------------------------------ status

    def test_live(self):
        self.check_status("live", dirt="registered", sprite="registered", machine="recipe")

    def test_renamed(self):
        self.check_status("renamed", old_name="alias to `g:new_name`", recolored="g:recolored_new")

    def test_absent_light_is_unknown_before_schema_3(self):
        old = {"kind": "node", "drawtype": "normal", "light_source": 14}
        new = {"kind": "node", "drawtype": "normal"}
        cfg = survival.Config({})
        self.assertEqual(survival.lost_in(old, new, cfg, (3, 2)), ([], ["light"]))
        self.assertEqual(survival.lost_in(new, old, cfg, (2, 3)), ([], ["light"]))
        # Schema 3 leaves out 0.
        self.assertEqual(survival.lost_in(old, new, cfg, (3, 3)), (["light 14 -> 0"], []))

    def test_absent_callbacks_and_drawtype_are_unknown(self):
        cfg = survival.Config({})
        old = {"kind": "entity", "callbacks": ["on_punch"]}
        self.assertEqual(survival.lost_in(old, {"kind": "entity"}, cfg), ([], []))
        node = {"kind": "node", "drawtype": "nodebox"}
        self.assertEqual(survival.lost_in(node, {"kind": "node"}, cfg)[0], [])
        # Item callbacks are recorded, not judged.
        self.assertEqual(survival.lost_in(dict(node, callbacks=["on_use"]), dict(node, callbacks=[]), cfg)[0], [])

    def test_changed(self):
        self.check_status("changed", dull="groups attached", square="drawtype normal -> nodebox",
                          lamp="light 14 -> 0", talker="entity callbacks on_punch")

    def test_inert(self):
        self.check_status("inert", deprecated="description matches", wire="group `legacy`",
                          stub="only removes the object", helped="only removes the object",
                          declared="stand-in at mods/h/migrations.lua")

    def test_a_blank_definition_with_an_lbm_is_inert(self):
        self.check_status("inert", blank="blank definition")

    def test_an_undescribed_growth_stage_with_an_lbm_is_live(self):
        self.check_status("live", sprout="registered", crop="registered")

    def test_disabled(self):
        self.check_status("disabled", switched="group `off`")

    def test_no_source(self):
        self.check_status("no-source", lost="had one in 1")

    def test_dropped(self):
        self.check_status("dropped", dropped="test content")

    def test_gone(self):
        self.check_status("gone", vanished="no alias", retired="broken alias")

    def test_undetermined(self):
        self.check_status("undetermined", lbm_only="only an LBM")

    def test_alias_only_names_are_counted_not_listed(self):
        self.assertNotIn("g:never", self.rows)
        self.assertEqual(self.data["meta"]["alias_only_names"], 1)

    # ------------------------------------------------------------ reach

    def test_survival_routes(self):
        for name in ("button", "fabricated", "loot", "stone", "copy", "saw_slab"):
            self.assertEqual(self.reach(name), ("survival", "survival"), name)

    def test_creative(self):
        self.assertEqual(self.reach("shown"), ("creative", "creative"))

    def test_hidden(self):
        # Commented-out recipes and ignored mods supply nothing.
        for name in ("commented", "secret"):
            self.assertEqual(self.reach(name), ("hidden", "hidden"), name)
        self.assertEqual(self.reach("unspawned"), (None, "hidden"))

    def test_a_route_is_no_better_than_its_owner(self):
        # Only a creative-only block drops it.
        self.assertEqual(self.reach("rare"), ("creative", "creative"))
        self.assertIn("only through `g:shown`", self.rows["g:rare"]["reach"]["held"]["evidence"])

    def test_unknown(self):
        self.assertEqual(self.reach("dyed_red")[0], "unknown")
        # Named in a file whose drops are computed.
        self.assertEqual(self.reach("sand")[0], "unknown")

    def test_seen_but_never_held(self):
        self.assertEqual(self.reach("ghost"), (None, "survival"))
        # Mapgen places it; no dig groups, so nobody picks it up.
        self.assertEqual(self.reach("bedrock"), ("hidden", "survival"))
        # Placed by code through a constant: in the world, not in an inventory.
        self.assertEqual(self.reach("core_active"), ("hidden", "survival"))

    def test_per_release(self):
        spans = self.rows["g:lost"]["reach"]["releases"]
        self.assertEqual([(s["first"], s["last"], s["held"]) for s in spans],
                         [("1", "1", "survival"), ("HEAD", "HEAD", "creative")])
        # Overall is the best of any release.
        self.assertEqual(self.reach("lost")[0], "survival")

    def test_first_and_last(self):
        self.assertEqual((self.rows["g:dull"]["first"], self.rows["g:dull"]["last"]), ("1", "1"))
        self.assertEqual((self.rows["g:mute"]["first"], self.rows["g:mute"]["last"]), ("HEAD", "HEAD"))

    # ------------------------------------------------------------ output

    def test_markdown_groups_by_status(self):
        for status in survival.STATUSES:
            self.assertIn("\n## %s (%d)\n" % (status.title(), self.data["meta"]["counts"][status]), self.markdown)
        self.assertIn("| `g:commented` |", self.markdown)

    def test_no_hidden_and_stdout(self):
        rc, out, err = call(["--game-repo", self.repo, "--stdout", "--no-hidden"])
        self.assertEqual((rc, err), (0, ""))
        self.assertNotIn("| `g:commented` |", out)
        self.assertIn("| `g:dirt` |", out)
        self.assertIn("Left out by `--no-hidden`", out)

    def test_bad_input(self):
        for text, word in (('{"survival": {"frob": 1}}', "frob"),
                           ('{"survival": {"inert": {"description": ["("]}}}', "description"),
                           ('{"survival": {"derived": [{"match": "a"}]}}', "how")):
            path = os.path.join(self.repo, "devkit_project.json")
            write(path, text)
            try:
                rc, _, err = call(["--game-repo", self.repo, "--stdout"])
            finally:
                write(path, json.dumps(CONFIG))
            self.assertEqual(rc, 2, text)
            self.assertIn(word, err)
        rc, _, err = call(["--game-repo", self.repo, "--dumps", os.path.join(self.tmp, "none")])
        self.assertEqual(rc, 2)
        self.assertIn("dump directory not found", err)


class GuideRecipeTest(unittest.TestCase):
    """Which of a dump's `ui:` recipes are a route to an item."""

    MADE = {
        "g:dug": "ui:digging: g:ore -> g:dug",
        "g:chance": "ui:digging_chance: g:ore -> g:chance",
        "g:ore_gen": "ui:mapgen_ore: air -> g:ore_gen",
        "g:punched": "ui:punching: g:ore -> g:punched",
    }

    def routes(self, guide):
        rel = types.SimpleNamespace(items={n: {"made_by": [r]} for n, r in self.MADE.items()},
                                    entities={}, aliases={}, files=[], full=True, listed=lambda e: False)
        cfg = types.SimpleNamespace(suffixes=(), derived=())
        return sorted(survival.analyse(rel, lambda rx: [], cfg, guide)[2])

    def test_drop_and_mapgen_entries_are_left_to_the_source_reader(self):
        self.assertEqual(self.routes(True), ["g:punched"])

    def test_none_count_when_head_cannot_list_them(self):
        self.assertEqual(self.routes(False), [])


class SupplyTest(unittest.TestCase):
    def test_constants_need_one_assignment(self):
        toks = lua_supply.tokenize('local A = "m:a"\nlocal B = A .. "_on"\nlocal C = "m:c"\nC = pick()\n'
                                   'local D = "m:d"\nlocal function f(D) end\nlocal E = "m:e" .. x\n')
        self.assertEqual(lua_supply.constants(toks), {"A": "m:a", "B": "m:a_on"})

    def test_a_drop_statement_ends_with_its_line(self):
        text = ('def.drop = name\ncore.register_node("m:after", def)\nmake("m:later")\n'
                'local drop = ItemStack("m:rune")\nuse("m:other", 1)\n'
                'd.drop = "m:a"\n    .. "_b"\nx = { drop = "m:c", light = 1 }\n')
        drops = [name for kind, name, _, _, _, _ in lua_supply.scan_file("x.lua", text).sites if kind == "drop"]
        self.assertEqual(drops, ["m:rune", "m:a_b", "m:c"])

    def test_a_stub_only_removes_itself(self):
        text = ('core.register_entity("m:a", { on_activate = function(self) self.object:remove() end })\n'
                'core.register_entity("m:b", { on_activate = function(self) self.object:remove() end,\n'
                '    on_step = function() end })\n'
                'core.register_entity("m:c", { on_activate = function(self) log() self.object:remove() end })\n')
        self.assertEqual(lua_supply.scan_file("x.lua", text).stubs, {"m:a"})


if __name__ == "__main__":
    unittest.main()
