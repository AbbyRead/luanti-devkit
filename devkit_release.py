#!/usr/bin/env python3
"""Make installed games and laid-out worlds of releases: `devkit release`.

    devkit release [--game-repo DIR] [--luanti-root DIR] [--layout NAME] [--center X,Y,Z]
                   [--timeout SEC] [--browser] [--no-freeze] [--no-light] [--terrain] [NAMING] REF... | --all
    devkit release [--game-repo DIR] [--luanti-root DIR] --game-only [NAMING] REF... | --all

NAMING: [--no-pad] [--min-digits N,N,...] [--semver] [--tag-format FORMAT] [--check]

DIR is a Luanti user folder (holds games/ and worlds/): --luanti-root, else
$LUANTI_ROOT ($DEVKIT_INTO, the old name, still wins over it), else $LUANTI_USER_PATH or $MINETEST_USER_PATH,
else Luanti's own folder for this OS.
For each REF it makes
DIR/games/<prefix><REF> (a copy of the ref, not a worktree) and
DIR/worlds/<world prefix><REF> (`sbz_` and `SBZ_` for Skyblock: Zero; see devkit_profile.py)
with the showcase worldmod (devtools/showcase/) and a node grid. --all means
every tag. --layout is diagonal (default),
spiral (Skyblock: Zero only) or chains. --browser puts an item browser node
next to spawn.
--timeout SEC is the server limit per ref (10..270, default 200). The world is left frozen (ABMs, node timers,
liquids and falling stopped) and says so in chat until `/freeze off`;
--no-freeze leaves it running. Full light is baked
over the grid (/light); --no-light skips that, and --terrain worlds get it only
with --light. The world holds only what devkit places: the game's
map generation is switched off. --terrain keeps it, as does --mapgen. Existing folders are left alone. Both are built in a staging folder
and moved into place only when the build worked; a failed one stays in
DIR/.devkit_release/<REF>/ with its build.log.

--game-only installs only DIR/games/<prefix><REF>: no world, no Luanti server.
It refuses the world options (--layout, --center, --browser, --no-freeze, --light,
--no-light, --terrain, --mapgen, --compat, --timeout). A ref with a game or a world installed is still
skipped.

A version REF (3, v2.1, <game>-2.1) is named by its number in folder names, name
and title (sbz_3, SBZ_45.1) and drawn on the copy of menu/icon.png, which needs
ImageMagick (`magick` or `convert`). Names are zero-padded by default: the tags
are scanned first, and each version part gets as many digits as its largest
number. The scan is printed. --semver reads MAJOR.MINOR.PATCH[-PRE]: missing
parts are 0. --min-digits 2,3,3 sets a higher least width per part, left to
right; 0 keeps the scanned one. --no-pad keeps numbers unpadded. --check prints
the scan and the install names, then stops: nothing is built. --tag-format (or "tag_format" in
devkit_project.json) reads other tags, such as "release-{version}" or
"{version}_*". An install under another spelling counts as existing; `devkit
update` and `devkit remove` (devkit_installs.py) find any padding.

Exit codes: 0 ok, 1 a ref failed, 64 bad usage, 70 tool error, 130 interrupted.
"""

import argparse
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "headless"))
import devkit_compat  # noqa: E402
import devkit_icon  # noqa: E402
import devkit_profile  # noqa: E402
import devkit_submodules  # noqa: E402
import devkit_run as dr  # noqa: E402
import free_port  # noqa: E402
import paths  # noqa: E402

EXIT = dr.EXIT
USAGE = ("devkit release [--game-repo DIR] [--luanti-root DIR] [--layout NAME] [--center X,Y,Z] [--timeout SEC] "
         "[--browser] [--no-freeze] [--light | --no-light] [--terrain] [--game-only] "
         "[--no-pad] [--min-digits N,N,...] [--semver] [--tag-format FORMAT] [--check] [--all | REF...]")
