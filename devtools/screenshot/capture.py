#!/usr/bin/env python3
"""Screenshot a showcase world's node grid with a real client.

See docs/SCREENSHOTS.md. Needs Pillow, a Luanti client, and either Linux with
Xvfb or macOS with pyobjc and Screen Recording permission.
--transparent shoots a black and a white sky and solves for alpha.
Exit status: 0 settled, 3 saved but still changing, 1 failed.
"""
import argparse
import io
import math
import os
import re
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
MAC_TITLE_MAX = 80  # pixels
MAC_EDGE_ROWS = 2  # darkened under the title bar
MAC_TITLE_SHADOW = 2  # content rows the title bar darkens
MAC_WINDOW_WAIT = 5  # seconds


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


BLACK, WHITE = "#000000", "#ffffff"
SKY_SLACK = 8  # how far a shot background may be from the color asked for
SKY_FILE = "screenshot_sky"  # camera.lua reads it from the world folder


def corner_color(image):
    """Return the RGB shared by all four corners, or None if they differ."""
    right, bottom = image.width - 1, image.height - 1
    corners = [image.getpixel(xy) for xy in
               ((0, 0), (right, 0), (0, bottom), (right, bottom))]
    if any(max(c) - min(c) > 2 for c in zip(*corners)):
        return None
    return corners[0]


def is_sky(image, level):
    color = corner_color(image)
    return color is not None and all(abs(c - level) <= SKY_SLACK
                                     for c in color)


def combine(black, white):
    """Return RGBA from two RGB shots that differ only in the background.

    A pixel is shot = alpha * node + (1 - alpha) * sky, so the change between
    the two skies gives (1 - alpha), and the black shot is alpha * node.
    """
    low, high = corner_color(black), corner_color(white)
    change = ImageChops.subtract(white, black).split()
    # Scale by the sky colors actually shot, not the ones asked for.
    change = Image.merge("RGB", [
        band.point(lambda v, span=h - l: min(255, round(v * 255 / span)))
        for band, l, h in zip(change, low, high)])
    alpha = ImageChops.invert(change.convert("L"))
    color = ImageChops.subtract(black, Image.new("RGB", black.size, low))
    # "RGBa" is premultiplied alpha; converting divides the color back out.
    return Image.merge("RGBa", color.split() + (alpha,)).convert("RGBA")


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


def stop(proc):
    proc.terminate()
    try:
        proc.wait(20)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def free_display():
    for n in range(90, 200):
        if not os.path.exists("/tmp/.X%d-lock" % n):
            return ":%d" % n
    raise SystemExit("no free X display")


def check_window_fits(size, scale, title, visible):
    """Raise RuntimeError if the window would not fit the screen.

    size is in pixels; title and visible (width, height) are in points.
    """
    width, height = visible
    if size / scale > width or size / scale + title > height:
        largest = int(min(width, height - title) * scale)
        raise RuntimeError("--size %d does not fit the screen; the largest "
                           "size that fits is %d" % (size, largest))


