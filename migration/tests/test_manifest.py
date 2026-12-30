"""Run: python3 migration/tests/test_manifest.py"""

import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import alias_lint  # noqa: E402
import compat_inventory  # noqa: E402
import leftover_names  # noqa: E402
import modsrc  # noqa: E402
import hostgame  # noqa: E402
import manifest  # noqa: E402
import registry_diff  # noqa: E402

REPO = os.path.join(HERE, "manifest_repo")


def capture(fn, argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = fn(argv)
    return code, buf.getvalue()


def lint_text(text, mod="t"):
    mf = manifest.load_manifest(text, mod, "mods/%s/migrations.lua" % mod, internal=True)
    return mf, manifest.lint([mf], REPO)


SWAP_CASES = os.path.join(modsrc.PATH, "spec", "fixtures", "swap_cases.lua")


@modsrc.needs_mod
class SwapTest(unittest.TestCase):
    """Cases shared with spec/manifest_spec.lua."""

    @classmethod
    def setUpClass(cls):
        with open(SWAP_CASES, encoding="utf-8") as f:
            cls.fixture = manifest.parse(f.read())

    def test_shared_cases(self):
        for case in self.fixture["cases"]:
            with self.subTest(case["name"]):
                got, error = manifest.expand_swap(case["entry"], self.fixture["registry"])
                if "expect" in case:
                    self.assertIsNone(error)
                    self.assertEqual(got, case["expect"])
                else:
                    self.assertIsNone(got)
                    self.assertEqual([error[0]], list(case["errors"]))

    def load(self, body, schema=2, registry=None):
        text = "return { schema = %d, migrations = { %s } }" % (schema, body)
        return manifest.load_manifest(text, "m", "mods/m/migrations.lua", registry)

    def test_inert_true_has_no_visual_and_warns(self):
        mf = self.load('{ swap = "m:a", as = "item", inert = true, since = 48 }')
        self.assertEqual(mf.errors, [])
        (entry,) = mf.entries
        self.assertEqual((entry.kind, entry.raw.get("visual")), ("retire", None))
        self.assertEqual([(lv, code) for lv, _, code, _ in manifest.lint([mf], REPO) if code == "visual_default"],
                         [("warning", "visual_default")])
        mf = self.load('{ swap = "m:a", as = "item", inert = { inventory_image = "a.png" }, since = 48 }')
        self.assertFalse([f for f in manifest.lint([mf], REPO) if f[2] == "visual_default"])
        self.assertTrue(self.load('{ swap = "m:a", as = "item", inert = "x", since = 48 }').errors)

    def test_load_mixes_swap_and_adopt_entries(self):
        mf = self.load(
            '{ swap = "m:a", to = "m:new", since = 48 },'
            '{ kind = "adopt", outcome = "lbm", names = "m:b", impl = "m/init.lua", since = 48 }',
            registry=self.fixture["registry"],
        )
        self.assertEqual(mf.errors, [])
        self.assertEqual([(e.label, e.kind) for e in mf.entries], [("m/m:a", "rename_node"), ("m/adopt m:b", "adopt")])

    def test_convert_swap_label_is_converter_id(self):
        mf = self.load('{ swap = "m:pick", as = "item", convert = "fix", since = 48 }', 2)
        self.assertEqual([e.label for e in mf.entries], ["m/fix"])

    def test_load_errors(self):
        for body, schema, code, text in (
            ('{ swap = "m:a", to = "m:new", since = 48 }', 2, "swap_target_missing", "give `as`"),
            ('{ swap = "m:a", as = "node", to = "m:new", lossy = 1, since = 48 }', 2, "schema", "m/m:a: lossy"),
        ):
            with self.subTest(body=body, schema=schema):
                mf = self.load(body, schema)
                self.assertEqual(mf.entries, [])
                self.assertEqual([e[1] for e in mf.errors], [code])
                self.assertIn(text, mf.errors[0][2])


class ReplacesBakedTest(unittest.TestCase):
    """`replaces_baked` per entry and at the top of a manifest (PLAN 6.3), as in manifest.lua."""

    ENTRY = '{ swap = "m:old", to = "m:new", as = "node", since = 48 }'

    def load(self, entry, top=""):
        text = "return { schema = 2, %smigrations = { %s } }" % (top, entry)
        return manifest.load_manifest(text, "m", "mods/m/migrations.lua")

    def test_flag_defaults_to_false(self):
        mf = self.load(self.ENTRY)
        self.assertEqual(mf.errors, [])
        self.assertFalse(mf.entries[0].replaces_baked)

    def test_entry_flag(self):
        mf = self.load(self.ENTRY.replace("since", "replaces_baked = true, since"))
        self.assertEqual(mf.errors, [])
        self.assertTrue(mf.entries[0].replaces_baked)

    def test_top_level_flag_marks_every_entry(self):
        mf = self.load(self.ENTRY + ", " + self.ENTRY.replace('"a"', '"b"').replace("m:old", "m:old2"), "replaces_baked = true, ")
        self.assertEqual(mf.errors, [])
        self.assertEqual([e.replaces_baked for e in mf.entries], [True, True])

    def test_top_level_false_changes_nothing(self):
        mf = self.load(self.ENTRY, "replaces_baked = false, ")
        self.assertEqual(mf.errors, [])
        self.assertFalse(mf.entries[0].replaces_baked)

    def test_swap_entry_keeps_the_flag(self):
        mf = manifest.load_manifest(
            "return { schema = 2, migrations = { %s } }" % '{ swap = "m:old", as = "node", to = "m:new", replaces_baked = true, since = 48 }',
            "m",
            "mods/m/migrations.lua",
        )
        self.assertEqual(mf.errors, [])
        self.assertTrue(mf.entries[0].replaces_baked)

    def test_non_boolean_is_an_error(self):
        mf = self.load(self.ENTRY.replace("since", 'replaces_baked = "yes", since'))
        self.assertEqual(mf.entries, [])
        self.assertEqual([e[1] for e in mf.errors], ["schema"])
        mf = self.load(self.ENTRY, 'replaces_baked = "yes", ')
        self.assertEqual([e[1] for e in mf.errors], ["manifest"])


CHAIN_CASES = os.path.join(modsrc.PATH, "spec", "fixtures", "chain_cases.lua")


@modsrc.needs_mod
class ChainTest(unittest.TestCase):
    """Cases shared with spec/manifest_spec.lua: alias chains flatten, loops are errors."""

    @classmethod
    def setUpClass(cls):
        with open(CHAIN_CASES, encoding="utf-8") as f:
            cls.fixture = manifest.parse(f.read())

    def run_case(self, case):
        mf = manifest.Manifest("m", "mods/m/migrations.lua")
        for raw in case["entries"]:
            raw = dict(raw, since=raw.get("since", 48))
            entry = manifest._normalize(mf, raw, None)
            self.assertIsNotNone(entry, mf.errors)
            mf.entries.append(entry)
        return mf, manifest.lint([mf], REPO)

    def test_shared_cases(self):
        for case in self.fixture["cases"]:
            with self.subTest(case["name"]):
                mf, found = self.run_case(case)
                errors = sorted({f[2] for f in found if f[0] == "error"})
                self.assertEqual(errors, list(case.get("errors", [])))
                if "targets" in case:
                    self.assertEqual({e.label: e.to() for e in mf.entries}, dict(case["targets"]))
                    self.assertEqual(sorted(e.label for e in mf.entries if e.resolved_to), list(case["flattened"]))

    def test_info_line_names_the_moved_entry(self):
        mf, found = self.run_case(self.fixture["cases"][1])
        infos = [f for f in found if f[0] == "info"]
        self.assertEqual([f[2] for f in infos], ["chain_flattened"])
        self.assertIn("m/m:a", infos[0][3])
        self.assertEqual(mf.entries[0].declared_to(), "m:b")

    def test_active_resolves_and_summary_counts_info(self):
        mf, found = self.run_case(self.fixture["cases"][1])
        for e in mf.entries:
            e.resolved_to = None
        self.assertEqual([e.to() for e in manifest.active([mf])], ["m:c", "m:c"])
        self.assertIn("1 info.", manifest.render([mf], found, REPO, False))

    def test_summary_line_is_unchanged_without_info(self):
        mf, found = self.run_case(self.fixture["cases"][0])
        self.assertIn("Findings: 0 errors, 0 warnings.", manifest.render([mf], found, REPO, False))


class RetiredInputsTest(unittest.TestCase):
    """Schema 1 and public `kind = ...` entries are gone (T17); `adopt` stays."""

    ENTRY = 'since = 1, %s'

    def load(self, body, schema=2, internal=False):
        text = "return { schema = %d, migrations = { { %s } } }" % (schema, self.ENTRY % body)
        return manifest.load_manifest(text, "m", "mods/m/migrations.lua", internal=internal)

    def test_schema_1_is_refused(self):
        mf = manifest.load_manifest("return { schema = 1, migrations = {} }", "m", "mods/m/migrations.lua")
        self.assertEqual([e[1] for e in mf.errors], ["manifest"])
        self.assertIn("schema must be 2", mf.errors[0][2])

    def test_public_kind_entries_are_refused(self):
        for kind in ("rename_node", "rename_item", "rename_entity", "remove_node", "replace_entity", "retire", "dropped", "convert_item"):
            with self.subTest(kind):
                mf = self.load('kind = "%s", from = "m:a", to = "m:b"' % kind)
                self.assertEqual(mf.entries, [])
                self.assertEqual([e[1] for e in mf.errors], ["schema"])
                self.assertIn("entries are gone", mf.errors[0][2])

    def test_adopt_stays_a_kind(self):
        mf = self.load('kind = "adopt", outcome = "lbm", names = "m:a", impl = "m/init.lua"')
        self.assertEqual(mf.errors, [])
        self.assertEqual([e.kind for e in mf.entries], ["adopt"])

    def test_internal_kinds_load_only_on_request(self):
        mf = self.load('kind = "rename_node", from = "m:a", to = "m:b"', internal=True)
        self.assertEqual(mf.errors, [])
        self.assertEqual([e.kind for e in mf.entries], ["rename_node"])


class ParserTest(unittest.TestCase):
    def test_values(self):
        v = manifest.parse('return { a = 1, b = -2.5, c = 0x10, d = true, e = "x\\n\\65\\x42", f = {1, 2}, [ "k-k" ] = false }')
        self.assertEqual(v["a"], 1)
        self.assertEqual(v["b"], -2.5)
        self.assertEqual(v["c"], 16)
        self.assertIs(v["d"], True)
        self.assertEqual(v["e"], "x\nAB")
        self.assertEqual(list(v["f"]), [1, 2])
        self.assertIs(v["k-k"], False)

    def test_comments_and_long_strings(self):
        v = manifest.parse("--[==[ block\n]==]\n{ a = [[\nfirst]], --[[inline]] b = 'q' ; }")
        self.assertEqual(v["a"], "first")
        self.assertEqual(v["b"], "q")

    def test_lines(self):
        v = manifest.parse("{\n  list = {\n    { x = 1 },\n  },\n}")
        self.assertEqual(v["list"][0].line, 3)

    def test_rejects_code(self):
        for text in ("{ a = foo }", "{ a = f() }", "{ a = nil }", "{ a = 1 + 2 }", "{ a = function() end }", "{ a = 1 } x", "{ a = 1, a = 2 }", "{ 1, a = 2 }", '{ a = "\\q" }', '{ a = "open }'):
            with self.assertRaises(manifest.ManifestError, msg=text):
                manifest.parse(text)

    def test_error_has_line(self):
        with self.assertRaises(manifest.ManifestError) as cm:
            manifest.parse("{\n a = 1,\n b = oops,\n}")
        self.assertEqual(cm.exception.line, 3)

    def test_real_manifests_parse(self):
        game_repo = hostgame.GAME_REPO
        if not os.path.isdir(os.path.join(game_repo, "mods")):
            self.skipTest("not inside the game repo")
        for mf in manifest.find_manifests(game_repo):
            self.assertEqual(mf.errors, [], mf.source)


class LabelTest(unittest.TestCase):
    """Labels are `<mod>/<key>` (PLAN 3.1); `id` is a schema error."""

    def load(self, body):
        return manifest.load_manifest("return { schema = 2, migrations = { %s } }" % body, "m", "mods/m/migrations.lua",
                                      internal=True)

    def test_label_forms(self):
        mf = self.load(
            '{ kind = "rename_node", since = 2, from = { "m:old", "m:o2" }, to = "m:new" },'
            '{ kind = "replace_entity", since = 2, from = "m:e", discard = "x" },'
            '{ kind = "dropped", since = 2, names = "m:d", reason = "r", decided = "2026-01-01" },'
            '{ kind = "convert_item", since = 2, names = "m:o3", convert = "fix" },'
        )
        self.assertEqual([e.label for e in mf.entries],
                         ["m/m:old", "m/entity m:e", "m/dropped m:d", "m/fix"])

    def test_id_field_is_a_schema_finding(self):
        mf = self.load('{ id = "x", kind = "rename_node", since = 2, from = "m:a", to = "m:b" }')
        self.assertEqual(mf.entries, [])
        self.assertEqual([e[1] for e in mf.errors], ["schema"])
        self.assertIn("`id` was removed", mf.errors[0][2])


class SchemaTest(unittest.TestCase):
    def test_fixture_is_clean(self):
        mfs = manifest.find_manifests(REPO)
        self.assertEqual([m.mod for m in mfs], ["g", "m"])
        # The gated fixture entry is the one deliberate inert_by_gate finding.
        self.assertEqual([(f[1], f[2]) for f in manifest.lint(mfs, REPO)], [("mods/g/migrations.lua:5", "inert_by_gate")])
        entry = mfs[1].entries[0]
        self.assertEqual(entry.label, "m/m:lost")
        self.assertEqual(entry.froms(), ["m:lost", "m:lost_too"])
        self.assertEqual(entry.to(), "m:target")
        self.assertEqual(mfs[1].entries[1].get("discard"), "rebuilt\nelsewhere")

    def schema_codes(self, body):
        _, found = lint_text("return { schema = 2, migrations = { %s } }" % body)
        return [f[2] for f in found], [f[3] for f in found]

    def test_errors(self):
        cases = {
            "unknown field": '{ kind = "rename_node", since = 1, from = "m:a", to = "m:b", color = 1 }',
            "unknown kind": '{ kind = "nope", since = 1 }',
            "missing to": '{ kind = "rename_node", since = 1, from = "m:a" }',
            "missing since": '{ kind = "rename_node", from = "m:a", to = "m:b" }',
            "id field": '{ id = "x", kind = "rename_node", since = 1, from = "m:a", to = "m:b" }',
            "leading colon": '{ kind = "rename_node", since = 1, from = ":m:a", to = "m:b" }',
            "both to and discard": '{ kind = "replace_entity", since = 1, from = "m:a", to = "m:b", discard = "x" }',
            "convert without to": '{ kind = "replace_entity", since = 1, from = "m:a", discard = "x", convert = "c" }',
            "empty visual": '{ kind = "retire", since = 1, name = "m:a", as = "node", visual = {} }',
            "old policy": '{ kind = "retire", since = 1, name = "m:a", as = "node", policy = "inert", visual = { tiles = {} } }',
            "old returns": '{ kind = "retire", since = 1, name = "m:a", as = "node", visual = { tiles = {} }, returns = { "m:x" } }',
            "old crush": '{ kind = "retire", since = 1, name = "m:a", as = "node", visual = { tiles = {} }, crush = { "m:x" } }',
            "itemstring not a list": '{ kind = "retire", since = 1, name = "m:a", as = "node", visual = { tiles = {} }, on_recycle = "m:x" }',
            "function without outputs": '{ kind = "retire", since = 1, name = "m:a", as = "node", visual = { tiles = {} }, on_recycle = "fn" }',
            "outputs with a list": '{ kind = "retire", since = 1, name = "m:a", as = "node", visual = { tiles = {} }, on_recycle = { "m:x" }, recycle_outputs = { "m:y" } }',
            "type without on_recycle": '{ kind = "retire", since = 1, name = "m:a", as = "node", visual = { tiles = {} }, recycle_type = "crushing" }',
            "empty components_of": '{ kind = "retire", since = 1, name = "m:a", as = "node", visual = { tiles = {} }, on_recycle = { { components_of = "x" } } }',
            "bad guard": '{ kind = "convert_item", since = 1, names = "m:a", convert = "c", guard = { nope = "k" } }',
        }
        for label, body in cases.items():
            codes, _ = self.schema_codes(body)
            self.assertIn("schema", codes, label)

    def test_convert_node_is_unsupported(self):
        entries = (
            (2, '{ kind = "convert_node", since = 1, nodes = "m:a", convert = "c" }'),
            (2, '{ swap = "m:a", as = "node", convert = "c", since = 1 }'),
            (2, '{ swap = "m:a", as = "node", ops = { set_param2 = 0 }, since = 1 }'),
            (2, '{ swap = "m:a", to = "m:b", as = "node", convert = "c", since = 1 }'),
        )
        for schema, body in entries:
            with self.subTest(body):
                text = "return { schema = %d, migrations = { %s } }" % (schema, body)
                mf = manifest.load_manifest(text, "m", "mods/m/migrations.lua", internal=True)
                self.assertEqual([e[1] for e in mf.errors], ["convert_node_unsupported"])
                self.assertEqual(mf.entries, [])

    def test_retire_on_recycle(self):
        base = '{ kind = "retire", since = 1, name = "m:a", as = "node", visual = { tiles = {} }, %s }'
        good = (
            'on_recycle = { "m:x 2", "m:y" }',
            'on_recycle = { { components_of = "m:x" }, "m:y" }',
            'on_recycle = { { from_recipe = { items = { "m:x 2" }, output_count = 2 } } }',
            'on_recycle = "fn_id", recycle_outputs = { "m:x" }, recycle_type = "crushing"',
            'on_recycle = { "m:x" }, recycle_type = "crushing"',
        )
        for field in good:
            codes, _ = self.schema_codes(base % field)
            self.assertNotIn("schema", codes, field)
        bad = (
            'on_recycle = { "not an item" }',
            'on_recycle = { { components_of = "m:x", extra = 1 } }',
            'on_recycle = { { from_recipe = { items = { "m:x" }, output_count = 0 } } }',
            'on_recycle = { { from_recipe = { items = {}, output_count = 1 } } }',
            'on_recycle = "Bad-Id", recycle_outputs = { "m:x" }',
            'on_recycle = "fn", recycle_outputs = { "bad" }',
        )
        for field in bad:
            codes, _ = self.schema_codes(base % field)
            self.assertIn("schema", codes, field)

    def test_retire_recycle_static_errors(self):
        base = '{ kind = "retire", since = 1, name = "m:a", as = "node", visual = { tiles = {} }, %s }'
        bad = {
            "normal, several outputs": 'on_recycle = { "m:x", "m:y" }, recycle_type = "normal"',
            "regular, several outputs": 'on_recycle = { "m:x", "m:y" }, recycle_type = "regular"',
            "normal, from_recipe with two parts": 'on_recycle = { { from_recipe = { items = { "m:x", "m:y" }, output_count = 1 } } }, recycle_type = "normal"',
            "normal, function": 'on_recycle = "fn", recycle_outputs = { "m:x" }, recycle_type = "normal"',
            "from_recipe group": 'on_recycle = { { from_recipe = { items = { "group:wood" }, output_count = 1 } } }',
            "from_recipe rounds to nothing": 'on_recycle = { { from_recipe = { items = { "m:x" }, output_count = 2 } } }',
        }
        for label, field in bad.items():
            codes, _ = self.schema_codes(base % field)
            self.assertIn("schema", codes, label)
        good = (
            'on_recycle = { "m:x" }, recycle_type = "normal"',
            'on_recycle = { "m:x", "m:y" }',
            'on_recycle = { "m:x", "m:y" }, recycle_type = "crushing"',
            'on_recycle = { { components_of = "m:x" } }, recycle_type = "normal"',
            'on_recycle = { { from_recipe = { items = { "m:x 4", "m:y" }, output_count = 2 } } }',
            'on_recycle = "fn", recycle_outputs = { "m:x", "m:y" }',
        )
        for field in good:
            codes, _ = self.schema_codes(base % field)
            self.assertNotIn("schema", codes, field)

    def test_duplicates_and_chains(self):
        codes, _ = self.schema_codes(
            '{ kind = "rename_node", since = 1, from = "m:a", to = "m:b" },'
            '{ kind = "rename_node", since = 1, from = "m:c", to = "m:d" },'
            '{ kind = "rename_node", since = 1, from = "m:a", to = "m:e" },'
            '{ kind = "rename_node", since = 1, from = "m:b", to = "m:f" }'
        )
        self.assertEqual(codes.count("duplicate_from"), 1)
        self.assertIn("chain_flattened", codes)
        self.assertNotIn("chain", codes)

    def test_converter_must_exist(self):
        body = 'return { schema = 2, migrations = { { kind = "replace_entity", since = 1, from = "m:a", to = "m:b", convert = "%s" } } }'
        _, found = lint_text(body % "fix_ent", mod="m")  # defined in manifest_repo/mods/m/migrations_code.lua
        self.assertEqual(found, [])
        _, found = lint_text(body % "nope", mod="m")
        self.assertEqual([f[2] for f in found], ["converter_missing"])
        _, found = lint_text(body % "fix_ent", mod="g")  # mod g has no migrations_code.lua
        self.assertEqual([f[2] for f in found], ["converter_missing"])

    def test_version_gate(self):
        mf, _ = lint_text('return { schema = 2, migrations = { { kind = "rename_node", since = 99, from = "m:a", to = "m:b" } } }')
        found = manifest.lint([mf], REPO, version=50)
        self.assertEqual([f[2] for f in found], ["since_future"])

    def test_last_seen(self):
        body = 'return { schema = 2, migrations = { { kind = "rename_node", %s from = "m:a", to = "m:b" } } }'
        mf, found = lint_text(body % "last_seen = 2,")
        self.assertEqual((mf.entries[0].since, found), (3, []))
        mf, found = lint_text(body % "last_seen = 2, since = 3,")
        self.assertEqual(found, [])
        mf, found = lint_text(body % "last_seen = 2, since = 50,")
        self.assertEqual([(f[0], f[2]) for f in found], [("warning", "since_mismatch")])
        mf, found = lint_text(body % "")
        self.assertTrue(mf.errors)
        found = manifest.lint([lint_text(body % "last_seen = 98,")[0]], REPO, version=50)
        self.assertEqual([f[2] for f in found], ["since_future"])

    def test_top_level(self):
        for text in ("return { schema = 3, migrations = {} }", "return { migrations = {} }", "return { schema = 2, migrations = {}, extra = 1 }", "return { schema = 2, migrations = 5 }", 'return { schema = 2, when_setting = "a b", migrations = {} }'):
            mf, found = lint_text(text)
            self.assertTrue(mf.errors, text)

    def test_dump_checks(self):
        old = manifest.load_dump(os.path.join(HERE, "fixture_old.json"))
        new = manifest.load_dump(os.path.join(HERE, "fixture_new.json"))
        mfs = manifest.find_manifests(REPO)
        codes = [f[2] for f in manifest.lint(mfs, REPO, old_dumps=[old], new_dump=new)]
        self.assertIn("target_missing", codes)  # m:target / m:new_ent are not in the fixture dump
        self.assertIn("from_unseen", codes)  # m:lost_too never existed


class InertByGateTest(unittest.TestCase):
    GATED = 'return { schema = 2, when_setting = "s_on", migrations = { %s } }'
    ENTRY = '{ as = "%s", since = 5, swap = "o:a", %s }'

    def run_lint(self, files, new_dump=None):
        """files: {relative path: text}; returns the inert_by_gate findings."""
        with tempfile.TemporaryDirectory() as tmp:
            for rel, text in files.items():
                path = os.path.join(tmp, rel)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w") as f:
                    f.write(text)
            mfs = manifest.find_manifests(tmp)
            return [f for f in manifest.lint(mfs, tmp, new_dump=new_dump) if f[2] == "inert_by_gate"]

    def gated(self, kind="node", extra='to = "n:a"'):
        return self.GATED % (self.ENTRY % (kind, extra))

    def test_gated_only_warns(self):
        found = self.run_lint({"mods/old/migrations.lua": self.gated()})
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0][0], "warning")
        self.assertIn("'o:a'", found[0][3])
        self.assertIn("s_on", found[0][3])

    def test_ungated_manifest_is_quiet(self):
        text = "return { schema = 2, migrations = { %s } }" % (self.ENTRY % ("node", 'to = "n:a"'))
        self.assertEqual(self.run_lint({"mods/new/migrations.lua": text}), [])

    def test_ungated_twin_covers(self):
        twin = "return { schema = 2, migrations = { { swap = \"o:a\", to = \"n:a\", as = \"node\", since = 5 } } }"
        files = {"mods/old/migrations.lua": self.gated(), "mods/new/migrations.lua": twin}
        found = [f for f in self.run_lint(files)]
        self.assertEqual(found, [])

    def test_literal_alias_covers(self):
        files = {
            "mods/old/migrations.lua": self.gated(),
            "mods/old/init.lua": 'core.register_alias("o:a", "n:a")\n',
        }
        self.assertEqual(self.run_lint(files), [])
        files["mods/old/init.lua"] = '-- core.register_alias("o:a", "n:a")\n'
        self.assertEqual(len(self.run_lint(files)), 1)

    def test_entity_registration_covers(self):
        gated = self.gated("entity", 'discard = "gone"')
        literal = 'core.register_entity(":o:a", {})\n'
        const = 'local OLD = "o:a"\nif true then core.register_entity(OLD, {}) end\n'
        for code in (literal, const):
            self.assertEqual(self.run_lint({"mods/old/migrations.lua": gated, "mods/old/init.lua": code}), [])
        self.assertEqual(len(self.run_lint({"mods/old/migrations.lua": gated, "mods/old/init.lua": "local OLD = 1\n"})), 1)

    def test_dump_covers_all_but_retire(self):
        dump = {"nodes": {"o:a": {}}, "aliases": {}}
        self.assertEqual(self.run_lint({"mods/old/migrations.lua": self.gated()}, new_dump=dump), [])
        dump = {"nodes": {}, "aliases": {"o:a": "n:a"}}
        self.assertEqual(self.run_lint({"mods/old/migrations.lua": self.gated()}, new_dump=dump), [])
        retire = self.GATED % '{ swap = "o:a", as = "node", since = 5, description = "A", inert = { tiles = { "a.png" } } }'
        dump = {"nodes": {"o:a": {}}, "aliases": {}}
        self.assertEqual(len(self.run_lint({"mods/old/migrations.lua": retire}, new_dump=dump)), 1)

    def test_dropped_in_gated_manifest_is_not_flagged(self):
        text = self.GATED % '{ kind = "dropped", since = 5, decided = "2026-12-12", names = "o:a", reason = "unused" }'
        self.assertEqual(self.run_lint({"mods/old/migrations.lua": text}), [])

    def test_cli_still_exits_zero_on_warning(self):
        code, out = capture(manifest.main, ["--game-repo", REPO])
        self.assertEqual(code, 0)
        self.assertIn("[inert_by_gate]", out)


