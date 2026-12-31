#!/usr/bin/env python3
"""Screenshot the node grid of releases: `devkit screenshot`.

    devkit screenshot [--game-repo DIR] [--client BIN] [--out DIR] [--size N]
                      [--sky COLOR] [--mapgen NAME] [--compat NAMES] REF...

For each REF it builds a showcase world as `release` does (frozen, diagonal
layout) in a temporary folder, photographs it with a real client and removes
the folder. It writes DIR/<release world name>.png and .log, and replaces files
of those names. Needs a Luanti client, a server and Pillow, plus:

  Linux  Xvfb; the client runs on a virtual display. --size defaults to 2160.
  macOS  screencapture and pyobjc (Quartz, AppKit); the client opens a window
         on the logged-in, unlocked desktop, and the terminal needs Screen
         Recording permission. --size defaults to 1600.

See docs/SCREENSHOTS.md.

Exit codes: 0 every ref OK, 1 a ref UNSETTLED or FAIL, 64 bad usage,
70 a tool is missing, 130 interrupted.
"""

import os
import re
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
import devkit_profile  # noqa: E402
import devkit_release  # noqa: E402
import devkit_run as dr  # noqa: E402
import paths  # noqa: E402

EXIT = dr.EXIT
USAGE = ("devkit screenshot [--game-repo DIR] [--client BIN] [--out DIR] [--size N] "
         "[--sky COLOR] [--mapgen NAME] [--compat NAMES] REF...")
CLIENT_ENV = "LUANTI_CLIENT"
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
                                    exec_fn=exec_fn, layout="diagonal", options=["freeze"],
                                    mapgen=args.mapgen, name=name)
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


def shoot(game_repo, ref, name, profile, tools, args):
    """Screenshot REF; return its report line without the ref."""
    stem = os.path.join(args.out, profile.world_prefix + name)
    png, log = stem + ".png", stem + ".log"
    for path in (png, log, log + ".first"):  # nothing stale may survive a failure
        remove_file(path)
    tmp = os.path.abspath(tempfile.mkdtemp(prefix="devkit_screenshot."))
    part = png + ".part"
    try:
        into = os.path.join(tmp, "install")
        for sub in ("games", "worlds"):
            os.makedirs(os.path.join(into, sub))
        built = build_world(game_repo, ref, name, into, tools, args, tmp, log)
        if not built.startswith("OK"):
            return built
        games = os.path.join(into, "games")
        shot = os.path.join(tmp, "shot.png")
        cmd = [sys.executable, CAPTURE, os.path.join(into, "worlds", profile.world_prefix + name), games,
               shot, "--client", tools["client"], "--size", str(args.size), "--log", log,
               "--set", "debug_log_level=info"]  # for check_game_path
        if args.sky is not None:
            cmd.append("--sky=" + args.sky)
        output = os.path.join(tmp, "capture.txt")
        try:
            status = run_capture(cmd, private_env(os.environ, tmp), output)
        except subprocess.TimeoutExpired:
            return "FAIL capture took over %d s" % CAPTURE_LIMIT
        check_game_path(devkit_release.read_text(log), games)
        if status not in (0, CAPTURE_UNSETTLED) or not os.path.isfile(shot):
            seen = ", see " + log if os.path.isfile(log) else ""
            return "FAIL %s%s" % (capture_reason(devkit_release.read_text(output)), seen)
        shutil.copyfile(shot, part)
        os.replace(part, png)
        # build()'s line carries the compat shims in use.
        compat = re.search(r" \(with compat: [^)]*\)", built)
        note = compat.group(0) if compat else ""
        if status == CAPTURE_UNSETTLED:
            return "UNSETTLED %s saved, but still changing%s" % (png, note)
        return "OK %s%s" % (png, note)
    except WrongGame as e:
        return "FAIL %s" % e
    finally:
        with dr.deferred_signals():  # a second signal must not cut cleanup short
            remove_file(part)
            shutil.rmtree(tmp, ignore_errors=True)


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


