#!/usr/bin/env python3
"""Make installed games and laid-out worlds of releases: `devkit release`.

    devkit release --into DIR [--layout NAME] [--center X,Y,Z] [--timeout SEC]
                           [--browser] [--freeze] [--light] REF... | --all
    devkit release --into DIR --update [REF... | --all]
    devkit release --into DIR --remove REF...

DIR is a Luanti user folder (holds games/ and worlds/). For each REF it makes
DIR/games/<prefix><REF> (a copy of the ref, not a worktree) and
DIR/worlds/<world prefix><REF> (`sbz_` and `SBZ_` for Skyblock: Zero; see devkit_profile.py)
with the showcase worldmod (devtools/showcase/) and a node grid. --all means
every tag. --layout is diagonal (default),
spiral (Skyblock: Zero only) or chains. --browser puts an item browser node
next to spawn. --freeze builds and leaves the world frozen (/freeze). --light bakes full
light over the grid (/light). Existing folders are left alone. Both are built in a staging folder
and moved into place only when the build worked; a failed one stays in
DIR/.devkit_release/<REF>/ with its build.log.

A version REF (3, 45.1) is zero-padded in folder names, name and title (sbz_003,
SBZ_045.1) and drawn on the copy of menu/icon.png, which needs ImageMagick
(`magick` or `convert`). An older unpadded install counts as existing; --update
and --remove find both spellings and need no ImageMagick.

--update replaces the showcase worldmod of existing worlds with the current
one (default: every such world). Maps and games are not touched, and no server
runs. Close the world first.

--remove deletes the game and world made for each REF, including everything built
in that world. It refuses, deleting neither, when one of them was not made by
`release`. REF need not exist in git any more. Close the world first.

Exit codes: 0 ok, 1 a ref failed, 64 bad usage, 70 tool error, 130 interrupted.
"""

import io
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
import devkit_icon  # noqa: E402
import devkit_profile  # noqa: E402
import devkit_run as dr  # noqa: E402
import free_port  # noqa: E402
import paths  # noqa: E402

EXIT = dr.EXIT
USAGE = ("devkit release --into DIR [--layout NAME] [--center X,Y,Z] [--timeout SEC] "
         "[--browser] [--freeze] [--light] [--update | --remove] [--all | REF...]")
LAYOUTS = ("diagonal", "spiral", "chains")  # mirrors node_grid.lua
DEFAULT_TIMEOUT = 200
OPTIONS = ("browser", "freeze", "light")  # opt-in build switches: --NAME sets showcase_NAME
STAGING = ".devkit_release"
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
    "entity_spawner.lua": "devtools/entity_spawner.lua",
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


def export_game(root, ref, dest, profile, git_fn=subprocess.check_output):
    """Unpack REF into DEST and title it; return the mapgen to build with."""
    data = git_fn(["git", "-C", root, "archive", "--format=tar", ref + "^{commit}"])
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        if hasattr(tarfile, "data_filter"):
            tar.extractall(dest, filter="data")
        else:
            tar.extractall(dest)
    conf = os.path.join(dest, "game.conf")
    name = devkit_profile.install_name(ref)
    text = read_text(conf)
    text = set_key(set_key(text, "name", profile.prefix + name), "title", profile.world_prefix + name)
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


def build(root, ref, into, binary, flag, center, timeout, exec_fn=dr.exec_runner,
          layout="diagonal", options=(), magick=None):
    """Make the game and world of REF; return the report line ("OK ..." or "FAIL ...").

    With MAGICK, a version REF is also drawn on the game's icon."""
    name = devkit_profile.install_name(ref)
    profile = devkit_profile.load(root)
    game_name, world_name = profile.prefix + name, profile.world_prefix + name
    stage = os.path.join(into, STAGING, name)
    shutil.rmtree(stage, ignore_errors=True)
    game = os.path.join(stage, "games", game_name)
    world = os.path.join(stage, "worlds", world_name)
    os.makedirs(game)
    os.makedirs(world)
    mapgen = export_game(root, ref, game, profile)
    version = devkit_profile.version_of(ref)
    icon = os.path.join(game, "menu", "icon.png")
    if magick and version and os.path.isfile(icon):
        devkit_icon.stamp(magick, icon, version)
    write_text(os.path.join(world, "world.mt"), world_mt(name, profile))
    install_mod(world)
    conf = os.path.join(stage, "build.conf")
    write_text(conf, build_conf(mapgen, center, layout, options))
    log = os.path.join(stage, "build.log")
    env = dict(os.environ)
    env["LUANTI_GAME_PATH"] = env["MINETEST_GAME_PATH"] = os.path.join(stage, "games")
    cmd = [binary] + flag + ["--world", world, "--config", conf, "--logfile", log,
                             "--port", str(free_port.free_udp_port())]
    try:
        exec_fn(cmd, env, stage, timeout, os.path.join(stage, "console.txt"))
    except subprocess.TimeoutExpired:
        return "FAIL timed out, see " + log
    line = (read_text(os.path.join(world, "showcase_report.txt")).splitlines() or [""])[0]
    if not line:
        return "FAIL no report, see " + log
    if not line.startswith("OK"):
        return "%s, see %s" % (line, log)
    with dr.deferred_signals():  # never leave a game without its world
        os.rename(game, os.path.join(into, "games", game_name))
        os.rename(world, os.path.join(into, "worlds", world_name))
    shutil.rmtree(stage, ignore_errors=True)
    return line


