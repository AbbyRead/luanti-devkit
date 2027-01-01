#!/usr/bin/env python3
"""Front door for the devkit commands. Run from the game repo, or name it.

`devkit help` lists the commands. `devkit help COMMAND` and `devkit COMMAND --help`
show the options of one command; neither needs a valid GAME_REPO. `devkit help scan index`
works too. An unknown command is named on stderr and exits 64.

`--game-repo DIR` or `--game-repo=DIR` works anywhere before a `--`, for every command;
words after `--` are left alone. Giving it twice or empty is a usage error. The old
`--root` means the same.

The game repo (GAME_REPO) is `--game-repo DIR`, else $DEVKIT_GAME_REPO
(or the old $DEVKIT_ROOT), else the dir of $DEVKIT_PROJECT, else found upward from the current directory.
"""

import contextlib
import difflib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import devkit_engine  # noqa: E402
import devkit_fetch  # noqa: E402
import devkit_fixture  # noqa: E402
import devkit_installs  # noqa: E402
import devkit_release  # noqa: E402
import devkit_run  # noqa: E402
import devkit_screenshot  # noqa: E402
import devkit_sweep  # noqa: E402
import devkit_sync  # noqa: E402
# Import after devkit_run: it puts headless/, which holds world_scan, on sys.path.
import world_scan  # noqa: E402
import migration  # noqa: E402
import paths  # noqa: E402

SHORT_USAGE = "usage: devkit [--game-repo DIR] COMMAND ..."
HELP_FLAGS = ("-h", "--help")
GAME_REPO_FLAGS = ("--game-repo", "--root")
# One line per help topic, in the order shown.
DESCRIPTIONS = (
    ("run", "run a headless suite (default boot) on any git ref"),
    ("suites", "list the suites and the input each needs"),
    ("fixture", "build and verify a legacy-world fixture of a ref"),
    ("release", "make installed games and laid-out worlds of releases"),
    ("remove", "delete what release made"),
    ("update", "refresh the dev tools of release worlds"),
    ("screenshot", "photograph the node grid of refs (needs a Luanti client)"),
    ("scan", "build a world per ref, then reopen it"),
    ("scan index", "write a table of the scan records"),
    ("sweep", "boot and mapgen on every release tag, in one table"),
    ("fetch", "cache the submodule commits of refs (uses the network)"),
    ("engine", "fetch and build a Luanti tag or commit"),
    ("sync", "update GAME_REPO's submodules (may use the network)"),
    ("migration", "migration tools: dump, manifest, lint, check, verify, art"),
    ("help", "show this list, or the options of COMMAND"),
)
USAGE = """%s
       devkit help [COMMAND]

Commands:
%s

GAME_REPO (the game repo under test) is the first of:
  --game-repo DIR or --game-repo=DIR, anywhere before `--` (old name: --root)
  $DEVKIT_GAME_REPO (old name: $DEVKIT_ROOT)
  the folder of $DEVKIT_PROJECT
  a search upward from the current directory, then from the devkit folder
  the current directory

LUANTI_ROOT (not GAME_REPO) is your Luanti install or user data folder:
  its bin/ server is used when $LUANTI_BIN is unset
  `release` installs into it; `remove` deletes from it; `update` changes it
  --luanti-root DIR overrides it for those commands
  unset, `release` and `remove` use Luanti's own user folder

`devkit help COMMAND` or `devkit COMMAND --help` shows all options.""" % (
    SHORT_USAGE, "\n".join("  %-11s %s" % row for row in DESCRIPTIONS))

COMMANDS = {
    "run": devkit_run.main,
    "suites": devkit_run.suites_main,
    "fixture": devkit_fixture.main,
    "release": devkit_release.main,
    "remove": devkit_installs.remove_main,
    "update": devkit_installs.update_main,
    "screenshot": devkit_screenshot.main,
    "scan": world_scan.main,
    "sweep": devkit_sweep.main,
    "fetch": devkit_fetch.main,
    "engine": devkit_engine.main,
    "sync": devkit_sync.main,
    "migration": migration.main,
}


