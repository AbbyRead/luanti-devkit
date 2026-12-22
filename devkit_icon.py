#!/usr/bin/env python3
"""Stamp a version number on a game icon, for `devkit release`.

Needs ImageMagick. The digits come from a built-in bitmap font, so no system
font is used.
"""

import os
import shutil
import struct
import subprocess
import sys

# 5x7 digits; "#" is a lit pixel.
FONT = {
    "0": (".###.", "#...#", "#..##", "#.#.#", "##..#", "#...#", ".###."),
    "1": ("..#..", ".##..", "..#..", "..#..", "..#..", "..#..", ".###."),
    "2": (".###.", "#...#", "....#", "...#.", "..#..", ".#...", "#####"),
    "3": ("####.", "....#", "....#", ".###.", "....#", "....#", "####."),
    "4": ("...#.", "..##.", ".#.#.", "#..#.", "#####", "...#.", "...#."),
    "5": ("#####", "#....", "####.", "....#", "....#", "#...#", ".###."),
    "6": ("..##.", ".#...", "#....", "####.", "#...#", "#...#", ".###."),
    "7": ("#####", "....#", "...#.", "..#..", ".#...", ".#...", ".#..."),
    "8": (".###.", "#...#", "#...#", ".###.", "#...#", "#...#", ".###."),
    "9": (".###.", "#...#", "#...#", ".####", "....#", "...#.", ".##.."),
    ".": ("..", "..", "..", "..", "..", "##", "##"),
}
ROWS = 7

INSTALL = {
    "darwin": "  brew install imagemagick        (MacPorts: sudo port install ImageMagick)",
    "linux": ("  Debian/Ubuntu: sudo apt install imagemagick\n"
              "  Fedora:        sudo dnf install ImageMagick\n"
              "  Arch:          sudo pacman -S imagemagick"),
    "win32": ("  winget install ImageMagick.ImageMagick\n"
              "  Then open a new terminal. (Windows' own convert.exe is not ImageMagick.)"),
}
DOWNLOAD = "  See https://imagemagick.org/script/download.php"


def install_help(platform=None):
    """Return the message for a missing ImageMagick on PLATFORM (sys.platform)."""
    platform = platform or sys.platform
    key = "linux" if platform.startswith("linux") else platform
    return ("ImageMagick is required to put version numbers on game icons.\n"
            "No `magick` or ImageMagick `convert` was found on PATH. Install it:\n"
            + INSTALL.get(key, DOWNLOAD))


def find_magick():
    """Return the ImageMagick command (`magick`, else `convert`), or None."""
    for name in ("magick", "convert"):
        path = shutil.which(name)
        if not path:
            continue
        try:
            out = subprocess.run([path, "-version"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, timeout=30).stdout
        except (OSError, subprocess.TimeoutExpired):
            continue
        if b"ImageMagick" in out:
            return path
    return None


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n":
        raise OSError("not a PNG: %s" % path)
    return struct.unpack(">II", head[16:24])


def layout(text, width, height):
    """Return (outline, fill) rectangles (x0, y0, x1, y1) for TEXT on a WIDTH x HEIGHT icon."""
    cells, col = [], 0
    for char in text:
        glyph = FONT[char]
        cells += [(col + x, y) for y, row in enumerate(glyph) for x, dot in enumerate(row) if dot == "#"]
        col += len(glyph[0]) + 1
    # One font pixel of outline on every side; one column between glyphs.
    cols, rows = col - 1 + 2, ROWS + 2
    size = max(1, min(height // 24, width * 92 // 100 // cols))
    left = (width - cols * size) // 2 + size
    top = height - height // 40 - rows * size + size

    def rect(x, y, grow):
        x0, y0 = left + (x - grow) * size, top + (y - grow) * size
        side = (2 * grow + 1) * size - 1
        return (x0, y0, x0 + side, y0 + side)

    return [rect(x, y, 1) for x, y in cells], [rect(x, y, 0) for x, y in cells]


def draw_arg(rects):
    return " ".join("rectangle %d,%d %d,%d" % r for r in rects)


def stamp(magick, icon, text):
    """Draw TEXT on the PNG at ICON in place; raise OSError on failure."""
    outline, fill = layout(text, *png_size(icon))
    new = icon + ".new"
    done = subprocess.run([magick, icon, "+antialias", "-stroke", "none",
                           "-fill", "black", "-draw", draw_arg(outline),
                           "-fill", "white", "-draw", draw_arg(fill), "PNG32:" + new],
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if done.returncode:
        raise OSError("icon overlay failed: %s" % done.stdout.decode("utf-8", "replace").strip())
    os.replace(new, icon)