def update(into, names, profile):
    """Refresh the worldmod of the named worlds; return the failed names."""
    failed = []
    for name in names:
        world = os.path.join(into, "worlds", profile.world_prefix + name)
        if not is_showcase_world(world):
            print("%s: FAIL no showcase world at %s" % (name, world), flush=True)
            failed.append(name)
            continue
        try:
            install_mod(world)
        except OSError as e:
            print("%s: FAIL %s" % (name, e), flush=True)
            failed.append(name)
            continue
        print("%s: updated" % name, flush=True)
    return failed


def showcase_worlds(into, profile):
    worlds = os.path.join(into, "worlds")
    names = os.listdir(worlds) if os.path.isdir(worlds) else []
    prefix = profile.world_prefix
    return sorted(n[len(prefix):] for n in names
                  if n.startswith(prefix) and is_showcase_world(os.path.join(worlds, n)))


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


def skip_reason(into, ref, profile):
    """Why REF must not be built (something is installed for it), or None."""
    names = devkit_profile.install_names(ref)
    for name in names:
        game, world = install_paths(into, name, profile)
        for path, ours in ((game, is_release_game), (world, is_release_world)):
            if not os.path.lexists(path):
                continue
            if name == names[0]:
                return "%s exists" % path
            if os.path.isfile(os.path.join(path, ".git")):
                how = "run `devkit play --remove %s`" % ref
            elif ours(path, name, profile):
                how = ("run `devkit release --into %s --remove %s` "
                       "(deletes what you built there)" % (shlex.quote(into), ref))
            else:
                how = "move or delete it yourself"
            return ("%s exists (old unpadded name). To build %s, close the world, %s, then build again"
                    % (path, names[0], how))
    return None


def remove(into, ref, profile):
    """Delete what `release` made for REF; return "removed ..." or "FAIL ..."."""
    names = devkit_profile.install_names(ref)
    parts = [(path, name, ours) for name in names
             for path, ours in zip(install_paths(into, name, profile), (is_release_game, is_release_world))]
    found = [part for part in parts if os.path.lexists(part[0])]
    for path, name, ours in found:  # check all before deleting any
        if os.path.islink(path) or not ours(path, name, profile):
            hint = ""
            if os.path.isfile(os.path.join(path, ".git")):
                hint = " (a worktree; try `devkit play --remove %s`)" % ref
            return "FAIL not made by release, nothing removed: %s%s" % (path, hint)
    doomed = [part[0] for part in found]
    stages = [os.path.join(into, STAGING, name) for name in names]  # left by a failed build
    doomed += [stage for stage in stages if os.path.isdir(stage)]
    if not doomed:
        return "FAIL nothing to remove (no %s)" % " or ".join(part[0] for part in parts)
    for path in doomed:
        shutil.rmtree(path)
    return "removed %s" % ", ".join(doomed)


def update_names(into, refs, profile):
    """World suffixes --update touches for REFS: every installed spelling."""
    names = []
    for ref in refs:
        wanted = devkit_profile.install_names(ref)
        have = [n for n in wanted if os.path.lexists(install_paths(into, n, profile)[1])]
        names += [n for n in have or wanted[:1] if n not in names]
    return names


