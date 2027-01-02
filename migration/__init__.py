"""Migration tools for a game: `devkit migration COMMAND`."""

import argparse
import sys
import textwrap

import paths
from devkit_run import EXIT

from . import art, census, check_cmd, dump, lint_cmd, manifest_cmd, survival, verify

USAGE = "devkit migration [--game-repo DIR] COMMAND ..."
# name: (entry point, one-line description)
COMMANDS = {
    "dump": (dump.main, "write <dumps>/registry_<REF>.json for each git ref"),
    "manifest": (manifest_cmd.main, "lint, inspect and edit manifests; index and ledger"),
    "lint": (lint_cmd.main, "static lints: aliases, leftovers, converters, compat, reports"),
    "check": (check_cmd.main, "every check in order, with the game's tests and specs"),
    "verify": (verify.main, "check the game on a real server: boot, load, probe, textures, minimal"),
    "survival": (survival.main, "report the status and reach of every registered name"),
    "art": (art.main, "find art that releases used and HEAD no longer has"),
    "census": (census.main, "report the nodes that hold a meta inventory"),
}

SURFACE = """\
  dump REF...
  manifest [--check | --status | --todo | --why NAME | --history | --diff OLD NEW |
            --add rename|swap|draft ... | --index [--check] | --bake [--dry-run] |
            --baked-check | --ledger check|write | --scaffold | --import MOD]
  lint [aliases|leftovers|converters|compat|reports]
  check [--strict] [--engine] [--keep-going]
  verify [boot|load|probe|textures|minimal]
  art [--dumps DIR] --out DIR
  survival [--stdout] [--no-hidden] [--out-dir DIR]
  census RESULT.json [--out-dir DIR]
  help [COMMAND]"""


def help_text():
    ap = argparse.ArgumentParser(
        prog="devkit migration", usage=USAGE, formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Migration tools for a game.\n\ncommand surface:\n%s\n\ncommands:\n%s\n\n"
                    "`devkit migration help COMMAND` shows the options of one command."
                    % (SURFACE, "\n".join("  %-9s %s" % (name, text) for name, (_, text) in COMMANDS.items())))
    ap.add_argument_group("game selection", textwrap.fill(paths.GAME_REPO_NOTE, 76, break_on_hyphens=False))
    return ap.format_help()


def main(argv, game_repo=None):
    """Dispatch ARGV to a migration command; return the exit code."""
    words = list(argv)
    if words and words[0] == "help":
        if len(words) == 1:
            words = ["--help"]
        elif len(words) == 2 and words[1] in COMMANDS:
            words = [words[1], "--help"]
        else:
            print("devkit migration help: unknown command: %s\nusage: %s" % (" ".join(words[1:]), USAGE), file=sys.stderr)
            return EXIT["usage"]
    if words and words[0] in ("-h", "--help"):
        print(help_text(), end="")
        return 0
    if words and words[0] in COMMANDS:
        return COMMANDS[words[0]][0](words[1:], game_repo=game_repo)
    what = "unknown command: %s" % words[0] if words else "missing COMMAND"
    print("devkit migration: %s\nusage: %s" % (what, USAGE), file=sys.stderr)
    return EXIT["usage"]
