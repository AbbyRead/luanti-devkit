#!/usr/bin/env python3
"""Put devkit's root on sys.path and locate the mod in a game.

    devroot.py [GAME]     print $MIGRATE_SRC, else the mod's folder in GAME
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEVKIT = os.path.dirname(HERE)
if DEVKIT not in sys.path:
    sys.path.append(DEVKIT)

import paths  # noqa: E402

# api_version values of the mod's runtime that devkit can bake for
SUPPORTED_API = (1,)


def mod_dir(game_repo=None):
    """The mod in the game at GAME_REPO: <mods_dir>/migrate."""
    return os.path.join(paths.load(game_repo=game_repo).mods_dir, "migrate")


def api_problem(game_repo=None):
    """Why devkit cannot work with the mod installed at GAME_REPO, or None."""
    folder = mod_dir(game_repo)
    want = ", ".join(str(v) for v in SUPPORTED_API)
    try:
        with open(os.path.join(folder, "api.lua"), encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return "no migrate mod at %s (cannot read api.lua); install migrate in the game first" % folder
    found = re.search(r"^[ \t]*M\.api_version[ \t]*=[ \t]*(\d+)[ \t]*(?:--.*)?$", text, re.M)
    if not found:
        return "migrate at %s declares no api_version; devkit supports %s" % (folder, want)
    if int(found.group(1)) not in SUPPORTED_API:
        return "migrate at %s has api_version %s, but devkit supports %s; update devkit or migrate" % (folder, found.group(1), want)
    return None


def mod_source(game_repo=None):
    """mod_dir(), or $MIGRATE_SRC for runs that build their own game."""
    given = os.environ.get("MIGRATE_SRC")
    return os.path.abspath(given) if given else mod_dir(game_repo)


if __name__ == "__main__":
    print(mod_source(sys.argv[1] if len(sys.argv) > 1 else None))
