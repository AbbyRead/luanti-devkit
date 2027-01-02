"""Resolve project paths for devkit (stdlib only).

Game repo: $DEVKIT_GAME_REPO (or the old $DEVKIT_ROOT), else dir of $DEVKIT_PROJECT, else the nearest dir above START holding
devkit_project.json, else one holding mods/ and .git. The old names $MIGRATE_PROJECT and
migrate_project.json still work. Keys in the config are
paths relative to the game repo (or absolute); omitted keys use neutral defaults.
Optional files are never required to exist.

devkit's games/<name>/ (<name> from GAME_REPO's game.conf) is an overlay laid out like
a game repo. It gives defaults; the game repo's config keys and headless files win.
"""
import json
import os
import re
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
GAMES = os.path.join(TOOLS, "games")
CONFIG_NAME = "devkit_project.json"
# Accept the pre-devkit file name; the new one wins.
CONFIG_NAMES = (CONFIG_NAME, "migrate_project.json")
ENV = "DEVKIT_PROJECT"
GAME_REPO_ENV = "DEVKIT_GAME_REPO"
# Accept the old name; the new one wins.
LEGACY_GAME_REPO_ENV = "DEVKIT_ROOT"
GAME_REPO_ENVS = (GAME_REPO_ENV, LEGACY_GAME_REPO_ENV)
# Luanti's install or user data folder; unrelated to GAME_REPO, the game repo.
LUANTI_ENV = "LUANTI_ROOT"
# Luanti's own user folder overrides, in its order of preference.
LUANTI_USER_ENVS = ("LUANTI_USER_PATH", "MINETEST_USER_PATH")
SERVER_NAMES = ("luantiserver", "minetestserver")

