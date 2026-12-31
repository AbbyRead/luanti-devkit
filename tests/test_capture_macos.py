#!/usr/bin/env python3
"""Test capture.py's macOS code with fake Quartz, AppKit and screencapture.

Run: python3 tests/test_capture_macos.py
"""
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

try:
    from PIL import Image, ImageCms
except ImportError:
    Image = None
else:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "devtools", "screenshot"))
    import capture

SIZE, TITLE = 100, 56
SKY, NODE, BAR = (128, 128, 128), (200, 40, 10), (42, 42, 42)


def window(width=SIZE, height=SIZE + TITLE):
    """Return a fake capture: title bar, sky, one node, clear bottom corners."""
    image = Image.new("RGBA", (width, height), SKY + (255,))
    image.paste(BAR + (255,), (0, 0, width, TITLE))
    image.paste(NODE + (255,), (40, height - 60, 60, height - 40))
    for x in (0, width - 8):
        image.paste((0, 0, 0, 0), (x, height - 8, x + 8, height))
    return image


@unittest.skipIf(Image is None, "Pillow is not installed")
class FinishTest(unittest.TestCase):
    def test_crops_the_title_bar_from_the_top(self):
        out = capture.finish_mac_capture(window(), SIZE)
        self.assertEqual((out.mode, out.size), ("RGB", (SIZE, SIZE)))
        for y, color in ((39, SKY), (40, NODE), (59, NODE), (60, SKY)):
            self.assertEqual(out.getpixel((50, y)), color, y)

    def test_replaces_the_dark_rows_under_the_title_bar(self):
        image = window()
        image.paste((0, 0, 0, 255), (0, TITLE, SIZE, TITLE + 1))
        image.paste((96, 96, 96, 255), (0, TITLE + 1, SIZE, TITLE + 2))
        # the row that gets repeated keeps its own pixels
        image.putpixel((50, TITLE + 2), NODE + (255,))
        out = capture.finish_mac_capture(image, SIZE)
        for y in (0, 1, 2):
            self.assertEqual(out.getpixel((50, y)), NODE, y)
            self.assertEqual(out.getpixel((10, y)), SKY, y)
        self.assertEqual(out.size, (SIZE, SIZE))

    def test_removes_the_title_bar_shadow(self):
        image = window()
        image.paste((0, 0, 0, 255), (0, TITLE, SIZE, TITLE + 1))
        image.paste((96, 96, 96, 255), (0, TITLE + 1, SIZE, TITLE + 2))
        out = capture.finish_mac_capture(image, SIZE)
        self.assertEqual(out.size, (SIZE, SIZE))
        self.assertEqual(out.crop((0, 0, SIZE, 3)).getcolors(),
                         [(3 * SIZE, SKY)])

    def test_transparent_corners_become_sky(self):
        image = window()
        # half transparent black over sky
        image.putpixel((8, image.height - 1), (0, 0, 0, 128))
        out = capture.finish_mac_capture(image, SIZE)
        for xy in ((0, 99), (7, 92), (99, 99), (92, 92)):
            self.assertEqual(out.getpixel(xy), SKY, xy)
        self.assertIn(out.getpixel((8, 99))[0], (63, 64))

    def test_height_limits(self):
        for height in (SIZE + 1, SIZE + 80):
            out = capture.finish_mac_capture(window(height=height), SIZE)
            self.assertEqual(out.size, (SIZE, SIZE))

    def assert_rejected(self, width, height):
        with self.assertRaises(RuntimeError) as caught:
            capture.finish_mac_capture(window(width, height), SIZE)
        self.assertIn("expected width 100 and height 101 to 180",
                      str(caught.exception))
        self.assertIn("got %dx%d" % (width, height), str(caught.exception))

    def test_wrong_width(self):
        self.assert_rejected(SIZE - 1, SIZE + TITLE)
        self.assert_rejected(SIZE + 1, SIZE + TITLE)

    def test_height_under_size(self):
        self.assert_rejected(SIZE, SIZE - 1)
        self.assert_rejected(SIZE, SIZE)

    def test_height_far_over_size(self):
        self.assert_rejected(SIZE, SIZE + 81)
        self.assert_rejected(SIZE, 2 * SIZE)

    def test_converts_the_profile_to_srgb(self):
        # Read as linear light, mid gray is much brighter in sRGB.
        image = window()
        image.info["icc_profile"] = linear_profile()
        out = capture.finish_mac_capture(image, SIZE)
        self.assertGreater(out.getpixel((50, 0))[0], 180)
        self.assertNotIn("icc_profile", out.info)

    def test_bad_profile(self):
        image = window()
        image.info["icc_profile"] = b"not a profile"
        with self.assertRaises(RuntimeError):
            capture.finish_mac_capture(image, SIZE)


