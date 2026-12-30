"""Run: python3 migration/tests/test_alias_lint.py"""

import subprocess
import tempfile
import contextlib
import io
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import alias_lint  # noqa: E402

REPO = os.path.join(HERE, "alias_repo")


def run(*args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = alias_lint.main(list(args))
    return code, buf.getvalue()


def section(out, title):
    body = out.split("## " + title, 1)[1]
    return body.split("\n## ", 1)[0]


class DumpModeTest(unittest.TestCase):
    def setUp(self):
        self.code, self.out = run(os.path.join(HERE, "alias_dump.json"), "--game-repo", REPO)

    def test_exit(self):
        self.assertEqual(self.code, 1)

    def test_cycles(self):
        s = section(self.out, "Alias cycles (2)")
        self.assertIn("`m:cyc_a -> m:cyc_b -> m:cyc_a`", s)
        self.assertIn("`m:self -> m:self`", s)

    def test_chains(self):
        s = section(self.out, "Alias chains (2)")
        self.assertIn("`m:hop1 -> m:hop2 -> m:final` (point it at `m:final`)", s)
        self.assertIn("`m:to_missing_chain -> m:hop_missing -> m:nowhere`", s)
        self.assertNotIn("m:fine", s)

    def test_missing(self):
        s = section(self.out, "Alias targets that do not exist (3)")
        self.assertIn("`m:hop_missing` -> `m:nowhere`", s)
        self.assertIn("`m:dangling` -> `m:nowhere2`", s)
        self.assertIn("`m:to_missing_chain` -> `m:nowhere` (via `m:hop_missing`)", s)
        self.assertNotIn("m:hop1", s)

    def test_shadowed(self):
        self.assertIn("`m:still_here` -> `m:final`", section(self.out, "Old name still registered (1)"))

    def test_air_and_empty(self):
        s = section(self.out, "Aliases to air / empty name (2)")
        self.assertIn("`m:to_air` -> `air`", s)
        self.assertIn("`m:to_empty` -> (empty name)", s)
        self.assertNotIn("CraftItem", self.out)

    def test_force(self):
        s = section(self.out, "register_alias_force uses (1)")
        self.assertIn("mods/m_b/init.lua:2", s)
        self.assertNotIn("in_comment", s)

    def test_force_ignores_docs(self):
        with tempfile.TemporaryDirectory() as d:
            os.mkdir(os.path.join(d, "mods"))
            for name in ("README.md", "init.lua"):
                with open(os.path.join(d, "mods", name), "w") as f:
                    f.write("register_alias_force\n")
            subprocess.run(["git", "init", "-q", d], check=True)
            subprocess.run(["git", "-C", d, "add", "-A"], check=True)
            self.assertEqual([h[0] for h in alias_lint.grep_force(d)[0]], ["mods/init.lua"])

    def test_force_skips_tool_fixtures(self):
        hits = [("mods/migrate/spec/x/init.lua", 1, "core.register_alias_force(a, b)"),
                ("mods/m/init.lua", 2, "core.register_alias_force(a, b)")]
        self.assertEqual([h[0] for h in alias_lint.real_force_uses(hits)], ["mods/m/init.lua"])

    def test_no_static_footer(self):
        self.assertNotIn("## Not checked", self.out)


class StaticModeTest(unittest.TestCase):
    def setUp(self):
        self.code, self.out = run("--game-repo", REPO)

    def test_exit(self):
        self.assertEqual(self.code, 1)

    def test_literals(self):
        self.assertIn("`m:a -> m:b -> m:c` (point it at `m:c`)", self.out)
        self.assertIn("`m:x -> m:y -> m:x`", self.out)
        self.assertIn("`m:gone` -> `air`", self.out)
        self.assertIn("`m:twice`: `m:one` (mods/m_a/init.lua:", self.out)
        self.assertIn("`m:real` -> `m:other` (alias mods/m_a/init.lua:", self.out)

    def test_quoting_and_multiline_parsed(self):
        self.assertIn("Aliases examined: 11.", self.out)

    def test_commented_ignored(self):
        self.assertNotIn("m:commented", self.out)
        self.assertNotIn("m:in_comment", self.out)

    def test_not_checked_notice(self):
        self.assertIn("Loop-registered and helper-registered targets were NOT checked", self.out)
        self.assertIn("non-literal arguments (1)", self.out)

    def test_clean_repo(self):
        code, out = run("--game-repo", os.path.join(HERE, "clean_repo"))
        self.assertEqual(code, 0)
        self.assertIn("Findings: 0.", out)


class InputTest(unittest.TestCase):
    def test_bad_dump(self):
        with self.assertRaises(SystemExit) as cm:
            run(os.path.join(REPO, "mods", "m_b", "init.lua"), "--game-repo", REPO)
        self.assertIn("alias_lint:", str(cm.exception))

    def test_no_mods_dir(self):
        with self.assertRaises(SystemExit) as cm:
            run("--game-repo", HERE)
        self.assertIn("no mods/", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
