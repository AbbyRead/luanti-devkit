#!/usr/bin/env python3
"""Screenshot the node grid of releases: `devkit screenshot`.

    devkit screenshot [--game-repo DIR] [--client BIN] [--out DIR] [--size N]
                      [--sky COLOR | --transparent] [--terrain]
                      [--mapgen NAME] [--settle-timeout SEC] [--compat NAMES] REF...
    devkit screenshot [--game-repo DIR] [--client BIN] [--out DIR] [--size N]
                      [--sky COLOR | --transparent] [--settle-timeout SEC]
                      [--luanti-root DIR] [--tag-format FORMAT] --all

--transparent saves a transparent background instead of the sky.

--all photographs the release worlds that `release` already made in the Luanti
user folder (--luanti-root, else $LUANTI_ROOT, else Luanti's own), as they are:
nothing is built, no server is needed and the worlds are not changed. It then
lists the tags that have no such world. Close those worlds first.

For each REF it builds a showcase world as `release` does (frozen, diagonal
layout) in a temporary folder, photographs it with a real client and removes
the folder. The grid is fully lit. The world holds only the grid unless --terrain or --mapgen keeps the
game's map generation. It writes DIR/<release world name>.png and .log, and replaces files
of those names. Needs a Luanti client and Pillow (REFs also need a server), plus:

  Linux  Xvfb; the client runs on a virtual display. --size defaults to 2160.
  macOS  screencapture and pyobjc (Quartz, AppKit); the client opens a window
         on the logged-in, unlocked desktop, and the terminal needs Screen
         Recording permission. --size defaults to 1600.

See docs/SCREENSHOTS.md.

Exit codes: 0 every picture OK, 1 one UNSETTLED, FAIL or SKIP (or --all found
nothing), 64 bad usage,
70 a tool is missing, 130 interrupted.
"""

import contextlib
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import devkit_compat  # noqa: E402
import devkit_installs  # noqa: E402
import devkit_profile  # noqa: E402
import devkit_release  # noqa: E402
import devkit_run as dr  # noqa: E402
import paths  # noqa: E402

EXIT = dr.EXIT
USAGE = ("devkit screenshot [--game-repo DIR] [--client BIN] [--out DIR] [--size N] "
         "[--sky COLOR | --transparent] [--terrain] [--mapgen NAME] [--settle-timeout SEC] [--compat NAMES] "
         "[--luanti-root DIR] [--tag-format FORMAT] (--all | REF...)")
# They shape a build, and --all builds nothing.
BUILD_OPTIONS = ("terrain", "mapgen", "compat")
CLIENT_ENVS = ("LUANTI_CLIENT", "LUANTI_BIN")  # first one set wins
DEFAULT_SIZE = 1600 if sys.platform == "darwin" else 2160
# Run as a child only: capture.py needs Pillow.
CAPTURE = os.path.join(HERE, "devtools", "screenshot", "capture.py")
CAPTURE_UNSETTLED = 3
CAPTURE_LIMIT = 900  # backstop; capture.py has its own shorter limits
STOP_GRACE = 10
# The server's info line that names the game folder it loaded.
GAME_LINE_RE = re.compile(r"- game:[ \t]+(.+?)[ \t]*$", re.M)


class WrongGame(Exception):
    pass


def check_game_path(text, games):
    """Raise WrongGame when log TEXT shows a game loaded from outside GAMES.

    Luanti searches its own games/ folders before $LUANTI_GAME_PATH, so an
    install of the same name would be photographed instead of the ref.
    """
    root = os.path.realpath(games) + os.sep
    for path in GAME_LINE_RE.findall(text):
        if not os.path.realpath(path).startswith(root):
            raise WrongGame("Luanti loaded %s instead of the ref; move that installed game away" % path)


def private_env(env, tmp):
    """ENV with every Luanti user and cache folder inside TMP."""
    env = dict(env, TMPDIR=tmp)
    env.pop("MINETEST_USER_PATH", None)
    for name, sub in (("HOME", "home"), ("LUANTI_USER_PATH", "user"), ("XDG_CACHE_HOME", "cache"),
                      ("XDG_CONFIG_HOME", "config"), ("XDG_DATA_HOME", "data")):
        env[name] = os.path.join(tmp, sub)
        os.makedirs(env[name], exist_ok=True)
    return env


