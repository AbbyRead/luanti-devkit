#!/usr/bin/env python3
"""dump_history.run_one never accepts a dump whose adapter dump_extra failed."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(HERE)
sys.path.insert(0, TOOLS_DIR)
sys.path.insert(0, os.path.join(TOOLS_DIR, "..", "..", "..", "util", "migration"))
import hostgame  # noqa: E402

if not hostgame.PRESENT:
    raise unittest.SkipTest(hostgame.REASON)  # dump_history is a project script
import dump_history  # noqa: E402


def fake_run(world_files, base):
    """Return a subprocess.run stand-in that writes world_files in a run dir under base."""

    def run(cmd, **kw):
        run_dir = tempfile.mkdtemp(prefix="dk5_run.", dir=base)
        world = os.path.join(run_dir, "world")
        os.makedirs(world)
        for name, data in world_files.items():
            with open(os.path.join(world, name), "w", encoding="utf-8") as f:
                json.dump(data, f)
        out = "run dir: %s\nexit status: 0\n" % run_dir
        return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")

    return run


def dump(extra_error=None):
    meta = {"label": "T"}
    if extra_error:
        meta["dump_extra_error"] = extra_error
    return {"meta": meta, "nodes": {"a:b": {}}}


class RunOneTest(unittest.TestCase):
    def run_one(self, files):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with mock.patch.object(dump_history.subprocess, "run", fake_run(files, tmp.name)):
            return dump_history.run_one("T", "/nowhere", "c" * 40, tmp.name)

    def test_clean_dump_is_stored(self):
        status, detail = self.run_one({"registry_T.json": dump(), "selftest_dump.json": {"ok": True}})
        self.assertEqual(status, "ok")
        self.assertIn("file", detail)

    def test_failed_suite_is_not_stored(self):
        files = {"registry_T.json": dump("boom"), "selftest_dump.json": {"ok": False}}
        status, detail = self.run_one(files)
        self.assertEqual(status, "suite failed")
        self.assertNotIn("file", detail)

    def test_extra_error_in_dump_blocks_storing_even_if_suite_says_ok(self):
        files = {"registry_T.json": dump("boom"), "selftest_dump.json": {"ok": True}}
        status, detail = self.run_one(files)
        self.assertEqual(status, "suite failed")
        self.assertNotIn("file", detail)
        self.assertEqual(detail["errors"], ["devkit: dump_extra: boom"])


if __name__ == "__main__":
    unittest.main()
