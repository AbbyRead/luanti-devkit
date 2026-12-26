"""Resolve project paths for devkit (stdlib only).

Root: $DEVKIT_ROOT, else dir of $DEVKIT_PROJECT, else the nearest dir above START holding
devkit_project.json, else one holding mods/ and .git. The old names $MIGRATE_PROJECT and
migrate_project.json still work. Keys in the config are
paths relative to the root (or absolute); omitted keys use neutral defaults.
Optional files are never required to exist.
"""
import json
import os
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
CONFIG_NAME = "devkit_project.json"
# Accept the pre-devkit file name; the new one wins.
CONFIG_NAMES = (CONFIG_NAME, "migrate_project.json")
ENV = "DEVKIT_PROJECT"
ROOT_ENV = "DEVKIT_ROOT"

DEFAULTS = {
    "dumps": "migration/dumps",
    "reports": "migration/reports",
    "lbm_ledger": "migration/lbm_ledger.txt",
    "ignore": "migration/ignore.txt",
    "progress": "migration/PROGRESS.md",
    "mods_dir": "mods",
    "index_dir": "migration/index",
    "headless_worlds": "migration/headless/worlds",
    "headless_suites": "migration/headless/suites",
    "headless_adapter": "migration/headless/adapter.lua",
    "headless_conf": "migration/headless/server.conf",
    "project_tests": "migration/tests",
    "baked_mod": "mods/legacy_content",
    "game_version_file": "migration/game_version.lua",
    "tools": TOOLS,
}
KEYS = tuple(DEFAULTS)
# Config keys that hold an object, not a path. devkit ignores `baked_glue`; it and
# the migration keys above stay accepted so shared project files keep loading.
OBJECT_KEYS = ("baked_glue",)
# Accepted and ignored: tells other tools where devkit is installed.
IGNORED_KEYS = ("devkit_dir",)
# Config keys that hold plain text.
TEXT_KEYS = ("tag_format",)


# headless_* files left unset in the config come from the first of these folders
# that holds them; new ones go in the first folder that exists, else the last.
HEADLESS_BASES = ("util_headless", "migration/headless")
HEADLESS_ITEMS = {
    "headless_worlds": "worlds",
    "headless_suites": "suites",
    "headless_adapter": "adapter.lua",
    "headless_conf": "server.conf",
}
_warned = set()


def headless_default(root, key):
    """The default path of headless KEY, relative to ROOT."""
    item = HEADLESS_ITEMS[key]
    for base in HEADLESS_BASES:
        if os.path.exists(os.path.join(root, base, item)):
            return base + "/" + item
    for base in HEADLESS_BASES:
        if os.path.isdir(os.path.join(root, base)):
            return base + "/" + item
    return HEADLESS_BASES[-1] + "/" + item


def _warn_both(root, keys_set):
    """Say once per process which folder wins when a project has both."""
    if root in _warned or set(HEADLESS_ITEMS) <= set(keys_set):
        return
    if not all(os.path.isdir(os.path.join(root, b)) for b in HEADLESS_BASES):
        return
    _warned.add(root)
    used = ", ".join(headless_default(root, k) for k in HEADLESS_ITEMS if k not in keys_set)
    sys.stderr.write("warning: %s has both %s/ and %s/; using %s. Merge them or set the headless_* keys.\n"
                     % (root, HEADLESS_BASES[0], HEADLESS_BASES[1], used))


class Project:
    """Resolved paths: root, config (or None), plus one attribute per key.

    `baked_glue` is the config's object of that name ({} when absent).
    """

    def __init__(self, root, config=None, data=None):
        self.root = os.path.abspath(root)
        self.config = config
        for key in KEYS:
            val = (data or {}).get(key)
            if val is None:
                val = headless_default(self.root, key) if key in HEADLESS_ITEMS else DEFAULTS[key]
            setattr(self, key, os.path.normpath(os.path.join(self.root, val)))
        glue = (data or {}).get("baked_glue", {})
        if not isinstance(glue, dict):
            raise ValueError("baked_glue must be an object")
        self.baked_glue = dict(glue)
        self.tag_format = (data or {}).get("tag_format", "")
        if not isinstance(self.tag_format, str):
            raise ValueError("tag_format must be a string")

    def rel(self, path):
        """Path relative to the root, with forward slashes."""
        return os.path.relpath(path, self.root).replace(os.sep, "/")


