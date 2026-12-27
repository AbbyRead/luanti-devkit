#!/usr/bin/env python3
"""Tests for history_coverage.py."""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import history_coverage  # noqa: E402


def write(meta, **sections):
    f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
    json.dump({"meta": meta, **sections}, f)
    f.close()
    return f.name


class RowTest(unittest.TestCase):
    def test_missing(self):
        self.assertEqual(history_coverage.row("7", None)[1], "missing")

    def test_old_schema(self):
        path = write({"label": "7"}, nodes={"a:b": {}})
        self.addCleanup(os.remove, path)
        self.assertEqual(history_coverage.row("7", path)[1:3], ["old schema", "1"])

    def test_ok_counts_names(self):
        path = write({"label": "7", "schema": 2}, nodes={"a:b": {}}, tools={"a:t": {}}, entities={"a:e": {}})
        self.addCleanup(os.remove, path)
        self.assertEqual(history_coverage.row("7", path), ["7", "ok", "3", ""])


if __name__ == "__main__":
    unittest.main()
