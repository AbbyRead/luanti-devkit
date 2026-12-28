"""manifest.py's kind table must match the mod's manifest.lua. Needs $MIGRATE_SRC."""

import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import manifest  # noqa: E402

import modsrc  # noqa: E402


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


@modsrc.needs_mod
class SchemaTest(unittest.TestCase):
    def test_kinds_match_manifest_py(self):
        lua = read(os.path.join(modsrc.PATH, "manifest.lua"))
        block = lua[lua.index("M.KINDS = {") :]
        lua_kinds = set(re.findall(r"^    (\w+) = \{$", block, re.M))
        self.assertEqual(lua_kinds, set(manifest.KINDS))

    def test_kind_fields_match_manifest_py(self):
        lua = read(os.path.join(modsrc.PATH, "manifest.lua"))
        for kind, spec in manifest.KINDS.items():
            m = re.search(r"^    %s = \{\n(.*?)\n    \},\n" % kind, lua, re.M | re.S)
            self.assertTrue(m, kind)
            fields = re.search(r"fields = \{(.*?)\},\n\s+required", m.group(1), re.S).group(1)
            lua_fields = set(re.findall(r"\b(\w+) = check_|\b(\w+) = enum", fields))
            lua_fields = {a or b for a, b in lua_fields}
            self.assertEqual(lua_fields, set(spec["fields"]), kind)


if __name__ == "__main__":
    unittest.main()