def getenv(name, env=None):
    """$DEVKIT_<name>, else the legacy $MIGRATE_<name>; "" when neither is set."""
    env = os.environ if env is None else env
    return env.get("DEVKIT_" + name) or env.get("MIGRATE_" + name) or ""


def cache_dir(given=None, env=None):
    """devkit's cache outside any repo: GIVEN, $DEVKIT_CACHE, else ~/.cache/devkit."""
    env = os.environ if env is None else env
    base = given or env.get("DEVKIT_CACHE")
    if not base:
        base = os.path.join(env.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "devkit")
    return os.path.abspath(base)


def _config_in(d):
    for name in CONFIG_NAMES:
        path = os.path.join(d, name)
        if os.path.isfile(path):
            return path
    return None


def _walk_up(start):
    d = os.path.abspath(start)
    found_game = None
    while True:
        if _config_in(d):
            return d
        if found_game is None and os.path.isdir(os.path.join(d, "mods")) and os.path.exists(os.path.join(d, ".git")):
            found_game = d
        parent = os.path.dirname(d)
        if parent == d:
            return found_game
        d = parent


def find_root(start=None):
    """Repo root for START (default: cwd, then the tools dir); None if not found."""
    env = os.environ.get(ROOT_ENV)
    if env:
        return os.path.abspath(env)
    env = getenv("PROJECT")
    if env:
        return os.path.dirname(os.path.abspath(env))
    for s in ([start] if start else [os.getcwd(), TOOLS]):
        r = _walk_up(s)
        if r:
            return r
    return None


def load(root=None, config=None):
    """Project for ROOT (default: found) and CONFIG (default: $DEVKIT_PROJECT or ROOT/devkit_project.json)."""
    config = config or getenv("PROJECT")
    if config:
        config = os.path.abspath(config)
        root = root or os.path.dirname(config)
    root = root or find_root() or os.getcwd()
    if not config:
        config = _config_in(root)
    data = {}
    if config:
        with open(config, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("%s: expected a JSON object" % config)
        bad = sorted(set(data) - set(KEYS) - set(TEXT_KEYS) - set(OBJECT_KEYS) - set(IGNORED_KEYS))
        if bad:
            raise ValueError("%s: unknown keys: %s" % (config, ", ".join(bad)))
    project = Project(root, config, data)
    _warn_both(project.root, data)
    return project


def resolve_root(root=None):
    """ROOT as given, else the found repo root, else the current directory."""
    return os.path.abspath(root) if root else (find_root() or os.getcwd())


# Shared by the --help texts; devkit.py takes --root off before a command sees it.
ROOT_NOTE = ("--root DIR or --root=DIR picks the game repo (ROOT); it may go anywhere before `--`. "
             "Without it: $%s, else the folder of $%s, else a search upward from the current directory."
             % (ROOT_ENV, ENV))


SPECIAL = ("root", "config")


def main(argv=None):
    """CLI: paths.py --get KEY [--rel] [--root DIR] [--start DIR]; print one path."""
    import argparse

    ap = argparse.ArgumentParser(description="Print one resolved project path.")
    ap.add_argument("--get", required=True, metavar="KEY", help="one of: " + ", ".join(SPECIAL + KEYS))
    ap.add_argument("--rel", action="store_true", help="print relative to the root")
    ap.add_argument("--root", help="project root (default: found from --start, cwd or the tools dir)")
    ap.add_argument("--start", help="directory to search upward from (default: cwd)")
    args = ap.parse_args(argv)
    if args.get not in SPECIAL + KEYS:
        sys.stderr.write("paths.py: unknown key: %s\n" % args.get)
        return 2
    try:
        root = args.root or find_root(args.start)
        proj = load(root=root)
    except (OSError, ValueError) as e:
        sys.stderr.write("paths.py: %s\n" % e)
        return 2
    val = {"root": proj.root, "config": proj.config}.get(args.get)
    if val is None and args.get in KEYS:
        val = getattr(proj, args.get)
    if val is None:
        return 1
    print(proj.rel(val) if args.rel and args.get != "root" else val)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
