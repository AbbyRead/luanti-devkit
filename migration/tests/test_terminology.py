"""Report terminology. Run: python3 migration/tests/test_terminology.py"""
import os
import re
import unittest
import sys


HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(HERE)

GENERATORS = [
    "dead_names.py", "history_names.py", "registry_diff.py", "migration_index.py",
    "migrate.py", "census.py",
]

# phrase -> glossary term to use (mods/migrate/docs/GLOSSARY.md)
BANNED = {
    r"dropped on purpose": "declared `dropped`",
    r"abandoned on purpose": "declared `dropped`",
    r"item is dropped": "empty target",
    r"inert unless": "inactive unless",
    r"entries are inert": "entries are inactive",
    r"DROPPED names": "names declared `dropped`",
    r"\bmuseum\b": "retired",
}


def read(name):
    with open(os.path.join(TOOLS_DIR, name), encoding="utf-8") as f:
        return f.read()


class Terminology(unittest.TestCase):
    def test_no_banned_phrases(self):
        for name in GENERATORS:
            src = read(name)
            for pat, use in BANNED.items():
                self.assertIsNone(re.search(pat, src), "%s: %r, write %s" % (name, pat, use))

    def test_empty_target_alias_is_not_dropped(self):
        import sys
        sys.path.insert(0, TOOLS_DIR)
        import registry_diff
        cls, detail = registry_diff.classify_item(
            "m:gone", "node", {}, set(), {"aliases": {"m:gone": ""}, "items": {}}, None, None)
        self.assertEqual(cls, "aliased")
        self.assertNotIn("dropped", detail)


if __name__ == "__main__":
    unittest.main()
