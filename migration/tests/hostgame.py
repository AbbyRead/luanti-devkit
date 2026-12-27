"""Test helper: detect the host game, for tests that read its files.

The marker is one core mod, so inside that game a missing file still fails.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import devroot  # noqa: F401,E402
import paths  # noqa: E402

ROOT = paths.find_root() or HERE
PRESENT = os.path.isfile(os.path.join(ROOT, "mods", "sbz_base", "init.lua"))
REASON = "needs the Skyblock Zero game files"
needs_host = unittest.skipUnless(PRESENT, REASON)
