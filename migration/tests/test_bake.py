"""bake.py: marker reader, source_hash, staleness, managed names (PLAN 6, T10).

Run: python3 migration/tests/test_bake.py
"""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
import bake  # noqa: E402
import frontdoor  # noqa: E402
import manifest  # noqa: E402
import registry_diff  # noqa: E402

MANIFEST = """-- fixture
return {
    schema = 2,
    migrations = {
        { since = 48, swap = "m:old_cable", to = "m:cable", as = "node", note = "first" },
        { since = 48, swap = "m:old_pick", to = "m:pick", as = "item" },
    },
}
"""
CODE = """-- converters
local function clamp(n) return math.max(0, n) end
return {
    fix_wear = function(stack)
        -- comment
        stack:set_wear(clamp(stack:get_wear()))
        return stack
    end,
    other = function(stack) return stack end,
}
"""
MARKER = """-- BAKED by migrate bake. Do not edit; regenerate with `migrate bake`.
return {
    schema = 1,
    baked_by = "migrate bake 1",
    game_version = 49,
    source_hash = "%s",
    names = { "m:old_cable", "m:old_pick" },
    lbms = { "migrate:m_fix_wear_v1" },
    converters = %s,
}
"""


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


class Repo(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.game_repo = self._tmp.name
        self.m = os.path.join(self.game_repo, "mods", "m")
        write(os.path.join(self.m, "migrations.lua"), MANIFEST)
        write(os.path.join(self.m, "migrations_code.lua"), CODE)
        write(os.path.join(self.m, "init.lua"), "-- m\n")

    def put_manifest(self, text):
        write(os.path.join(self.m, "migrations.lua"), text)

    def put_code(self, text):
        write(os.path.join(self.m, "migrations_code.lua"), text)

    def bake(self, mod="legacy_content", source_hash=None, converters=None, init=True):
        """Write a marker that matches the current sources (or the given hash)."""
        now, conv = bake.compute(self.game_repo)
        lua = "{ " + ", ".join('["%s"] = "%s"' % kv for kv in sorted((converters or conv).items())) + " }"
        d = os.path.join(self.game_repo, "mods", mod)
        write(os.path.join(d, bake.FILE), MARKER % (source_hash or now, lua))
        if init:
            write(os.path.join(d, "init.lua"), bake.HEADER + "\n")
        return d


class HashTest(Repo):
    def test_stable_and_shaped(self):
        a, conv = bake.compute(self.game_repo)
        b, _ = bake.compute(self.game_repo)
        self.assertEqual(a, b)
        self.assertRegex(a, r"^sha256:[0-9a-f]{64}$")
        self.assertEqual(sorted(conv), ["m/fix_wear", "m/other"])

    def test_cosmetic_edits_keep_hash(self):
        a, _ = bake.compute(self.game_repo)
        self.put_manifest("-- other comment\n\n" + MANIFEST.replace("first", "second").replace("{ id", "\n\n{   id"))
        self.put_code(CODE.replace("-- comment", "-- another").replace("n)\n", "n)\n\n"))
        self.assertEqual(bake.compute(self.game_repo)[0], a)

    def test_entry_change_changes_hash(self):
        a, _ = bake.compute(self.game_repo)
        self.put_manifest(MANIFEST.replace("m:cable", "m:cable2"))
        self.assertNotEqual(bake.compute(self.game_repo)[0], a)

    def test_replaces_baked_is_left_out(self):
        a, _ = bake.compute(self.game_repo)
        self.put_manifest(MANIFEST.replace('as = "node",', 'as = "node", replaces_baked = true,').replace("m:cable", "m:other"))
        flagged, _ = bake.compute(self.game_repo)
        self.assertNotEqual(flagged, a)  # the cable entry left the hash
        self.put_manifest(MANIFEST.replace('as = "node",', 'as = "node", replaces_baked = true,').replace("m:cable", "m:third"))
        self.assertEqual(bake.compute(self.game_repo)[0], flagged)  # and what it says no longer matters

    def test_top_level_replaces_baked_drops_all_entries(self):
        self.put_manifest(MANIFEST.replace("schema = 2,", "schema = 2,\n    replaces_baked = true,"))
        empty, _ = bake.compute(self.game_repo)
        self.put_manifest(MANIFEST.replace("schema = 2,", "schema = 2,\n    replaces_baked = true,").replace("m:cable", "m:x"))
        self.assertEqual(bake.compute(self.game_repo)[0], empty)

    def test_code_change_changes_hash_and_one_converter(self):
        a, conv = bake.compute(self.game_repo)
        self.put_code(CODE.replace("math.max(0, n)", "math.max(1, n)"))
        b, conv2 = bake.compute(self.game_repo)
        self.assertNotEqual(a, b)
        self.assertEqual(conv["m/fix_wear"], conv2["m/fix_wear"])  # helper changed, bodies did not
        self.put_code(CODE.replace("return stack\n    end", "return nil\n    end"))
        _, conv3 = bake.compute(self.game_repo)
        self.assertNotEqual(conv["m/fix_wear"], conv3["m/fix_wear"])
        self.assertEqual(conv["m/other"], conv3["m/other"])

    def test_gate_is_hashed(self):
        a, _ = bake.compute(self.game_repo)
        self.put_manifest(MANIFEST.replace("schema = 2,", 'schema = 2,\n    when_setting = "x_on",'))
        self.assertNotEqual(bake.compute(self.game_repo)[0], a)

    def test_converter_hashes_bracket_keys_and_nesting(self):
        text = 'return {\n  ["a"] = function(s) for i = 1, 2 do if s then s = s end end return s end,\n  b = function() end,\n}\n'
        h = bake.converter_hashes(text)
        self.assertEqual(sorted(h), ["a", "b"])


class MarkerTest(Repo):
    def test_no_bake(self):
        self.assertIsNone(bake.read(self.game_repo))
        self.assertEqual(bake.staleness(self.game_repo), [])
        self.assertEqual(bake.managed(self.game_repo), [])

    def test_fresh_marker_is_not_stale(self):
        self.bake()
        b = bake.read(self.game_repo)
        self.assertEqual((b.mod, b.problems), ("legacy_content", []))
        self.assertEqual(sorted(b.names), ["m:old_cable", "m:old_pick"])
        self.assertEqual(bake.staleness(self.game_repo), [])

    def test_stale_after_manifest_edit(self):
        self.bake()
        self.put_manifest(MANIFEST.replace("m:pick", "m:pick2"))
        why = bake.staleness(self.game_repo)
        self.assertEqual(len(why), 1)
        self.assertIn("source_hash differs", why[0])

    def test_stale_names_the_changed_converter(self):
        self.bake()
        self.put_code(CODE.replace("return stack\n    end", "return nil\n    end") + "")
        why = " | ".join(bake.staleness(self.game_repo))
        self.assertIn("changed converters: m/fix_wear", why)
        self.assertNotIn("m/other", why)

    def test_new_and_removed_converters(self):
        self.bake()
        self.put_code(CODE.replace("    other = function(stack) return stack end,\n", "    extra = function(s) return s end,\n"))
        why = " | ".join(bake.staleness(self.game_repo))
        self.assertIn("new converters: m/extra", why)
        self.assertIn("removed converters: m/other", why)

    def test_replacing_a_name_keeps_marker_fresh(self):
        self.bake()
        self.put_manifest(MANIFEST + "")  # same file: sanity
        extra = MANIFEST.replace("    },\n}", '        { since = 49, swap = "m:old_cable", to = "m:cable3", as = "node", replaces_baked = true },\n    },\n}')
        self.put_manifest(extra)
        self.assertEqual(bake.staleness(self.game_repo), [])

    def test_unreadable_and_invalid_markers(self):
        d = self.bake()
        cases = {
            "garbage (": "unreadable",
            MARKER.replace("schema = 1", "schema = 2") % ("sha256:ab", "{}"): "schema must be 1",
            MARKER.replace("game_version = 49", "game_version = 0") % ("sha256:ab", "{}"): "game_version",
            MARKER % ("md5:ab", "{}"): "source_hash",
            MARKER.replace('"m:old_cable"', '"bad name"') % ("sha256:ab", "{}"): "names[1]",
            MARKER.replace("migrate:m_fix_wear_v1", "x:y") % ("sha256:ab", "{}"): "lbms[1]",
            MARKER.replace("lbms = {", "extra = 1, lbms = {") % ("sha256:ab", "{}"): "unknown key 'extra'",
            MARKER % ("sha256:ab", '{ ["nohash"] = "sha256:ab" }'): "converters key",
        }
        for text, needle in cases.items():
            write(os.path.join(d, bake.FILE), text)
            why = " | ".join(bake.staleness(self.game_repo))
            self.assertIn(needle, why, text)
            self.assertEqual(bake.managed(self.game_repo), [], text)

    def test_header_problems(self):
        d = self.bake()
        write(os.path.join(d, "init.lua"), "-- hand edited\n")
        self.assertIn("init.lua does not start", " | ".join(bake.staleness(self.game_repo)))
        os.remove(os.path.join(d, "init.lua"))
        self.assertIn("init.lua is missing", " | ".join(bake.staleness(self.game_repo)))
        self.bake()
        with open(os.path.join(d, bake.FILE)) as f:
            text = f.read()
        write(os.path.join(d, bake.FILE), text.split("\n", 1)[1])
        self.assertIn("BAKED header", " | ".join(bake.staleness(self.game_repo)))

    def test_two_baked_mods(self):
        self.bake()
        self.bake(mod="legacy_two")
        why = " | ".join(bake.staleness(self.game_repo))
        self.assertIn("two baked mods (legacy_content, legacy_two)", why)


class ManagedTest(Repo):
    def test_managed_entries_fill_declared(self):
        self.bake()
        entries = bake.with_managed(self.game_repo, [])
        self.assertEqual(sorted(manifest.declared_items(entries)), ["m:old_cable", "m:old_pick"])
        self.assertEqual(sorted(manifest.declared_entities(entries)), ["m:old_cable", "m:old_pick"])
        e = manifest.declared_items(entries)["m:old_cable"]
        self.assertEqual((e.kind, e.label, e.to()), ("baked", "baked:legacy_content", None))
        self.assertTrue(e.where().endswith("legacy_content/migrate_baked.lua"))

    def test_real_entry_wins(self):
        self.bake()
        real = manifest.active(manifest.find_manifests(self.game_repo))
        got = manifest.declared_items(bake.with_managed(self.game_repo, real))["m:old_cable"]
        self.assertEqual(got.kind, "rename_node")

    def test_registry_diff_counts_baked_names_as_covered(self):
        old = os.path.join(HERE, "fixture_old.json")
        new = os.path.join(HERE, "fixture_new.json")

        def run():
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = registry_diff.main([old, new, "--game-repo", self.game_repo])
            return code, buf.getvalue()

        _, before = run()
        self.assertIn("| UNCOVERED | `m:lost` | node |", before)
        # Marker covers m:lost and the entity m:gone.
        d = self.bake()
        with open(os.path.join(d, bake.FILE)) as f:
            text = f.read().replace('"m:old_cable", "m:old_pick"', '"m:lost", "m:gone"')
        write(os.path.join(d, bake.FILE), text)
        _, after = run()
        self.assertIn("| declared | `m:lost` | node |", after)
        self.assertIn("| declared | `m:gone` | entity |", after)
        self.assertIn("baked:legacy_content", after)
        self.assertIn("| UNCOVERED | `m:dangling` | node |", after)  # others stay


class CliTest(Repo):
    def check(self, *args):
        # The caller's DEVKIT_GAME_REPO or DEVKIT_PROJECT would point check at another game.
        env = {k: v for k, v in os.environ.items() if k not in ("DEVKIT_GAME_REPO", "DEVKIT_ROOT", "DEVKIT_PROJECT")}
        env["MIGRATE_PROJECT"] = os.path.join(self.game_repo, "migrate_project.json")
        res = subprocess.run(frontdoor.command("check", "--no-tests", *args),
                             cwd=self.game_repo, capture_output=True, text=True, env=env)
        line = next((x for x in res.stdout.splitlines() if "] bake " in x), "")
        return res.returncode, line

    def setUp(self):
        super().setUp()
        write(os.path.join(self.game_repo, "migrate_project.json"), "{}")
        dumps = os.path.join(self.game_repo, "migration", "dumps")
        os.makedirs(dumps)
        write(os.path.join(dumps, "registry_HEAD.json"), '{"meta": {"label": "HEAD"}, "nodes": {}, "lbms": [], "aliases": {}}')
        subprocess.run(["git", "init", "-q"], cwd=self.game_repo, capture_output=True)

    def test_step_states(self):
        _, line = self.check()
        self.assertRegex(line, r"ok\s+no baked mod")
        self.bake()
        _, line = self.check()
        self.assertRegex(line, r"ok\s+legacy_content: 2 names, source_hash matches")
        self.put_manifest(MANIFEST.replace("m:pick", "m:pick2"))
        rc, line = self.check()
        self.assertRegex(line, r"STALE\s+legacy_content: 2 names; source_hash differs")
        self.assertIn("devkit migration manifest --bake", line)
        self.assertNotEqual(rc, 0)

    def test_bake_py_cli(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(bake.main(["--game-repo", self.game_repo]), 0)
        self.assertIn("no baked mod", buf.getvalue())
        self.bake()
        self.put_code(CODE + "\n-- x\nlocal y = 1\n")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(bake.main(["--game-repo", self.game_repo]), 1)
        self.assertIn("STALE", buf.getvalue())
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(bake.main(["--game-repo", self.game_repo, "--hash"]), 0)
        self.assertEqual(buf.getvalue().strip(), bake.compute(self.game_repo)[0])


if __name__ == "__main__":
    unittest.main()
