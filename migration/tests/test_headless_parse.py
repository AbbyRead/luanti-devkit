"""runner.py --parse: devkit's parser plus the `migrate` line."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

RUNNER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "runner.py")


class ParseTest(unittest.TestCase):
    def parse(self, ok):
        data = {"suite": "x", "ok": ok, "engine": "e", "errors": [],
                "results": {"migrate": {"errors": 0, "line": "long", "warnings": 1},
                            "log": {"error_count": 0, "warning_count": 0}}}
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "result.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f)
            return subprocess.run([sys.executable, RUNNER, "--parse", path], capture_output=True, text=True)

    def test_adds_migrate_line_before_the_log(self):
        res = self.parse(True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.splitlines()[-2:],
                         ["migrate: errors=0, warnings=1", "log: 0 errors, 0 warnings"])

    def test_keeps_the_status(self):
        self.assertEqual(self.parse(False).returncode, 1)


if __name__ == "__main__":
    unittest.main()
