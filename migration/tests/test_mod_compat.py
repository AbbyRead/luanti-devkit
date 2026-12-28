"""The sample project file must load."""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import devroot  # noqa: E402
import paths  # noqa: E402


def read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return f.read()


class ModCompatTest(unittest.TestCase):
    def test_sample_project_keys_load(self):
        data = json.loads(read(devroot.DEVKIT, "docs", "migration", "project.example.json"))
        self.assertLessEqual(set(data), set(paths.KEYS + paths.OBJECT_KEYS + paths.IGNORED_KEYS))
        paths.Project(os.path.abspath(os.sep), data=data)


if __name__ == "__main__":
    unittest.main()
