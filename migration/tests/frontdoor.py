"""Test helper: run old `migrate COMMAND` words through `devkit migration`."""
import os
import subprocess
import sys

DEVKIT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ENTRY = os.path.join(DEVKIT, "devkit.py")
# The Lua specs need busted and the lints have their own tests.
CHECK = ["--keep-going", "--no-lua"]


def translate(words):
    """The words after `devkit.py` for `migrate` WORDS."""
    words = list(words)
    head = []
    while words and words[0] in ("--game-repo", "--dumps"):
        head, words = head + words[:2], words[2:]
    game_repo = head[:2] if head[:1] == ["--game-repo"] else []
    dumps = head[len(game_repo):]
    name, rest = words[0], words[1:]
    if name == "check":
        return game_repo + ["migration", "check"] + CHECK + dumps + rest
    mode = "--bake" if name == "bake" else "--" + name
    return game_repo + ["migration", "manifest"] + dumps + [mode] + rest


def command(*words):
    return [sys.executable, ENTRY] + translate(words)


if __name__ == "__main__":
    # devkit wants a git repo at a named root; TUTORIAL.md's sandbox is not one.
    if "--game-repo" in sys.argv:
        game_repo = sys.argv[sys.argv.index("--game-repo") + 1]
        subprocess.run(["git", "init", "-q", game_repo], check=True)
    os.execv(sys.executable, command(*sys.argv[1:]))
