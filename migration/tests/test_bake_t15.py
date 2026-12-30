"""T15: bake of converter-id entity stubs, marker hashes, ledger guard, golden output.

Regenerate goldens after an intended change: UPDATE_GOLDEN=1 python3 <this file>
"""

import os
import re
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
GOLDEN = os.path.join(HERE, "golden", "bake_converter")
sys.path.insert(0, TOOLS)
import bake  # noqa: E402
import hostgame  # noqa: E402

FIX = os.path.join(HERE, "fixtures")


class T15(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.game_repo = self._tmp.name
        self.mod = os.path.join(self.game_repo, "mods", "c")
        os.makedirs(self.mod)
        shutil.copy(os.path.join(FIX, "bake_converter_stub.lua"), os.path.join(self.mod, "migrations.lua"))
        shutil.copy(os.path.join(FIX, "bake_converter_code.lua"), os.path.join(self.mod, "migrations_code.lua"))
        self.dest = os.path.join(self.game_repo, "mods", "legacy_content")

    def read_code(self):
        with open(os.path.join(self.mod, "migrations_code.lua"), encoding="utf-8") as f:
            return f.read()

    def bake(self, **kw):
        return bake.bake(self.game_repo, self.dest, 50, **kw)

    def write_code(self, text):
        with open(os.path.join(self.mod, "migrations_code.lua"), "w", encoding="utf-8") as f:
            f.write(text)

    def test_golden(self):
        for name, text in self.bake().items():
            path = os.path.join(GOLDEN, name)
            if os.environ.get("UPDATE_GOLDEN"):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), text, name)

    def test_converter_file_is_verbatim_after_header(self):
        files = self.bake()
        src = self.read_code()
        self.assertTrue(files["converters/c.lua"].startswith(bake.HEADER))
        self.assertTrue(files["converters/c.lua"].endswith(src))

    def test_marker_hash_matches_and_is_fresh(self):
        self.bake()
        marker = bake.read(self.game_repo).marker
        _, conv = bake.compute(self.game_repo)
        self.assertEqual(marker["converters"], {"c/fix_data": conv["c/fix_data"]})
        self.assertEqual(bake.staleness(self.game_repo), [])

    def test_changed_converter_is_stale_and_named(self):
        self.bake()
        self.write_code(self.read_code().replace("return staticdata end", "return staticdata .. 'x' end"))
        why = " ".join(bake.staleness(self.game_repo))
        self.assertIn("source_hash differs", why)
        self.assertIn("changed converters: c/fix_data", why)

    def test_only_used_converters_in_marker(self):
        self.write_code(self.read_code().replace("\n}", "\n    unused = function() return nil end,\n}"))
        self.bake()
        self.assertEqual(list(bake.read(self.game_repo).marker["converters"]), ["c/fix_data"])

    def test_no_guard_has_no_migrate_reference(self):
        files = self.bake(guard=False)
        for name in ("init.lua", "converters/c.lua"):
            code = [ln for ln in files[name].splitlines() if not ln.startswith("--")]
            bad = [ln for ln in code if "skip" in ln or "rawget" in ln or re.search(r"(?<![\w\[])migrate\s*[.=]", ln)]
            self.assertEqual(bad, [], name)
        self.assertIn("optional_depends", self.bake()["mod.conf"])
        self.assertNotIn("optional_depends", files["mod.conf"])

    def test_guard_skips_each_stub_name(self):
        init = self.bake()["init.lua"]
        self.assertIn('if not skip("c:old_ent") then', init)
        self.assertIn("code_c.fix_data", init)

    def test_helper_without_converters_is_unchanged(self):
        os.remove(os.path.join(self.mod, "migrations_code.lua"))
        with open(os.path.join(self.mod, "migrations.lua"), "w") as f:
            f.write('return { schema = 2, migrations = { { swap = "c:plain", to = "c:n", entity = true, since = 1 } } }\n')
        init = self.bake()["init.lua"]
        self.assertNotIn("convert", init.replace("converter", ""))
        self.assertNotIn("converters/", init)

    def test_missing_converter_blocks(self):
        self.write_code("return {\n    other = function() end,\n}\n")
        with self.assertRaises(bake.BakeError) as cm:
            self.bake()
        self.assertIn("fix_data", str(cm.exception))

    def test_missing_code_file_blocks(self):
        os.remove(os.path.join(self.mod, "migrations_code.lua"))
        with self.assertRaises(bake.BakeError) as cm:
            self.bake()
        self.assertIn("migrations_code.lua", str(cm.exception))

    def test_unportable_converter_blocks(self):
        self.write_code("return {\n    fix_data = function(d) return some_mod.x(d) end,\n}\n")
        with self.assertRaises(bake.BakeError) as cm:
            self.bake()
        self.assertIn("not self-contained", str(cm.exception))

    def test_migrate_call_in_converter_blocks(self):
        self.write_code("return {\n    fix_data = function(d) migrate.register_swap('a', 'b') end,\n}\n")
        with self.assertRaises(bake.BakeError):
            self.bake()

    def test_ledger_name_must_survive(self):
        ledger = os.path.join(self.game_repo, "ledger.txt")
        with open(ledger, "w") as f:
            f.write("# head\nmigrate:c_fix_wear_v1\n")
        with self.assertRaises(bake.BakeError) as cm:
            self.bake(ledger_path=ledger)
        self.assertIn("migrate:c_fix_wear_v1", str(cm.exception))

    def test_ledger_ok_when_covered_or_higher_rev(self):
        self.assertEqual(bake.ledger_problems(None, []), [])
        ledger = os.path.join(self.game_repo, "ledger.txt")
        with open(ledger, "w") as f:
            f.write("migrate:c_x_v1\n")
        self.assertEqual(bake.ledger_problems(ledger, ["migrate:c_x_v2"]), [])
        self.assertEqual(bake.ledger_problems(ledger, ["migrate:c_x_v1"]), [])
        self.assertEqual(len(bake.ledger_problems(ledger, [])), 1)
        self.assertEqual(bake.ledger_problems(os.path.join(self.game_repo, "none.txt"), []), [])

    def test_stale_converter_file_is_removed_on_rebake(self):
        self.bake()
        extra = os.path.join(self.dest, "converters", "gone.lua")
        with open(extra, "w") as f:
            f.write(bake.HEADER_LINE + "\n")
        self.bake()
        self.assertFalse(os.path.exists(extra))
        self.assertTrue(os.path.exists(os.path.join(self.dest, "converters", "c.lua")))

    def test_hand_written_converter_file_is_kept(self):
        self.bake()
        mine = os.path.join(self.dest, "converters", "mine.lua")
        with open(mine, "w") as f:
            f.write("return {}\n")
        self.bake()
        self.assertTrue(os.path.exists(mine))


@hostgame.needs_host
class AsteroidTypes(unittest.TestCase):
    """The converter copies the type list (it may not reach sbz_asteroids); keep them equal."""

    def test_converter_types_match_asteroid_types(self):
        base = os.path.join(hostgame.GAME_REPO, "mods", "sbz_asteroids")
        with open(os.path.join(base, "asteroid_types.lua"), encoding="utf-8") as f:
            types = f.read()
        with open(os.path.join(base, "migrations_code.lua"), encoding="utf-8") as f:
            code = f.read()
        head = types.split("-- Keep track", 1)[0]
        want = set(re.findall(r"^    (\w+) = \{", head, re.M))
        block = code.split("local ASTEROID_TYPES = {", 1)[1].split("}", 1)[0]
        have = set(re.findall(r"(\w+) = true", block))
        self.assertTrue(want)
        self.assertEqual(have, want)


if __name__ == "__main__":
    unittest.main()
