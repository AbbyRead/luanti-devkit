"""Settings that may gate registrations, and the warnings in survival and diff.

Run: python3 tests/test_migration_setting_gates.py
"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
DEVKIT = os.path.dirname(HERE)
sys.path.insert(0, DEVKIT)
sys.path.insert(0, os.path.join(DEVKIT, "migration"))
import registry_diff  # noqa: E402
import setting_gates  # noqa: E402
import survival  # noqa: E402

GIT_ENV = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")


def found(lua, registered=(), conf=None):
    """Settings that would be warned about for the source LUA."""
    conf = conf or {}
    sites = setting_gates.find([("mods/g/init.lua", lua, "g")], conf)
    matching = lambda rx: [n for n in registered if setting_gates.re.fullmatch(rx, n)]
    return sorted(setting_gates.suspects(sites, set(registered), conf, matching))


NODE = 'core.register_node("g:a", {})'


class Gated(unittest.TestCase):
    def test_if_on_get_bool(self):
        self.assertEqual(found('if core.settings:get_bool("x") then %s end' % NODE), ["x"])

    def test_variable_and_computed_name(self):
        lua = '''local on = minetest.settings:get_bool("x")
        function g.add(s)
            if on then minetest.register_node(":g:stair_" .. s .. "down", {}) end
        end'''
        self.assertEqual(found(lua, ["g:stair_wood"]), ["x"])
        self.assertEqual(found(lua, ["g:stair_wooddown"]), [])

    def test_text_setting_read_as_yes_or_no(self):
        lua = '''local on = core.settings:get("x") or "auto"
        if on == "auto" then on = core.is_singleplayer() else on = core.is_yes(on) end
        local function add(name) if on then core.register_node(":" .. name, {}) end end'''
        self.assertEqual(found(lua), ["x"])
        # A computed name cannot be checked, so server.conf decides.
        self.assertEqual(found(lua, conf={"x": "true"}), [])

    def test_else_early_return_and_helper(self):
        for lua in ('if not core.settings:get_bool("x") then else %s end' % NODE,
                    'if core.settings:get_bool("x") then a() elseif true then b() end\n'
                    'if core.settings:get_bool("x") == true then %s end' % NODE,
                    'if not core.settings:get_bool("x") then return end\n' + NODE,
                    'function g.add() %s end\nif core.settings:get_bool("x") then g.add() end' % NODE,
                    'g.on = core.settings:get_bool("x")\nif g.on then %s end' % NODE):
            with self.subTest(lua=lua):
                self.assertEqual(found(lua), ["x"])

    def test_dump_has_the_name(self):
        lua = 'if core.settings:get_bool("x") then %s end' % NODE
        self.assertEqual(found(lua, ["g:a"]), [])
        # Still absent although server.conf enables it: the dump is older.
        self.assertEqual(found(lua, conf={"x": "true"}), ["x"])
        self.assertEqual(found(lua, conf={"x": "false"}), [])


class NotGated(unittest.TestCase):
    def test_no_warning(self):
        computed = "core.register_node(name, {})"
        for lua in (
                NODE,
                'if core.settings:get_bool("x") then core.register_abm({}) end',
                'if core.settings:get_bool("x") then core.after(0, go) end\n' + computed,
                # On by default.
                'if core.settings:get_bool("x") ~= false then %s end' % computed,
                'if core.settings:get_bool("x", true) then %s end' % computed,
                'if core.settings:get_bool("x") == false then return end\n' + computed,
                'if not core.settings:get_bool("x") then %s end' % computed,
                # Not a yes-or-no setting.
                'if core.settings:get("x") == "keep" then %s end' % computed,
                'local r = tonumber(core.settings:get("x"))\nif r > 1 then %s end' % computed,
                # The setting changes a value, not what is registered.
                'local h = core.settings:get_bool("x") and 1 or 0\ncore.register_node("g:b", {h = h})',
                # Another variable of the same name.
                'do local on = core.settings:get_bool("x") end\nlocal on = f()\nif on then %s end' % computed,
                '-- if core.settings:get_bool("x") then\n' + computed):
            with self.subTest(lua=lua):
                self.assertEqual(found(lua), [])


class Reports(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.repo)
        self.write("game.conf", "name = gates_test\n")
        self.write("mods/g/init.lua", 'if core.settings:get_bool("extra") then\n    %s\nend\n' % NODE)
        for args in (["init", "-q"], ["add", "."], ["commit", "-qm", "c"]):
            subprocess.run(["git", "-C", self.repo] + args, check=True, env=GIT_ENV)
        commit = subprocess.run(["git", "-C", self.repo, "rev-parse", "HEAD"],
                                capture_output=True, text=True, check=True).stdout.strip()
        node = {"description": "A", "groups": {}, "modname": "g"}
        self.paths = []
        for label, nodes in (("1.0", {"g:a": node}), ("HEAD", {})):
            dump = {"meta": {"schema": 2, "label": label, "commit": commit}, "nodes": nodes,
                    "craftitems": {}, "tools": {}, "entities": {}, "aliases": {}, "lbms": []}
            self.paths.append(self.write("migration/dumps/registry_%s.json" % label, json.dumps(dump)))

    def write(self, rel, text):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def run_tool(self, main, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_survival(self):
        code, out, err = self.run_tool(survival.main, ["--game-repo", self.repo, "--stdout"])
        self.assertEqual(code, 0)
        self.assertIn("## Warnings", out)
        self.assertIn("`extra` may gate", out)
        self.assertIn("mods/g/init.lua:2", err)
        self.assertIn("server.conf", err)

    def test_diff(self):
        code, out, err = self.run_tool(registry_diff.main, self.paths + ["--keep-order", "--game-repo", self.repo])
        self.assertEqual(code, 1)  # a hint does not change the verdict
        self.assertTrue(out.startswith("# Registry diff: 1.0 -> HEAD\n\n## Warnings\n\n- The setting `extra`"), out)
        self.assertIn("`extra`", err)


if __name__ == "__main__":
    unittest.main()
