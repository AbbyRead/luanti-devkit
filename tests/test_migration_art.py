"""`devkit migration art`, on a small game repo; dumps are written by hand.

Run: python3 tests/test_migration_art.py
"""

import contextlib
import csv
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
DEVKIT = os.path.dirname(HERE)
sys.path.insert(0, DEVKIT)
import migration  # noqa: E402
from migration import art  # noqa: E402

try:
    from PIL import Image
except ImportError:
    Image = None

GIT_ENV = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
RED, GREEN, BLUE, GREY, PINK = ((200, 0, 0, 255), (0, 200, 0, 255), (0, 0, 200, 255),
                                (90, 90, 90, 255), (200, 0, 200, 255))


def png(colour, size=(4, 4), level=6):
    out = io.BytesIO()
    Image.new("RGBA", size, colour).save(out, "PNG", compress_level=level)
    return out.getvalue()


def item(tiles=None, groups=None, shown=True, mod="a", **fields):
    entry = dict(fields, groups=groups or {}, modname=mod, player_accessible=shown)
    if tiles is not None:
        entry["tiles"] = tiles
    return entry


class NamesTest(unittest.TestCase):
    def test_file_names_in_texture_strings(self):
        value = [{"name": "a.png^[colorize:#808080:200"}, "[combine:16x16:0,8=[combine\\:8x8\\:0,-8=b_1.png",
                 "[inventorycube{top.png{side.png&[mask:m.png", "[png:iVBORw0KGgo=", "mod:item", ""]
        self.assertEqual(art.file_names(value), ["a.png", "b_1.png", "top.png", "side.png", "m.png"])

    def test_ranges(self):
        self.assertEqual(art.ranges([0, 1, 2, 4], ["1", "2", "3", "4", "5"]), "1-3, 5")

    def test_recipe_or_listing_makes_a_user_seen(self):
        dump = {"nodes": {"a:listed": item(["l.png"]), "a:made": item(["m.png"], shown=False, made_by=["x"]),
                          "a:machine": item(["n.png"], shown=False), "a:secret": item(["s.png"], shown=False)},
                "crafts": [{"output": "a:machine 2"}],
                "entities": {"a:e": {"modname": "a", "initial_properties": {"textures": ["e.png"]}}}}
        hidden = {name: flag for _, _, name, flag in art.dump_uses(dump)}
        self.assertEqual(hidden, {"l.png": False, "m.png": False, "n.png": False, "s.png": True, "e.png": True})

    def test_overlay_and_special_tiles_count_as_uses(self):
        entry = item(overlay_tiles=[{"name": "o.png"}], special_tiles=["s.png"])
        self.assertEqual([found for _, _, found, _ in art.dump_uses({"nodes": {"a:n": entry}})],
                         ["o.png", "s.png"])

    def test_registered(self):
        self.assertIn("art", migration.COMMANDS)


