#!/usr/bin/env python3
"""Screenshot a showcase world's node grid with a real client on Xvfb.

See docs/SCREENSHOTS.md. Needs Linux, Xvfb, Pillow and a Luanti client.
Exit status: 0 settled, 3 saved but still changing, 1 failed.
"""
import argparse
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time

from PIL import Image, ImageChops, ImageGrab

HERE = os.path.dirname(os.path.abspath(__file__))
EYE_HEIGHT = 1.625
# camera.cpp: clamp(sqrt(1.6 / aspect), 1, 1.4) on a square window
FOV_MULT = math.sqrt(1.6)


def unit(x, y, z):
    n = math.sqrt(x * x + y * y + z * z)
    return (x / n, y / n, z / n)


F, R, U = unit(1, -1, 1), unit(1, 0, -1), unit(1, 2, 1)


def dot(a, b):
    return sum(i * j for i, j in zip(a, b))


def frame(nodes, dist, margin):
    """Return (player position, set_fov degrees) centering the nodes."""
    mid = [sum(c) / len(nodes) for c in zip(*nodes)]
    corners = [[n[i] - mid[i] + (((k >> i) & 1) - 0.5) for i in range(3)]
               for n in nodes for k in range(8)]
    a = b = 0.0
    # Perspective shifts the extents, so re-center a few times.
    for _ in range(8):
        proj = []
        for c in corners:
            d = dist + dot(c, F)
            proj.append(((dot(c, R) - a) / d, (dot(c, U) - b) / d))
        xs, ys = zip(*proj)
        a += (min(xs) + max(xs)) / 2 * dist
        b += (min(ys) + max(ys)) / 2 * dist
    half = max(max(map(abs, xs)), max(map(abs, ys))) * (1 + margin)
    fov = math.degrees(2 * math.atan(half)) / FOV_MULT
    eye = [mid[i] + a * R[i] + b * U[i] - dist * F[i] for i in range(3)]
    eye[1] -= EYE_HEIGHT
    return eye, fov


def auto_distance(nodes):
    """Scale with the grid to limit perspective, but keep a floor."""
    span = max(max(c) - min(c) for c in zip(*nodes))
    return max(40.0, 4.0 * span)


def read_nodes(path):
    with open(path) as f:
        return [tuple(map(int, line.split())) for line in f if line.strip()]


class NotReady(RuntimeError):
    """The client never reported the scene ready; worth one more launch."""


def differs(a, b, tolerance):
    return max(hi for _, hi in ImageChops.difference(a, b).getextrema()) > tolerance


