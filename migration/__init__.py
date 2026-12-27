"""Migration tools for a game: `devkit migration COMMAND`."""

import argparse
import sys
import textwrap

import paths
from devkit_run import EXIT

from . import dump

USAGE = "devkit migration [--root DIR] COMMAND ..."
# name: (entry point, one-line description)
COMMANDS = {
    "dump": (dump.main, "write <dumps>/registry_<REF>.json for each git ref"),
}


def help_text():
    ap = argparse.ArgumentParser(
        prog="devkit migration", usage=USAGE, formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Migration tools for a game.\n\ncommands:\n%s\n\n"
                    "`devkit help migration COMMAND` shows the options of one command."
                    % "\n".join("  %-8s %s" % (name, text) for name, (_, text) in COMMANDS.items()))
    ap.add_argument_group("game selection", textwrap.fill(paths.ROOT_NOTE, 76, break_on_hyphens=False))
    return ap.format_help()


def main(argv, root=None):
    """Dispatch ARGV to a migration command; return the exit code."""
    words = list(argv)
    if words and words[0] in ("-h", "--help"):
        print(help_text(), end="")
        return 0
    if words and words[0] in COMMANDS:
        return COMMANDS[words[0]][0](words[1:], root=root)
    what = "unknown command: %s" % words[0] if words else "missing COMMAND"
    print("devkit migration: %s\nusage: %s" % (what, USAGE), file=sys.stderr)
    return EXIT["usage"]