def ps_states():
    """Yield (pid, pgid, state) from `ps`, for systems without /proc (macOS)."""
    try:
        out = subprocess.check_output(["ps", "-A", "-o", "pid=,pgid=,state="], universal_newlines=True)
    except (OSError, subprocess.CalledProcessError):
        return
    for line in out.splitlines():
        words = line.split()
        if len(words) == 3 and words[0].isdigit() and words[1].isdigit():
            yield int(words[0]), int(words[1]), words[2]  # state may carry flags: "Z+"


def group_members(pgid):
    """Live processes of process group PGID."""
    try:
        names = os.listdir(dr.PROC)
    except OSError:
        return {pid for pid, group, state in ps_states() if group == pgid and not state.startswith("Z")}
    found = set()
    for name in names:
        if not name.isdigit():
            continue
        try:
            with open(os.path.join(dr.PROC, name, "stat"), errors="replace") as f:
                state, _, group = f.read().rsplit(")", 1)[1].split()[:3]
        except (OSError, ValueError, IndexError):
            continue
        if state != "Z" and int(group) == pgid:
            found.add(int(name))
    return found


def alive(pid):
    if not os.path.isdir(dr.PROC):
        return any(p == pid and not state.startswith("Z") for p, _, state in ps_states())
    try:
        with open(os.path.join(dr.PROC, str(pid), "stat"), errors="replace") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return False


def stop(proc, interrupted):
    """End PROC's group; when INTERRUPTED, every descendant of this process too.

    SIGTERM first, so that Xvfb removes its lock file.
    """
    victims = group_members(proc.pid) if proc else set()
    if interrupted:
        victims.update(dr.descendants(os.getpid())[1:])
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for pid in victims:
            try:
                os.kill(pid, sig)
            except OSError:
                pass
        deadline = time.time() + STOP_GRACE
        while victims and time.time() < deadline:
            if proc:
                proc.poll()  # reap
            victims = {pid for pid in victims if alive(pid)}
            time.sleep(0.05)
    if proc:
        proc.kill()  # no-op once reaped; never hang if `ps` failed
        proc.wait()


def run_capture(cmd, env, out_path, limit=CAPTURE_LIMIT):
    """Run CMD with output to OUT_PATH; return its status, leaving no process behind."""
    proc, interrupted = None, True
    try:
        with open(out_path, "w") as out:
            proc = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=out,
                                    stderr=subprocess.STDOUT, start_new_session=True)
        status = proc.wait(timeout=limit)
        interrupted = False
        return status
    finally:
        with dr.deferred_signals():
            stop(proc, interrupted)