def finish_mac_capture(image, size):
    """Turn a window capture, title bar included, into a size x size RGB."""
    if image.width != size or not 0 < image.height - size <= MAC_TITLE_MAX:
        raise RuntimeError(
            "window capture: expected width %d and height %d to %d, got %dx%d"
            % (size, size + 1, size + MAC_TITLE_MAX, image.width,
               image.height))
    profile = image.info.get("icc_profile")
    content = image.convert("RGBA").crop(
        (0, image.height - size, size, image.height))
    # Repeat the first clean row over them to keep the size.
    clean = content.crop((0, MAC_EDGE_ROWS, size, MAC_EDGE_ROWS + 1))
    for y in range(MAC_EDGE_ROWS):
        content.paste(clean, (0, y))
    # Repeat the first clean row, which keeps the frame size.
    clean = content.crop((0, MAC_TITLE_SHADOW, size, MAC_TITLE_SHADOW + 1))
    for y in range(MAC_TITLE_SHADOW):
        content.paste(clean, (0, y))
    # The rounded corners are transparent; the left-edge middle is sky.
    sky = content.getpixel((0, size // 2))[:3] + (255,)
    result = Image.alpha_composite(
        Image.new("RGBA", content.size, sky), content).convert("RGB")
    if profile:
        # The capture is in the display's color space, F12 shots are not.
        from PIL import ImageCms
        try:
            result = ImageCms.profileToProfile(
                result, ImageCms.ImageCmsProfile(io.BytesIO(profile)),
                ImageCms.createProfile("sRGB"), outputMode="RGB")
        except (ImageCms.PyCMSError, OSError) as err:
            raise RuntimeError("cannot convert the capture to sRGB: %s" % err)
    result.info.clear()  # save() would embed a leftover profile
    return result


class LinuxXvfbBackend:
    """A private X display for one launch of the client."""

    def __init__(self, size):
        self.size = size
        self.display = None
        self.xvfb = None

    def start(self):
        self.display = free_display()
        self.xvfb = subprocess.Popen(
            ["Xvfb", self.display, "-screen", "0",
             "%dx%dx24" % (self.size, self.size)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(1)

    def client_env(self, env):
        """Call after start(), which picks the display."""
        return dict(env, DISPLAY=self.display, ALSOFT_DRIVERS="null")

    def launched(self, client_proc):
        pass  # the whole display is grabbed, so the window is not needed

    def check_ready(self, log_text):
        pass  # the Xvfb screen fixes the frame size

    def grab(self, tmp_shot):
        # tmp_shot is for backends that can only capture to a file.
        return ImageGrab.grab(xdisplay=self.display).convert("RGB")

    def stop(self):
        if self.xvfb is not None:
            stop(self.xvfb)


class MacWindowBackend:
    """The client's own window on the logged-in macOS desktop."""

    def __init__(self, size):
        self.size = size
        self.scale = None
        self.client = None
        self.quartz = None

    def start(self):
        """Check everything that can fail before the client is launched."""
        try:
            import AppKit
            import Quartz
        except ImportError as err:
            raise RuntimeError(
                "%s; run: %s -m pip install pyobjc-framework-Quartz "
                "pyobjc-framework-Cocoa" % (err, sys.executable))
        self.quartz = Quartz
        if not Quartz.CGPreflightScreenCaptureAccess():
            raise RuntimeError(
                "no Screen Recording permission; allow your terminal in System "
                "Settings > Privacy & Security, then restart it")
        screens = AppKit.NSScreen.screens()
        if not screens:
            raise RuntimeError("no screen; log in to the desktop and wake the "
                               "display")
        self.scale = screens[0].backingScaleFactor()
        visible = screens[0].visibleFrame().size
        content = AppKit.NSMakeRect(0, 0, 500, 500)
        framed = AppKit.NSWindow.frameRectForContentRect_styleMask_(
            content, AppKit.NSWindowStyleMaskTitled)
        # May read higher than the real title bar, which only errs safe.
        check_window_fits(self.size, self.scale, framed.size.height - 500,
                          (visible.width, visible.height))

    def client_env(self, env):
        return env

    def launched(self, client_proc):
        self.client = client_proc  # its window does not exist yet

    def check_ready(self, log_text):
        """Require the render size that camera.lua logged to be size x size."""
        found = re.findall(r"SCREENSHOT window (\d+)x(\d+)", log_text)
        if not found:
            raise RuntimeError("the client did not report its window size; "
                               "use Luanti 5.7 or newer")
        width, height = map(int, found[-1])
        if (width, height) != (self.size, self.size):
            raise RuntimeError(
                "the client rendered %dx%d, not %dx%d; use a --size divisible "
                "by %g and do not resize the window"
                % (width, height, self.size, self.size, self.scale))

    def window_id(self):
        quartz = self.quartz
        options = (quartz.kCGWindowListOptionOnScreenOnly
                   | quartz.kCGWindowListExcludeDesktopElements)
        deadline = time.time() + MAC_WINDOW_WAIT
        while True:
            windows = [
                w for w in quartz.CGWindowListCopyWindowInfo(
                    options, quartz.kCGNullWindowID) or ()
                if w.get("kCGWindowLayer") == 0
                and w.get("kCGWindowOwnerPID") == self.client.pid]
            if windows:
                largest = max(windows, key=lambda w: (
                    w["kCGWindowBounds"]["Width"]
                    * w["kCGWindowBounds"]["Height"]))
                return largest["kCGWindowNumber"]
            if self.client.poll() is not None:
                raise NotReady("client exited before its window was captured")
            if time.time() > deadline:
                raise RuntimeError(
                    "no client window on screen; unminimize it, stay on its "
                    "Space and keep the display awake")
            time.sleep(0.2)

    def grab(self, tmp_shot):
        window = self.window_id()
        if os.path.exists(tmp_shot):
            os.remove(tmp_shot)  # never accept the previous grab
        # -o drops the window shadow
        done = subprocess.run(
            ["screencapture", "-x", "-o", "-l%d" % window, tmp_shot],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            universal_newlines=True, errors="replace")
        if done.returncode or not os.path.isfile(tmp_shot):
            raise RuntimeError("screencapture failed (status %d): %s" % (
                done.returncode,
                " ".join(done.stderr.split()) or "no file written"))
        with Image.open(tmp_shot) as image:
            image.load()
            return finish_mac_capture(image, self.size)

    def stop(self):
        pass  # the window closes with the client


def make_backend(size):
    if sys.platform.startswith("linux"):
        return LinuxXvfbBackend(size)
    if sys.platform == "darwin":
        return MacWindowBackend(size)
    raise RuntimeError("no capture backend for %s" % sys.platform)


def settings_for(args, tmp):
    conf = {
        "screen_w": args.size, "screen_h": args.size,
        "autosave_screensize": "false", "fullscreen": "false",
        "enable_sound": "false", "name": "singleplayer",
        "time_speed": 0, "enable_damage": "false", "enable_fog": "false",
        "viewing_range": args.viewing_range,
        "max_block_send_distance": args.send_distance,
        "screenshot_path": tmp + "/shots",
        "showcase_freeze": "true",  # for the freeze.lua that camera.lua loads
    }
    # A game's minetest.conf may turn these on; each one moves the picture.
    for effect in ("waving_water", "waving_leaves", "waving_plants",
                   "auto_exposure", "dynamic_shadows"):
        conf["enable_" + effect] = "false"
    if args.transparent:
        # These make node pixels depend on what surrounds them.
        for effect in ("enable_bloom", "enable_volumetric_lighting",
                       "debanding"):
            conf[effect] = "false"
        conf["tone_mapping"] = "false"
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
    color = BLACK if args.transparent else args.sky
    sky = '"%s"' % color if color else "nil"
    return ("local CAM = { pos = { x = %r, y = %r, z = %r }, fov = %r,\n"
            "\tzoom_fov = %r, sky = %s, fog_distance = %d }\n"
            % (pos[0], pos[1], pos[2], fov, args.zoom_fov, sky,
               args.fog_distance))


def wait_ready(args, client, log, backend):
    """Wait for camera.lua to report the scene ready."""
    start = time.time()
    while "SCREENSHOT ready" not in read_text(log):
        if client.poll() is not None:
            raise NotReady("client exited before the scene was ready")
        if time.time() - start > args.timeout:
            raise NotReady("no ready message in %ds" % args.timeout)
        time.sleep(0.5)
    backend.check_ready(read_text(log))
    time.sleep(args.delay)


def settle(args, backend, tmp_shot, level=None):
    """Return (image, settled) once the picture stops changing.

    With level, only count frames whose background is that gray level.
    """
    deadline = time.time() + args.settle_timeout
    anchor, streak = None, 0
    while True:
        image = backend.grab(tmp_shot)
        # Compare with the start of the quiet streak, so slow drift counts.
        if anchor is not None and not differs(anchor, image, args.tolerance):
            streak += 1
        else:
            anchor, streak = image, 0
        # Far or missing nodes leave a flat frame with 1-level noise.
        blank = all(hi - lo <= 2 for lo, hi in image.getextrema())
        ready = level is None or is_sky(image, level)
        if streak >= args.quiet and ready and not blank:
            return image, True
        if time.time() > deadline:
            if blank:
                raise RuntimeError("frame is one solid color")
            if not ready:
                raise RuntimeError(
                    "the corners are not plain sky of gray level %d; is "
                    "something in front of it?" % level)
            return image, False
        time.sleep(1)


def shoot(args, backend, tmp_shot, sky_file):
    """Return (image, settled) for the scene that is ready on screen."""
    if not args.transparent:
        return settle(args, backend, tmp_shot)

    def under(color, level):
        with open(sky_file, "w") as f:
            f.write(color)
        return settle(args, backend, tmp_shot, level)

    black, first = settle(args, backend, tmp_shot, 0)
    white, second = under(WHITE, 255)
    again, third = under(BLACK, 0)
    # Anything that moved between the shots would corrupt the alpha.
    still = not differs(black, again, args.tolerance)
    return combine(black, white), first and second and third and still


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
    backend = make_backend(args.size)
    tmp = tempfile.mkdtemp(prefix="screenshot-")
    client = None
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
        shutil.copy(os.path.join(HERE, os.pardir, "freeze.lua"), mod)
        with open(tmp + "/client.conf", "w") as f:
            f.writelines("%s = %s\n" % kv
                         for kv in settings_for(args, tmp).items())
        if os.path.exists(tmp + "/world/" + SKY_FILE):
            os.remove(tmp + "/world/" + SKY_FILE)
        backend.start()
        env = backend.client_env(dict(
            os.environ, HOME=tmp + "/home", LUANTI_USER_PATH=tmp + "/user",
            LUANTI_GAME_PATH=os.path.abspath(args.games)))
        log = tmp + "/client.log"
        with open(tmp + "/client.out", "w") as out:
            client = subprocess.Popen(
                [args.client, "--config", tmp + "/client.conf", "--world",
                 tmp + "/world", "--go", "--logfile", log],
                env=env, stdout=out, stderr=subprocess.STDOUT)
        try:
            backend.launched(client)
            start = time.time()
            wait_ready(args, client, log, backend)
            image, settled = shoot(args, backend, tmp + "/grab.png",
                                   tmp + "/world/" + SKY_FILE)
            seconds = time.time() - start
        finally:
            if args.log and os.path.exists(log):
                shutil.copy(log, args.log)
        image.save(args.out)
        print("%s %dx%d fov=%.3f dist=%g %s after %.1fs" % (
            args.out, image.width, image.height, fov, distance,
            "settled" if settled else "STILL CHANGING", seconds))
        return 0 if settled else 3
    finally:
        try:
            # The client goes first: it needs the display until it exits.
            if client is not None:
                stop(client)
        finally:
            backend.stop()
            shutil.rmtree(tmp, ignore_errors=True)


def parser():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("world", help="showcase world with node_grid_positions.txt")
    p.add_argument("games", help="directory holding the world's game")
    p.add_argument("out", help="PNG to write")
    p.add_argument("--client", required=True, help="Luanti client or AppRun")
    p.add_argument("--size", type=int,
                   default=1600 if sys.platform == "darwin" else 2160,
                   help="width and height in pixels (default %(default)s)")
    p.add_argument("--distance", type=float,
                   help="camera distance in nodes (default: from grid size)")
    p.add_argument("--margin", type=float, default=0.04)
    background = p.add_mutually_exclusive_group()
    background.add_argument("--sky", default="#808080",
                            help="plain sky color; empty keeps the game's sky")
    background.add_argument("--transparent", action="store_true",
                            help="save RGBA with a transparent background")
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
