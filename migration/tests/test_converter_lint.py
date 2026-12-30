"""Converter lint (T14). Run: python3 migration/tests/test_converter_lint.py"""

import contextlib
import io
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import hostgame  # noqa: E402
import converter_lint  # noqa: E402

MANIFEST = """return { schema = 2, migrations = {
    { swap = "m:old", as = "item", since = 48, convert = "fix" },
} }
"""
ENTITY_MANIFEST = """return { schema = 2, migrations = {
    { swap = "m:old", to = "m:new", as = "entity", since = 48, convert = "fix" },
} }
"""
CLEAN = """local function double(n) return n * 2 end
return {
    -- idempotent
    fix = function(stack)
        for _, v in ipairs({ 1, 2 }) do stack:get_meta():set_int("k", double(v)) end
        return core.serialize({ a = 1 })
    end,
}
"""


def make(files):
    tmp = tempfile.TemporaryDirectory()
    for rel, text in files.items():
        path = os.path.join(tmp.name, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    return tmp


def codes(files, strict=False):
    with make(files) as game_repo:
        found = converter_lint.lint(game_repo)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = converter_lint.main(["--game-repo", game_repo] + (["--strict"] if strict else []))
    return sorted(r["code"] for r in found), rc, found


def mod(code, manifest=MANIFEST):
    return {"mods/m/migrations.lua": manifest, "mods/m/migrations_code.lua": code}


class TrapTest(unittest.TestCase):
    def test_clean_file(self):
        got, rc, _ = codes(mod(CLEAN))
        self.assertEqual((got, rc), ([], 0))

    def test_global_use(self):
        got, rc, found = codes(mod("return { fix = function(s) return sbz_api.x(s) end }\n"))
        self.assertEqual(got, ["converter_global", "converter_unguarded"])
        self.assertEqual(rc, 1)
        self.assertTrue(any(r["msg"].startswith("fix:") for r in found))

    def test_global_assignment(self):
        got, _, _ = codes(mod("return { fix = function(s) counter = 1 end }\n"), strict=False)
        self.assertIn("converter_global", got)

    def test_table_keys_and_fields_are_not_globals(self):
        src = "return { -- idempotent\n fix = function(s) local t = { name = 1 } return t.name, s:get_meta() end }\n"
        self.assertEqual(codes(mod(src))[0], [])

    def test_locals_params_and_loop_vars_are_not_globals(self):
        src = "local helper = function(a, ...) return a end\nreturn { -- idempotent\n fix = function(s, extra) for i = 1, 2 do helper(i, extra) end end }\n"
        self.assertEqual(codes(mod(src))[0], [])

    def test_migrate_call(self):
        got, rc, _ = codes(mod("return { -- idempotent\n fix = function(s) migrate.log(s) end }\n"))
        self.assertEqual((got, rc), (["converter_migrate_call"], 1))

    def test_external(self):
        got, _, _ = codes(mod("local h = dofile('x.lua')\nreturn { -- idempotent\n fix = function(s) return h end }\n"))
        self.assertEqual(got, ["converter_external"])

    def test_no_return(self):
        got, rc, _ = codes(mod("local x = 1\n"))
        self.assertIn("converter_no_return", got)
        self.assertEqual(rc, 1)

    def test_not_function(self):
        got, rc, _ = codes(mod("local f = function() end\nreturn { -- idempotent\n fix = function(s) end, other = f }\n"))
        self.assertEqual(got, ["converter_not_function"])
        self.assertEqual(rc, 0)
        self.assertEqual(codes(mod("local f = function() end\nreturn { -- idempotent\n fix = function(s) end, other = f }\n"), strict=True)[1], 1)

    def test_comments_and_strings_are_ignored(self):
        src = 'return { -- idempotent\n fix = function(s) --[[ migrate.x() ]] return "sbz_api" .. [[dofile]] end }\n'
        self.assertEqual(codes(mod(src))[0], [])

    def test_bracket_key_form(self):
        src = 'return { -- idempotent\n ["fix"] = function(s) return badglobal end }\n'
        got, _, found = codes(mod(src))
        self.assertEqual(got, ["converter_global"])
        self.assertTrue(found[0]["msg"].startswith("fix:"))

    def test_unguarded_item_converter(self):
        got, rc, found = codes(mod("return { fix = function(s) return s end }\n"))
        self.assertEqual((got, rc), (["converter_unguarded"], 0))
        self.assertIn("m/fix", found[0]["msg"])

    def test_guard_or_idempotent_comment_clears_it(self):
        guarded = MANIFEST.replace('convert = "fix"', 'convert = "fix", guard = { meta_missing = "v2" }')
        self.assertEqual(codes(mod("return { fix = function(s) return s end }\n", guarded))[0], [])

    def test_entity_converter_needs_no_guard(self):
        self.assertEqual(codes(mod("return { fix = function(s) return s end }\n", ENTITY_MANIFEST))[0], [])


class InlineFunctionTest(unittest.TestCase):
    def test_inline_function_and_bare_name(self):
        code = (
            "migrate.register_swap('m:a', { as = 'item', convert = function(s) return s end })\n"
            "local fn = function() end\n"
            "migrate.register_swap({ old = 'm:b', as = 'item', convert = fn })\n"
        )
        got, rc, found = codes({"mods/g/init.lua": code})
        self.assertEqual((got, rc), (["unbakeable_inline_function"] * 2, 0))
        self.assertEqual([r["where"] for r in found], ["mods/g/init.lua:1", "mods/g/init.lua:3"])

    def test_id_string_is_fine_and_other_calls_are_ignored(self):
        code = "migrate.register_swap('m:a', { as = 'item', convert = 'fix' })\nlocal t = { convert = function() end }\n"
        self.assertEqual(codes({"mods/g/init.lua": code})[0], [])

    def test_spec_and_tool_dirs_are_skipped(self):
        code = "migrate.register_swap('m:a', { convert = function() end })\n"
        files = {"mods/migrate/spec/x_spec.lua": code, "mods/migrate/spec/t.lua": code}
        self.assertEqual(codes(files)[0], [])


class AllowListTest(unittest.TestCase):
    def test_comes_from_luacheckrc(self):
        allowed = converter_lint.allow_list()
        for name in ("core", "vector", "ItemStack", "pairs", "math"):
            self.assertIn(name, allowed)
        for name in ("sbz_api", "migrate", "dofile", "io", "mesecon"):
            self.assertNotIn(name, allowed)

    def test_real_repo_runs(self):
        game_repo = hostgame.GAME_REPO
        found = converter_lint.lint(game_repo)
        self.assertTrue(all(r["code"] in converter_lint.SEVERITY for r in found))


if __name__ == "__main__":
    unittest.main()
