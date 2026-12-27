"""load_report.py takes its release tags from the run directories."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import load_report  # noqa: E402


class FindTagsTest(unittest.TestCase):
    def test_every_run_directory_in_release_order(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("3_on", "1_off", "2.1_on", "2_off", "49_on", "notes"):
                os.mkdir(os.path.join(d, name))
            open(os.path.join(d, "extras_off"), "w").close()
            self.assertEqual(load_report.find_tags(d), ["1", "2", "2.1", "3", "49"])

    def test_missing_directory_is_empty(self):
        self.assertEqual(load_report.find_tags(os.path.join(tempfile.gettempdir(), "no-such-dir-x")), [])


if __name__ == "__main__":
    unittest.main()