def build_parser():
    ap = dr._Parser(prog="devkit release", usage=USAGE, description=__doc__.split("\n")[0])
    ap.add_argument("--into", metavar="DIR", help="Luanti user folder (holds games/, worlds/)")
    ap.add_argument("--all", action="store_true", help="every tag (with --update: every showcase world)")
    ap.add_argument("--update", action="store_true", help="only refresh the dev tools of existing worlds")
    ap.add_argument("--remove", action="store_true", help="delete the games and worlds made for REFs")
    ap.add_argument("--layout", choices=LAYOUTS, help="grid arrangement (default diagonal)")
    ap.add_argument("--center", metavar="X,Y,Z", help="grid center (default 0,0,0)")
    ap.add_argument("--browser", action="store_true", help="put an item browser node next to spawn")
    ap.add_argument("--freeze", action="store_true", help="start the world frozen (toggle with /freeze)")
    ap.add_argument("--light", action="store_true", help="light up the grid (toggle with /light)")
    ap.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, metavar="SEC", help="limit per ref")
    ap.add_argument("refs", metavar="REF", nargs="*", help="tags, branches or commits")
    return ap


def parse_args(argv):
    """Return the validated namespace; raise UsageError."""
    args = build_parser().parse_args(list(argv))
    if not args.into:
        raise dr.UsageError("missing --into DIR")
    for ref in args.refs:
        if not dr.REF_RE.match(ref):
            raise dr.UsageError("bad ref: %s" % ref)
    if args.remove and (args.update or args.all):
        raise dr.UsageError("--remove takes REFs only, not --update or --all")
    if args.all and args.refs:
        raise dr.UsageError("give REFs or --all, not both")
    if not (args.update or args.all or args.refs):
        raise dr.UsageError("missing REF (or --all)")
    for flag in ("update", "remove"):
        if getattr(args, flag):
            for opt in ("center", "layout") + OPTIONS:
                if getattr(args, opt):
                    raise dr.UsageError("--%s has no effect with --%s" % (opt, flag))
    args.layout = args.layout or LAYOUTS[0]
    args.center = args.center or "0,0,0"
    if not CENTER_RE.match(args.center):
        raise dr.UsageError("--center must be X,Y,Z integers")
    if args.timeout < 10:
        raise dr.UsageError("--timeout must be at least 10")
    return args


def run(root, args):
    """Do what ARGS ask; return the exit code."""
    into = os.path.abspath(os.path.expanduser(args.into))
    root = os.path.abspath(root)
    profile = devkit_profile.load(root)
    if args.remove:
        failed = []
        for ref in args.refs:
            try:
                result = remove(into, ref, profile)
            except OSError as e:
                result = "FAIL %s" % e
            print("%s: %s" % (ref, result), flush=True)
            if result.startswith("FAIL"):
                failed.append(ref)
        return EXIT["unsupported"] if failed else EXIT["ok"]
    if args.update:
        names = update_names(into, args.refs, profile) or showcase_worlds(into, profile)
        if not names:
            print("devkit release: no showcase worlds in %s" % into, file=sys.stderr)
            return EXIT["usage"]
        failed = update(into, names, profile)
        return EXIT["unsupported"] if failed else EXIT["ok"]

    refs = args.refs
    if args.all:
        refs = subprocess.check_output(["git", "-C", root, "tag", "--sort=v:refname"],
                                       universal_newlines=True).split()
    for ref in refs:  # fail before any build
        if dr.git(root, "rev-parse", "--verify", "--quiet", ref + "^{commit}")[0]:
            raise dr.UsageError(dr.unknown_ref_text(ref))
    magick = None
    if any(devkit_profile.version_of(ref) for ref in refs):
        magick = devkit_icon.find_magick()
        if not magick:
            print("devkit release: %s" % devkit_icon.install_help(), file=sys.stderr)
            return EXIT["error"]
    binary = find_server()
    if not binary:
        print("devkit release: no Luanti server found (set LUANTI_BIN)", file=sys.stderr)
        return EXIT["error"]
    flag = server_flag(binary)
    for sub in ("games", "worlds"):
        os.makedirs(os.path.join(into, sub), exist_ok=True)

    failed = []
    for ref in refs:
        reason = skip_reason(into, ref, profile)
        if reason:
            print("%s: skipped, %s" % (ref, reason), flush=True)
            continue
        try:
            result = build(root, ref, into, binary, flag, args.center, args.timeout,
                           layout=args.layout, magick=magick,
                           options=[o for o in OPTIONS if getattr(args, o)])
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


def main(argv, root=None):
    """CLI entry; return the exit code."""
    try:
        args = parse_args(argv)
        root = paths.resolve_root(root)
        restore = dr.install_handlers()
        try:
            return run(root, args)
        finally:
            restore()
    except SystemExit as e:  # --help
        return e.code
    except dr.UsageError as e:
        print("devkit release: %s\nusage: %s" % (e, USAGE), file=sys.stderr)
        return EXIT["usage"]
    except KeyboardInterrupt:
        print("devkit release: interrupted; unfinished builds stay in %s/ under --into" % STAGING,
              file=sys.stderr)
        return EXIT["interrupted"]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
