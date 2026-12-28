"""Check relative links and anchors in devkit's docs. Run: python3 tests/test_doc_links.py"""
import os
import re
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LINK = re.compile(r"\]\(([^)#\s]*)(?:#([^)\s]*))?\)")
# Test repos hold docs as data.
SKIP = ("migration/tests/",)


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
    res = subprocess.run(["git", "-C", ROOT, "ls-files", "--cached", "--others", "--exclude-standard", "*.md"],
                         capture_output=True, text=True, check=True)
    return [os.path.join(ROOT, n) for n in res.stdout.splitlines()
            if not n.startswith(SKIP) and os.path.isfile(os.path.join(ROOT, n))]


class DocLinks(unittest.TestCase):
    def test_links_and_anchors_resolve(self):
        bad = []
        for path in docs():
            with open(path, encoding="utf-8") as f:
                for n, line in enumerate(f, 1):
                    for target, frag in LINK.findall(line):
                        if "://" in target or target.startswith("mailto:"):
                            continue
                        dest = os.path.normpath(os.path.join(os.path.dirname(path), target)) if target else path
                        if not os.path.exists(dest) or (frag and dest.endswith(".md") and frag not in anchors(dest)):
                            bad.append("%s:%d %s#%s" % (os.path.relpath(path, ROOT), n, target, frag))
        self.assertEqual(bad, [])

    def test_guides_are_ascii(self):
        for path in docs():
            if os.path.relpath(path, ROOT).replace(os.sep, "/").startswith("docs/"):
                with open(path, encoding="utf-8") as f:
                    f.read().encode("ascii")


if __name__ == "__main__":
    unittest.main()
