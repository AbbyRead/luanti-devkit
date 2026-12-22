#!/usr/bin/env python3
"""Add or remove a playable worktree of any git ref: `devkit play`.

    devkit play REF            add ../<prefix><REF> (detached worktree)
    devkit play --remove REF   remove a worktree this command made

`devkit run` is headless; `play` is for looking at an old release in Luanti.
It only adds a worktree beside the game folder and prints how to open it. It
never launches anything. The prefix comes from devkit_profile.py (`sbz_` for
Skyblock: Zero), as for `devkit release`. A version REF is zero-padded in the
folder name (sbz_003); name and title stay as the ref has them, so the worktree
stays clean. Refuses when the folder or an older unpadded one already exists.
`--remove` also finds the older unpadded and <prefix>play_<REF> folders. It
deletes only a worktree this command made (marker file in the worktree's git
admin dir, so the tree stays clean) and refuses when it has local changes.
For a `devkit release` copy it names the command that removes it.
Warns when the parent folder is not named `games`.

Ctrl-C or SIGTERM while adding removes the unfinished worktree.

Exit codes: 0 ok, 64 refused or bad usage (nothing changed), 70 git failed,
130 interrupted while adding.
"""

import argparse
import os
import shlex
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import devkit_profile  # noqa: E402
import devkit_run as dr  # noqa: E402
import paths  # noqa: E402

EXIT = dr.EXIT
MARKER = "migrate_devkit_play"
USAGE = "usage: devkit play REF\n       devkit play --remove REF"


def folder_name(ref, profile):
    return profile.prefix + devkit_profile.install_name(ref)


def build_parser():
    ap = dr._Parser(prog="devkit play", usage=USAGE[len("usage: "):],
                    description=__doc__.split("\n")[0])
    ap.add_argument("--remove", action="store_true", help="remove the worktree made for REF")
    ap.add_argument("ref", metavar="REF", nargs="?", help="branch, tag or commit")
    return ap


def parse_args(argv):
    """Return the validated namespace; raise UsageError."""
    args = build_parser().parse_args(list(argv))
    if not args.ref:
        raise dr.UsageError("missing REF")
    if not dr.REF_RE.match(args.ref):
        raise dr.UsageError("bad ref: %s" % args.ref)
    return args


def _same(a, b):
    return os.path.realpath(a) == os.path.realpath(b)


def registered(root, folder, git_fn):
    """True when FOLDER is a linked worktree of the repo at ROOT."""
    rc, out = git_fn(root, "worktree", "list", "--porcelain")
    if rc:
        return False
    return any(ln.startswith("worktree ") and _same(ln[9:], folder) for ln in out.splitlines())


def admin_dir(folder, git_fn):
    rc, out = git_fn(folder, "rev-parse", "--absolute-git-dir")
    return out.strip() if rc == 0 and out.strip() else None


def discard(root, folder, git_fn):
    """Remove a half-made worktree; FOLDER must not have existed before the add."""
    # Twice --force: a killed `worktree add` leaves the entry locked.
    git_fn(root, "worktree", "remove", "--force", "--force", folder)
    shutil.rmtree(folder, ignore_errors=True)
    git_fn(root, "worktree", "prune")


def add(root, ref, git_fn=None, out=None, err=None):
    """Add the worktree for REF; return an exit code."""
    out, err = out or sys.stdout, err or sys.stderr
    git_fn = git_fn or dr.git
    root = os.path.abspath(root)
    parent = os.path.dirname(root)
    profile = devkit_profile.load(root)
    folder = os.path.join(parent, folder_name(ref, profile))
    for old in (os.path.join(parent, profile.prefix + n) for n in devkit_profile.install_names(ref)):
        if not os.path.lexists(old):
            continue
        hint = release_hint(old, ref, profile) or (
            "Remove it with `devkit play --remove %s` if this command made it." % ref)
        print("devkit play: %s already exists; nothing changed.\n  %s" % (old, hint), file=err)
        return EXIT["usage"]
    rc, sha = git_fn(root, "rev-parse", "--verify", "--quiet", ref + "^{commit}")
    if rc:
        print("devkit play: %s" % dr.unknown_ref_text(ref), file=err)
        return EXIT["usage"]
    try:
        rc, text = git_fn(root, "worktree", "add", "--detach", folder, ref)
        if rc:
            print("devkit play: git worktree add failed:\n%s" % text.strip(), file=err)
            return EXIT["error"]
        adm = admin_dir(folder, git_fn)
        if adm:
            with open(os.path.join(adm, MARKER), "w") as f:
                f.write(ref + "\n")
        else:
            print("devkit play: warning: no marker written; --remove will refuse this worktree", file=err)
    except KeyboardInterrupt:
        discard(root, folder, git_fn)
        print("devkit play: interrupted; %s %s" % (
            folder, "is still there, delete it by hand" if os.path.lexists(folder) else "not added"), file=err)
        return EXIT["interrupted"]
    if os.path.basename(parent) != "games":
        print("devkit play: warning: the parent folder is '%s', not 'games'. Luanti only lists games from a\n"
              "  `games` folder (user data dir or install dir); move %s there, or run this from a game\n"
              "  folder inside one." % (os.path.basename(parent), os.path.basename(folder)), file=err)
    print("added %s at %s (%s)" % (folder, ref, sha.strip()[:10]), file=out)
    print("To open it:\n"
          "  1. Restart Luanti if it is running (the game list is read at start).\n"
          "  2. The game list now has a second \"%s\" (same title; Luanti shows no path).\n"
          "     Pick the new one and make a new world.\n"
          "To remove it: devkit play --remove %s" % (profile.title, ref), file=out)
    return EXIT["ok"]