def read_text(path):
    try:
        with open(path, errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def free_display():
    for n in range(90, 200):
        if not os.path.exists("/tmp/.X%d-lock" % n):
            return ":%d" % n
    raise SystemExit("no free X display")


def stop(proc):
    proc.terminate()
    try:
        proc.wait(20)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def settings_for(args, tmp):
    conf = {
        "screen_w": args.size, "screen_h": args.size,
        "autosave_screensize": "false", "fullscreen": "false",
        "enable_sound": "false", "name": "singleplayer",
        "time_speed": 0, "enable_damage": "false", "enable_fog": "false",
        "viewing_range": args.viewing_range,
        "max_block_send_distance": args.send_distance,
        "screenshot_path": tmp + "/shots",
    }
    # A game's minetest.conf may turn these on; each one moves the picture.
    for effect in ("waving_water", "waving_leaves", "waving_plants",
                   "auto_exposure", "dynamic_shadows"):
        conf["enable_" + effect] = "false"
    # Some trimmed clients lack the CJK font and print errors on screen.
    fonts = os.path.join(os.path.dirname(os.path.realpath(args.client)),
                         "share", "luanti", "fonts")
    spare = os.path.join(fonts, "Arimo-Regular.ttf")
    cjk = os.path.join(fonts, "DroidSansFallbackFull.ttf")
    if os.path.isfile(spare) and not os.path.isfile(cjk):
        conf["fallback_font_path"] = spare
    for item in args.set:
        key, _, value = item.partition("=")
        conf[key.strip()] = value.strip()
    return conf


def lua_header(args, pos, fov):
    sky = '"%s"' % args.sky if args.sky else "nil"
    return ("local CAM = { pos = { x = %r, y = %r, z = %r }, fov = %r,\n"
            "\tzoom_fov = %r, sky = %s, fog_distance = %d }\n"
            % (pos[0], pos[1], pos[2], fov, args.zoom_fov, sky,
               args.fog_distance))


def wait_and_grab(args, client, log, display):
    """Return (image, settled, seconds) or raise RuntimeError."""
    start = time.time()
    while "SCREENSHOT ready" not in read_text(log):
        if client.poll() is not None:
            raise NotReady("client exited before the scene was ready")
        if time.time() - start > args.timeout:
            raise NotReady("no ready message in %ds" % args.timeout)
        time.sleep(0.5)
    time.sleep(args.delay)
    deadline = time.time() + args.settle_timeout
    anchor, streak = None, 0
    while True:
        image = ImageGrab.grab(xdisplay=display).convert("RGB")
        # Compare with the start of the quiet streak, so slow drift counts.
        if anchor is not None and not differs(anchor, image, args.tolerance):
            streak += 1
        else:
            anchor, streak = image, 0
        # Far or missing nodes leave a flat frame with 1-level noise.
        blank = all(hi - lo <= 2 for lo, hi in image.getextrema())
        if streak >= args.quiet and not blank:
            return image, True, time.time() - start
        if time.time() > deadline:
            if blank:
                raise RuntimeError("frame is one solid color")
            return image, False, time.time() - start
        time.sleep(1)


def capture(args):
    world = os.path.abspath(args.world)
    nodes = read_nodes(os.path.join(world, "node_grid_positions.txt"))
    distance = args.distance or auto_distance(nodes)
    pos, fov = frame(nodes, distance, args.margin)
    if fov < 1:
        # camera.cpp clamps to 1 degree, which would shrink the grid
        raise RuntimeError("FOV %.3f is under 1; lower --distance" % fov)
    if args.log and os.path.exists(args.log):
        os.remove(args.log)
    try:
        return attempt(args, world, pos, fov, distance)
    except NotReady as err:
        kept = ""
        # Keep the failed log; the retry writes args.log again.
        if args.log and os.path.exists(args.log):
            first = args.log + ".first"
            os.replace(args.log, first)
            kept = " (first log: %s)" % first
        print("capture: %s; retrying once%s" % (err, kept), file=sys.stderr,
              flush=True)
    return attempt(args, world, pos, fov, distance)


def attempt(args, world, pos, fov, distance):
    """Launch once on a fresh copy of the world."""
    tmp = tempfile.mkdtemp(prefix="screenshot-")
    procs = []
    try:
        shutil.copytree(world, tmp + "/world")
        for name in ("players.sqlite", "players"):
            path = os.path.join(tmp, "world", name)
            if os.path.isdir(path):
                shutil.rmtree(path)
            elif os.path.exists(path):
                os.remove(path)
        mod = tmp + "/world/worldmods/zz_screenshot"
        os.makedirs(mod)
        os.makedirs(tmp + "/home")
        os.makedirs(tmp + "/shots")
        with open(mod + "/mod.conf", "w") as f:
            f.write("name = zz_screenshot\n")
        with open(os.path.join(HERE, "camera.lua")) as f:
            body = f.read()
        with open(mod + "/init.lua", "w") as f:
            f.write(lua_header(args, pos, fov) + body)
        with open(tmp + "/client.conf", "w") as f:
            f.writelines("%s = %s\n" % kv
                         for kv in settings_for(args, tmp).items())
        display = free_display()
        env = dict(os.environ, DISPLAY=display, HOME=tmp + "/home",
                   LUANTI_USER_PATH=tmp + "/user", ALSOFT_DRIVERS="null",
                   LUANTI_GAME_PATH=os.path.abspath(args.games))
        procs.append(subprocess.Popen(
            ["Xvfb", display, "-screen", "0", "%dx%dx24" % (args.size, args.size)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        time.sleep(1)
        log = tmp + "/client.log"
        with open(tmp + "/client.out", "w") as out:
            procs.append(subprocess.Popen(
                [args.client, "--config", tmp + "/client.conf", "--world",
                 tmp + "/world", "--go", "--logfile", log],
                env=env, stdout=out, stderr=subprocess.STDOUT))
        try:
            image, settled, seconds = wait_and_grab(args, procs[-1], log, display)
        finally:
            if args.log and os.path.exists(log):
                shutil.copy(log, args.log)
        image.save(args.out)
        print("%s %dx%d fov=%.3f dist=%g %s after %.1fs" % (
            args.out, image.width, image.height, fov, distance,
            "settled" if settled else "STILL CHANGING", seconds))
        return 0 if settled else 3
    finally:
        for proc in reversed(procs):
            stop(proc)
        shutil.rmtree(tmp, ignore_errors=True)


def parser():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("world", help="showcase world with node_grid_positions.txt")
    p.add_argument("games", help="directory holding the world's game")
    p.add_argument("out", help="PNG to write")
    p.add_argument("--client", required=True, help="Luanti client or AppRun")
    p.add_argument("--size", type=int, default=2160)
    p.add_argument("--distance", type=float,
                   help="camera distance in nodes (default: from grid size)")
    p.add_argument("--margin", type=float, default=0.04)
    p.add_argument("--sky", default="#808080",
                   help="plain sky color; empty keeps the game's sky")
    p.add_argument("--fog-distance", type=int, default=4000)
    p.add_argument("--viewing-range", type=int, default=1000)
    p.add_argument("--send-distance", type=int, default=64,
                   help="max_block_send_distance, in mapblocks")
    p.add_argument("--zoom-fov", type=float, default=1)
    p.add_argument("--delay", type=float, default=2,
                   help="seconds to wait after the ready message")
    p.add_argument("--quiet", type=int, default=5,
                   help="matching grabs, 1s apart, that count as settled")
    p.add_argument("--tolerance", type=int, default=1,
                   help="largest channel difference treated as unchanged")
    p.add_argument("--timeout", type=int, default=90)
    p.add_argument("--settle-timeout", type=int, default=90)
    p.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                   help="extra client/server setting")
    p.add_argument("--log", help="copy the client log here")
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        return capture(args)
    except (RuntimeError, OSError) as err:
        print("capture: %s" % err, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
