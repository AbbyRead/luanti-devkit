"""Find art that a release used and HEAD no longer has: `devkit migration art`.

Reads the dumps of the release tags and registry_HEAD.json. Each tile, overlay
and special tile, inventory_image, wield_image, mesh and entity texture a release registered is
looked up in that release's tree, in the registering mod first. Images compare
by decoded RGBA pixels (fully transparent pixels count as equal), meshes by
bytes. A file is lost when no file under <mods_dir> in HEAD is equal to it, so
recompressed, moved and renamed files are not lost. Items in group `legacy` do
not count as users. HEAD means the last commit, not the working tree.

Art is hidden when every user in every release had no recipe and was not
player_accessible; entities are neither, so they count as hidden. Hidden art
is listed apart, not dropped. World blocks and state variants are seen in game
without being listed, so check the hidden sheets too.

Writes into --out DIR:
  MANIFEST.csv      one row per lost file: releases, users, current same-named
                    file and a `git show` restore command (run it at the game
                    repo; it overwrites the file at the old path)
  old_art.zip       the old files, as <last release>/<path in the repo>
  sheets/MOD.png    old image beside the current same-named one
  sheets/MOD_hidden.png
                    the same for hidden art
A rerun replaces these. Needs Pillow.

Exit codes: 0 done (with or without lost art), 2 bad input, 4 Pillow missing,
64 usage error, 70 git failure.
"""

import argparse
import csv
import glob
import hashlib
import io
import json
import os
import posixpath
import re
import shlex
import subprocess
import sys
import zipfile

import devkit_run as dr
import paths
import releases

from . import dumplib

USAGE = "devkit migration art [--game-repo DIR] [--dumps DIR] --out DIR"
BAD_INPUT = 2

IMAGE_EXT = ("png", "jpg", "jpeg", "tga", "bmp")
MESH_EXT = ("obj", "b3d", "x", "gltf", "glb", "ms3d")
MEDIA_DIRS = ("textures", "media", "models")  # the engine's order within a mod
# A file name inside a texture string; modifiers use other characters around it.
FILE_RE = re.compile(r"[A-Za-z0-9_.-]+\.(?:%s)(?![A-Za-z0-9_-])" % "|".join(IMAGE_EXT + MESH_EXT), re.I)
INLINE_RE = re.compile(r"\[png:[A-Za-z0-9+/=]*")
ITEM_SECTIONS = ("nodes", "craftitems", "tools", "other_items")
ENTITY_SECTIONS = ("entities", "pipeworks_entities")
FIELDS = ("tiles", "overlay_tiles", "special_tiles", "inventory_image", "wield_image", "mesh")
COLUMNS = ("mod", "file", "kind", "hidden", "first_release", "last_release", "releases", "users",
           "current_file", "head_files", "same_art_as", "zip_path", "restore")
ZIP_NAME, CSV_NAME, SHEETS = "old_art.zip", "MANIFEST.csv", "sheets"
HIDDEN_NOTE = "Hidden: no recipe, not listed. World blocks and state variants are still seen."


class InputError(Exception):
    pass


class GitError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise dr.UsageError(message)