INTO_ENV = "DEVKIT_INTO"  # old name, still honored
ROOT_FLAG = "--luanti-root"
MOVED = {"update": "--update is now `devkit update [--luanti-root DIR] [REF...]`",
         "remove": "--remove is now `devkit remove [--luanti-root DIR] REF...`"}
LAYOUTS = ("diagonal", "spiral", "chains")  # mirrors node_grid.lua
DEFAULT_TIMEOUT = dr.DEFAULT_TIMEOUT
OPTIONS = ("browser", "freeze", "light", "void")  # build switches: each sets showcase_NAME
# Refused with --game-only; None or False means not given.
WORLD_OPTIONS = ("layout", "center", "browser", "freeze", "no_freeze", "light", "no_light", "terrain", "mapgen", "compat", "timeout")
STAGING = ".devkit_release"
RECORD = "devkit_release.json"  # in the world: what `update --rebuild` needs
MOD = "showcase"
TOOLS_DIR = HERE
# worldmod file -> source under the repo root
SOURCES = {
    "init.lua": "devtools/showcase/init.lua",
    "mod.conf": "devtools/showcase/mod.conf",
    "node_grid.lua": "node_grid.lua",
    "grid_commands.lua": "devtools/grid_commands.lua",
    "item_browser.lua": "devtools/item_browser.lua",
    "node_tools.lua": "devtools/node_tools.lua",
    "freeze.lua": "devtools/freeze.lua",
    "light.lua": "devtools/light.lua",
    "void.lua": "devtools/showcase/void.lua",
    "entity_spawner.lua": "devtools/entity_spawner.lua",
    "entity_data.lua": "devtools/entity_data.lua",
    "entity_data_skyblock_zero.lua": "devtools/entity_data_skyblock_zero.lua",
    "core_registry.lua": "devtools/core_registry.lua",
    "textures/entity_spawner.png": "textures/entity_spawner.png",
}
CENTER_RE = re.compile(r"^-?\d+,-?\d+,-?\d+$")


def set_key(text, key, value):
    """Return conf TEXT with `key = value`, replacing an existing line."""
    line = "%s = %s" % (key, value)
    pat = re.compile(r"^[ \t]*%s[ \t]*=.*$" % re.escape(key), re.M)
    if pat.search(text):
        return pat.sub(lambda _: line, text)
    return (text.rstrip("\n") + "\n" if text.strip() else "") + line + "\n"


def pick_mapgen(game_conf):
    """Return singlenode when the game allows it, else its first allowed mapgen."""
    found = re.search(r"^[ \t]*allowed_mapgens[ \t]*=[ \t]*(.+)$", game_conf, re.M)
    allowed = [m.strip() for m in found.group(1).split(",")] if found else []
    return "singlenode" if not allowed or "singlenode" in allowed else allowed[0]


