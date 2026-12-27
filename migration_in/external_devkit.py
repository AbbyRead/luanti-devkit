"""Locate the external devkit and run `migrate devkit ...` in it (stdlib only).

devkit is found by the first of these that is set or present:
  1. $MIGRATE_DEVKIT (relative to the current directory)
  2. "devkit_dir" in migrate_project.json (relative to the project root)
  3. a `devkit` folder beside the migrate checkout
  4. a `devkit` folder beside the project root
A setting (1, 2) that does not hold devkit.py is an error: it never falls through.
Scripts that need devkit call `--require NAME FILE...` first, naming the devkit
files they use: exit 2 and one message when devkit or a file is missing.
devkit.py alone picks the folder; an incomplete copy never falls through.

devkit runs in its own process. Both repos ship modules named paths and
repostamp, so importing it here would mix them.

As a script, this runs devkit's headless/run.sh with our hooks (see
headless/run.sh).
"""

import os
import signal
import subprocess
import sys

import paths

ENV = "MIGRATE_DEVKIT"
KEY = "devkit_dir"
ENTRY = "devkit.py"
# Files of devkit our scripts use.
RUNNER = "headless/run.sh"
PARSER = "headless/parse_result.py"
CHECKOUT = os.path.dirname(paths.TOOLS)
# devkit runs these after the game's adapter when it dumps.
EXTRA_ENV = "DEVKIT_DUMP_EXTRA"
DUMP_EXTRA = os.path.join(os.path.dirname(paths.TOOLS), "dump_migrate.lua")
# Our suites (boot_migrate, boot_ported, load_migrate, migrate_status, probe, retire_textures).
SUITES_ENV = "DEVKIT_SUITES_PATH"
SUITES = os.path.join(paths.TOOLS, "devkit_suites")
# (variable devkit reads, our entry in it)
HOOKS = ((EXTRA_ENV, DUMP_EXTRA), (SUITES_ENV, SUITES))
# Keys an older devkit does not look for in migration/headless/.
MOVED = ("headless_suites", "headless_conf", "headless_worlds")


class NotFound(Exception):
    pass


def _has_entry(d):
    return os.path.isfile(os.path.join(d, ENTRY))


def locate(project, environ=None):
    """Return devkit's directory for PROJECT; raise NotFound with advice."""
    environ = os.environ if environ is None else environ
    named = environ.get(ENV)
    if named:
        source, d = "$" + ENV, os.path.abspath(os.path.expanduser(named))
    elif project.devkit_dir:
        source, d = '"%s" in %s' % (KEY, project.config), project.devkit_dir
    else:
        tried = []
        for base in (os.path.dirname(CHECKOUT), os.path.dirname(project.root)):
            d = os.path.join(base, "devkit")
            if _has_entry(d):
                return d
            if d not in tried:
                tried.append(d)
        raise NotFound(
            "devkit not found. It is a separate, optional download, needed only for `migrate devkit`\n"
            "and the real-server scripts.\n"
            "Get it, then do one of:\n"
            "  set $%s to its folder\n"
            '  set "%s" in %s\n'
            "  put it in one of: %s" % (ENV, KEY, paths.CONFIG_NAME, ", ".join(tried)))
    if not _has_entry(d):
        raise NotFound("%s points to %s, which has no %s. Fix or unset it.\n"
                       "devkit is a separate, optional download: get it, then set $%s or \"%s\" to its folder."
                       % (source, d, ENTRY, ENV, KEY))
    return d


def require(name, *files):
    """Exit status for script NAME: 0 when devkit has FILES, else 2 after saying why."""
    try:
        devkit = locate(paths.load())
        missing = [f for f in files if not os.path.isfile(os.path.join(devkit, f))]
        if missing:
            raise NotFound("devkit in %s is incomplete, missing: %s\n"
                           "Restore it, or point $%s or \"%s\" at a complete copy."
                           % (devkit, ", ".join(missing), ENV, KEY))
    except NotFound as e:
        sys.stderr.write("%s: tool error: needs devkit.\n%s\n" % (name, e))
        return 2
    except (OSError, ValueError) as e:
        sys.stderr.write("%s: tool error: %s\n" % (name, e))
        return 2
    return 0


def _inner_root(words):
    """The --root among devkit's own WORDS (before `--`): value, "" if empty, else None."""
    head = words[:words.index("--")] if "--" in words else words
    for i, word in enumerate(head):
        if word == "--root":
            return head[i + 1] if i + 1 < len(head) else ""
        if word.startswith("--root="):
            return word[len("--root="):]
    return None


