"""Check a game on a real server: `devkit migration verify [MODE]`.

  boot [--ported] [GAME]   suites boot_migrate and migrate_status; with
                           --ported, boot_ported on a copy without the baked mod
  load [ARGS...]           headless/load.sh ARGS; without ARGS, extras then
                           replay of every release, each with the ported
                           manifests off and on
  probe [OPTIONS] [GAME]   headless/probe.sh (--bare, --refs A,B, --worlds DIR;
                           an OUT_DIR may follow GAME)
  textures [GAME]          suite retire_textures
  minimal [OUT_DIR]        headless/minimal.sh, the acceptance run on its own game

MODE defaults to boot and GAME to the game repo. LUANTI_BIN names the server,
else the server in $LUANTI_ROOT/bin, else bin/luantiserver above the mod.

Exit codes: 0 passed, 1 a check failed, 2 setup failed, 64 usage error.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile

import devkit_run as dr
import paths

HERE = os.path.dirname(os.path.abspath(__file__))
HEADLESS = os.path.join(HERE, "headless")
RUNNER = os.path.join(HERE, "runner.py")
RUN_SH = os.path.join(os.path.dirname(HERE), "headless", "run.sh")
USAGE = "devkit migration verify [--game-repo DIR] [boot|load|probe|textures|minimal] [ARGS...]"
MODES = ("boot", "load", "probe", "textures", "minimal")
TIMEOUT = "120"
LOAD_DEFAULT = (("extras", "off"), ("extras", "on"), ("replay", "off"), ("replay", "on"))


def _runner():
    """runner.py imports its neighbours as top-level modules."""
    if HERE not in sys.path:
        sys.path.append(HERE)
    import runner
    return runner


def worst(codes):
    """Setup failures (and anything unexpected) win over failed checks."""
    codes = [c for c in codes if c]
    return next((c for c in codes if c != 1), 1 if codes else 0)


def suite(game, name, env):
    """Run one suite with run.sh, print its result, return 0, 1 or 2."""
    res = subprocess.run(["bash", RUN_SH, game, "-", name, TIMEOUT], env=env, capture_output=True, text=True)
    found = re.search(r"^run dir: (.*)$", res.stdout, re.M)
    if res.returncode == 2 or not found:
        sys.stderr.write(res.stdout + res.stderr)
        return 2
    world = os.path.join(found.group(1), "world")
    print("== %s" % name, flush=True)
    code = subprocess.run([sys.executable, RUNNER, "--parse", world, "--suite", name]).returncode
    if code:
        print("run dir: %s" % found.group(1))
    else:
        shutil.rmtree(found.group(1), ignore_errors=True)
    return code


def boot(game, env, ported):
    if not ported:
        return worst([suite(game, "boot_migrate", env), suite(game, "migrate_status", env)])
    # A baked mod skips live manifests, so run on a copy without it.
    path = paths.load(game_repo=game).baked_mod
    baked = os.path.relpath(os.path.join(game, path), game) if path else None
    with tempfile.TemporaryDirectory(prefix="devkit_verify.") as tmp:
        copy = os.path.join(tmp, "game")
        shutil.copytree(game, copy, symlinks=True, ignore=shutil.ignore_patterns(".git"))
        if baked and not baked.startswith(".."):
            shutil.rmtree(os.path.join(copy, baked), ignore_errors=True)
        return suite(copy, "boot_ported", env)


def driver(name, words, env):
    return subprocess.run(["bash", os.path.join(HEADLESS, name)] + words, env=env).returncode


def split_probe(words):
    """Return probe.sh WORDS as (options, positionals)."""
    options, rest = [], list(words)
    while rest and rest[0].startswith("--"):
        take = 1 if rest[0] == "--bare" else 2
        options, rest = options + rest[:take], rest[take:]
    return options, rest


def usage(message):
    print("devkit migration verify: %s\nusage: %s" % (message, USAGE), file=sys.stderr)
    return dr.EXIT["usage"]


def main(argv, game_repo=None):
    """CLI entry; return the exit code."""
    words = list(argv)
    if words[:1] == ["--game-repo"] and len(words) > 1:
        game_repo, words = words[1], words[2:]
    if words and words[0] in ("-h", "--help"):
        print("usage: %s\n\n%s" % (USAGE, __doc__), end="")
        return 0
    mode = words.pop(0) if words else "boot"
    if mode not in MODES:
        return usage("unknown mode: %s" % mode)
    ported = mode == "boot" and "--ported" in words
    if ported:
        words.remove("--ported")
    if mode in ("boot", "textures") and (len(words) > 1 or words and words[0].startswith("-")):
        return usage("%s takes one GAME" % mode)
    if mode == "minimal" and len(words) > 1:
        return usage("minimal takes one OUT_DIR")

    game = None
    if mode in ("boot", "textures") and words:
        game = os.path.abspath(words[0])
    elif mode == "probe":
        options, rest = split_probe(words)
        if rest:
            game = os.path.abspath(rest[0])
    # The project found from here, else a named GAME; minimal brings its own game.
    game_repo = os.path.abspath(game_repo or paths.find_game_repo() or game or os.getcwd())
    env = _runner().runner_env(os.environ, game_repo)
    env.update(paths.game_repo_vars(game_repo))
    game = game or game_repo
    if mode != "minimal" and not os.path.isfile(os.path.join(game, "game.conf")):
        print("devkit migration verify: not a game dir (no game.conf): %s" % game, file=sys.stderr)
        return 2

    if mode == "boot":
        return boot(game, env, ported)
    if mode == "textures":
        return suite(game, "retire_textures", env)
    if mode == "minimal":
        return driver("minimal.sh", words, env)
    if mode == "probe":
        if not rest:
            words = options + [game_repo]
        return driver("probe.sh", words, env)
    if words:
        return driver("load.sh", words, env)
    codes = []
    for args in LOAD_DEFAULT:
        print("== load.sh %s" % " ".join(args), flush=True)
        codes.append(driver("load.sh", list(args), env))
    return worst(codes)