def build_parser():
    ap = _Parser(prog="devkit migration art", usage=USAGE, description=__doc__,
                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", metavar="DIR", help="where to write (required)")
    ap.add_argument("--dumps", metavar="DIR", help="dump directory (default: the project's)")
    ap.add_argument_group("game selection", paths.GAME_REPO_NOTE)
    return ap


def kind_of(name):
    return "mesh" if name.rsplit(".", 1)[-1].lower() in MESH_EXT else "image"


def file_names(value):
    """Every file name in VALUE: a texture string, or nested tile tables and lists."""
    if isinstance(value, str):
        return FILE_RE.findall(INLINE_RE.sub("", value))
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return [name for item in value for name in file_names(item)]
    return []


def recipe_outputs(dump):
    """Names that a machine craft makes."""
    found = set()
    for craft in dump.get("crafts") or []:
        outputs = craft.get("outputs")
        for stack in [craft.get("output")] + (outputs if isinstance(outputs, list) else []):
            if isinstance(stack, str) and stack.split():
                found.add(stack.split()[0])
    return found


def dump_uses(dump):
    """Yield (user, mod, file name, hidden) for every file DUMP's registrations name."""
    made = recipe_outputs(dump)
    for section in ITEM_SECTIONS:
        for name, entry in sorted((dump.get(section) or {}).items()):
            if (entry.get("groups") or {}).get("legacy"):
                continue
            hidden = not (entry.get("player_accessible") or entry.get("made_by") or name in made)
            for field in FIELDS:
                for found in file_names(entry.get(field)):
                    yield name, entry.get("modname"), found, hidden
    for section in ENTITY_SECTIONS:
        for name, entry in sorted((dump.get(section) or {}).items()):
            props = entry.get("initial_properties") or {}
            for field in ("textures", "mesh"):
                for found in file_names(props.get(field)):
                    yield name, entry.get("modname"), found, True


def git(game_repo, *args):
    proc = subprocess.run(["git", "-C", game_repo] + list(args), capture_output=True, check=False)
    if proc.returncode != 0:
        raise GitError("git %s failed: %s" % (args[0], proc.stderr.decode("utf-8", "replace").strip()))
    return proc.stdout.decode("utf-8", "surrogateescape")


class Blobs:
    """Read objects through one `git cat-file --batch`."""

    def __init__(self, game_repo):
        self.proc = subprocess.Popen(["git", "-C", game_repo, "cat-file", "--batch"],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def read(self, oid):
        # One request at a time, so neither pipe can fill up and block.
        self.proc.stdin.write(oid.encode("ascii") + b"\n")
        self.proc.stdin.flush()
        head = self.proc.stdout.readline().split()
        if len(head) != 3:
            raise GitError("cannot read object %s" % oid)
        data = self.proc.stdout.read(int(head[2]))
        self.proc.stdout.read(1)
        return data

    def close(self):
        self.proc.stdin.close()
        self.proc.stdout.close()
        self.proc.wait()


class Tree:
    """The files under the mods folder of one commit."""

    def __init__(self, game_repo, commit, mods_dir, blobs, mod_names):
        self.files, self.submodules = {}, []
        listing = git(game_repo, "ls-tree", "-r", "-z", "--full-tree", commit, "--", mods_dir)
        for record in listing.split("\0"):
            if not record:
                continue
            meta, path = record.split("\t", 1)
            _, kind, oid = meta.split()
            if kind == "blob":
                self.files[path] = oid
            elif kind == "commit":
                self.submodules.append(path)
        # A mod is the outermost folder with mod.conf or init.lua.
        self.roots = {posixpath.dirname(p) for p in self.files if posixpath.basename(p) in ("mod.conf", "init.lua")}
        self.blobs, self.mod_names = blobs, mod_names
        self.by_name = {}
        order = {}
        for path in sorted(self.files):
            root = self.root_of(path)
            if not root:
                continue
            top, *folders = path[len(root) + 1:].split("/")[:-1] or [""]
            # Like the engine, skip folders that start with `_` or `.`.
            if top in MEDIA_DIRS and not any(f.startswith(("_", ".")) for f in folders):
                # A folder's own files come before those of its subfolders.
                order[path] = (MEDIA_DIRS.index(top), folders)
        for path in sorted(order, key=order.get):
            self.by_name.setdefault(posixpath.basename(path), []).append(path)

    def root_of(self, path):
        parts = path.split("/")
        for end in range(1, len(parts)):
            root = "/".join(parts[:end])
            if root in self.roots:
                return root
        return None

    def mod_of(self, path):
        root = self.root_of(path)
        if not root:
            return posixpath.basename(posixpath.dirname(path))
        conf = self.files.get(root + "/mod.conf")
        if conf and conf not in self.mod_names:
            self.mod_names[conf] = paths.conf_value(self.blobs.read(conf).decode("utf-8", "replace"), "name")
        return self.mod_names.get(conf) or posixpath.basename(root)

    def find(self, name, mods):
        """The path of media file NAME, from the first of MODS that has it; or None."""
        found = self.by_name.get(name, [])
        for mod in mods:
            for path in found:
                if self.mod_of(path) == mod:
                    return path
        return found[0] if found else None


class Content:
    """Comparable identity of a blob: pixels for images, bytes for meshes."""

    def __init__(self, blobs, image_module):
        self.blobs, self.Image = blobs, image_module
        self.keys, self.unreadable = {}, set()

    def image(self, data):
        with self.Image.open(io.BytesIO(data)) as source:
            rgba = source.convert("RGBA")
        # Zero the colour of fully transparent pixels.
        clear = rgba.getchannel("A").point(lambda a: 255 if a == 0 else 0)
        rgba.paste((0, 0, 0, 0), (0, 0), clear)
        return rgba

    def key(self, oid, kind):
        if (oid, kind) not in self.keys:
            data = self.blobs.read(oid)
            if kind == "image":
                try:
                    rgba = self.image(data)
                    data = b"%dx%d:" % rgba.size + rgba.tobytes()
                except Exception:  # Pillow raises many types on bad input
                    self.unreadable.add(oid)
            self.keys[oid, kind] = (kind, hashlib.sha256(data).hexdigest())
        return self.keys[oid, kind]


def load_dumps(game_repo, folder, warn):
    """Return ([(tag, commit, dump)] oldest first, HEAD dump)."""
    tags, odd = releases.release_tags(game_repo)
    if odd:
        warn(releases.warn_text(odd))
    found, missing = [], []
    for tag in tags:
        path = dumplib.dump_path(folder, releases.file_label(tag))
        if not os.path.isfile(path):
            missing.append(tag)
            continue
        dump = dumplib.read_json(path)
        commit = git(game_repo, "rev-parse", "--verify", "refs/tags/%s^{commit}" % tag).strip()
        dumped = (dump.get("meta") or {}).get("commit")
        if dumped and dumped != commit:
            warn("%s was dumped from another commit than tag %s; dump it again" % (path, tag))
        found.append((tag, commit, dump))
    if not found:
        raise InputError("no dump of a release tag in %s (`devkit migration dump TAG... HEAD`)" % folder)
    if missing:
        warn("release tags without a dump, not searched: %s" % ", ".join(missing))
    head = dumplib.dump_path(folder, "HEAD")
    if not os.path.isfile(head):
        raise InputError("missing %s (`devkit migration dump HEAD`)" % head)
    return found, dumplib.read_json(head)


def check_head_dump(game_repo, dump, mods_dir, warn):
    commit = (dump.get("meta") or {}).get("commit")
    if not commit:
        return
    proc = subprocess.run(["git", "-C", game_repo, "diff", "--quiet", commit, "HEAD", "--", mods_dir],
                          capture_output=True, check=False)
    if proc.returncode == 1:
        warn("registry_HEAD.json is older than the %s/ of HEAD; run `devkit migration dump HEAD`" % mods_dir)
    elif proc.returncode:
        warn("cannot check registry_HEAD.json: its commit %s is not in the game repo" % commit[:12])


class Lost:
    """One piece of art that HEAD no longer has, over all releases."""

    def __init__(self, kind):
        self.kind, self.hidden = kind, True
        self.releases, self.users, self.paths = [], set(), set()

    def use(self, index, tag, commit, path, oid, mod, user, hidden):
        if not self.releases or self.releases[-1] != index:
            self.releases.append(index)
            self.latest = []
        # Keep the files of the newest release that used the art.
        self.latest.append((path, mod, tag, oid))
        self.paths.add(path)
        self.users.add(user)
        self.hidden = self.hidden and hidden

    def settle(self):
        self.path, self.mod, self.tag, self.oid = sorted(self.latest)[0]
        self.commit_ref = "refs/tags/" + self.tag


def find_lost(game_repo, found, head_tree, mods_dir, blobs, content, mod_names):
    """Return ([Lost], {unresolved file name}, {submodule path})."""
    head_oids, head_keys = set(head_tree.files.values()), set()
    for path, oid in head_tree.files.items():
        ext = path.rsplit(".", 1)[-1].lower()
        if ext in IMAGE_EXT + MESH_EXT:
            head_keys.add(content.key(oid, kind_of(path)))
    lost, unresolved, submodules = {}, set(), set(head_tree.submodules)
    for index, (tag, commit, dump) in enumerate(found):
        tree = Tree(game_repo, commit, mods_dir, blobs, mod_names)
        submodules.update(tree.submodules)
        for user, modname, name, hidden in dump_uses(dump):
            path = tree.find(name, [modname, user.split(":")[0]])
            if not path:
                unresolved.add(name)
                continue
            oid, kind = tree.files[path], kind_of(name)
            if oid in head_oids:
                continue
            key = content.key(oid, kind)
            if key in head_keys:
                continue
            lost.setdefault(key, Lost(kind)).use(index, tag, commit, path, oid, tree.mod_of(path), user, hidden)
    for art in lost.values():
        art.settle()
    return sorted(lost.values(), key=lambda a: (a.mod, a.hidden, a.path, a.releases)), unresolved, submodules


def ranges(indexes, tags):
    """`1-3, 7` for INDEXES into TAGS."""
    runs = []
    for i in indexes:
        if runs and runs[-1][1] == i - 1:
            runs[-1][1] = i
        else:
            runs.append([i, i])
    return ", ".join(tags[a] if a == b else "%s-%s" % (tags[a], tags[b]) for a, b in runs)


def restore_command(art, head_dirs):
    folder = posixpath.dirname(art.path)
    make = "" if folder in head_dirs else "mkdir -p %s && " % shlex.quote(folder)
    return "%sgit show %s > %s" % (make, shlex.quote("%s:%s" % (art.commit_ref, art.path)), shlex.quote(art.path))


def rows(lost, tags, head_tree, head_dump):
    now = {}
    for user, _, name, _ in dump_uses(head_dump):
        now.setdefault(user, set()).add(name)
    head_dirs = {posixpath.dirname(p) for p in head_tree.files}
    for art in lost:
        name = posixpath.basename(art.path)
        art.current = head_tree.find(name, [art.mod])
        art.span = ranges(art.releases, tags)
        art.zip_path = "%s/%s" % (releases.file_label(art.tag), art.path)
        yield {
            "mod": art.mod, "file": art.path, "kind": art.kind, "hidden": "yes" if art.hidden else "no",
            "first_release": tags[art.releases[0]], "last_release": tags[art.releases[-1]],
            "releases": art.span, "users": " ".join(sorted(art.users)),
            "current_file": art.current or "",
            "head_files": " ".join(sorted(set().union(*(now.get(u, set()) for u in art.users)))),
            "same_art_as": " ".join(sorted(art.paths - {art.path})),
            "zip_path": art.zip_path, "restore": restore_command(art, head_dirs),
        }


def thumbnail(image_module, rgba, size):
    """The first frame of RGBA, scaled to fit SIZE, on a checkerboard."""
    width, height = rgba.size
    if height >= 2 * width and height % width == 0:  # vertical animation strip
        rgba = rgba.crop((0, 0, width, width))
    scale = size / max(rgba.size)
    if scale > 1:
        scale = int(scale)  # keep pixel art sharp
    rgba = rgba.resize((max(1, round(rgba.width * scale)), max(1, round(rgba.height * scale))),
                       image_module.NEAREST)
    back = image_module.new("RGBA", (size, size), (90, 90, 90, 255))
    for x in range(0, size, 8):
        for y in range(0, size, 8):
            if (x + y) // 8 % 2:
                back.paste((130, 130, 130, 255), (x, y, min(x + 8, size), min(y + 8, size)))
    back.alpha_composite(rgba, ((size - rgba.width) // 2, (size - rgba.height) // 2))
    return back


def sheet(mod, arts, hidden, head_tree, content):
    from PIL import ImageDraw, ImageFont

    size, pad, top, width = 96, 8, 40, 820
    font = ImageFont.load_default()
    page = content.Image.new("RGBA", (width, top + len(arts) * (size + pad)), (32, 32, 32, 255))
    draw = ImageDraw.Draw(page)

    def text(x, y, words, colour=(230, 230, 230, 255)):
        words = words if len(words) <= 95 else words[:92] + "..."
        draw.text((x, y), words.encode("ascii", "replace").decode(), fill=colour, font=font)

    text(pad, 6, "%s%s" % (mod, " (hidden)" if hidden else ""))
    text(pad, 22, HIDDEN_NOTE if hidden else "Left: old. Right: current file of the same name.")
    left, right, words = pad, 2 * pad + size, 3 * pad + 2 * size
    for row, art in enumerate(arts):
        y = top + row * (size + pad)
        for x, oid in ((left, art.oid), (right, head_tree.files.get(art.current))):
            if oid is None:
                text(x + 30, y + 42, "(none)", (160, 160, 160, 255))
                continue
            try:
                page.paste(thumbnail(content.Image, content.image(content.blobs.read(oid)), size), (x, y))
            except Exception:
                text(x + 4, y + 42, "(unreadable)", (255, 120, 120, 255))
        users = sorted(art.users)
        for line, value in enumerate((posixpath.basename(art.path), "releases " + art.span,
                                      "%d users: %s" % (len(users), " ".join(users)), art.path)):
            text(words, y + 12 + 20 * line, value)
    return page


def write(out, lost, table, head_tree, content):
    """Write the manifest, zip and sheets into OUT."""
    sheets = os.path.join(out, SHEETS)
    # Replace only what an earlier run left: it always has the manifest.
    if os.path.isfile(os.path.join(out, CSV_NAME)):
        for old in glob.glob(os.path.join(glob.escape(sheets), "*.png")):
            os.remove(old)
    os.makedirs(sheets, exist_ok=True)
    with open(os.path.join(out, CSV_NAME), "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
        writer = csv.DictWriter(f, COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(table)
    with zipfile.ZipFile(os.path.join(out, ZIP_NAME), "w", zipfile.ZIP_DEFLATED) as z:
        for art in lost:
            info = zipfile.ZipInfo(art.zip_path)  # fixed date, so reruns match
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, content.blobs.read(art.oid))
    groups = {}
    for art in lost:
        if art.kind == "image":
            groups.setdefault((art.mod, art.hidden), []).append(art)
    for (mod, hidden), arts in sorted(groups.items()):
        name = re.sub(r"[^A-Za-z0-9_.-]", "_", mod) + ("_hidden" if hidden else "")
        sheet(mod, arts, hidden, head_tree, content).save(os.path.join(sheets, name + ".png"))


def run(game_repo, dumps, out, image_module):
    warn = lambda line: print("warning: " + line, file=sys.stderr)  # noqa: E731
    project = paths.load(game_repo=game_repo)
    mods_dir = project.rel(project.mods_dir)
    found, head_dump = load_dumps(game_repo, dumps or project.dumps, warn)
    check_head_dump(game_repo, head_dump, mods_dir, warn)
    blobs = Blobs(game_repo)
    try:
        content, mod_names = Content(blobs, image_module), {}
        head_tree = Tree(game_repo, "HEAD", mods_dir, blobs, mod_names)
        lost, unresolved, submodules = find_lost(game_repo, found, head_tree, mods_dir, blobs, content, mod_names)
        table = list(rows(lost, [tag for tag, _, _ in found], head_tree, head_dump))
        write(out, lost, table, head_tree, content)
    finally:
        blobs.close()
    if submodules:
        warn("submodules are not searched: %s" % ", ".join(sorted(submodules)))
    if content.unreadable:
        warn("%d images could not be decoded; compared by bytes" % len(content.unreadable))
    if unresolved:
        names = sorted(unresolved)
        warn("%d file names are in no release tree (engine textures?): %s%s"
             % (len(names), ", ".join(names[:8]), ", ..." if len(names) > 8 else ""))
    for kind, noun in (("image", "lost images"), ("mesh", "lost meshes")):
        of_kind = [a for a in lost if a.kind == kind]
        hidden = sum(a.hidden for a in of_kind)
        print("%s: %d (%d seen by players, %d hidden)" % (noun, len(of_kind), len(of_kind) - hidden, hidden))
    if any(a.hidden for a in lost):
        print(HIDDEN_NOTE)
    print("searched %d releases; wrote %s" % (len(found), out))
    return 0


def main(argv, game_repo=None):
    """CLI entry; return the exit code."""
    try:
        args = build_parser().parse_args(list(argv))
        if not args.out:
            raise dr.UsageError("missing --out DIR")
        try:
            from PIL import Image
        except ImportError:
            print("devkit migration art: needs Pillow (`%s -m pip install Pillow`)" % sys.executable, file=sys.stderr)
            return dr.EXIT["missing_deps"]
        game_repo = os.path.abspath(paths.resolve_game_repo(game_repo))
        return run(game_repo, args.dumps, os.path.abspath(args.out), Image)
    except SystemExit as e:  # --help
        return e.code
    except dr.UsageError as e:
        print("devkit migration art: %s\nusage: %s" % (e, USAGE), file=sys.stderr)
        return dr.EXIT["usage"]
    except GitError as e:
        print("devkit migration art: %s" % e, file=sys.stderr)
        return dr.EXIT["error"]
    except (InputError, dumplib.DumpError, OSError, ValueError) as e:
        print("devkit migration art: %s" % e, file=sys.stderr)
        return BAD_INPUT