def read_text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def write_text(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


class MissingSubmodules(Exception):
    pass


def export_game(game_repo, ref, dest, profile, git_fn=subprocess.check_output, name=None):
    """Unpack REF into DEST and title it; return the mapgen to build with."""
    data = git_fn(["git", "-C", game_repo, "archive", "--format=tar", ref + "^{commit}"])
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        if hasattr(tarfile, "data_filter"):
            tar.extractall(dest, filter="data")
        else:
            tar.extractall(dest)
    missing = devkit_submodules.populate(game_repo, ref + "^{commit}", dest)
    if missing:
        raise MissingSubmodules(devkit_submodules.missing_text(game_repo, ref, missing))
    conf = os.path.join(dest, "game.conf")
    name = name or devkit_profile.install_name(ref, profile)
    text = read_text(conf)
    text = set_key(set_key(text, "name", profile.prefix + name), "title", profile.world_prefix + name)
    text = set_key(text, devkit_profile.SOURCE_KEY, profile.name)
    write_text(conf, text)
    return pick_mapgen(text)


def world_mt(name, profile):
    return ("gameid = %s%s\nworld_name = %s%s\nbackend = sqlite3\nplayer_backend = sqlite3\n"
            "auth_backend = sqlite3\nmod_storage_backend = sqlite3\n"
            % (profile.prefix, name, profile.world_prefix, name))


def install_mod(world, source_dir=TOOLS_DIR):
    """Put a fresh copy of the showcase worldmod into WORLD, replacing any old one."""
    mods = os.path.join(world, "worldmods")
    dest = os.path.join(mods, MOD)
    # Luanti skips dot folders, so a half-made copy is never loaded.
    new, old = os.path.join(mods, "." + MOD + ".new"), os.path.join(mods, "." + MOD + ".old")
    for path in (new, old):
        shutil.rmtree(path, ignore_errors=True)
    os.makedirs(os.path.join(new, "textures"))
    for name, source in SOURCES.items():
        # Art is optional: without it the tool shows the unknown-item texture.
        if name.startswith("textures/") and not os.path.isfile(os.path.join(source_dir, source)):
            continue
        shutil.copyfile(os.path.join(source_dir, source), os.path.join(new, name))
    if os.path.lexists(dest):
        os.rename(dest, old)
    os.rename(new, dest)
    shutil.rmtree(old, ignore_errors=True)


def is_showcase_world(world):
    """True when WORLD holds a showcase worldmod made by a release tool."""
    mod = os.path.join(world, "worldmods", MOD)
    return ("name = %s" % MOD in read_text(os.path.join(mod, "mod.conf"))
            and "showcase_report.txt" in read_text(os.path.join(mod, "init.lua")))


def find_server(env=None):
    """Return the Luanti binary the way headless/run.sh picks it, or None."""
    env = os.environ if env is None else env
    if env.get("LUANTI_BIN"):
        return shutil.which(env["LUANTI_BIN"])
    if paths.luanti_server(env):
        return paths.luanti_server(env)
    d = HERE
    while os.path.dirname(d) != d:
        path = os.path.join(d, "bin", "luantiserver")
        if os.access(path, os.X_OK):
            return path
        d = os.path.dirname(d)
    return shutil.which("luantiserver")


def server_flag(binary):
    """Client builds need --server; server builds do not list it."""
    out = subprocess.run([binary, "--help"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT).stdout
    return ["--server"] if re.search(rb"^\s*--server(\s|$)", out, re.M) else []


def build_conf(mapgen, center, layout="diagonal", options=()):
    """Settings of the build run. No test-only trust settings: a world must hold
    only nodes that a default install registers."""
    return ("server_announce = false\nenable_ipv6 = false\nbind_address = 127.0.0.1\n"
            "mg_name = %s\nshowcase_build = true\nshowcase_center = %s\nshowcase_layout = %s\n"
            % (mapgen, center, layout)
            + "".join("showcase_%s = true\n" % name for name in options))


def stage_game(game_repo, ref, into, profile, magick=None, name=None, semver=False):
    """Export REF into a fresh staging folder; return (stage, game, picked mapgen).

    With MAGICK, a version REF is also drawn on the game's icon."""
    name = name or devkit_profile.install_name(ref, profile, semver=semver)
    stage = os.path.join(into, STAGING, name)
    shutil.rmtree(stage, ignore_errors=True)
    game = os.path.join(stage, "games", profile.prefix + name)
    os.makedirs(game)
    try:
        picked = export_game(game_repo, ref, game, profile, name=name)
    except MissingSubmodules:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    version = devkit_profile.version_of(ref, profile, semver)  # the icon font has digits only
    icon = os.path.join(game, "menu", "icon.png")
    if magick and version and os.path.isfile(icon):
        devkit_icon.stamp(magick, icon, version)
    return stage, game, picked


def install_game(game_repo, ref, into, magick=None, name=None, semver=False, tag_format=None):
    """Install only the game of REF; return the report line ("OK ..." or "FAIL ...")."""
    profile = load_profile(game_repo, tag_format)
    name = name or devkit_profile.install_name(ref, profile, semver=semver)
    try:
        stage, game, _ = stage_game(game_repo, ref, into, profile, magick, name, semver)
    except MissingSubmodules as e:
        return "FAIL %s" % e
    dest = install_paths(into, name, profile)[0]
    os.rename(game, dest)
    shutil.rmtree(stage, ignore_errors=True)
    return "OK installed " + dest


def build(game_repo, ref, into, binary, flag, center, timeout, exec_fn=dr.exec_runner,
          layout="diagonal", options=(), magick=None, mapgen=None, name=None, semver=False, tag_format=None,
          compat=None, replace=False):
    """Make the game and world of REF; return the report line ("OK ..." or "FAIL ...").

    With MAGICK, a version REF is also drawn on the game's icon. COMPAT is a
    list of shims, default $DEVKIT_COMPAT. REPLACE swaps out an existing
    install, only once the new one has built."""
    profile = load_profile(game_repo, tag_format)
    name = name or devkit_profile.install_name(ref, profile, semver=semver)
    game_name, world_name = profile.prefix + name, profile.world_prefix + name
    try:
        stage, game, picked = stage_game(game_repo, ref, into, profile, magick, name, semver)
    except MissingSubmodules as e:
        return "FAIL %s" % e
    world = os.path.join(stage, "worlds", world_name)
    os.makedirs(world)
    compat = devkit_compat.parse(os.environ.get(devkit_compat.ENV) if compat is None else ",".join(compat))
    record = {"layout": layout, "center": center, "mapgen": mapgen, "semver": semver,
              "options": list(options), "compat": compat}
    write_text(os.path.join(world, RECORD), json.dumps(record, indent=1) + "\n")
    write_text(os.path.join(world, "world.mt"), world_mt(name, profile)
               + ("load_mod_%s = true\n" % devkit_compat.MOD if compat else ""))
    install_mod(world)
    devkit_compat.install(world, compat)
    mapgen = mapgen or ("singlenode" if "void" in options else picked)
    conf = os.path.join(stage, "build.conf")
    write_text(conf, build_conf(mapgen, center, layout, options))
    log = os.path.join(stage, "build.log")
    env = dict(os.environ)
    env["LUANTI_GAME_PATH"] = env["MINETEST_GAME_PATH"] = os.path.join(stage, "games")
    cmd = [binary] + flag + ["--world", world, "--config", conf, "--logfile", log,
                             "--port", str(free_port.free_udp_port())]
    console = os.path.join(stage, "console.txt")

    def failed(result):
        enabled = ",".join(compat)
        hint = devkit_compat.suggest(read_text(log) + "\n" + read_text(console), enabled)
        return result + ("\n  " + devkit_compat.hint_text(hint, enabled) if hint else "")

    try:
        exec_fn(cmd, env, stage, timeout, console)
    except subprocess.TimeoutExpired:
        return failed("FAIL timed out, see " + log)
    line = (read_text(os.path.join(world, "showcase_report.txt")).splitlines() or [""])[0]
    if not line:
        return failed("FAIL no report, see " + log)
    if not line.startswith("OK"):
        return failed("%s, see %s" % (line, log))
    if compat:
        line += " (with compat: %s)" % ",".join(compat)
    with dr.deferred_signals():  # never leave a game without its world
        move_in(stage, (game, world), install_paths(into, name, profile), replace)
    shutil.rmtree(stage, ignore_errors=True)
    return line


def move_in(stage, built, dests, replace):
    """Rename the BUILT folders to DESTS; with REPLACE, swap out what is there.

    On failure, put the old folders back."""
    moved = []  # (from, to), to undo

    def move(src, dest):
        os.rename(src, dest)
        moved.append((src, dest))

    try:
        for i, (new, dest) in enumerate(zip(built, dests)):
            if replace and os.path.lexists(dest):
                move(dest, os.path.join(stage, "old%d" % i))  # removed with the stage
            move(new, dest)
    except OSError:
        for src, dest in reversed(moved):
            os.rename(dest, src)
        raise


def read_record(world):
    """The options WORLD was built with; None when it has no record.

    Raise ValueError when the record cannot be used."""
    path = os.path.join(world, RECORD)
    if not os.path.lexists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            record = json.load(f)
        mapgen = record["mapgen"]
        if not (record["layout"] in LAYOUTS and CENTER_RE.match(record["center"])
                and (mapgen is None or re.match(r"^[a-z0-9_]+\Z", mapgen))
                and isinstance(record["semver"], bool) and set(record["options"]) <= set(OPTIONS)):
            raise ValueError("unknown value")
        record["compat"] = devkit_compat.parse(",".join(record["compat"]))
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise ValueError("cannot use %s: %s" % (path, e))
    return record


def default_record():
    """What a plain `release` builds with."""
    return {"layout": LAYOUTS[0], "center": "0,0,0", "mapgen": None, "semver": False,
            "options": ["freeze", "light", "void"], "compat": None}


def is_release_game(game, name, profile):
    """True when GAME is the copy `release` made for NAME (not a worktree)."""
    if os.path.lexists(os.path.join(game, ".git")):
        return False
    conf = read_text(os.path.join(game, "game.conf"))
    return (devkit_profile.conf_value(conf, "name") == profile.prefix + name
            and devkit_profile.conf_value(conf, "title") == profile.world_prefix + name)


def is_release_world(world, name, profile):
    """True when WORLD is the world `release` made for NAME."""
    gameid = devkit_profile.conf_value(read_text(os.path.join(world, "world.mt")), "gameid")
    return gameid == profile.prefix + name and is_showcase_world(world)


def install_paths(into, name, profile):
    """The (game, world) folders of the install with suffix NAME."""
    return (os.path.join(into, "games", profile.prefix + name),
            os.path.join(into, "worlds", profile.world_prefix + name))


def installed_suffixes(into, profile):
    """The install suffixes found in INTO: games, worlds and failed builds."""
    found = set()
    for sub, prefix in (("games", profile.prefix), ("worlds", profile.world_prefix), (STAGING, "")):
        folder = os.path.join(into, sub)
        if os.path.isdir(folder):
            found.update(n[len(prefix):] for n in os.listdir(folder) if n.startswith(prefix))
    return found


def skip_reason(into, ref, profile, name=None, tags=()):
    """Why REF must not be built as NAME (something is installed for it), or None."""
    name = name or devkit_profile.install_name(ref, profile)
    others = devkit_profile.matching_names(ref, installed_suffixes(into, profile), profile, tags)
    for other in [name] + [n for n in others if n != name]:
        game, world = install_paths(into, other, profile)
        for path, ours in ((game, is_release_game), (world, is_release_world)):
            if not os.path.lexists(path):
                continue
            if other == name:
                return "%s exists" % path
            if ours(path, other, profile):
                how = ("run `devkit remove --luanti-root %s %s` "
                       "(deletes what you built there)" % (shlex.quote(into), shlex.quote(ref)))
            else:
                how = "move or delete it yourself"
            return ("%s exists (same version, other spelling). To build %s, close the world, %s, "
                    "then build again" % (path, name, how))
    return None


def add_root_argument(ap, help_text):
    """Add --luanti-root (args.into), and the old --into as a hidden alias."""
    ap.add_argument(ROOT_FLAG, dest="into", metavar="DIR", help=help_text)
    ap.add_argument("--into", dest="into", help=argparse.SUPPRESS)


def resolve_into(flag):
    """The absolute user folder from --luanti-root, else $DEVKIT_INTO, else $LUANTI_ROOT; else None."""
    if flag is None:
        flag = os.environ.get(INTO_ENV) or paths.explicit_luanti_root()
    elif not flag:
        raise dr.UsageError("%s needs a directory" % ROOT_FLAG)
    return os.path.abspath(os.path.expanduser(flag)) if flag else None


def load_profile(game_repo, tag_format=None):
    """devkit_profile.load(), with TAG_FORMAT (from --tag-format) winning."""
    try:
        profile = devkit_profile.load(game_repo)
    except ValueError as e:  # bad devkit_project.json or tag_format
        raise dr.UsageError(str(e))
    return profile._replace(tag_format=tag_format) if tag_format else profile


def build_parser():
    ap = dr._Parser(prog="devkit release", usage=USAGE, description=__doc__.split("\n")[0])
    add_root_argument(ap, "Luanti user folder to install into, holds games/, worlds/ "
                      "(default $%s, else Luanti's own; old name: --into)" % paths.LUANTI_ENV)
    ap.add_argument("--all", action="store_true", help="every tag")
    ap.add_argument("--update", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--remove", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--layout", choices=LAYOUTS, help="grid arrangement (default diagonal)")
    ap.add_argument("--center", metavar="X,Y,Z", help="grid center (default 0,0,0)")
    ap.add_argument("--game-only", action="store_true", help="install the game only: no world, no server")
    ap.add_argument("--browser", action="store_true", help="put an item browser node next to spawn")
    ap.add_argument("--freeze", action="store_true", help=argparse.SUPPRESS)  # now the default
    ap.add_argument("--no-freeze", action="store_true", help="leave the world running, not frozen")
    ap.add_argument("--light", action="store_true", help="light up the grid (default without --terrain; toggle with /light)")
    ap.add_argument("--no-light", action="store_true", help="do not light up the grid")
    ap.add_argument("--timeout", type=int, metavar="SEC", help="server limit per ref, %d..%d s (default %d)" % (dr.MIN_TIMEOUT, dr.MAX_TIMEOUT, DEFAULT_TIMEOUT))
    ap.add_argument("--terrain", action="store_true", help="keep what the game generates (default: an empty world)")
    ap.add_argument("--mapgen", metavar="NAME", help="world mapgen, such as v7; implies --terrain")
    ap.add_argument("--compat", metavar="NAMES", help="shims for old releases: %s (default $DEVKIT_COMPAT)" % ", ".join(devkit_compat.available()))
    ap.add_argument("--pad", action="store_true", help=argparse.SUPPRESS)  # now the default
    ap.add_argument("--no-pad", action="store_true", help="leave version numbers unpadded")
    ap.add_argument("--min-digits", metavar="N,N,...", help="least width of each version part (default: what the tags need)")
    ap.add_argument("--check", action="store_true", help="print the padding pre-check and names, build nothing")
    ap.add_argument("--semver", action="store_true", help="read and name versions as MAJOR.MINOR.PATCH[-PRE]")
    ap.add_argument("--tag-format", metavar="FORMAT", help="how tags are written, such as 'release-{version}' (* = any text)")
    ap.add_argument("refs", metavar="REF", nargs="*", help="tags, branches or commits")
    ap.add_argument_group("game selection", paths.GAME_REPO_NOTE)
    return ap


def parse_min_digits(text):
    """(2, 3, 3) for "2,3,3"; () when not given."""
    if text is None:
        return ()
    if not re.match(r"[0-9](,[0-9])*\Z", text):
        raise dr.UsageError("--min-digits must be digits 0-9 separated by commas, such as 2,3,3")
    return tuple(int(n) for n in text.split(","))


def padding_report(tags, profile, widths, semver):
    """The pre-check lines: digits the tags need, widths used, tags left alone."""
    parts = devkit_profile.scan_parts(tags, profile, semver)
    labels = ("major", "minor", "patch")
    lines = ["padding check: %d tags" % len(tags)]
    for i, width in enumerate(widths):
        label = labels[i] if i < len(labels) else "part %d" % (i + 1)
        seen = ("largest %d (%s), needs %d" % (parts[i][0], parts[i][1], len(str(parts[i][0])))
                if i < len(parts) else "no tag has it")
        lines.append("  %s: %s, width %d" % (label, seen, width))
    other = [t for t in tags if not devkit_profile.parse(t, profile, semver)]
    if other:
        lines.append("  not version tags, names kept as is: " + ", ".join(other))
    return lines


def parse_args(argv):
    """Return the validated namespace; raise UsageError."""
    args = build_parser().parse_args(list(argv))
    for flag, message in MOVED.items():
        if getattr(args, flag):
            raise dr.UsageError(message)
    args.into = resolve_into(args.into)
    # `release` only adds, so it may fall back to Luanti's own folder.
    args.into_guessed = not args.into
    args.into = args.into or paths.luanti_root()
    args.min_digits = parse_min_digits(args.min_digits)
    if args.no_pad and (args.pad or args.min_digits):
        raise dr.UsageError("--no-pad cannot go with --pad or --min-digits")
    args.pad = not args.no_pad
    for ref in args.refs:
        if not dr.REF_RE.match(ref):
            raise dr.UsageError("bad ref: %s" % ref)
    if args.all and args.refs:
        raise dr.UsageError("give REFs or --all, not both")
    if not (args.all or args.refs):
        raise dr.UsageError("missing REF (or --all)")
    if args.tag_format:
        try:
            devkit_profile.releases.format_regex(args.tag_format)
        except ValueError as e:
            raise dr.UsageError(str(e))
    if args.game_only:
        given = ["--" + o.replace("_", "-") for o in WORLD_OPTIONS if getattr(args, o) not in (None, False)]
        if given:
            raise dr.UsageError("--game-only makes no world; drop %s" % ", ".join(given))
        return args
    if args.freeze and args.no_freeze:
        raise dr.UsageError("give --freeze or --no-freeze, not both")
    args.freeze = not args.no_freeze
    args.void = not (args.terrain or args.mapgen)
    if args.light and args.no_light:
        raise dr.UsageError("give --light or --no-light, not both")
    # Nothing generates an empty world, so nothing else lights it.
    args.light = not args.no_light and (args.light or args.void)
    if args.timeout is None:
        args.timeout = DEFAULT_TIMEOUT
    args.layout = args.layout or LAYOUTS[0]
    args.center = args.center or "0,0,0"
    if args.mapgen and not re.match(r"^[a-z0-9_]+\Z", args.mapgen):
        raise dr.UsageError("bad --mapgen: %s" % args.mapgen)
    try:
        devkit_compat.parse(os.environ.get(devkit_compat.ENV) if args.compat is None else args.compat)
    except ValueError as e:
        raise dr.UsageError(str(e))
    if not CENTER_RE.match(args.center):
        raise dr.UsageError("--center must be X,Y,Z integers")
    if not dr.MIN_TIMEOUT <= args.timeout <= dr.MAX_TIMEOUT:
        raise dr.UsageError("--timeout must be %d..%d" % (dr.MIN_TIMEOUT, dr.MAX_TIMEOUT))
    return args


def run(game_repo, args):
    """Do what ARGS ask; return the exit code."""
    into = args.into
    if args.into_guessed and not args.check:
        print("devkit release: installing into %s (change with --luanti-root or $%s)" % (into, paths.LUANTI_ENV),
              file=sys.stderr, flush=True)
    if args.compat is not None:
        os.environ[devkit_compat.ENV] = args.compat
    game_repo = os.path.abspath(game_repo)
    profile = load_profile(game_repo, args.tag_format)
    refs = args.refs
    if args.all:
        refs = subprocess.check_output(["git", "-C", game_repo, "tag", "--sort=v:refname"],
                                       universal_newlines=True).split()
    for ref in refs:  # fail before any build
        if dr.git(game_repo, "rev-parse", "--verify", "--quiet", ref + "^{commit}")[0]:
            raise dr.UsageError(dr.unknown_ref_text(ref, takes_all=True))
    rc, listed = dr.git(game_repo, "tag")
    tags = listed.split() if rc == 0 else []
    scanned = list(dict.fromkeys(tags + refs))
    widths = devkit_profile.pad_widths(scanned, profile, args.semver, args.min_digits) if args.pad else ()
    names, taken = {}, {}
    for ref in refs:
        names[ref] = devkit_profile.install_name(ref, profile, widths, args.semver)
        taken.setdefault(names[ref], ref)
    if args.pad or args.check:
        print("\n".join(padding_report(scanned, profile, widths, args.semver)), flush=True)
    if args.check:
        for ref in refs:
            name = names[ref]
            clash = "" if taken[name] == ref else " (skipped, same name as %s)" % taken[name]
            print("%s -> %s%s%s" % (ref, profile.prefix, name, clash))
        return EXIT["ok"]
    magick = None
    if any(devkit_profile.version_of(ref, profile, args.semver) for ref in refs):
        magick = devkit_icon.find_magick()
        if not magick:
            print("devkit release: %s" % devkit_icon.install_help(), file=sys.stderr)
            return EXIT["error"]
    subfolders = ("games",)
    if not args.game_only:
        binary = find_server()
        if not binary:
            print("devkit release: no Luanti server found (set LUANTI_BIN or LUANTI_ROOT)", file=sys.stderr)
            return EXIT["error"]
        flag = server_flag(binary)
        engine = dr.run_outcome.engine_note(dr.run_outcome.binary_engine(binary))
        subfolders = ("games", "worlds")
        if args.freeze:
            print("devkit release: warning: building with the world frozen, so late errors may be "
                  "missed; test a ref with `devkit run REF`", file=sys.stderr, flush=True)
    for sub in subfolders:
        os.makedirs(os.path.join(into, sub), exist_ok=True)

    failed = []
    for ref in refs:
        name = names[ref]
        if taken[name] != ref:
            reason = "same install name (%s) as %s" % (name, taken[name])
        else:
            reason = skip_reason(into, ref, profile, name, tags)
        if reason:
            print("%s: skipped, %s" % (ref, reason), flush=True)
            continue
        try:
            if args.game_only:
                result = install_game(game_repo, ref, into, magick, name, args.semver, args.tag_format)
            else:
                result = build(game_repo, ref, into, binary, flag, args.center, args.timeout,
                               layout=args.layout, magick=magick, mapgen=args.mapgen,
                               options=[o for o in OPTIONS if getattr(args, o)],
                               name=name, semver=args.semver, tag_format=args.tag_format)
                first, newline, rest = result.partition("\n")
                result = first + engine + newline + rest
        except (OSError, subprocess.CalledProcessError, tarfile.TarError) as e:
            result = "FAIL %s" % e
        print("%s: %s" % (ref, result), flush=True)
        if not result.startswith("OK"):
            failed.append(ref)
    try:
        os.rmdir(os.path.join(into, STAGING))  # only when empty
    except OSError:
        pass
    if failed:
        print("failed: %s" % " ".join(failed))
    return EXIT["unsupported"] if failed else EXIT["ok"]


def main(argv, game_repo=None):
    """CLI entry; return the exit code."""
    try:
        args = parse_args(argv)
        game_repo = paths.resolve_game_repo(game_repo)
        restore = dr.install_handlers()
        try:
            return run(game_repo, args)
        finally:
            restore()
    except SystemExit as e:  # --help
        return e.code
    except dr.UsageError as e:
        print("devkit release: %s\nusage: %s" % (e, USAGE), file=sys.stderr)
        return EXIT["usage"]
    except KeyboardInterrupt:
        print("devkit release: interrupted; unfinished builds stay in %s/ under --luanti-root" % STAGING,
              file=sys.stderr)
        return EXIT["interrupted"]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
