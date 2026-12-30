"""Run: python3 migration/tests/test_leftover_names.py"""

import contextlib
import io
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import leftover_names  # noqa: E402

REPO = os.path.join(HERE, "leftover_repo")
NAMES = os.path.join(HERE, "leftover_names.txt")
DUMP = os.path.join(HERE, "leftover_dump.json")
IGNORE = os.path.join(HERE, "leftover_ignore.txt")


def run(*args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = leftover_names.main(list(args))
    return code, buf.getvalue()


def rows(out):
    """Return {(name, 'path:line'): kind} from the References table."""
    res = {}
    for line in out.split("## References", 1)[1].split("\n## ", 1)[0].splitlines():
        if line.startswith("| `"):
            c = [x.strip(" `") for x in line.strip("|").split(" | ")]
            res[(c[0], c[1])] = c[2]
    return res


class LeftoverTest(unittest.TestCase):
    def setUp(self):
        self.code, self.out = run(DUMP, NAMES, "--game-repo", REPO, "--ignore", IGNORE, "--show-compat")
        self.rows = rows(self.out)

    def kind(self, name, loc):
        return self.rows[(name, "mods/m_a/" + loc)]

    def test_exit_and_inputs(self):
        self.assertEqual(self.code, 1)
        self.assertIn("Names checked: 5 (2 alias keys skipped", self.out)

    def test_lua_kinds(self):
        k = self.kind
        self.assertEqual(k("m_a:old_item", "init.lua:4"), "alias call")
        self.assertEqual(k("m_a:old_item", "init.lua:27"), "entity registration")
        self.assertEqual(k("m_a:old_item", "init.lua:35"), "mod storage key")
        self.assertEqual(k("m_a:old_item", "init.lua:49"), "string literal")
        self.assertEqual(k("m_a:old_item", "init.lua:59"), "formspec")
        self.assertEqual(k("m_a:old_node", "init.lua:2"), "local assignment")
        self.assertEqual(k("m_a:old_node", "init.lua:8"), "recipe")
        self.assertEqual(k("m_a:old_tool", "init.lua:8"), "recipe")
        self.assertEqual(k("m_a:old_node", "init.lua:12"), "mapgen")
        self.assertEqual(k("m_a:old_tool", "init.lua:18"), "lbm")
        self.assertEqual(k("m_a:old_node", "init.lua:23"), "abm")
        self.assertEqual(k("m_a:old_tool", "init.lua:29"), "register helper call")
        self.assertEqual(k("m_a:old_node", "init.lua:34"), "name compare")
        self.assertEqual(k("m_a:old_node", "init.lua:37"), "registry lookup (alias not followed)")
        self.assertEqual(k("m_a:old_tool", "init.lua:38"), "table key")
        self.assertEqual(k("m_a:old_tool", "init.lua:39"), "meta value")
        self.assertEqual(k("m_a:old_tool", "init.lua:44"), "registration (still registered)")
        self.assertEqual(k("m_a:old_node", "init.lua:47"), "group")
        self.assertEqual(k("m_a:old_node", "init.lua:60"), "group")

    def test_comments_and_long_strings(self):
        k = self.kind
        self.assertEqual(k("m_a:old_node", "init.lua:52"), "comment")
        self.assertEqual(k("m_a:old_item", "init.lua:54"), "comment")
        self.assertEqual(k("m_a:old_tool", "init.lua:61"), "comment")
        self.assertEqual(k("m_a:old_item", "init.lua:57"), "string literal")

    def test_other_files(self):
        self.assertEqual(self.kind("m_a:old_node", "locale/m_a.tr:2"), "locale")
        self.assertEqual(self.kind("m_a:old_tool", "data.json:1"), "data")
        self.assertEqual(self.kind("m_a:old_node", "schems/s.mts:names"), "schematic (.mts)")

    def test_word_boundary_and_exclusions(self):
        # old_node_extra is a different name; util/migration is never scanned
        self.assertFalse([r for r in self.rows if r[1].startswith("util/")])
        self.assertNotIn(("m_a:old_node", "mods/m_a/init.lua:40"), self.rows)

    def test_ignore_rules(self):
        self.assertFalse([r for r in self.rows if r[0] == "m_a:ign_me"])
        self.assertFalse([r for r in self.rows if r[1].startswith("docs/NOTES.md")])
        self.assertIn("Ignored via ignore.txt: 3", self.out)
        self.assertIn("`m_a:unused`", self.out.split("## Names with no references", 1)[1])


class HiddenCompatTest(unittest.TestCase):
    def test_default_hides_compat(self):
        _, out = run(NAMES, "--game-repo", REPO, "--ignore", IGNORE)
        kinds = set(rows(out).values())
        for hidden in ("alias call", "lbm", "entity registration", "register helper call"):
            self.assertNotIn(hidden, kinds)
        self.assertIn("recipe", kinds)
        self.assertIn("Hidden compat", out)


class ContextAndMtsTest(unittest.TestCase):
    def test_context_column(self):
        _, out = run(NAMES, "--game-repo", REPO, "--ignore", IGNORE, "--context")
        self.assertIn("| Source |", out)
        self.assertIn('node.name == "m_a:old_node"', out)

    def test_mts_count(self):
        _, out = run(NAMES, "--game-repo", REPO, "--ignore", IGNORE, "--context")
        self.assertIn("2 nodes", out)

    def test_clean_repo(self):
        code, out = run(NAMES, "--game-repo", os.path.join(HERE, "clean_repo"), "--ignore", IGNORE)
        self.assertEqual(code, 0)
        self.assertIn("References: 0.", out)


class ModToolsTest(unittest.TestCase):
    def test_the_mods_tools_copy_is_not_scanned(self):
        with tempfile.TemporaryDirectory() as game_repo:
            names = os.path.join(game_repo, "migration", "names.txt")
            for path, text in ((names, "m:old\n"), (os.path.join(game_repo, "mods", "migrate", "tools", "x.lua"), 'x = "m:old"\n')):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
            self.assertIn("References: 0.", run(names, "--game-repo", game_repo)[1])


class BadInputTest(unittest.TestCase):
    def fails(self, *args):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as ctx:
            run(*args)
        self.assertEqual(ctx.exception.code, 2)
        self.assertTrue(err.getvalue().startswith("leftover_names: "))
        self.assertNotIn("Traceback", err.getvalue())

    def test_bad_dump(self):
        self.fails(os.path.join(HERE, "fixture_old.json"), "--game-repo", REPO)

    def test_unreadable_dump(self):
        self.fails(os.path.join(HERE, "nope.json"), "--game-repo", REPO)

    def test_missing_names_file(self):
        self.fails(os.path.join(HERE, "nope.txt"), "--game-repo", REPO)

    def test_missing_game_repo(self):
        self.fails(os.path.join(HERE, "leftover_names.txt"), "--game-repo", os.path.join(HERE, "nodir"))


if __name__ == "__main__":
    unittest.main()
