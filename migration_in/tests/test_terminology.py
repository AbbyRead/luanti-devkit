"""Report terminology. Run: python3 mods/migrate/tools/tests/test_terminology.py"""
import os
import re
import unittest
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hostgame  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(HERE)

GENERATORS = [
    "abandoned_report.py", "dead_names.py", "history_names.py", "registry_diff.py",
    "revival_candidates.py", "migration_index.py", "migrate.py",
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


PROJECT = os.path.join(TOOLS_DIR, "..", "..", "..", "util", "migration")


def read(name):
    path = os.path.join(TOOLS_DIR, name)
    if not os.path.exists(path):
        path = os.path.join(PROJECT, name)
    with open(path, encoding="utf-8") as f:
        return f.read()


class Terminology(unittest.TestCase):
    def test_no_banned_phrases(self):
        for name in GENERATORS:
            if name in ("abandoned_report.py", "revival_candidates.py") and not hostgame.PRESENT:
                continue  # project scripts
            src = read(name)
            for pat, use in BANNED.items():
                self.assertIsNone(re.search(pat, src), "%s: %r, write %s" % (name, pat, use))

    @hostgame.needs_host
    def test_abandoned_is_label_not_decision(self):
        src = read("abandoned_report.py")
        self.assertIn("never a decision", src)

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