def linear_profile():
    """Return sRGB's ICC bytes with its tone curves made linear."""
    data = bytearray(ImageCms.ImageCmsProfile(
        ImageCms.createProfile("sRGB")).tobytes())
    count = int.from_bytes(data[128:132], "big")
    for i in range(count):
        entry = data[132 + 12 * i:144 + 12 * i]
        if entry[:4] in (b"rTRC", b"gTRC", b"bTRC"):
            at = int.from_bytes(entry[4:8], "big")
            # a "curv" tag with no points is the identity curve
            data[at:at + 12] = b"curv" + bytes(8)
    return bytes(data)


@unittest.skipIf(Image is None, "Pillow is not installed")
class FitTest(unittest.TestCase):
    SCREEN = (1440, 870)

    def test_fits(self):
        for size in (1600, 1676):
            capture.check_window_fits(size, 2, 32, self.SCREEN)

    def assert_too_big(self, size, scale, screen, largest):
        with self.assertRaises(RuntimeError) as caught:
            capture.check_window_fits(size, scale, 32, screen)
        self.assertIn("largest size that fits is %d" % largest,
                      str(caught.exception))
        capture.check_window_fits(largest, scale, 32, screen)

    def test_too_tall(self):
        self.assert_too_big(1677, 2, self.SCREEN, 1676)
        self.assert_too_big(2160, 2, self.SCREEN, 1676)
        self.assert_too_big(900, 1, self.SCREEN, 838)

    def test_too_wide(self):
        self.assert_too_big(1600, 2, (700, 870), 1400)


def fake_modules(allowed=True, windows=()):
    """Return Quartz and AppKit stand-ins: 1440x870 points at scale 2."""
    ns = types.SimpleNamespace
    screen = ns(backingScaleFactor=lambda: 2.0,
                visibleFrame=lambda: ns(size=ns(width=1440, height=870)))
    return {
        "Quartz": ns(
            CGPreflightScreenCaptureAccess=lambda: allowed,
            CGWindowListCopyWindowInfo=lambda options, wid: list(windows),
            kCGWindowListOptionOnScreenOnly=1,
            kCGWindowListExcludeDesktopElements=16, kCGNullWindowID=0),
        "AppKit": ns(
            NSScreen=ns(screens=lambda: [screen]),
            NSWindow=ns(frameRectForContentRect_styleMask_=(
                lambda rect, mask: ns(size=ns(height=532)))),
            NSMakeRect=lambda *a: a, NSWindowStyleMaskTitled=1),
    }


def entry(number, side, pid=7, layer=0):
    return {"kCGWindowNumber": number, "kCGWindowOwnerPID": pid,
            "kCGWindowLayer": layer,
            "kCGWindowBounds": {"Width": side, "Height": side}}


