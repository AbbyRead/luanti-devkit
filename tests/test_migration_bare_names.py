"""Names registered without a `mod:` prefix (`rat`) are reported like any other.

Run: python3 tests/test_migration_bare_names.py
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def node(mod):
    return {"modname": mod, "description": "", "groups": {}}


def dump(label, nodes, aliases):
    return {"meta": {"label": label, "commit": ""}, "nodes": nodes, "aliases": aliases}


class BareNames(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.repo = cls.tmp.name
        os.makedirs(os.path.join(cls.repo, "mods", "m"))
        dumps = os.path.join(cls.repo, "migration", "dumps")
        os.makedirs(dumps)
        # `stone` is an engine-era alias that no dump registers; `air` is builtin.
        old = dump("1", {"rat": node("m"), "firefly": node("m"), "m:a": node("m"), "air": node("*builtin*")},
                   {"stone": "m:a"})
        head = dump("HEAD", {"m:a": node("m"), "air": node("*builtin*")}, {"firefly": "m:a"})
        for data in (old, head):
            with open(os.path.join(dumps, "registry_%s.json" % data["meta"]["label"]), "w") as f:
                json.dump(data, f)
        for cmd in (["init", "-q"], ["add", "-A"],
                    ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "t"]):
            subprocess.run(["git", "-C", cls.repo] + cmd, check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_tool(self, *args):
        res = subprocess.run([sys.executable, os.path.join(TOOLS, "devkit.py"), "migration", *args,
                              "--game-repo", self.repo], capture_output=True, text=True)
        return res.returncode, res.stdout + res.stderr

    def test_survival(self):
        _, out = self.run_tool("survival", "--stdout")
        self.assertIn("`rat`", out)
        self.assertIn("`firefly`", out)
        self.assertNotIn("`stone`", out)
        self.assertNotIn("`air`", out)

    def test_history(self):
        rc, out = self.run_tool("manifest", "--history")
        self.assertEqual(rc, 1, out)
        self.assertIn("UNCOVERED 1,", out)
        self.assertIn("| `rat` |", out)
        self.assertNotIn("`stone`", out)

    def test_todo(self):
        _, out = self.run_tool("manifest", "--todo")
        self.assertIn("UNCOVERED: 1 names", out)
        self.assertIn("core.register_alias", out)

    def test_why(self):
        rc, out = self.run_tool("manifest", "--why", "rat")
        self.assertEqual(rc, 0, out)
        self.assertIn("rat", out)

    def test_dead_names(self):
        out = os.path.join(self.repo, "out")
        subprocess.run([sys.executable, os.path.join(TOOLS, "migration", "dead_names.py"), "--game-repo", self.repo,
                        "--dumps", os.path.join(self.repo, "migration", "dumps"), "--out-dir", out],
                       check=True, capture_output=True)
        with open(os.path.join(out, "dead_names.json")) as f:
            text = f.read()
        self.assertIn('"rat"', text)
        self.assertNotIn('"stone"', text)


if __name__ == "__main__":
    unittest.main()
