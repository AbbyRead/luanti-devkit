"""Run: python3 tests/test_worlds.py (no engine, no devkit)."""

import io
import os
import sys
import tempfile
import unittest
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
sys.path.insert(0, os.path.join(TOOLS, "headless"))
import worlds  # noqa: E402


class SplitTest(unittest.TestCase):
    def test_every_result_is_a_world_or_named(self):
        data = {"results": [
            {"ref": "9", "outcome": "ok", "world": "/w/9"},
            {"ref": "10", "outcome": "unsupported", "world": "/w/10", "reason": "verify failed"},
            {"ref": "11", "outcome": "unsupported", "world": "", "reason": "build failed"},
            {"ref": "12", "outcome": "unbootable", "world": "", "reason": "no start"},
        ], "left": ["13"]}
        got, skipped, failed = worlds.split_results(data)
        self.assertEqual([w[0] for w in got], ["9", "10"])
        self.assertEqual(skipped, [("11", "build failed")])
        self.assertEqual([f[0] for f in failed], ["12", "13"])
        out = io.StringIO()
        self.assertEqual(worlds.report(got, skipped, failed, out), 2)
        for ref in ("11", "12", "13"):
            self.assertIn("no world: %s: " % ref, out.getvalue())

    def test_status(self):
        out = io.StringIO()
        self.assertEqual(worlds.report([("1", "/w")], [("2", "r")], [], out), 0)
        self.assertEqual(worlds.report([], [("2", "r")], [], out), 2)  # releases, but no world
        self.assertEqual(worlds.report([], [], [], out), 0)  # no releases


class FolderTest(unittest.TestCase):
    def test_saved_worlds_in_version_order_and_subset(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("2.1", "9", "2", "mine"):
                os.makedirs(os.path.join(tmp, name))
                open(os.path.join(tmp, name, "world.mt"), "w").close()
            with mock.patch.dict(os.environ, {}, clear=True):
                got = worlds.resolve("/nowhere", folder=tmp)[0]
                self.assertEqual([w[0] for w in got], ["2", "2.1", "9", "mine"])
                got, _, failed = worlds.resolve("/nowhere", refs="2,7", folder=tmp)
            self.assertEqual([w[0] for w in got], ["2"])
            self.assertEqual(failed[0][0], "7")


class TagsTest(unittest.TestCase):
    def test_no_release_tags_means_no_worlds_and_no_devkit(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(sys, "stderr", io.StringIO()):
            self.assertEqual(worlds.resolve(tmp), ([], [], []))

    def test_given_refs_run_devkit_fixture(self):
        def fake(cmd, **kwargs):
            self.assertTrue(os.path.isfile(cmd[1]), cmd[1])
            self.assertEqual(cmd[4], "fixture")
            with open(cmd[cmd.index("--json") + 1], "w") as f:
                f.write('{"results": [{"ref": "1", "outcome": "ok", "world": "/w/1"}]}')
            return mock.Mock(returncode=0)

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(worlds.subprocess, "run", fake), \
                mock.patch.object(worlds.runner, "runner_env", return_value={}):
            self.assertEqual(worlds.fixture_worlds(tmp, ["1"])[0], [("1", "/w/1")])


if __name__ == "__main__":
    unittest.main()