class ScriptsTest(unittest.TestCase):
    def diff(self, *extra):
        return capture(registry_diff.main, [os.path.join(HERE, "fixture_old.json"), os.path.join(HERE, "fixture_new.json"), "--game-repo", REPO, *extra])

    def test_registry_diff_declared(self):
        code, out = self.diff()
        self.assertIn("| declared | `m:lost` | node |", out)
        self.assertIn("| declared | `m:gone` | entity |", out)
        self.assertIn("| UNCOVERED | `m:dangling` | node | alias target missing: m:nowhere |", out)
        self.assertEqual(code, 1)

    def test_registry_diff_gates_and_off_switch(self):
        _, out = self.diff("--gates-on")
        self.assertIn("m:dangling", out)
        _, out = self.diff("--no-manifests")
        self.assertIn("| UNCOVERED | `m:lost` | node | no alias, no LBM |", out)

    def test_alias_lint_static_reads_manifests(self):
        code, out = capture(alias_lint.main, ["--game-repo", REPO])
        self.assertIn("Aliases examined: 2.", out)
        code, out = capture(alias_lint.main, ["--game-repo", REPO, "--gates-on"])
        self.assertIn("Aliases examined: 3.", out)
        code, out = capture(alias_lint.main, ["--game-repo", REPO, "--no-manifests"])
        self.assertIn("Aliases examined: 0.", out)

    def test_alias_lint_static_conflict_with_lua(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "mods", "m"))
            shutil.copy(os.path.join(REPO, "mods", "m", "migrations.lua"), os.path.join(tmp, "mods", "m"))
            with open(os.path.join(tmp, "mods", "m", "init.lua"), "w") as f:
                f.write('core.register_alias("m:lost", "m:elsewhere")\n')
            code, out = capture(alias_lint.main, ["--game-repo", tmp])
            self.assertEqual(code, 1)
            self.assertIn("Conflicting aliases (1)", out)
            self.assertIn("migrations.lua:5", out)

    def test_alias_lint_dump_split(self):
        code, out = capture(alias_lint.main, [os.path.join(HERE, "alias_dump.json"), "--game-repo", REPO])
        self.assertIn("Managed by manifests:", out)

    def test_leftover_names_manifests(self):
        code, out = capture(leftover_names.main, ["--manifests", "--game-repo", REPO, "--show-compat"])
        self.assertIn("Names checked: 4 ", out)  # lost, lost_too, gone, old_ent; the adopted LBM is not an old name
        self.assertIn("manifest entry", out)
        code, out = capture(leftover_names.main, ["--manifests", "--game-repo", REPO])
        self.assertEqual(code, 0)
        self.assertIn("Names with only hidden compat references", out)

    def test_leftover_names_needs_input(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            capture(leftover_names.main, ["--game-repo", REPO])

    def test_compat_inventory_lists_declarations(self):
        code, out = capture(compat_inventory.main, ["--game-repo", REPO])
        self.assertIn("## Manifest declarations", out)
        self.assertIn("| m/entity m:old_ent | replace_entity |", out)

    def test_cli(self):
        code, out = capture(manifest.main, ["--game-repo", REPO])
        self.assertEqual(code, 0)
        self.assertIn("Entries: 5", out)



class WrongHomeTest(unittest.TestCase):
    def run_lint(self, files):
        """files: {relative path: text}; returns the wrong_home findings."""
        with tempfile.TemporaryDirectory() as tmp:
            for rel, text in files.items():
                path = os.path.join(tmp, rel)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w") as f:
                    f.write(text)
            mfs = manifest.find_manifests(tmp)
            return [f for f in manifest.lint(mfs, tmp) if f[2] == "wrong_home"]

    def mf(self, body, gate=False):
        head = 'schema = 2, when_setting = "s_on", ' if gate else "schema = 2, "
        return "return { %smigrations = { %s } }" % (head, body)

    def entry(self, kind="node", frm="o:a", extra='to = "n:a"'):
        return '{ as = "%s", since = 5, swap = "%s", %s }' % (kind, frm, extra)

    def test_old_mod_warns(self):
        found = self.run_lint({"mods/o/migrations.lua": self.mf(self.entry())})
        self.assertEqual([f[0] for f in found], ["warning"])
        self.assertIn("`n`", found[0][3])

    def test_gated_old_mod_is_error(self):
        found = self.run_lint({"mods/o/migrations.lua": self.mf(self.entry(), gate=True)})
        self.assertEqual([f[0] for f in found], ["error"])

    def test_target_mod_is_quiet(self):
        self.assertEqual(self.run_lint({"mods/n/migrations.lua": self.mf(self.entry())}), [])

    def test_same_mod_is_quiet(self):
        text = self.mf(self.entry(extra='to = "o:b"'))
        self.assertEqual(self.run_lint({"mods/o/migrations.lua": text}), [])

    def test_no_target_is_quiet(self):
        retire = '{ swap = "o:a", as = "node", since = 5, description = "A", inert = { tiles = { "a.png" } } }'
        stub = self.entry("entity", extra='discard = "gone"')
        for body in (retire, stub):
            self.assertEqual(self.run_lint({"mods/o/migrations.lua": self.mf(body)}), [])


if __name__ == "__main__":
    unittest.main()