def _root_words(root, words):
    """The --root to hand devkit, so both tools act on the same game."""
    if _inner_root(words) is not None:
        return []
    if root:
        return ["--root", os.path.abspath(root)]
    if os.environ.get("DEVKIT_ROOT") or os.environ.get("DEVKIT_PROJECT"):
        return []
    # devkit searches from its own folder, not ours: name the game we found.
    found = paths.find_root()
    if found and os.path.exists(os.path.join(found, ".git")):
        return ["--root", found]
    return []


def _warn_moved(devkit, project):
    """An older devkit looks only in util_headless/ for these."""
    try:
        with open(os.path.join(devkit, "paths.py"), encoding="utf-8") as f:
            if "HEADLESS_BASES" in f.read():
                return
    except OSError:
        pass
    for key in MOVED:
        old = paths.DEFAULTS[key]
        if key not in project.keys_set and os.path.exists(os.path.join(project.root, old)):
            sys.stderr.write('migrate: warning: devkit does not look in %s by default; set "%s" in %s\n'
                             % (old, key, paths.CONFIG_NAME))


def _missing_hooks(devkit):
    """The hook variables this devkit's runner does not read."""
    try:
        with open(os.path.join(devkit, "headless", "run.sh"), encoding="utf-8") as f:
            text = f.read()
    except OSError:
        text = ""
    return [name for name, _ in HOOKS if name not in text]


def _warn_old(devkit, words):
    missing = _missing_hooks(devkit) if words[:1] in (["run"], ["suites"]) else []
    if missing:
        sys.stderr.write("migrate: warning: this devkit ignores %s, so migrate's suites and dump sections "
                         "(`migrate`, meta.baked) are missing; update devkit\n" % " and ".join(missing))


def hook_env(environ):
    """ENVIRON plus our suites and dump sections, after any the caller already set."""
    env = dict(environ)
    for name, mine in HOOKS:
        parts = [p for p in env.get(name, "").split(":") if p]
        env[name] = ":".join(parts if mine in parts else parts + [mine])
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


def _find_luanti(start):
    """The nearest bin/luantiserver above START, as when the runner lived here."""
    d = os.path.realpath(start)
    while True:
        cand = os.path.join(d, "bin", "luantiserver")
        if os.access(cand, os.X_OK):
            return cand
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def runner_env(environ, root):
    """The environment for devkit's run.sh: hooks, game ROOT and server binary."""
    env = hook_env(environ)
    # devkit would search from its own folder, not ours.
    if root and not env.get("DEVKIT_ROOT"):
        env["DEVKIT_ROOT"] = root
    if not env.get("LUANTI_BIN"):
        found = _find_luanti(paths.TOOLS)
        if found:
            env["LUANTI_BIN"] = found
    # devkit reads only one of the two; our scripts set the old name.
    old, new = env.get("MIGRATE_HEADLESS_CONF"), env.get("DEVKIT_HEADLESS_CONF")
    if old and new:
        env["DEVKIT_HEADLESS_CONF"] = new + "\n" + old
    return env


def run_sh(words):
    """Replace this process with devkit's headless/run.sh WORDS."""
    if require("run.sh", RUNNER):
        return 2
    project = paths.load()
    devkit = locate(project)
    _warn_moved(devkit, project)
    _warn_old(devkit, ["run"])
    env = runner_env(os.environ, paths.find_root())
    cmd = ["bash", os.path.join(devkit, RUNNER)] + list(words)
    sys.stdout.flush()
    sys.stderr.flush()
    if os.name == "posix":
        os.execvpe(cmd[0], cmd, env)
    return _wait(cmd, env)


def run(words, root=None, replace=False):
    """Run devkit with WORDS. REPLACE: become devkit (POSIX), keeping pid and signals."""
    inner = _inner_root(words)
    try:
        project = paths.load(root=paths.resolve_root(inner or root))
        entry = os.path.join(locate(project), ENTRY)
    except (NotFound, OSError, ValueError) as e:
        sys.stderr.write("migrate: %s\n" % e)
        return 2
    if words and words[0] != "help" and not {"-h", "--help"} & set(words):
        _warn_moved(os.path.dirname(entry), project)
        _warn_old(os.path.dirname(entry), words)
    cmd = [sys.executable, entry] + _root_words(root, words) + list(words)
    sys.stdout.flush()
    sys.stderr.flush()
    if replace and os.name == "posix":
        os.execve(cmd[0], cmd, hook_env(os.environ))
    return _wait(cmd, hook_env(os.environ))


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) >= 2 and args[0] == "--require":
        raise SystemExit(require(*args[1:]))
    raise SystemExit(run_sh(args))
