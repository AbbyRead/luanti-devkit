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


class ReleaseDiscoveryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.dumps = os.path.join(self.root, "dumps")
        os.makedirs(self.dumps)

    def put(self, rel, *nodes):
        with open(os.path.join(self.dumps, rel), "w", encoding="utf-8") as f:
            json.dump({"nodes": {n: {} for n in nodes}}, f)

    def run_main(self, *tags):
        out = os.path.join(self.root, "names")
        with contextlib.redirect_stdout(io.StringIO()):
            fixture_names.main(list(tags) + ["--root", self.root, "--dumps", self.dumps, "--out-dir", out])
        return out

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
        self.put("full/registry_1.json", "mod:old")
        self.put("registry_HEAD.json")
        with self.assertRaises(SystemExit) as cm, contextlib.redirect_stderr(io.StringIO()) as err:
            self.run_main("1")
        self.assertEqual(cm.exception.code, 2)
        self.assertIn("old dump layout", err.getvalue())


if __name__ == "__main__":
    unittest.main()
