"""Check relative links in the migration docs and READMEs. Run: python3 mods/migrate/tools/tests/test_doc_links.py"""
import os
import re
import unittest
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hostgame  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
# The mod's own files come from this checkout; ROOT is only for the host game's.
MOD = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
LINK = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")
ANCHOR = re.compile(r"\]\(([^)#\s]*)#([^)\s]+)\)")


def slug(heading):
    s = re.sub(r"[^a-z0-9 _-]", "", heading.strip().lower())
    return s.replace(" ", "-")


def anchors(path):
    out, seen = set(), {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            m = re.match(r"#+\s+(.*)", line)
            if m:
                s = slug(m.group(1))
                n = seen.get(s, 0)
                seen[s] = n + 1
                out.add(s if n == 0 else "%s-%d" % (s, n))
    return out


def docs():
    out = [os.path.join(MOD, "README.md"), os.path.join(MOD, "tools", "README.md"),
           os.path.join(MOD, "tools", "headless", "README.md")]
    if hostgame.PRESENT:
        out += [os.path.join(ROOT, "util", "migration", "README.md"),
                os.path.join(ROOT, "util", "migration", "headless", "README.md"),
                os.path.join(ROOT, "docs", "LEGACY_POLICY.md")]
    d = os.path.join(MOD, "docs")
    out += [os.path.join(d, n) for n in sorted(os.listdir(d)) if n.endswith(".md")]
    return [p for p in out if os.path.isfile(p)]


OS_JUNK = {".DS_Store", "Thumbs.db", "desktop.ini"}


def real_entries(path):
    """List entries, ignoring OS metadata files."""
    if not os.path.isdir(path):
        return []
    return sorted(n for n in os.listdir(path) if n not in OS_JUNK and not n.startswith("._"))


class DocLinks(unittest.TestCase):
    def test_relative_links_resolve(self):
        bad = []
        for path in docs():
            with open(path, encoding="utf-8") as f:
                for n, line in enumerate(f, 1):
                    for t in LINK.findall(line):
                        if "://" in t or t.startswith("mailto:"):
                            continue
                        dest = os.path.normpath(os.path.join(os.path.dirname(path), t))
                        if not hostgame.PRESENT and not dest.startswith(MOD + os.sep):
                            continue  # points into the host game
                        if not os.path.exists(dest):
                            bad.append("%s:%d %s" % (os.path.relpath(path, MOD), n, t))
        self.assertEqual(bad, [])

    def test_anchors_resolve(self):
        bad = []
        for path in docs():
            with open(path, encoding="utf-8") as f:
                for n, line in enumerate(f, 1):
                    for target, frag in ANCHOR.findall(line):
                        if "://" in target:
                            continue
                        dest = os.path.normpath(os.path.join(os.path.dirname(path), target)) if target else path
                        if dest.endswith(".md") and os.path.isfile(dest) and frag not in anchors(dest):
                            bad.append("%s:%d %s#%s" % (os.path.relpath(path, MOD), n, target, frag))
        self.assertEqual(bad, [])

    def test_landing_page_is_short(self):
        with open(os.path.join(MOD, "README.md"), encoding="utf-8") as f:
            self.assertLess(len(f.read().splitlines()), 150)

    def test_old_doc_dir_is_gone(self):
        old = os.path.join(ROOT, "docs", "migration")
        self.assertEqual(real_entries(old), [])

    def test_real_entries_skips_os_junk(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            for name in (".DS_Store", "Thumbs.db", "desktop.ini", "._x.md"):
                open(os.path.join(d, name), "w").close()
            self.assertEqual(real_entries(d), [])
            open(os.path.join(d, "stray.md"), "w").close()
            self.assertEqual(real_entries(d), ["stray.md"])


if __name__ == "__main__":
    unittest.main()