@unittest.skipIf(Image is None, "Pillow is not installed")
class BackendTest(unittest.TestCase):
    def start(self, size=SIZE, exited=None, **fakes):
        patch = mock.patch.dict(sys.modules, fake_modules(**fakes))
        patch.start()
        self.addCleanup(patch.stop)
        backend = capture.MacWindowBackend(size)
        backend.start()
        backend.launched(mock.Mock(pid=7, poll=lambda: exited))
        return backend

    def assert_fails(self, text, call, *args, kind=RuntimeError):
        with self.assertRaises(kind) as caught:
            call(*args)
        self.assertIn(text, str(caught.exception))
        self.assertIs(type(caught.exception), kind)

    def test_chosen_on_macos_with_its_default_size(self):
        for platform, size in (("darwin", 1600), ("linux", 2160)):
            with mock.patch.object(sys, "platform", platform):
                args = capture.parser().parse_args(
                    ["w", "g", "o", "--client", "c"])
                self.assertEqual(args.size, size)
        with mock.patch.object(sys, "platform", "darwin"):
            self.assertIsInstance(capture.make_backend(SIZE),
                                  capture.MacWindowBackend)

    def test_checks_before_launch(self):
        self.assert_fails("Screen Recording", lambda: self.start(allowed=False))
        self.assert_fails("largest size that fits is 1676",
                          lambda: self.start(size=2160))
        with mock.patch.dict(sys.modules, {"Quartz": None}):
            self.assert_fails("pip install",
                              capture.MacWindowBackend(SIZE).start)

    def test_environment_is_unchanged(self):
        env = {"HOME": "/h"}
        self.assertEqual(self.start().client_env(env), {"HOME": "/h"})

    def test_render_size(self):
        backend = self.start()
        backend.check_ready("x SCREENSHOT window 100x100\n")
        self.assert_fails("rendered 100x98", backend.check_ready,
                          "SCREENSHOT window 100x98\n")
        self.assert_fails("did not report", backend.check_ready,
                          "SCREENSHOT ready\n")

    def test_takes_the_largest_window_of_the_client(self):
        backend = self.start(windows=[
            entry(1, 10), entry(2, 100), entry(3, 500, pid=8),
            entry(4, 500, layer=25)])
        self.assertEqual(backend.window_id(), 2)

    def test_missing_window(self):
        with mock.patch.object(capture, "MAC_WINDOW_WAIT", 0):
            self.assert_fails("no client window", self.start().window_id)
            self.assert_fails("client exited", self.start(exited=1).window_id,
                              kind=capture.NotReady)

    def grab(self, status=0, error="", image=None):
        def run(cmd, **kwargs):
            self.assertEqual(cmd[:4], ["screencapture", "-x", "-o", "-l2"])
            if image:
                image.save(cmd[4], "PNG")
            return mock.Mock(returncode=status, stderr=error)

        backend = self.start(windows=[entry(2, 100)])
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(capture.subprocess, "run", run):
            path = os.path.join(tmp, "grab.png")
            window(1, 1).save(path)  # a stale grab must not be reused
            return backend.grab(path)

    def test_grab(self):
        self.assertEqual(self.grab(image=window()).size, (SIZE, SIZE))

    def test_grab_failures(self):
        self.assert_fails("status 1): could not create image", self.grab, 1,
                          "could not create image\n")
        self.assert_fails("no file written", self.grab)


@unittest.skipIf(Image is None, "Pillow is not installed")
class CombineTest(unittest.TestCase):
    """capture.combine() and its sky check, on every platform."""

    def shot(self, sky, node=None, alpha=1.0):
        image = Image.new("RGB", (9, 9), (sky,) * 3)
        if node:
            image.putpixel((4, 4), tuple(
                round(alpha * c + (1 - alpha) * sky) for c in node))
        return image

    def solve(self, node, alpha, low=0, high=255):
        return capture.combine(self.shot(low, node, alpha),
                               self.shot(high, node, alpha))

    def test_recovers_color_and_alpha(self):
        for node in ((200, 40, 10), (0, 0, 0), (255, 255, 255)):
            for alpha in (1.0, 0.5):
                out = self.solve(node, alpha)
                self.assertEqual(out.mode, "RGBA")
                self.assertEqual(out.getpixel((0, 0))[3], 0)
                got = out.getpixel((4, 4))
                for g, want in zip(got, node + (alpha * 255,)):
                    self.assertAlmostEqual(g, want, delta=2, msg=(node, alpha))

    def test_uses_the_sky_colors_actually_shot(self):
        out = capture.combine(self.shot(3), self.shot(251))
        self.assertEqual(out.getextrema()[3], (0, 0))

    def test_sky_check_needs_all_four_corners(self):
        image = self.shot(0)
        self.assertTrue(capture.is_sky(image, 0))
        self.assertFalse(capture.is_sky(image, 255))
        image.putpixel((8, 8), (90, 90, 90))
        self.assertFalse(capture.is_sky(image, 0))


if __name__ == "__main__":
    unittest.main()
