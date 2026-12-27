"""Test helper: detect the host game, for tests that read its files.

The marker is one core mod, so inside that game a missing file still fails.
"""
import os
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
PRESENT = os.path.isfile(os.path.join(ROOT, "mods", "sbz_base", "init.lua"))
REASON = "needs the Skyblock Zero game files"
needs_host = unittest.skipUnless(PRESENT, REASON)
