"""headless/parse_result.py must fail loudly and read Lua's null-for-empty JSON."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(__file__), "..", "headless", "parse_result.py")


def run(*args):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True)


def write(world, **over):
    data = {"suite": "boot", "ok": True, "results": {}, "errors": None, "engine": "5.18.0"}
    data.update(over)
    with open(os.path.join(world, "selftest_boot.json"), "w") as f:
        json.dump(data, f)


class ParseResultTest(unittest.TestCase):
    def test_missing_file_exits_2(self):
        with tempfile.TemporaryDirectory() as world:
            res = run(world)
            self.assertEqual(res.returncode, 2)
            self.assertIn("PARSE FAILURE", res.stderr)

    def test_invalid_json_exits_2(self):
        with tempfile.TemporaryDirectory() as world:
            with open(os.path.join(world, "selftest_boot.json"), "w") as f:
                f.write("{nope")
            self.assertEqual(run(world).returncode, 2)

    def test_missing_keys_exits_2(self):
        with tempfile.TemporaryDirectory() as world:
            with open(os.path.join(world, "selftest_boot.json"), "w") as f:
                json.dump({"suite": "boot"}, f)
            self.assertEqual(run(world).returncode, 2)

    def test_ok_with_null_lists_exits_0(self):
        with tempfile.TemporaryDirectory() as world:
            write(world)
            self.assertEqual(run(world).returncode, 0)

    def test_not_ok_exits_1(self):
        with tempfile.TemporaryDirectory() as world:
            write(world, ok=False, errors=["timeout"])
            res = run(world)
            self.assertEqual(res.returncode, 1)
            self.assertIn("timeout", res.stdout)

    def test_null_results_ok(self):
        with tempfile.TemporaryDirectory() as world:
            write(world, ok=False, results=None)
            self.assertEqual(run(world).returncode, 1)


if __name__ == "__main__":
    unittest.main()
