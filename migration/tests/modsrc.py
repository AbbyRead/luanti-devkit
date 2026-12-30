"""Test helper: the migrate checkout named by $MIGRATE_SRC, for tests that read mod files."""
import os
import shutil
import unittest

_GIVEN = os.environ.get("MIGRATE_SRC")
SRC = os.path.abspath(_GIVEN) if _GIVEN else None
# Stands in for SRC in module constants; nothing exists under it.
PATH = SRC or os.path.join(os.sep, "no-MIGRATE_SRC")
REASON = "set MIGRATE_SRC to a migrate checkout"
needs_mod = unittest.skipUnless(SRC, REASON)


# Enough of api.lua to pass the bake's version check.
API_STUB = "local M = {}\nM.api_version = 1\nreturn M\n"


def install_api(game_repo, text=API_STUB):
    """Put an api.lua into the mod folder of the game at GAME_REPO; return the folder."""
    dest = os.path.join(game_repo, "mods", "migrate")
    os.makedirs(dest, exist_ok=True)
    with open(os.path.join(dest, "api.lua"), "w", encoding="utf-8") as f:
        f.write(text)
    return dest


def install(game_repo):
    """Copy what a bake reads from the mod into the game at GAME_REPO."""
    if SRC:
        dest = install_api(game_repo)
        shutil.copy(os.path.join(SRC, "sweep.lua"), dest)
