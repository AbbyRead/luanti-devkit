"""`devkit help`, per-command --help and unknown commands.

Run: python3 tests/test_devkit_help.py
"""

import contextlib
import io
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import devkit  # noqa: E402
import paths  # noqa: E402

# Every option each help topic must describe, besides -h, --help and --game-repo.
OPTIONS = {
    "run": ("--timeout", "--out", "--keep-world", "--from-world", "--compat"),
    "suites": ("--all",),
    "fixture": ("--all-tags", "--timeout", "--cache", "--rebuild", "--jobs", "--budget", "--json",
                "--record"),
    "release": ("--luanti-root", "--all", "--layout", "--center", "--browser", "--no-freeze", "--light",
                "--timeout", "--mapgen", "--compat", "--game-only"),
    "remove": ("--luanti-root", "--all", "-n", "-y"),
    "update": ("--luanti-root", "--all", "--rebuild"),
    "screenshot": ("--all", "--luanti-root", "--client", "--out", "--size", "--sky", "--mapgen", "--compat"),
    "scan": ("--all", "--dry-run", "--no-reopen", "--out", "--timeout", "--budget", "--force", "--settle",
             "--scope"),
    "scan index": ("--out", "--file"),
    "sweep": ("--all", "--compat", "--budget", "--force", "--timeout", "--out"),
    "fetch": ("--all", "--jobs"),
    "sync": (),
    "migration": (),
    "engine": ("--repo", "--offline", "--refresh", "--no-build", "--rebuild", "--jobs", "--cmake"),
}


def call(argv):
    """Return (exit code, stdout, stderr) of devkit.main with a GAME_REPO that is no repo."""
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, {paths.GAME_REPO_ENV: "/nonexistent", "COLUMNS": "80"}), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = devkit.main(argv)
    return rc, out.getvalue(), err.getvalue()


class HelpTest(unittest.TestCase):
    def test_overview_describes_every_command_and_game_repo(self):
        rc, out, err = call(["help"])
        self.assertEqual((rc, err), (0, ""))
        for argv in (["--help"], ["-h"], ["help", "help"], ["help", "--help"]):
            self.assertEqual(call(argv), (0, out, ""), argv)
        for name, text in devkit.DESCRIPTIONS:
            self.assertIn("  %-11s %s\n" % (name, text), out)
        for text in ("--game-repo DIR", "$DEVKIT_GAME_REPO", "$DEVKIT_PROJECT"):
            self.assertIn(text, out)

    def test_every_command_is_listed_and_covered(self):
        listed = {name for name, _ in devkit.DESCRIPTIONS}
        self.assertEqual(listed, set(devkit.COMMANDS) | {"scan index", "help"})
        self.assertEqual(set(OPTIONS), listed - {"help"})

    def test_command_help_describes_its_options(self):
        for topic, options in OPTIONS.items():
            words = topic.split()
            rc, out, err = call(["help"] + words)
            self.assertEqual((rc, err), (0, ""), topic)
            self.assertIn("usage: devkit %s [--game-repo DIR]" % topic, out)
            for flag in ("-h", "--help"):
                self.assertEqual(call(words + [flag]), (0, out, ""), topic)
            # Look below the description, so the usage line alone does not count.
            listing = out.split("options:\n", 1)[1]
            for option in options:
                self.assertRegex(listing, r"(?m)^  %s\b" % option, topic)
            self.assertIn("game selection:\n", listing)
            self.assertIn("--game-repo=DIR", listing)

    def test_migration_dump_help(self):
        rc, out, err = call(["help", "migration", "dump"])
        self.assertEqual((rc, err), (0, ""))
        self.assertIn("usage: devkit migration dump [--game-repo DIR]", out)
        listing = out.split("options:\n", 1)[1]
        for option in ("--timeout", "--compat", "--out"):
            self.assertRegex(listing, r"(?m)^  %s\b" % option)
        self.assertIn("game selection:\n", listing)
        for flag in ("-h", "--help"):
            self.assertEqual(call(["migration", "dump", flag]), (0, out, ""), flag)

    def test_migration_survival_help(self):
        rc, out, err = call(["help", "migration", "survival"])
        self.assertEqual((rc, err), (0, ""))
        listing = out.split("options:\n", 1)[1]
        for option in ("--dumps", "--out-dir", "--stdout", "--no-hidden"):
            self.assertRegex(listing, r"(?m)^  %s\b" % option)
        self.assertIn("game selection:\n", listing)

    def test_migration_art_help(self):
        rc, out, err = call(["help", "migration", "art"])
        self.assertEqual((rc, err), (0, ""))
        listing = out.split("options:\n", 1)[1]
        for option in ("--out", "--dumps"):
            self.assertRegex(listing, r"(?m)^  %s\b" % option)
        self.assertIn("game selection:\n", listing)
        self.assertEqual(call(["migration", "art", "--help"]), (0, out, ""))

    def test_unknown_command_is_named(self):
        for argv, word in ((["frob"], "frob"), (["frob", "--help"], "frob"),
                           (["help", "frob"], "frob"), (["--frob"], "--frob")):
            rc, out, err = call(argv)
            self.assertEqual((rc, out), (64, ""), argv)
            self.assertIn("devkit: unknown command: %s\n" % word, err)

    def test_extra_word_after_help_is_a_usage_error(self):
        for argv in (["help", "run", "x"], ["help", "scan", "bogus"], ["help", "scan", "index", "x"],
                     ["help", "migration", "bogus"], ["help", "migration", "dump", "x"]):
            rc, out, err = call(argv)
            self.assertEqual((rc, out), (64, ""), argv)
            self.assertIn("unexpected word: %s\n" % argv[-1], err)


if __name__ == "__main__":
    unittest.main()
