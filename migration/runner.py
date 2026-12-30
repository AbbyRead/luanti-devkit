#!/usr/bin/env python3
"""Run devkit for a migration tool, and print results with the `migrate` line.

    runner.py [OPTIONS] GAME_DIR [PRISTINE_WORLD|-] [SUITE] [TIMEOUT]
    runner.py --parse RESULT.json|WORLD_DIR [--suite NAME] [--json]
    runner.py --env

The first form is devkit's headless/run.sh with DEVKIT_GAME_REPO (the game repo found
from here; DEVKIT_ROOT is set too) and LUANTI_BIN (the server in $LUANTI_ROOT/bin, else bin/luantiserver
above the mod), unless already set;
--env prints those as shell exports. --parse is devkit's
headless/parse_result.py plus the `migrate` summary line.
"""
import importlib.util
import os
import shlex
import signal
import subprocess
import sys

import devroot
import paths

ENTRY = os.path.join(devroot.DEVKIT, "devkit.py")
RUN_SH = os.path.join(devroot.DEVKIT, "headless", "run.sh")
PARSER = os.path.join(devroot.DEVKIT, "headless", "parse_result.py")


def _find_luanti(start):
    """The nearest bin/luantiserver above START."""
    d = os.path.realpath(start)
    while True:
        cand = os.path.join(d, "bin", "luantiserver")
        if os.access(cand, os.X_OK):
            return cand
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def runner_env(environ, game_repo):
    """The environment for run.sh: game repo and server binary."""
    env = dict(environ)
    # run.sh would search from its own folder, not ours.
    named = paths.env_game_repo(env) or game_repo
    if named:
        env.update(paths.game_repo_vars(named))
    if not env.get("LUANTI_BIN"):
        found = paths.luanti_server(env) or _find_luanti(devroot.mod_dir(game_repo))
        if found:
            env["LUANTI_BIN"] = found
    # devkit reads only one of the two; our scripts set the old name.
    old, new = env.get("MIGRATE_HEADLESS_CONF"), env.get("DEVKIT_HEADLESS_CONF")
    if old and new:
        env["DEVKIT_HEADLESS_CONF"] = new + "\n" + old
    return env


def _wait(cmd, env):
    """Run CMD as a child; let it handle interrupts and report its status."""
    proc = subprocess.Popen(cmd, env=env)
    previous = None
    try:
        previous = signal.signal(signal.SIGTERM, lambda *_: proc.terminate())
    except ValueError:  # not the main thread
        pass
    try:
        while True:
            try:
                code = proc.wait()
                break
            except KeyboardInterrupt:
                continue
    finally:
        if previous is not None:
            signal.signal(signal.SIGTERM, previous)
    return code if code >= 0 else 128 - code


def _start(cmd, env, replace):
    """REPLACE: become CMD (POSIX), keeping pid and signals."""
    sys.stdout.flush()
    sys.stderr.flush()
    if replace and os.name == "posix":
        os.execvpe(cmd[0], cmd, env)
    return _wait(cmd, env)


def run_sh(words):
    """Replace this process with devkit's headless/run.sh WORDS."""
    env = runner_env(os.environ, paths.find_game_repo())
    return _start(["bash", RUN_SH] + list(words), env, True)


def exports(environ, game_repo):
    """Shell lines that set what runner_env adds for run.sh."""
    env = runner_env(environ, game_repo)
    return "".join("export %s=%s\n" % (name, shlex.quote(env[name]))
                   for name in paths.GAME_REPO_ENVS + ("LUANTI_BIN",) if env.get(name))


def with_migrate(summary):
    """Wrap SUMMARY to add the `migrate` line before the log and error lines."""
    def wrapped(data):
        lines = summary(data).split("\n")
        migrate = data["results"].get("migrate")
        if migrate:
            at = next((i for i, ln in enumerate(lines) if ln.startswith(("log: ", "suite error: "))), len(lines))
            pairs = sorted(migrate.items())
            lines.insert(at, "migrate: %s" % ", ".join("%s=%s" % kv for kv in pairs if kv[0] != "line"))
        return "\n".join(lines)
    return wrapped


def parse(words):
    spec = importlib.util.spec_from_file_location("devkit_parse_result", PARSER)
    parser = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(parser)
    parser.summary = with_migrate(parser.summary)
    sys.argv = ["parse_result.py"] + list(words)
    parser.main()


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["--parse"]:
        parse(args[1:])
    elif args == ["--env"]:
        print(exports(os.environ, paths.find_game_repo()), end="")
    else:
        raise SystemExit(run_sh(args))
