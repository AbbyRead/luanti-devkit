"""Tests for fixture_names.py release discovery (no engine)."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import fixture_names  # noqa: E402


class NamesCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.game_repo = tmp.name
        self.dumps = os.path.join(self.game_repo, "dumps")
        os.makedirs(self.dumps)

    def put(self, rel, *nodes):
        with open(os.path.join(self.dumps, rel), "w", encoding="utf-8") as f:
            label = rel[len("registry_"):-len(".json")]
            json.dump({"meta": {"label": label}, "nodes": {n: {} for n in nodes}}, f)

    def run_main(self, *tags):
        out = os.path.join(self.game_repo, "names")
        with contextlib.redirect_stdout(io.StringIO()):
            fixture_names.main(list(tags) + ["--game-repo", self.game_repo, "--dumps", self.dumps, "--out-dir", out])
        return out



class ReleaseDiscoveryTest(NamesCase):
    def test_default_tags_come_from_git(self):
        for rel in ("registry_3.json", "registry_1.json", "registry_60.2.3.json", "registry_9.json"):
            self.put(rel, "mod:old")
        self.put("registry_HEAD.json")
        git = (["1", "3", "48", "60.2.3"], ["dev"])  # 48 has no dump, 9 has no tag
        err = io.StringIO()
        with mock.patch.object(fixture_names.releases, "release_tags", return_value=git), \
                contextlib.redirect_stderr(err):
            out = self.run_main()
        self.assertEqual(sorted(os.listdir(out)), ["1.json", "3.json", "60.2.3.json"])
        self.assertIn("not version tags (ignored): dev", err.getvalue())
        self.assertIn("no dump, skipped: 48", err.getvalue())

    def test_old_full_folder_fails_loudly(self):
        os.makedirs(os.path.join(self.dumps, "full"))
        open(os.path.join(self.dumps, "full", "registry_1.json"), "w").close()
        self.put("registry_HEAD.json")
        with self.assertRaises(SystemExit) as cm, contextlib.redirect_stderr(io.StringIO()) as err:
            self.run_main("1")
        self.assertEqual(cm.exception.code, 2)
        self.assertIn("old dump layout", err.getvalue())


class ClassificationTest(NamesCase):
    """Statuses are the history classification."""

    MANIFEST = """return {
    schema = 2,
    migrations = {
        { swap = { "mod:dropped", "mod:dropped_ent" }, since = 1, gone = "test content", decided = "2026-01-01" },
    },
}
"""

    def put_dump(self, label, nodes=(), entities=(), aliases=None):
        with open(os.path.join(self.dumps, "registry_%s.json" % label), "w", encoding="utf-8") as f:
            json.dump({"meta": {"label": label}, "nodes": {n: {} for n in nodes},
                       "entities": {n: {} for n in entities}, "aliases": aliases or {}}, f)

    def names(self, *args):
        out = self.run_main("1", *args)
        with open(os.path.join(out, "1.json"), encoding="utf-8") as f:
            data = json.load(f)
        return {key: {x["name"]: (x["status"], x.get("target")) for x in data[key]}
                for key in ("items", "nodes", "entities")}

    def setUp(self):
        super().setUp()
        mod = os.path.join(self.game_repo, "mods", "mod")
        os.makedirs(mod)
        with open(os.path.join(mod, "migrations.lua"), "w", encoding="utf-8") as f:
            f.write(self.MANIFEST)
        old = ["mod:new", "mod:direct", "mod:dropped", "mod:chain", "mod:middle", "mod:loop", "mod:gone", "mod:empty"]
        self.put_dump("1", old, ["mod:dropped_ent", "mod:gone_ent"])
        self.put_dump("HEAD", ["mod:new"], aliases={
            "mod:direct": "mod:new", "mod:chain": "mod:middle", "mod:middle": "mod:new",
            "mod:loop": "mod:loop", "mod:empty": "",
        })

    def test_dropped_names_are_dropped(self):
        got = self.names()
        self.assertEqual(got["nodes"]["mod:dropped"], ("dropped", None))
        self.assertEqual(got["entities"]["mod:dropped_ent"], ("dropped", None))
        self.assertEqual(got["entities"]["mod:gone_ent"], ("UNCOVERED", None))
        self.assertEqual(self.names("--no-manifests")["nodes"]["mod:dropped"], ("UNCOVERED", None))

    def test_an_alias_chain_is_not_covered(self):
        got = self.names()["items"]
        self.assertEqual(got["mod:chain"], ("UNCOVERED", None))
        self.assertEqual(got["mod:loop"], ("UNCOVERED", None))
        self.assertEqual(got["mod:gone"], ("UNCOVERED", None))
        self.assertEqual(got["mod:middle"], ("alias", "mod:new"))
        self.assertEqual(got["mod:direct"], ("alias", "mod:new"))
        self.assertEqual(got["mod:empty"], ("alias", ""))
        self.assertNotIn("mod:new", got)


if __name__ == "__main__":
    unittest.main()