def split_game_repo(words):
    """Return (GAME_REPO or None, remaining words); take --game-repo/--root from anywhere before `--`.

    Raise ValueError when --game-repo is repeated or has no directory.
    """
    cut = words.index("--") if "--" in words else len(words)
    game_repo, rest = None, []
    before = iter(words[:cut])
    for word in before:
        name, equals, value = word.partition("=")
        if name not in GAME_REPO_FLAGS:
            rest.append(word)
            continue
        if not equals:
            value = next(before, "")
        # A second --game-repo in the value position is a repeat, not a directory.
        if game_repo is not None or (not equals and value.partition("=")[0] in GAME_REPO_FLAGS):
            raise ValueError("%s given more than once" % name)
        if not value:
            raise ValueError("%s needs a directory" % name)
        game_repo = value
    return game_repo, rest + words[cut:]


@contextlib.contextmanager
def pinned_game_repo(game_repo):
    """Export GAME_REPO so that child scripts use it, and drop another project's config."""
    saved = {key: os.environ.get(key) for key in paths.GAME_REPO_ENVS + (paths.ENV,)}
    os.environ.update(paths.game_repo_vars(game_repo))
    config = saved[paths.ENV]
    if config and os.path.realpath(os.path.dirname(os.path.abspath(config))) != os.path.realpath(game_repo):
        del os.environ[paths.ENV]
    try:
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def topic_length(words):
    """The number of words that name the command: `scan index` and the like take two."""
    two = words[:2] == ["scan", "index"] or (words[:1] == ["migration"] and words[1:2] != []
                                             and words[1] in migration.COMMANDS)
    return 2 if two else 1


def unknown_command(word):
    """Name the bad WORD on stderr; return the usage exit code."""
    close = difflib.get_close_matches(word, list(COMMANDS) + ["help"], 1)
    hint = "did you mean `devkit %s`?\n" % close[0] if close else ""
    print("devkit: unknown command: %s\n%s%s\nRun `devkit help` for the list of commands."
          % (word, hint, SHORT_USAGE), file=sys.stderr)
    return devkit_run.EXIT["usage"]


def command_help(words):
    """Run the help path of a command; it needs no GAME_REPO."""
    try:
        return COMMANDS[words[0]](words[1:], game_repo=None)
    except SystemExit as e:  # scan lets argparse exit
        return e.code


def help_main(topic):
    """`devkit help [COMMAND]`: print the list or one command's options."""
    if topic and topic[-1] in HELP_FLAGS:
        topic = topic[:-1]
    if topic in ([], ["help"]):
        print(USAGE)
        return 0
    if topic[0] not in COMMANDS:
        return unknown_command(topic[0])
    extra = topic[topic_length(topic):]
    if extra:
        print("devkit help: unexpected word: %s\nusage: devkit help [COMMAND]" % extra[0], file=sys.stderr)
        return devkit_run.EXIT["usage"]
    return command_help(topic + ["--help"])


def main(argv=None, game_repo=None):
    """Dispatch ARGV to a command; return the exit code."""
    words = list(sys.argv[1:] if argv is None else argv)
    try:
        flag, words = split_game_repo(words)
    except ValueError as e:
        print("devkit: %s\n%s" % (e, USAGE), file=sys.stderr)
        return devkit_run.EXIT["usage"]
    if words[:1] == ["help"]:
        return help_main(words[1:])
    if words and words[0] in HELP_FLAGS:
        print(USAGE)
        return 0
    if not words:
        print(USAGE, file=sys.stderr)
        return devkit_run.EXIT["usage"]
    if words[0] not in COMMANDS:
        return unknown_command(words[0])
    options = words[topic_length(words):]
    if len(options) == 1 and options[0] in HELP_FLAGS:
        return command_help(words)
    named = flag or paths.env_game_repo()
    if flag:
        game_repo = flag
    if not named:
        return COMMANDS[words[0]](words[1:], game_repo=paths.resolve_game_repo(game_repo))
    game_repo = paths.resolve_game_repo(game_repo or named)
    if not os.path.exists(os.path.join(game_repo, ".git")):
        print("devkit: GAME_REPO is not a git repo: %s" % game_repo, file=sys.stderr)
        return devkit_run.EXIT["usage"]
    with pinned_game_repo(game_repo):
        return COMMANDS[words[0]](words[1:], game_repo=game_repo)


def cli():
    """Run main() as a process: exit with its code, tolerate a closed pipe."""
    try:
        sys.exit(main())
    except BrokenPipeError:
        sys.stderr.close()
        sys.exit(0)


if __name__ == "__main__":
    cli()