DEFAULTS = {
    "dumps": "migration/dumps",
    "reports": "migration/reports",
    "lbm_ledger": "migration/lbm_ledger.txt",
    "ignore": "migration/ignore.txt",
    "census": "migration/census.json",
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
# Config keys that hold an object, not a path. `survival` configures that
# report. devkit ignores `baked_glue`; it and
# the migration keys above stay accepted so shared project files keep loading.
OBJECT_KEYS = ("baked_glue", "survival")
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


def headless_default(game_repo, key):
    """The default path of headless KEY, relative to GAME_REPO."""
    item = HEADLESS_ITEMS[key]
    for base in HEADLESS_BASES:
        if os.path.exists(os.path.join(game_repo, base, item)):
            return base + "/" + item
    for base in HEADLESS_BASES:
        if os.path.isdir(os.path.join(game_repo, base)):
            return base + "/" + item
    return HEADLESS_BASES[-1] + "/" + item


def _warn_both(game_repo, keys_set):
    """Say once per process which folder wins when a project has both."""
    if game_repo in _warned or set(HEADLESS_ITEMS) <= set(keys_set):
        return
    if not all(os.path.isdir(os.path.join(game_repo, b)) for b in HEADLESS_BASES):
        return
    _warned.add(game_repo)
    used = ", ".join(headless_default(game_repo, k) for k in HEADLESS_ITEMS if k not in keys_set)
    sys.stderr.write("warning: %s has both %s/ and %s/; using %s. Merge them or set the headless_* keys.\n"
                     % (game_repo, HEADLESS_BASES[0], HEADLESS_BASES[1], used))


def conf_value(text, key):
    """Return the value of `key = value` in conf TEXT, or an empty string."""
    found = re.search(r"^[ \t]*%s[ \t]*=[ \t]*(.*?)[ \t]*$" % re.escape(key), text, re.M)
    return found.group(1) if found else ""


def overlay_dir(game_repo):
    """devkit's games/ folder for the game at GAME_REPO, or None."""
    try:
        with open(os.path.join(game_repo, "game.conf"), encoding="utf-8", errors="replace") as f:
            conf = f.read()
    except OSError:
        return None
    name = conf_value(conf, "name") or os.path.basename(os.path.abspath(game_repo))
    if not re.match(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*\Z", name):
        return None
    path = os.path.join(GAMES, name)
    return path if os.path.isdir(path) else None


def _overlay_headless(overlay, game_repo, data):
    """{key: path} of the headless files OVERLAY has; its config keys are relative to it."""
    found = {}
    for key in HEADLESS_ITEMS:
        val = data.get(key)
        path = os.path.normpath(os.path.join(overlay, headless_default(overlay, key) if val is None else val))
        # Drop a path the game's own config already points at.
        if os.path.exists(path) and os.path.realpath(path) != os.path.realpath(game_repo[key]):
            found[key] = path
    return found


class Project:
    """Resolved paths: game_repo, config (or None), plus one attribute per key.

    `baked_glue` is the config's object of that name ({} when absent). The
    headless_* attributes are the game's own paths, where new files go; readers
    use layers(), which adds the OVERLAY's.
    """

    def __init__(self, game_repo, config=None, data=None, overlay=None, overlay_data=None):
        self.game_repo = os.path.abspath(game_repo)
        self.config = config
        self.overlay = overlay
        # Headless paths stay per layer; every other key is merged, game value wins.
        merged = {k: v for k, v in (overlay_data or {}).items() if k not in HEADLESS_ITEMS}
        merged.update((k, v) for k, v in (data or {}).items() if v is not None)
        data = merged
        for key in KEYS:
            val = data.get(key)
            if val is None:
                val = headless_default(self.game_repo, key) if key in HEADLESS_ITEMS else DEFAULTS[key]
            setattr(self, key, os.path.normpath(os.path.join(self.game_repo, val)))
        glue = data.get("baked_glue", {})
        if not isinstance(glue, dict):
            raise ValueError("baked_glue must be an object")
        self.baked_glue = dict(glue)
        self.survival = data.get("survival", {})
        self.tag_format = data.get("tag_format", "")
        if not isinstance(self.tag_format, str):
            raise ValueError("tag_format must be a string")
        self.overlay_headless = {}
        if overlay:
            own = {k: getattr(self, k) for k in HEADLESS_ITEMS}
            self.overlay_headless = _overlay_headless(overlay, own, overlay_data or {})

    @property
    def root(self):
        """Read-only alias of game_repo, for game scripts that still use it."""
        return self.game_repo

    def layers(self, key):
        """Paths of headless KEY, lowest priority first: the overlay's, then the game's."""
        base = self.overlay_headless.get(key)
        return ([base] if base else []) + [getattr(self, key)]

    def rel(self, path):
        """Path relative to the game repo, with forward slashes."""
        return os.path.relpath(path, self.game_repo).replace(os.sep, "/")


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


def _expand(path, env):
    """PATH made absolute, with a leading ~ taken from ENV's HOME."""
    if path == "~" or path.startswith("~/"):
        path = (env.get("HOME") or os.path.expanduser("~")) + path[1:]
    return os.path.abspath(os.path.expanduser(path))


def explicit_luanti_root(env=None):
    """$LUANTI_ROOT made absolute, or None when unset or empty."""
    env = os.environ if env is None else env
    value = env.get(LUANTI_ENV)
    return _expand(value, env) if value else None


def _user_folders(env, platform):
    """Where a Luanti that is not run-in-place may keep its data, best first.

    The first is the one Luanti's source uses. The rest only count when they
    already hold data.
    """
    home = env.get("HOME") or os.path.expanduser("~")
    if platform == "darwin":
        base = os.path.join(home, "Library", "Application Support")
        return [os.path.join(base, n) for n in ("minetest", "luanti")]
    if platform == "win32":
        base = env.get("APPDATA") or os.path.join(home, "AppData", "Roaming")
        return [os.path.join(base, n) for n in ("Minetest", "Luanti")]
    data = env.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share")
    flatpaks = [os.path.join(home, ".var", "app", app, ".minetest")
                for app in ("org.luanti.luanti", "net.minetest.Minetest")]
    return ([os.path.join(home, ".minetest")] + flatpaks
            + [os.path.join(data, "luanti"), os.path.join(home, ".luanti")])


def luanti_root(env=None, platform=None):
    """Luanti's data folder (holds games/ and worlds/); it may not exist yet.

    $LUANTI_ROOT, else $LUANTI_USER_PATH, else $MINETEST_USER_PATH, else the first
    of this OS's folders that holds games/ or worlds/, else Luanti's default.
    """
    env = os.environ if env is None else env
    for name in (LUANTI_ENV,) + LUANTI_USER_ENVS:
        if env.get(name):
            return _expand(env[name], env)
    folders = _user_folders(env, platform or sys.platform)
    for folder in folders:
        if any(os.path.isdir(os.path.join(folder, sub)) for sub in ("games", "worlds")):
            return os.path.abspath(folder)
    return os.path.abspath(folders[0])


def luanti_server(env=None):
    """The server in $LUANTI_ROOT/bin, or None. A guessed folder is never searched."""
    root = explicit_luanti_root(env)
    for name in SERVER_NAMES if root else ():
        path = os.path.join(root, "bin", name)
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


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


def env_game_repo(env=None):
    """$DEVKIT_GAME_REPO, else the old $DEVKIT_ROOT; "" when neither is set."""
    env = os.environ if env is None else env
    return env.get(GAME_REPO_ENV) or env.get(LEGACY_GAME_REPO_ENV) or ""


def game_repo_vars(path):
    """The variables that name the game repo PATH to child processes, old name included."""
    return {name: path for name in GAME_REPO_ENVS}


def find_game_repo(start=None):
    """Game repo for START (default: cwd, then the tools dir); None if not found."""
    env = env_game_repo()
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


def _read_config(path):
    """The checked object in config PATH; {} for None."""
    if not path:
        return {}
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("%s: expected a JSON object" % path)
    bad = sorted(set(data) - set(KEYS) - set(TEXT_KEYS) - set(OBJECT_KEYS) - set(IGNORED_KEYS))
    if bad:
        raise ValueError("%s: unknown keys: %s" % (path, ", ".join(bad)))
    return data


def load(game_repo=None, config=None):
    """Project for GAME_REPO (default: found) and CONFIG (default: $DEVKIT_PROJECT or GAME_REPO/devkit_project.json)."""
    config = config or getenv("PROJECT")
    if config:
        config = os.path.abspath(config)
        game_repo = game_repo or os.path.dirname(config)
    game_repo = game_repo or find_game_repo() or os.getcwd()
    if not config:
        config = _config_in(game_repo)
    data = _read_config(config)
    overlay = overlay_dir(game_repo)
    overlay_data = _read_config(_config_in(overlay)) if overlay else {}
    project = Project(game_repo, config, data, overlay, overlay_data)
    _warn_both(project.game_repo, data)
    return project


def resolve_game_repo(game_repo=None):
    """GAME_REPO as given, else the found one, else the current directory."""
    return os.path.abspath(game_repo) if game_repo else (find_game_repo() or os.getcwd())


# Shared by the --help texts; devkit.py takes --game-repo off before a command sees it.
GAME_REPO_NOTE = ("--game-repo DIR or --game-repo=DIR (or --root) picks the game repo (GAME_REPO); it may go anywhere before `--`. "
             "Without it: $%s (or the old $%s), else the folder of $%s, else a search upward from the current directory."
             % (GAME_REPO_ENV, LEGACY_GAME_REPO_ENV, ENV))


SERVER_NOTE = ("$LUANTI_BIN names the server, else $%s/bin, else bin/ above the devkit, else PATH."
               % LUANTI_ENV)


SPECIAL = ("game_repo", "config")
# Old --get keys.
KEY_ALIASES = {"root": "game_repo"}


def main(argv=None):
    """CLI: paths.py --get KEY [--rel] | --layers KEY [--game-repo DIR] [--start DIR]
    | --luanti-root | --luanti-server."""
    import argparse

    ap = argparse.ArgumentParser(description="Print one resolved project path.")
    ask = ap.add_mutually_exclusive_group(required=True)
    ask.add_argument("--get", metavar="KEY", help="one of: " + ", ".join(SPECIAL + KEYS))
    ask.add_argument("--layers", metavar="KEY", choices=tuple(HEADLESS_ITEMS),
                     help="print the existing files of a headless_* KEY, one per line, devkit's games/ first")
    ask.add_argument("--luanti-root", action="store_true", help="print Luanti's data folder ($%s)" % LUANTI_ENV)
    ask.add_argument("--luanti-server", action="store_true", help="print the server in $%s/bin, if any" % LUANTI_ENV)
    ap.add_argument("--rel", action="store_true", help="print relative to the game repo")
    ap.add_argument("--game-repo", "--root", help="game repo (default: found from --start, cwd or the tools dir)")
    ap.add_argument("--start", help="directory to search upward from (default: cwd)")
    args = ap.parse_args(argv)
    # Neither needs a game GAME_REPO.
    if args.luanti_root or args.luanti_server:
        val = luanti_root() if args.luanti_root else luanti_server()
        if val:
            print(val)
        return 0 if val else 1
    args.get = KEY_ALIASES.get(args.get, args.get)
    if args.get and args.get not in SPECIAL + KEYS:
        sys.stderr.write("paths.py: unknown key: %s\n" % args.get)
        return 2
    try:
        game_repo = args.game_repo or find_game_repo(args.start)
        proj = load(game_repo=game_repo)
    except (OSError, ValueError) as e:
        sys.stderr.write("paths.py: %s\n" % e)
        return 2
    if args.layers:
        for path in proj.layers(args.layers):
            if os.path.exists(path):
                print(path)
        return 0
    val = {"game_repo": proj.game_repo, "config": proj.config}.get(args.get)
    if val is None and args.get in KEYS:
        val = getattr(proj, args.get)
    if val is None:
        return 1
    print(proj.rel(val) if args.rel and args.get != "game_repo" else val)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
