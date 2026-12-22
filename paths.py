"""Resolve project paths for the migration scripts (stdlib only).

Root: $DEVKIT_ROOT, else dir of $MIGRATE_PROJECT, else the nearest dir above START holding
migrate_project.json, else one holding mods/ and .git. Keys in the config are
paths relative to the root (or absolute); omitted keys use neutral defaults.
Optional files are never required to exist.
"""
import json
import os

TOOLS = os.path.dirname(os.path.abspath(__file__))
CONFIG_NAME = "migrate_project.json"
ENV = "MIGRATE_PROJECT"
ROOT_ENV = "DEVKIT_ROOT"

DEFAULTS = {
    "dumps": "migration/dumps",
    "reports": "migration/reports",
    "lbm_ledger": "migration/lbm_ledger.txt",
    "ignore": "migration/ignore.txt",
    "progress": "migration/PROGRESS.md",
    "mods_dir": "mods",
    "index_dir": "migration/index",
    "headless_worlds": "util_headless/worlds",
    "headless_suites": "util_headless/suites",
    "headless_adapter": "migration/headless/adapter.lua",
    "headless_conf": "util_headless/server.conf",
    "project_tests": "migration/tests",
    "baked_mod": "mods/legacy_content",
    "game_version_file": "migration/game_version.lua",
    "tools": TOOLS,
}
KEYS = tuple(DEFAULTS)
# Config keys that hold an object, not a path. `baked_glue` feeds `migrate bake`
# (bake.py validates it); it is not part of source_hash: re-bake after changing it.
OBJECT_KEYS = ("baked_glue",)


class Project:
    """Resolved paths: root, config (or None), plus one attribute per key.

    `baked_glue` is the config's object of that name ({} when absent).
    """

    def __init__(self, root, config=None, data=None):
        self.root = os.path.abspath(root)
        self.config = config
        for key in KEYS:
            val = (data or {}).get(key, DEFAULTS[key])
            setattr(self, key, os.path.normpath(os.path.join(self.root, val)))
        glue = (data or {}).get("baked_glue", {})
        if not isinstance(glue, dict):
            raise ValueError("baked_glue must be an object")
        self.baked_glue = dict(glue)

    def rel(self, path):
        """Path relative to the root, with forward slashes."""
        return os.path.relpath(path, self.root).replace(os.sep, "/")


def _walk_up(start):
    d = os.path.abspath(start)
    found_game = None
    while True:
        if os.path.isfile(os.path.join(d, CONFIG_NAME)):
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
    env = os.environ.get(ENV)
    if env:
        return os.path.dirname(os.path.abspath(env))
    for s in ([start] if start else [os.getcwd(), TOOLS]):
        r = _walk_up(s)
        if r:
            return r
    return None


def load(root=None, config=None):
    """Project for ROOT (default: found) and CONFIG (default: $MIGRATE_PROJECT or ROOT/migrate_project.json)."""
    config = config or os.environ.get(ENV)
    if config:
        config = os.path.abspath(config)
        root = root or os.path.dirname(config)
    root = root or find_root() or os.getcwd()
    if not config:
        cand = os.path.join(root, CONFIG_NAME)
        config = cand if os.path.isfile(cand) else None
    data = {}
    if config:
        with open(config, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("%s: expected a JSON object" % config)
        bad = sorted(set(data) - set(KEYS) - set(OBJECT_KEYS))
        if bad:
            raise ValueError("%s: unknown keys: %s" % (config, ", ".join(bad)))
    return Project(root, config, data)


def resolve_root(root=None):
    """ROOT as given, else the found repo root, else the current directory."""
    return os.path.abspath(root) if root else (find_root() or os.getcwd())


SPECIAL = ("root", "config")


def main(argv=None):
    """CLI: paths.py --get KEY [--rel] [--root DIR] [--start DIR]; print one path."""
    import argparse
    import sys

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
