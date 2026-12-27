"""Pull the project's own tests (project_tests in migrate_project.json) into this run."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402


def load_tests(loader, standard_tests, pattern):
    d = paths.load().project_tests
    if os.path.isdir(d):
        standard_tests.addTests(unittest.TestLoader().discover(d, pattern=pattern or "test_*.py", top_level_dir=d))
    return standard_tests