@unittest.skipIf(Image is None, "Pillow is not installed")
class ArtTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        self.game = os.path.join(tmp, "game")
        self.out = os.path.join(tmp, "out")
        os.makedirs(self.game)
        self.git("init", "-q", "-b", "main")

    def git(self, *args):
        return subprocess.run(["git", "-C", self.game] + list(args), env=GIT_ENV, check=True,
                              capture_output=True).stdout

    def put(self, path, data):
        path = os.path.join(self.game, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)

    def commit(self, tag=None):
        self.git("add", "-A", "--", "mods")
        self.git("commit", "-q", "--allow-empty", "-m", "c")
        if tag:
            self.git("tag", tag)

    def dump(self, label, **sections):
        commit = self.git("rev-parse", "HEAD").decode().strip()
        sections["meta"] = {"label": label, "commit": commit}
        self.put("migration/dumps/registry_%s.json" % label, json.dumps(sections).encode())

    def build(self):
        """Release 1, then HEAD with each kind of change."""
        self.put("mods/a/mod.conf", b"name = a\n")
        self.put("mods/b/init.lua", b"")
        tex = "mods/a/textures/"
        self.put(tex + "packed.png", png(RED, level=0))
        self.put(tex + "clear.png", png((10, 20, 30, 0), (5, 5)))
        self.put(tex + "redraw.png", png(GREEN))
        self.put(tex + "gone.png", png(BLUE, (4, 16)))
        self.put(tex + "old_name.png", png(GREY))
        self.put(tex + "legacy.png", png(PINK, (3, 3)))
        self.put(tex + "secret.png", png(PINK, (6, 6)))
        self.put(tex + "shared.png", png(RED, (7, 7)))
        self.put("mods/b/textures/shared.png", png(BLUE, (7, 7)))
        self.put("mods/a/models/thing.obj", b"v 0 0 0\n")
        self.commit("1")
        nodes = {"a:%s" % n: item([n + ".png"]) for n in ("packed", "clear", "redraw", "gone", "old_name")}
        nodes["a:old_name"]["mesh"] = "thing.obj"
        nodes["a:legacy"] = item(["legacy.png"], groups={"legacy": 1})
        nodes["a:secret"] = item(["secret.png"], shown=False)
        nodes["b:shared"] = item(["shared.png"], mod="b")
        self.dump("1", nodes=nodes)

        self.put(tex + "packed.png", png(RED, level=9))
        self.put(tex + "clear.png", png((0, 0, 0, 0), (5, 5)))
        self.put(tex + "redraw.png", png(PINK))
        os.remove(os.path.join(self.game, tex + "gone.png"))
        os.rename(os.path.join(self.game, tex + "old_name.png"), os.path.join(self.game, tex + "new_name.png"))
        for name in ("legacy", "secret"):
            os.remove(os.path.join(self.game, tex + name + ".png"))
        shutil.rmtree(os.path.join(self.game, "mods/b/textures"))
        shutil.rmtree(os.path.join(self.game, "mods/a/models"))
        self.commit()
        self.dump("HEAD", nodes={"a:redraw": item(["redraw.png"]), "a:gone": item(["new_name.png"])})

    def run_art(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = art.main(list(argv), game_repo=self.game)
        return code, out.getvalue(), err.getvalue()

    def manifest(self):
        with open(os.path.join(self.out, "MANIFEST.csv"), newline="") as f:
            return {row["file"]: row for row in csv.DictReader(f)}

    def test_lost_art(self):
        self.build()
        code, out, err = self.run_art("--out", self.out)
        self.assertEqual((code, err), (0, ""))
        rows = self.manifest()
        # Not lost: recompressed, transparent colour, renamed, legacy-only user.
        self.assertEqual(sorted(rows), ["mods/a/models/thing.obj", "mods/a/textures/gone.png",
                                        "mods/a/textures/redraw.png", "mods/a/textures/secret.png",
                                        "mods/b/textures/shared.png"])
        self.assertIn("lost images: 4 (3 seen by players, 1 hidden)", out)
        self.assertIn("lost meshes: 1", out)
        redraw, gone = rows["mods/a/textures/redraw.png"], rows["mods/a/textures/gone.png"]
        self.assertEqual((redraw["current_file"], redraw["head_files"]), ("mods/a/textures/redraw.png", "redraw.png"))
        self.assertEqual((gone["current_file"], gone["head_files"]), ("", "new_name.png"))
        self.assertEqual((gone["releases"], gone["users"], gone["mod"]), ("1", "a:gone", "a"))
        self.assertEqual(rows["mods/a/textures/secret.png"]["hidden"], "yes")
        self.assertEqual(sorted(os.listdir(os.path.join(self.out, "sheets"))), ["a.png", "a_hidden.png", "b.png"])
        with zipfile.ZipFile(os.path.join(self.out, "old_art.zip")) as z:
            self.assertEqual(sorted(z.namelist()), sorted(r["zip_path"] for r in rows.values()))

    def test_restore_commands_work(self):
        self.build()
        self.run_art("--out", self.out)
        with zipfile.ZipFile(os.path.join(self.out, "old_art.zip")) as z:
            for path, row in self.manifest().items():
                subprocess.run(row["restore"], shell=True, cwd=self.game, check=True, env=GIT_ENV)
                with open(os.path.join(self.game, path), "rb") as f:
                    self.assertEqual(f.read(), z.read(row["zip_path"]), path)

    def test_releases_are_merged(self):
        self.put("mods/a/mod.conf", b"name = a\n")
        for tag, level in (("1", 0), ("2", 9), ("3", 9)):
            self.put("mods/a/textures/x.png", png(RED, level=level))
            self.commit(tag)
            self.dump(tag, nodes={"a:x": item(["x.png"], shown=tag == "3")})
        self.put("mods/a/textures/x.png", png(GREEN))
        self.commit()
        self.dump("HEAD")
        self.assertEqual(self.run_art("--out", self.out)[0], 0)
        row = self.manifest()["mods/a/textures/x.png"]
        self.assertEqual((row["first_release"], row["last_release"], row["releases"], row["hidden"]),
                         ("1", "3", "1-3", "no"))
        self.assertIn("refs/tags/3:", row["restore"])

    def test_a_name_twice_in_a_mod_is_the_file_the_engine_serves(self):
        tex = "mods/a/textures/"
        self.put("mods/a/mod.conf", b"name = a\n")
        self.put(tex + "x.png", png(RED))
        self.put(tex + "alternates/x.png", png(BLUE))
        # The engine reads no folder that starts with `_` or `.`.
        self.put(tex + "_drafts/y.png", png(GREY))
        self.put(tex + "z/y.png", png(GREEN))
        self.commit("1")
        self.dump("1", nodes={"a:x": item(["x.png"]), "a:y": item(["y.png"])})
        os.remove(os.path.join(self.game, tex + "x.png"))
        shutil.rmtree(os.path.join(self.game, tex + "_drafts"))
        shutil.rmtree(os.path.join(self.game, tex + "z"))
        self.commit()
        self.dump("HEAD")
        self.assertEqual(self.run_art("--out", self.out)[0], 0)
        # x.png: the top file is lost, though the copy below it stays.
        self.assertEqual(sorted(self.manifest()), [tex + "x.png", tex + "z/y.png"])

    def test_sheet_shows_the_first_frame(self):
        strip = Image.new("RGBA", (4, 16), BLUE)
        strip.paste(RED, (0, 0, 4, 4))
        thumb = art.thumbnail(Image, strip, 96)
        self.assertEqual({thumb.getpixel((48, 2)), thumb.getpixel((48, 93))}, {RED})

    def test_rerun_drops_old_sheets(self):
        self.build()
        self.run_art("--out", self.out)
        stale = os.path.join(self.out, "sheets", "stale.png")
        with open(stale, "wb"):
            pass
        self.run_art("--out", self.out)
        self.assertFalse(os.path.exists(stale))

    def test_bad_input(self):
        self.assertEqual(self.run_art()[0], 64)
        self.build()
        os.remove(os.path.join(self.game, "migration/dumps/registry_HEAD.json"))
        code, _, err = self.run_art("--out", self.out)
        self.assertEqual(code, 2)
        self.assertIn("migration dump HEAD", err)

    def test_missing_pillow_is_named(self):
        with mock.patch.dict(sys.modules, {"PIL": None}):
            code, _, err = self.run_art("--out", self.out)
        self.assertEqual(code, 4)
        self.assertIn("needs Pillow", err)
        self.assertFalse(os.path.exists(self.out))


if __name__ == "__main__":
    unittest.main()