def find_tools(client):
    """Return ({client, server, server_flag}, [what is missing])."""
    missing, tools = [], {}
    client = client or os.environ.get(CLIENT_ENV)
    found = shutil.which(os.path.expanduser(client)) if client else None
    if not client:
        missing.append("no Luanti client: give --client or set $%s" % CLIENT_ENV)
    elif not found:
        missing.append("Luanti client not found or not executable: %s" % client)
    elif not can_render(found):
        missing.append("not a Luanti client that can render (a server build cannot): %s" % client)
    else:
        tools["client"] = os.path.abspath(found)
    server = devkit_release.find_server()
    if server:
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
            missing.append("%s cannot import PIL, Quartz and AppKit" % sys.executable)
    elif not pillow_grabs():
        missing.append("%s cannot import Pillow with X support" % sys.executable)
    return tools, missing


def build_parser():
    ap = dr._Parser(prog="devkit screenshot", usage=USAGE, description=__doc__.split("\n")[0])
    ap.add_argument("--client", metavar="BIN", help="Luanti client or AppRun that can render (default $%s)" % CLIENT_ENV)
    ap.add_argument("--out", metavar="DIR", help="folder for the .png and .log files (default: current directory)")
    ap.add_argument("--size", type=int, default=DEFAULT_SIZE, metavar="N", help="width and height in pixels (default: 2160 on Linux, 1600 on macOS)")
    ap.add_argument("--sky", metavar="COLOR", help="plain background (default #808080); \"\" keeps the game's sky")
    ap.add_argument("--mapgen", metavar="NAME", help="world mapgen, such as v7 (default singlenode, if the game allows it)")
    ap.add_argument("--compat", metavar="NAMES", help="shims for old releases: %s (default $DEVKIT_COMPAT)" % ", ".join(devkit_compat.available()))
    ap.add_argument("refs", metavar="REF", nargs="*", help="tags, branches or commits")
    ap.add_argument_group("game selection", paths.GAME_REPO_NOTE)
    ap.add_argument_group("server", paths.SERVER_NOTE)
    return ap


def parse_args(argv):
    """Return the validated namespace; raise UsageError."""
    args = build_parser().parse_args(list(argv))
    if not args.refs:
        raise dr.UsageError("missing REF")
    for ref in args.refs:
        if not dr.REF_RE.match(ref):
            raise dr.UsageError("bad ref: %s" % ref)
    if args.size < 1:
        raise dr.UsageError("--size must be a positive number")
    if args.out == "":
        raise dr.UsageError("--out needs a directory")
    args.out = os.path.abspath(os.path.expanduser(args.out or "."))
    if args.mapgen and not re.match(r"^[a-z0-9_]+\Z", args.mapgen):
        raise dr.UsageError("bad --mapgen: %s" % args.mapgen)
    try:
        devkit_compat.parse(os.environ.get(devkit_compat.ENV) if args.compat is None else args.compat)
    except ValueError as e:
        raise dr.UsageError(str(e))
    return args


def run(game_repo, args):
    """Do what ARGS ask; return the exit code."""
    if not (sys.platform.startswith("linux") or sys.platform == "darwin"):
        print("devkit screenshot: only Linux and macOS are supported", file=sys.stderr)
        return EXIT["error"]
    game_repo = os.path.abspath(game_repo)
    refs = list(dict.fromkeys(args.refs))
    for ref in refs:  # fail before any build
        if dr.git(game_repo, "rev-parse", "--verify", "--quiet", ref + "^{commit}")[0]:
            raise dr.UsageError(dr.unknown_ref_text(ref))
    profile = devkit_release.load_profile(game_repo)
    tools, missing = find_tools(args.client)
    if missing:
        for text in missing:
            print("devkit screenshot: %s" % text, file=sys.stderr)
        return EXIT["error"]
    try:
        os.makedirs(args.out, exist_ok=True)
    except OSError as e:
        raise dr.UsageError("cannot create --out: %s" % e)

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
