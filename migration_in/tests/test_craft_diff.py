import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import craft_diff  # noqa: E402


class CraftDiffTest(unittest.TestCase):
    def test_same_crafts_any_order(self):
        a = {"type": "crushing", "output": "x 2", "items": ["m:a"]}
        b = {"type": "melting", "output": "y", "items": ["m:b"]}
        self.assertEqual(craft_diff.diff([a, b], [b, a]), ([], []))

    def test_reports_changes_and_duplicates(self):
        a = {"type": "crushing", "output": "x", "items": ["m:a"]}
        a2 = {"type": "crushing", "output": ["x", "y"], "items": ["m:a"]}
        self.assertEqual(craft_diff.diff([a], [a2]), ([a], [a2]))
        self.assertEqual(craft_diff.diff([a, a], [a]), ([a], []))

    def test_dict_key_order_is_irrelevant(self):
        a = {"type": "t", "output": "x"}
        b = {"output": "x", "type": "t"}
        self.assertEqual(craft_diff.diff([a], [b]), ([], []))


if __name__ == "__main__":
    unittest.main()
