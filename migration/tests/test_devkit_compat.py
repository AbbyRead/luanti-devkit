"""Files kept in both repos must not drift. Skipped when devkit is not found."""

import json
import os
import re
import sys
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MOD = os.path.dirname(TOOLS)
sys.path.insert(0, TOOLS)
import external_devkit as ed  # noqa: E402
import paths  # noqa: E402

SAMPLE = os.path.join(MOD, "docs", "migrate_project.example.json")


def read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return f.read()


def code(text):
    """Lua lines without blank and whole-line comments."""
    return [ln for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("--")]


# devkit carries what dump_migrate.lua adds here as a built-in section.
SECTION = re.compile(r"^-- BEGIN migrate section.*?^-- END migrate section\n", re.M | re.S)


class SharedFilesTest(unittest.TestCase):
    def setUp(self):
        try:
            self.devkit = ed.locate(paths.load())
        except (ed.NotFound, OSError, ValueError) as e:
            self.skipTest(str(e).splitlines()[0])

    def test_dump_lua_differs_only_in_default_extras(self):
        mine = code(read(MOD, "dump.lua"))
        start = mine.index("local extras = opts.extras")
        end = mine.index("end", start)
        mine[start:end + 1] = ["local extras = opts.extras or {}"]
        theirs = code(SECTION.sub("", read(self.devkit, "dump.lua")))
        self.assertEqual(mine, [ln for ln in theirs if ln.strip() != "run_extra(builtin)"])

    def test_repostamp_is_identical(self):
        self.assertEqual(read(TOOLS, "repostamp.py"), read(self.devkit, "repostamp.py"))


class SampleProjectTest(unittest.TestCase):
    def test_sample_keys_and_devkit_location(self):
        data = json.loads(read(SAMPLE))
        self.assertLessEqual(set(data), set(paths.KEYS + paths.OPTIONAL_KEYS + paths.OBJECT_KEYS))
        root = os.path.abspath(os.path.join(os.sep, "games", "g"))
        project = paths.Project(root, data=data)
        self.assertEqual(project.devkit_dir, os.path.join(os.path.dirname(root), "devkit"))


if __name__ == "__main__":
    unittest.main()