def release_hint(folder, ref, profile):
    """The command that removes FOLDER when `devkit release` made it, else None."""
    if os.path.lexists(os.path.join(folder, ".git")):
        return None
    try:
        with open(os.path.join(folder, "game.conf"), encoding="utf-8", errors="replace") as f:
            conf = f.read()
    except OSError:
        return None
    made = (devkit_profile.conf_value(conf, "name"), devkit_profile.conf_value(conf, "title"))
    if made not in [(profile.prefix + n, profile.world_prefix + n) for n in devkit_profile.install_names(ref)]:
        return None
    games = os.path.dirname(folder)
    into = os.path.dirname(games) if os.path.basename(games) == "games" else "DIR"
    return ("`devkit release` made it. Remove it and its world with:\n"
            "    devkit release --into %s --remove %s" % (shlex.quote(into), ref))


def marked_ref(adm):
    """The ref `add` recorded in the admin dir ADM, or None."""
    try:
        with open(os.path.join(adm, MARKER)) as f:
            return f.read().strip()
    except (OSError, TypeError):
        return None


def remove_one(root, folder, ref, legacy, profile, git_fn, out, err):
    """Remove the worktree at FOLDER; return an exit code."""
    def refuse(msg):
        print("devkit play: %s\n  %s: nothing removed." % (msg, folder), file=err)
        return EXIT["usage"]

    if not os.path.isdir(folder):
        return refuse("not a folder")
    if not registered(root, folder, git_fn):
        return refuse(release_hint(folder, ref, profile) or "not a worktree of this repo")
    adm = admin_dir(folder, git_fn)
    made = marked_ref(adm) if adm else None
    # An old <prefix>play_4 is also the new name of ref "play_4": trust only the recorded ref.
    if made is None or (legacy and made != ref):
        return refuse("not made by `devkit play %s`" % ref)
    rc, text = git_fn(folder, "status", "--porcelain")
    if rc:
        print("devkit play: git status failed:\n%s" % text.strip(), file=err)
        return EXIT["error"]
    if text.strip():
        return refuse("local changes (commit, stash or discard them first)")
    rc, text = git_fn(root, "worktree", "remove", folder)
    if rc:
        print("devkit play: git worktree remove failed:\n%s" % text.strip(), file=err)
        return EXIT["error"]
    git_fn(root, "worktree", "prune")
    print("removed %s" % folder, file=out)
    return EXIT["ok"]


def remove(root, ref, git_fn=None, out=None, err=None):
    """Remove the worktree(s) made for REF; return an exit code."""
    out, err = out or sys.stdout, err or sys.stderr
    git_fn = git_fn or dr.git
    root = os.path.abspath(root)
    parent = os.path.dirname(root)
    profile = devkit_profile.load(root)
    names = devkit_profile.install_names(ref)
    wanted = [(os.path.join(parent, profile.prefix + n), False) for n in names]
    wanted.append((os.path.join(parent, profile.prefix + "play_" + names[-1]), True))
    found = [(f, legacy) for f, legacy in wanted if os.path.lexists(f)]
    if not found:
        print("devkit play: no such folder: %s\n  nothing removed. For a `devkit release` install use\n"
              "  `devkit release --into DIR --remove %s`." % (wanted[0][0], ref), file=err)
        return EXIT["usage"]
    codes = [remove_one(root, f, ref, legacy, profile, git_fn, out, err) for f, legacy in found]
    return EXIT["ok"] if EXIT["ok"] in codes else codes[0]


def main(argv, root=None, **kw):
    """CLI entry; return the exit code."""
    try:
        args = parse_args(argv)
    except SystemExit as e:  # --help
        return e.code
    except dr.UsageError as e:
        print("devkit play: %s\n%s" % (e, USAGE), file=sys.stderr)
        return EXIT["usage"]
    root = paths.resolve_root(root)
    if args.remove:
        return remove(root, args.ref, **kw)
    restore = dr.install_handlers()
    try:
        return add(root, args.ref, **kw)
    finally:
        restore()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
