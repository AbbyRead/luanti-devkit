"""Check mods/migrate/docs/REFERENCE.md against the code. Run: python3 mods/migrate/tools/tests/test_docs.py"""

import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import manifest  # noqa: E402
import hostgame  # noqa: E402

ROOT = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
MOD = os.path.dirname(os.path.dirname(HERE))
README = os.path.join(MOD, "docs", "REFERENCE.md")
LANDING = os.path.join(MOD, "README.md")
LINKED = [
    os.path.join(ROOT, "CONTRIBUTING.md"),
    os.path.join(ROOT, "docs", "LEGACY_POLICY.md"),
]


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def defined_functions():
    """Names assigned on the public table: `function M.x`, `function api.x`, loops over kinds."""
    names = set()
    code = read(os.path.join(MOD, "api.lua")) + read(os.path.join(MOD, "init.lua"))
    names |= set(re.findall(r"^\s*function (?:M|api)\.(\w+)\s*\(", code, re.M))
    for loop in re.findall(r"for _, kind in ipairs\(\{([^}]*)\}\)", code):
        names |= set(re.findall(r'"(\w+)"', loop))
    return names


def code_finding_codes():
    codes = set()
    for fn in ("api.lua", "manifest.lua", "register.lua", "sweep.lua", "validate.lua"):
        text = read(os.path.join(MOD, fn))
        codes |= set(re.findall(r'(?:finding|add|err|warn|note)\(\s*"(?:error|warning|info)",\s*"(\w+)"', text))
        codes |= set(re.findall(r'\b(?:err|warn)\(\s*"(\w+)"', text))
    text = read(os.path.join(MOD, "manifest.lua"))
    codes |= set(re.findall(r'^\s*"(converter_missing)",$', text, re.M))
    return codes


class ReadmeTest(unittest.TestCase):
    def setUp(self):
        self.text = read(README)

    def test_function_names_exist(self):
        have = defined_functions()
        self.assertIn("convert_stack", have)  # the scan itself works
        used = set(re.findall(r"migrate\.(\w+)\(", self.text))
        self.assertTrue(used)
        self.assertEqual(sorted(used - have), [])

    def test_every_public_function_is_documented(self):
        documented = set(re.findall(r"migrate\.(\w+)\(", self.text))
        public = defined_functions()
        self.assertEqual(sorted(public - documented), [])

    def test_legacy_names_exist(self):
        retire = read(os.path.join(MOD, "retire.lua"))
        for name in set(re.findall(r"migrate\.retirement\.(\w+)", self.text)):
            self.assertRegex(retire, r"\bR\.%s\b" % name)

    def test_kinds_match_manifest_py(self):
        lua = read(os.path.join(MOD, "manifest.lua"))
        block = lua[lua.index("M.KINDS = {") :]
        lua_kinds = set(re.findall(r"^    (\w+) = \{$", block, re.M))
        self.assertEqual(lua_kinds, set(manifest.KINDS))
        for kind in manifest.KINDS:
            self.assertIn("`%s`" % kind, self.text, kind)

    def test_kind_fields_match_manifest_py(self):
        lua = read(os.path.join(MOD, "manifest.lua"))
        for kind, spec in manifest.KINDS.items():
            m = re.search(r"^    %s = \{\n(.*?)\n    \},\n" % kind, lua, re.M | re.S)
            self.assertTrue(m, kind)
            fields = re.search(r"fields = \{(.*?)\},\n\s+required", m.group(1), re.S).group(1)
            lua_fields = set(re.findall(r"\b(\w+) = check_|\b(\w+) = enum", fields))
            lua_fields = {a or b for a, b in lua_fields}
            self.assertEqual(lua_fields, set(spec["fields"]), kind)

    def test_finding_codes_documented(self):
        listed = set(re.findall(r"`([a-z_]+)`", self.text.split("Findings by `code`:")[1].split("- Runtime work")[0]))
        self.assertEqual(sorted(code_finding_codes() - listed), [])

    @hostgame.needs_host
    def test_settings_exist(self):
        settings = read(os.path.join(ROOT, "settingtypes.txt"))
        for name in set(re.findall(r"`(migrate_\w+)`", self.text)):
            self.assertIn(name + " (", settings, name)

    def test_converter_context_fields(self):
        reg = read(os.path.join(MOD, "register.lua"))
        for field in ("pos", "label", "from", "to", "dtime_s"):
            self.assertRegex(reg, r"\b%s = " % field)
        sweep = read(os.path.join(MOD, "sweep.lua"))
        for field in ("where", "player", "pos", "listname", "index"):
            self.assertRegex(sweep, r"\b%s\b" % field)

    def test_links_resolve(self):
        for path in [README, LANDING] + LINKED:
            if not os.path.isfile(path):
                continue
            for target in re.findall(r"\]\(([^)#]+)\)", read(path)):
                if "://" in target:
                    continue
                self.assertTrue(os.path.exists(os.path.normpath(os.path.join(os.path.dirname(path), target))), "%s -> %s" % (path, target))

    @hostgame.needs_host
    def test_linked_from_docs(self):
        for path in LINKED:
            self.assertTrue("migrate/docs/REFERENCE.md" in read(path), path)

    def test_ascii_only(self):
        for path in [README, LANDING] + (LINKED if hostgame.PRESENT else []):
            text = read(path)
            bad = sorted({c for c in text if ord(c) > 127})
            self.assertEqual(bad, [], path)


if __name__ == "__main__":
    unittest.main()
