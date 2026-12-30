"""Guard: pristine worlds carry no injected copies (one source of truth)."""

import os
import subprocess
import sys
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INJECTED = ("suites_extra", "dump.lua", "node_grid.lua", "adapter.lua")


def project_path(key):
    # Fail on a broken lookup: a skip would hide it.
    out = subprocess.run(
        [sys.executable, os.path.join(os.path.dirname(TOOLS), "paths.py"), "--get", key],
        capture_output=True,
        text=True,
        check=True,
    )
    return out.stdout.strip()


class HeadlessWorldsTest(unittest.TestCase):
    def test_no_injected_copies_in_pristine_worlds(self):
        worlds = project_path("headless_worlds")
        if not worlds or not os.path.isdir(worlds):
            self.skipTest("project has no headless worlds")
        found = [
            os.path.join(w, name)
            for w in sorted(os.listdir(worlds))
            for name in INJECTED
            if os.path.lexists(os.path.join(worlds, w, name))
        ]
        self.assertEqual(found, [], "the runner injects these; do not keep copies")


if __name__ == "__main__":
    unittest.main()
