"""The parse_result.py shim: devkit's parser (faked here) plus the `migrate` line."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "headless", "parse_result.py")
FAKE = """import sys
def summary(data):
    return "suite: x\\nlog: 0 errors"
def main():
    print(summary({"results": {"migrate": {"errors": 0, "line": "long", "warnings": 1}}}))
    sys.exit(int(sys.argv[1]))
"""


def run(devkit, *args):
    env = dict(os.environ, MIGRATE_DEVKIT=devkit, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, env=env)


class ParseResultShimTest(unittest.TestCase):
    def test_adds_migrate_line_and_keeps_status(self):
        with tempfile.TemporaryDirectory() as devkit:
            os.makedirs(os.path.join(devkit, "headless"))
            for name, text in (("devkit.py", ""), ("headless/parse_result.py", FAKE)):
                with open(os.path.join(devkit, name), "w") as f:
                    f.write(text)
            res = run(devkit, "1")
            self.assertEqual(res.returncode, 1, res.stderr)
            self.assertEqual(res.stdout.splitlines(), ["suite: x", "migrate: errors=0, warnings=1", "log: 0 errors"])

    def test_missing_devkit_is_a_tool_error(self):
        with tempfile.TemporaryDirectory() as empty:
            res = run(empty, "0")
            self.assertEqual(res.returncode, 2)
            self.assertIn("tool error", res.stderr)


if __name__ == "__main__":
    unittest.main()