def capture_reason(text):
    """The last `capture:` line of TEXT, else its last line."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    ours = [ln[len("capture:"):].strip() for ln in lines if ln.startswith("capture:")]
    return (ours or lines or ["no message from capture.py"])[-1]


def remove_file(path):
    if os.path.islink(path) or os.path.isfile(path):
        os.remove(path)


def build_world(game_repo, ref, name, into, tools, args, tmp, log):
    """Build REF under INTO as `release` does; return build()'s report line.

    A failed build leaves its server output in LOG.
    """
    server, flag = tools["server"], tools["server_flag"] + ["--info"]
    stage = os.path.join(into, devkit_release.STAGING, name)
    games = os.path.join(stage, "games")

    def exec_fn(cmd, env, cwd, timeout, console):
        status = dr.exec_runner(cmd, private_env(env, tmp), cwd, timeout, console)
        check_game_path(devkit_release.read_text(console), games)
        return status

    def save_log():
        text = "".join(devkit_release.read_text(os.path.join(stage, n)) for n in ("build.log", "console.txt"))
        if text:
            devkit_release.write_text(log, text)
        return bool(text)

    try:
        line = devkit_release.build(game_repo, ref, into, server, flag, "0,0,0", dr.DEFAULT_TIMEOUT,
                                    exec_fn=exec_fn, layout="diagonal",
                                    options=["freeze", "light"] + ([] if args.terrain or args.mapgen else ["void"]),
                                    mapgen=args.mapgen, name=name, tag_format=args.tag_format)
    except WrongGame:
        save_log()
        raise
    if line.startswith("OK"):
        return line
    saved = save_log()
    line = "; ".join(part.strip() for part in line.splitlines() if part.strip())
    old = os.path.join(stage, "build.log")
    line = line.replace(old, log) if saved else line.replace(", see " + old, "")
    return line if line.startswith("FAIL") else "FAIL " + line


@contextlib.contextmanager
def outputs(stem):
    """Yield (png, log, tmp) for one picture; remove the temporary files after."""
    png, log = stem + ".png", stem + ".log"
    for path in (png, log, log + ".first"):  # nothing stale may survive a failure
        remove_file(path)
    tmp = os.path.abspath(tempfile.mkdtemp(prefix="devkit_screenshot."))
    try:
        yield png, log, tmp
    finally:
        with dr.deferred_signals():  # a second signal must not cut cleanup short
            remove_file(png + ".part")
            shutil.rmtree(tmp, ignore_errors=True)


def photograph(world, games, png, log, tmp, tools, args, note=""):
    """Capture WORLD, whose game is in GAMES, to PNG; return the report line."""
    shot = os.path.join(tmp, "shot.png")
    cmd = [sys.executable, CAPTURE, world, games, shot, "--client", tools["client"],
           "--size", str(args.size), "--log", log,
           "--set", "debug_log_level=info"]  # for check_game_path
    if args.transparent:
        cmd.append("--transparent")
    if args.sky is not None:
        cmd.append("--sky=" + args.sky)
    if args.settle_timeout is not None:
        cmd += ["--settle-timeout", str(args.settle_timeout)]
    output = os.path.join(tmp, "capture.txt")
    try:
        status = run_capture(cmd, private_env(os.environ, tmp), output)
        check_game_path(devkit_release.read_text(log), games)
    except subprocess.TimeoutExpired:
        return "FAIL capture took over %d s" % CAPTURE_LIMIT
    except WrongGame as e:
        return "FAIL %s" % e
    if status not in (0, CAPTURE_UNSETTLED) or not os.path.isfile(shot):
        seen = ", see " + log if os.path.isfile(log) else ""
        return "FAIL %s%s" % (capture_reason(devkit_release.read_text(output)), seen)
    part = png + ".part"
    shutil.copyfile(shot, part)
    os.replace(part, png)
    if status == CAPTURE_UNSETTLED:
        return "UNSETTLED %s saved, but still changing%s" % (png, note)
    return "OK %s%s" % (png, note)


def shoot(game_repo, ref, name, profile, tools, args):
    """Build and screenshot REF; return its report line without the ref."""
    with outputs(os.path.join(args.out, profile.world_prefix + name)) as (png, log, tmp):
        into = os.path.join(tmp, "install")
        for sub in ("games", "worlds"):
            os.makedirs(os.path.join(into, sub))
        try:
            built = build_world(game_repo, ref, name, into, tools, args, tmp, log)
        except WrongGame as e:
            return "FAIL %s" % e
        if not built.startswith("OK"):
            return built
        # build()'s line carries the compat shims in use.
        compat = re.search(r" \(with compat: [^)]*\)", built)
        return photograph(os.path.join(into, "worlds", profile.world_prefix + name),
                          os.path.join(into, "games"), png, log, tmp, tools, args,
                          compat.group(0) if compat else "")


def can_render(binary):
    """Client builds list --server among their options; server builds do not."""
    try:
        return bool(devkit_release.server_flag(binary))
    except OSError:
        return False


def python_runs(code):
    """True when CODE succeeds in the Python that will run capture.py."""
    return subprocess.run([sys.executable, "-c", code], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL).returncode == 0


def pillow_grabs():
    """True when this Python has a Pillow that can grab an X display."""
    return python_runs("from PIL import Image, ImageChops, ImageGrab, features; assert features.check('xcb')")


def mac_modules():
    """True when this Python has what capture.py imports on macOS."""
    return python_runs("from PIL import Image, ImageChops, ImageGrab; import Quartz, AppKit")


def pick_client(flag):
    """Return (client or None, what named it)."""
    if flag:
        return flag, "--client"
    for name in CLIENT_ENVS:
        if os.environ.get(name):
            return os.environ[name], "$" + name
    return None, None


def find_tools(client, need_server=True):
    """Return ({client, server, server_flag}, [what is missing])."""
    missing, tools = [], {}
    client, source = pick_client(client)
    found = shutil.which(os.path.expanduser(client)) if client else None
    if not client:
        missing.append("no Luanti client: give --client or set $%s or $%s" % CLIENT_ENVS)
    elif not found:
        missing.append("Luanti client not found or not executable: %s (from %s)" % (client, source))
    elif not can_render(found):
        missing.append("not a Luanti client that can render (a server build cannot): %s (from %s)"
                       % (client, source))
    else:
        tools["client"] = os.path.abspath(found)
    server = devkit_release.find_server() if need_server else None
    if not need_server:
        pass
    elif server:
        tools["server"] = os.path.abspath(server)
        try:
            tools["server_flag"] = devkit_release.server_flag(tools["server"])
        except OSError as e:
            missing.append("cannot run the Luanti server: %s" % e)
    else:
        missing.append("no Luanti server found: set LUANTI_BIN or LUANTI_ROOT")
    mac = sys.platform == "darwin"
    program = "screencapture" if mac else "Xvfb"
    if not shutil.which(program):
        missing.append("%s is not on PATH" % program)
    if mac:
        if not mac_modules():
            missing.append("%s cannot import PIL, Quartz and AppKit; activate the venv "
                           "that has them (docs/SCREENSHOTS.md)" % sys.executable)
    elif not pillow_grabs():
        missing.append("%s cannot import Pillow with X support" % sys.executable)
    return tools, missing


def build_parser():
    ap = dr._Parser(prog="devkit screenshot", usage=USAGE, description=__doc__.split("\n")[0])
    ap.add_argument("--client", metavar="BIN", help="Luanti client or AppRun that can render (default $%s, else $%s)" % CLIENT_ENVS)
    ap.add_argument("--out", metavar="DIR", help="folder for the .png and .log files (default: current directory)")
    ap.add_argument("--size", type=int, default=DEFAULT_SIZE, metavar="N", help="width and height in pixels (default: 2160 on Linux, 1600 on macOS)")
    ap.add_argument("--sky", metavar="COLOR", help="plain background (default #808080); \"\" keeps the game's sky")
    ap.add_argument("--transparent", action="store_true", help="transparent background, from shots on a black and a white sky")
    ap.add_argument("--terrain", action="store_true", help="keep what the game generates (default: only the grid)")
    ap.add_argument("--mapgen", metavar="NAME", help="world mapgen, such as v7; implies --terrain")
    ap.add_argument("--settle-timeout", type=int, metavar="SEC", help="longest wait for an unchanging picture (default 90)")
    ap.add_argument("--compat", metavar="NAMES", help="shims for old releases: %s (default $DEVKIT_COMPAT)" % ", ".join(devkit_compat.available()))
    ap.add_argument("--all", action="store_true", help="every release world `release` made; lists the tags without one")
    devkit_release.add_root_argument(ap, "with --all: Luanti user folder that holds them (default $%s, else Luanti's own)" % paths.LUANTI_ENV)
    ap.add_argument("--tag-format", metavar="FORMAT", help="as given to release")
    ap.add_argument("refs", metavar="REF", nargs="*", help="tags, branches or commits")
    ap.add_argument_group("game selection", paths.GAME_REPO_NOTE)
    ap.add_argument_group("server", paths.SERVER_NOTE)
    return ap


def parse_args(argv):
    """Return the validated namespace; raise UsageError."""
    args = build_parser().parse_args(list(argv))
    if args.transparent and args.sky is not None:
        raise dr.UsageError("give --sky or --transparent, not both")
    if args.all and args.refs:
        raise dr.UsageError("give REFs or --all, not both")
    if not (args.all or args.refs):
        raise dr.UsageError("missing REF (or --all)")
    if args.all:
        given = ["--" + o for o in BUILD_OPTIONS if getattr(args, o) not in (None, False)]
        if given:
            raise dr.UsageError("--all builds nothing; drop %s" % ", ".join(given))
        args.into = devkit_release.resolve_into(args.into)
    elif args.into is not None:
        raise dr.UsageError("--luanti-root goes with --all")
    if args.tag_format:
        try:
            devkit_profile.releases.format_regex(args.tag_format)
        except ValueError as e:
            raise dr.UsageError(str(e))
    for ref in args.refs:
        if not dr.REF_RE.match(ref):
            raise dr.UsageError("bad ref: %s" % ref)
    if args.size < 1:
        raise dr.UsageError("--size must be a positive number")
    if args.settle_timeout is not None and args.settle_timeout < 0:
        raise dr.UsageError("--settle-timeout cannot be negative")
    if args.out == "":
        raise dr.UsageError("--out needs a directory")
    args.out = os.path.abspath(os.path.expanduser(args.out or "."))
    if args.mapgen and not re.match(r"^[a-z0-9_]+\Z", args.mapgen):
        raise dr.UsageError("bad --mapgen: %s" % args.mapgen)
    if not args.all:
        try:
            devkit_compat.parse(os.environ.get(devkit_compat.ENV) if args.compat is None else args.compat)
        except ValueError as e:
            raise dr.UsageError(str(e))
    return args


def release_installs(into, profile):
    """Sort the release installs in INTO.

    Return (names with a world to photograph, {name: why not}, names with a game only).
    """
    def ours(name):
        game = devkit_release.install_paths(into, name, profile)[0]
        source = devkit_profile.conf_value(devkit_release.read_text(os.path.join(game, "game.conf")),
                                           devkit_profile.SOURCE_KEY)
        # Another game's prefix may start with this one.
        return devkit_release.is_release_game(game, name, profile) and source in ("", profile.name)

    ready, broken, game_only = [], {}, []
    for name in devkit_installs.showcase_worlds(into, profile):
        world = devkit_release.install_paths(into, name, profile)[1]
        if not devkit_release.is_release_world(world, name, profile):
            continue  # a world the user copied or renamed
        if not ours(name):
            broken[name] = "no release game for this world"
        elif not os.path.isfile(os.path.join(world, "node_grid_positions.txt")):
            broken[name] = "no node grid in this world"
        else:
            ready.append(name)
    for name in devkit_release.installed_suffixes(into, profile):
        world = devkit_release.install_paths(into, name, profile)[1]
        if not os.path.lexists(world) and ours(name):
            game_only.append(name)

    def order(name):
        found = devkit_profile.SUFFIX_RE.match(name)
        numbers = [int(n) for n in found.group(1).split(".")] if found else []
        return (not found, numbers, name)

    return sorted(ready, key=order), broken, game_only


def left_out(game_repo, into, profile, ready, broken, game_only):
    """The lines naming the tags that --all did not photograph, and what to do."""
    rc, listed = dr.git(game_repo, "tag", "--sort=v:refname")
    tags = listed.split() if rc == 0 else []
    absent, unbuilt, skipped = [], [], []
    for tag in tags:
        def has(names):
            return devkit_profile.matching_names(tag, names, profile, tags)
        if has(ready):
            continue
        (skipped if has(broken) else unbuilt if has(game_only) else absent).append(tag)
    if not (absent or unbuilt or skipped):
        return []
    lines = ["tags not included (%d of %d):" % (len(absent + unbuilt + skipped), len(tags))]
    where = "--game-repo %s --luanti-root %s" % (shlex.quote(game_repo), shlex.quote(into))
    if absent:
        lines += ["  not installed: " + " ".join(absent),
                  "    add them: devkit release %s --all" % where]
    if unbuilt:
        lines += ["  game only, no world: " + " ".join(unbuilt),
                  "    `devkit remove` them, then `devkit release` them"]
    if skipped:
        lines.append("  skipped, see SKIP above: " + " ".join(skipped))
    return lines


def run_all(game_repo, profile, tools, args):
    """Photograph every release world in args.into; return the exit code."""
    into = args.into
    ready, broken, game_only = release_installs(into, profile)
    for name, why in sorted(broken.items()):
        print("%s: SKIP %s" % (name, why), flush=True)
    bad = bool(broken)
    games = os.path.join(into, "games")
    for name in ready:
        world = devkit_release.install_paths(into, name, profile)[1]
        try:
            with outputs(os.path.join(args.out, profile.world_prefix + name)) as (png, log, tmp):
                line = photograph(world, games, png, log, tmp, tools, args)
        except (OSError, subprocess.CalledProcessError) as e:
            line = "FAIL %s" % e
        print("%s: %s" % (name, line), flush=True)
        bad = bad or not line.startswith("OK")
    if not ready:
        print("devkit screenshot: no release worlds to photograph in %s" % into, file=sys.stderr)
        bad = True
    for line in left_out(game_repo, into, profile, ready, broken, game_only):
        print(line)
    return EXIT["unsupported"] if bad else EXIT["ok"]


def run(game_repo, args):
    """Do what ARGS ask; return the exit code."""
    if not (sys.platform.startswith("linux") or sys.platform == "darwin"):
        print("devkit screenshot: only Linux and macOS are supported", file=sys.stderr)
        return EXIT["error"]
    game_repo = os.path.abspath(game_repo)
    refs = list(dict.fromkeys(args.refs))
    for ref in refs:  # fail before any build
        if dr.git(game_repo, "rev-parse", "--verify", "--quiet", ref + "^{commit}")[0]:
            raise dr.UsageError(dr.unknown_ref_text(ref, takes_all=True))
    profile = devkit_release.load_profile(game_repo, args.tag_format)
    if args.all:
        if not args.into:  # reading only, so Luanti's own folder is safe to try
            args.into = paths.luanti_root()
            print("devkit screenshot: looking in %s (change with --luanti-root or $%s)"
                  % (args.into, paths.LUANTI_ENV), file=sys.stderr, flush=True)
        if not os.path.isdir(args.into):
            raise dr.UsageError("no such folder: %s" % shlex.quote(args.into))
    tools, missing = find_tools(args.client, need_server=not args.all)
    if missing:
        for text in missing:
            print("devkit screenshot: %s" % text, file=sys.stderr)
        return EXIT["error"]
    try:
        os.makedirs(args.out, exist_ok=True)
    except OSError as e:
        raise dr.UsageError("cannot create --out: %s" % e)
    if args.all:
        return run_all(game_repo, profile, tools, args)

    # Pad as `release` does: over every tag and every named ref.
    rc, listed = dr.git(game_repo, "tag")
    tags = listed.split() if rc == 0 else []
    widths = devkit_profile.pad_widths(list(dict.fromkeys(tags + refs)), profile)
    taken, bad = {}, False
    saved = os.environ.get(devkit_compat.ENV)
    if args.compat is not None:
        os.environ[devkit_compat.ENV] = args.compat  # build() reads it
    try:
        for ref in refs:
            name = devkit_profile.install_name(ref, profile, widths)
            if taken.setdefault(name, ref) != ref:
                line = "FAIL same file names (%s) as %s" % (profile.world_prefix + name, taken[name])
            else:
                try:
                    line = shoot(game_repo, ref, name, profile, tools, args)
                except (OSError, subprocess.CalledProcessError, tarfile.TarError) as e:
                    line = "FAIL %s" % e
            print("%s: %s" % (ref, line), flush=True)
            bad = bad or not line.startswith("OK")
    finally:
        if saved is None:
            os.environ.pop(devkit_compat.ENV, None)
        else:
            os.environ[devkit_compat.ENV] = saved
    return EXIT["unsupported"] if bad else EXIT["ok"]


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
        print("devkit screenshot: %s\nusage: %s" % (e, USAGE), file=sys.stderr)
        return EXIT["usage"]
    except KeyboardInterrupt:
        print("devkit screenshot: interrupted; temporary files removed", file=sys.stderr)
        return EXIT["interrupted"]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
