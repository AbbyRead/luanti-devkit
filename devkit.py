#!/usr/bin/env python3
"""Front door for the devkit commands. Run from the game repo, or name it.

    devkit run REF SUITE [ARGS...]                   run a headless suite on any git ref
    devkit suites                                    list suites and the input each needs
    devkit fixture [--timeout SEC] [--out DIR] [--save] REF
    devkit play [--remove] REF                       add or remove a playable worktree
    devkit release ...                               make installed games and worlds
    devkit scan run|reopen|index|list ...            per-tag worlds scan

`devkit COMMAND --help` shows the options of one command.

The game repo (ROOT) is `--root DIR` (before COMMAND), else $DEVKIT_ROOT, else
the dir of $MIGRATE_PROJECT, else found upward from the current directory.
"""

import contextlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import devkit_fixture  # noqa: E402
import devkit_play  # noqa: E402
import devkit_release  # noqa: E402
import devkit_run  # noqa: E402
# Import after devkit_run: it puts headless/ first, which holds the live world_scan.
import world_scan  # noqa: E402
import paths  # noqa: E402

USAGE = "usage: " + "\n       ".join((
    "devkit [--root DIR] COMMAND ...",
    devkit_run.USAGE, devkit_run.SUITES_USAGE, devkit_fixture.USAGE,
    "devkit play [--remove] REF",
    devkit_release.USAGE,
    "devkit scan run|reopen|index|list [OPTIONS] [REF...]"))

COMMANDS = {
    "run": devkit_run.main,
    "suites": devkit_run.suites_main,
    "fixture": devkit_fixture.main,
    "play": devkit_play.main,
    "release": devkit_release.main,
    "scan": world_scan.main,
}


def split_root(words):
    """Return (ROOT or None, remaining words); ROOT comes from a leading --root."""
    if words[:1] == ["--root"]:
        if len(words) < 2 or not words[1]:
            raise ValueError("--root needs a directory")
        return words[1], words[2:]
    if words and words[0].startswith("--root="):
        if words[0] == "--root=":
            raise ValueError("--root needs a directory")
        return words[0][len("--root="):], words[1:]
    return None, words


@contextlib.contextmanager
def pinned_root(root):
    """Export ROOT so that child scripts use it, and drop another project's config."""
    saved = {key: os.environ.get(key) for key in (paths.ROOT_ENV, paths.ENV)}
    os.environ[paths.ROOT_ENV] = root
    config = saved[paths.ENV]
    if config and os.path.realpath(os.path.dirname(os.path.abspath(config))) != os.path.realpath(root):
        del os.environ[paths.ENV]
    try:
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def main(argv=None, root=None):
    """Dispatch ARGV to a command; return the exit code."""
    words = list(sys.argv[1:] if argv is None else argv)
    try:
        flag, words = split_root(words)
    except ValueError as e:
        print("devkit: %s\n%s" % (e, USAGE), file=sys.stderr)
        return devkit_run.EXIT["usage"]
    if words[:1] in (["-h"], ["--help"]):
        print(USAGE)
        return 0
    if not words or words[0] not in COMMANDS:
        print(USAGE, file=sys.stderr)
        return devkit_run.EXIT["usage"]
    named = flag or os.environ.get(paths.ROOT_ENV)
    if flag:
        root = flag
    if not named:
        return COMMANDS[words[0]](words[1:], root=paths.resolve_root(root))
    root = paths.resolve_root(root or named)
    if not os.path.exists(os.path.join(root, ".git")):
        print("devkit: ROOT is not a git repo: %s" % root, file=sys.stderr)
        return devkit_run.EXIT["usage"]
    with pinned_root(root):
        return COMMANDS[words[0]](words[1:], root=root)


def cli():
    """Run main() as a process: exit with its code, tolerate a closed pipe."""
    try:
        sys.exit(main())
    except BrokenPipeError:
        sys.stderr.close()
        sys.exit(0)


if __name__ == "__main__":
    cli()
