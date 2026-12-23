#!/usr/bin/env python3
"""Remove or refresh what `play` and `release` made: `devkit remove`, `devkit update`.

    devkit remove [--root DIR] [--into DIR] REF...
    devkit update [--root DIR] [--into DIR] [REF...]

DIR is the Luanti user folder given to `release` (holds games/ and worlds/);
--into defaults to $DEVKIT_INTO. No folder is ever guessed.

`remove` deletes, for each REF, the worktrees `play` made beside the game folder
(also the older unpadded and <prefix>play_<REF> names) and, in DIR, the game,
world (including everything built in it) and failed build that `release` made.
Everything found for a REF is checked first; if anything is not its own, has
local changes, or is a locked or submodule worktree, nothing of that REF is
deleted. Without DIR only worktrees are removed. REF need not exist in git any
more. Close the world first.

`update` replaces the showcase worldmod of release worlds with the current one
(all of them when no REF is given). Maps and games are not touched, and no
server runs. Close the world first. It needs DIR.

Exit codes: 0 ok, 1 a ref failed or had nothing to remove, 64 bad usage, 70 git
failed, 130 interrupted.
"""

import os
import shlex
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import devkit_play as dp  # noqa: E402
import devkit_profile  # noqa: E402
import devkit_release as rel  # noqa: E402
import devkit_run as dr  # noqa: E402
import paths  # noqa: E402

EXIT = dr.EXIT
REMOVE_USAGE = "devkit remove [--root DIR] [--into DIR] REF..."
UPDATE_USAGE = "devkit update [--root DIR] [--into DIR] [REF...]"


class GitError(Exception):
    pass


def has_submodules(folder, adm, git_fn):
    """True when `git worktree remove` would refuse FOLDER for its submodules."""
    if os.path.isdir(os.path.join(adm, "modules")):
        return True
    rc, out = git_fn(folder, "ls-files", "-s", "-z")
    if rc:
        raise GitError("git ls-files failed in %s:\n%s" % (folder, out.strip()))
    return any(entry.startswith("160000 ")
               and os.path.lexists(os.path.join(folder, entry.split("\t", 1)[1], ".git"))
               for entry in out.split("\0"))


def worktree_problem(root, folder, ref, git_fn):
    """Why the worktree at FOLDER must not be removed, or None."""
    if os.path.islink(folder):
        return "a link, not made by `devkit play %s`" % ref
    if not os.path.isdir(folder):
        return "not a folder"
    if not dp.registered(root, folder, git_fn):
        return "not a worktree of this repo"
    adm = dp.admin_dir(folder, git_fn)
    if not adm or dp.marked_ref(adm) is None:
        return "not made by `devkit play %s`" % ref
    if os.path.exists(os.path.join(adm, "locked")):
        return "locked worktree (`git worktree unlock` it first)"
    if has_submodules(folder, adm, git_fn):
        return "has submodules; git cannot remove it (check it, then delete it by hand)"
    # Name the modes: user config could hide files that the removal deletes.
    rc, out = git_fn(folder, "status", "--porcelain", "--untracked-files=normal",
                     "--ignore-submodules=none")
    if rc:
        raise GitError("git status failed in %s:\n%s" % (folder, out.strip()))
    if out.strip():
        return "local changes (commit, stash or discard them first)"
    return None


def release_problem(path, name, ref, ours, profile):
    """Why the release folder PATH must not be deleted, or None."""
    if not os.path.islink(path) and ours(path, name, profile):
        return None
    if os.path.isfile(os.path.join(path, ".git")):
        return "a git worktree, not made by `devkit release`"
    return "not made by `devkit release %s`" % ref


def plan(root, into, ref, profile, git_fn):
    """Sort what exists for REF, deleting nothing.

    Return (worktrees, folders, problems, kept, looked): what to remove with git
    and with rmtree, why to refuse, hints about release copies left alone, and
    every path considered. INTO may be None."""
    parent = os.path.dirname(root)
    names = devkit_profile.install_names(ref)
    worktrees, folders, problems, kept, looked = [], [], [], [], []

    releases = {}  # real path -> (path, name, ownership check)
    if into:
        for name in names:
            for path, ours in zip(rel.install_paths(into, name, profile),
                                  (rel.is_release_game, rel.is_release_world)):
                releases[os.path.realpath(path)] = (path, name, ours)

    seen = set()  # ROOT may sit in DIR/games: one folder, judged once
    for name in names:
        folder = os.path.join(parent, profile.prefix + name)
        looked.append(folder)
        if not os.path.lexists(folder):
            continue
        real = os.path.realpath(folder)
        if rel.is_release_game(folder, name, profile):
            if real not in releases:
                hint = dp.release_hint(folder, ref, profile)
                kept.append("left alone: %s\n  %s" % (folder, hint))
            continue
        seen.add(real)
        problem = worktree_problem(root, folder, ref, git_fn)
        if problem:
            problems.append("%s: %s" % (folder, problem))
        else:
            worktrees.append(folder)

    # An old <prefix>play_4 is also the new name of ref "play_4": trust only the recorded ref.
    folder = os.path.join(parent, profile.prefix + "play_" + names[-1])
    looked.append(folder)
    if os.path.isdir(folder) and dp.registered(root, folder, git_fn):
        adm = dp.admin_dir(folder, git_fn)
        if adm and dp.marked_ref(adm) == ref:
            seen.add(os.path.realpath(folder))
            problem = worktree_problem(root, folder, ref, git_fn)
            if problem:
                problems.append("%s: %s" % (folder, problem))
            else:
                worktrees.append(folder)

    for real, (path, name, ours) in releases.items():
        if path not in looked:
            looked.append(path)
        if real in seen or not os.path.lexists(path):
            continue
        problem = release_problem(path, name, ref, ours, profile)
        if problem:
            problems.append("%s: %s" % (path, problem))
        else:
            folders.append(path)

    for name in names if into else ():
        stage = os.path.join(into, rel.STAGING, name)  # left by a failed build
        if os.path.islink(stage):
            problems.append("%s: a link, not a build folder" % stage)
        elif os.path.isdir(stage):
            folders.append(stage)
    return worktrees, folders, problems, kept, looked


def remove_ref(root, into, ref, profile, git_fn=None, out=None, err=None):
    """Remove everything made for REF; return an exit code."""
    out, err = out or sys.stdout, err or sys.stderr
    git_fn = git_fn or dr.git
    try:
        worktrees, folders, problems, kept, looked = plan(root, into, ref, profile, git_fn)
    except (GitError, OSError) as e:
        print("%s: FAIL nothing removed: %s" % (ref, e), file=err, flush=True)
        return EXIT["error"]
    for hint in kept:
        print("%s: %s" % (ref, hint), file=err, flush=True)
    if problems:
        print("%s: FAIL nothing removed:\n  %s" % (ref, "\n  ".join(problems)), file=err, flush=True)
        return EXIT["unsupported"]
    if not (worktrees or folders):
        print("%s: FAIL nothing to remove (looked for %s)" % (ref, ", ".join(looked)),
              file=err, flush=True)
        return EXIT["unsupported"]
    with dr.deferred_signals():  # a half-deleted install would fail the checks next time
        # Worktrees first: git can still fail, and then no world is lost.
        for folder in worktrees:
            rc, text = git_fn(root, "worktree", "remove", folder)
            if rc:
                print("%s: FAIL git worktree remove failed, stopped at %s:\n%s"
                      % (ref, folder, text.strip()), file=err, flush=True)
                return EXIT["error"]
            print("%s: removed %s" % (ref, folder), file=out, flush=True)
        if worktrees:
            git_fn(root, "worktree", "prune")
        for folder in folders:
            try:
                shutil.rmtree(folder)
            except OSError as e:
                print("%s: FAIL stopped at %s: %s" % (ref, folder, e), file=err, flush=True)
                return EXIT["unsupported"]
            print("%s: removed %s" % (ref, folder), file=out, flush=True)
    return EXIT["ok"]


def remove(root, into, refs, git_fn=None, out=None, err=None):
    """`devkit remove`: each REF on its own; return the exit code."""
    out, err = out or sys.stdout, err or sys.stderr
    root = os.path.abspath(root)
    profile = devkit_profile.load(root)
    codes = [remove_ref(root, into, ref, profile, git_fn, out, err) for ref in refs]
    if not into:
        print("release installs were not checked (give --into DIR or set $%s)" % rel.INTO_ENV,
              file=out)
    return max(codes, key=(EXIT["ok"], EXIT["unsupported"], EXIT["error"]).index)


def showcase_worlds(into, profile):
    worlds = os.path.join(into, "worlds")
    names = os.listdir(worlds) if os.path.isdir(worlds) else []
    prefix = profile.world_prefix
    return sorted(n[len(prefix):] for n in names
                  if n.startswith(prefix) and rel.is_showcase_world(os.path.join(worlds, n)))


def update_names(into, refs, profile):
    """World suffixes `update` touches for REFS: every installed spelling."""
    names = []
    for ref in refs:
        wanted = devkit_profile.install_names(ref)
        have = [n for n in wanted if os.path.lexists(rel.install_paths(into, n, profile)[1])]
        names += [n for n in have or wanted[:1] if n not in names]
    return names


def update_worlds(into, names, profile):
    """Refresh the worldmod of the named worlds; return the failed names."""
    failed = []
    for name in names:
        world = os.path.join(into, "worlds", profile.world_prefix + name)
        if not rel.is_showcase_world(world):
            print("%s: FAIL no showcase world at %s" % (name, world), flush=True)
            failed.append(name)
            continue
        try:
            rel.install_mod(world)
        except OSError as e:
            print("%s: FAIL %s" % (name, e), flush=True)
            failed.append(name)
            continue
        print("%s: updated" % name, flush=True)
    return failed


def update(root, into, refs):
    """`devkit update`: return the exit code."""
    profile = devkit_profile.load(os.path.abspath(root))
    names = update_names(into, refs, profile) if refs else showcase_worlds(into, profile)
    if not names:
        print("devkit update: no showcase worlds in %s" % into, file=sys.stderr)
        return EXIT["usage"]
    return EXIT["unsupported"] if update_worlds(into, names, profile) else EXIT["ok"]


def parse_args(command, argv):
    """Return the validated namespace for `remove` or `update`; raise UsageError."""
    usage = REMOVE_USAGE if command == "remove" else UPDATE_USAGE
    about = {"remove": "delete what play and release made for each REF",
             "update": "refresh the dev tools of release worlds"}[command]
    ap = dr._Parser(prog="devkit " + command, usage=usage, description=about)
    ap.add_argument("--into", metavar="DIR",
                    help="Luanti user folder, holds games/, worlds/ (default $%s%s)"
                    % (rel.INTO_ENV, "; required" if command == "update" else "; else only worktrees are removed"))
    ap.add_argument("refs", metavar="REF", nargs="*", help="tags, branches or commits"
                    + (" (default: every release world)" if command == "update" else ""))
    ap.add_argument_group("game selection", paths.ROOT_NOTE)
    args = ap.parse_args(list(argv))
    for ref in args.refs:
        if not dr.REF_RE.match(ref):
            raise dr.UsageError("bad ref: %s" % ref)
    if command == "remove" and not args.refs:
        raise dr.UsageError("missing REF")
    args.into = rel.resolve_into(args.into)
    if command == "update" and not args.into:
        raise dr.UsageError("missing --into DIR (or set $%s)" % rel.INTO_ENV)
    # A mistyped DIR would otherwise remove worktrees and silently miss the installs.
    if args.into and not os.path.isdir(args.into):
        raise dr.UsageError("no such folder: %s" % shlex.quote(args.into))
    return args


def _main(command, argv, root):
    usage = REMOVE_USAGE if command == "remove" else UPDATE_USAGE
    try:
        args = parse_args(command, argv)
        root = paths.resolve_root(root)
        restore = dr.install_handlers()
        try:
            if command == "remove":
                return remove(root, args.into, args.refs)
            return update(root, args.into, args.refs)
        finally:
            restore()
    except SystemExit as e:  # --help
        return e.code
    except dr.UsageError as e:
        print("devkit %s: %s\nusage: %s" % (command, e, usage), file=sys.stderr)
        return EXIT["usage"]
    except KeyboardInterrupt:
        print("devkit %s: interrupted" % command, file=sys.stderr)
        return EXIT["interrupted"]


def remove_main(argv, root=None):
    return _main("remove", argv, root)


def update_main(argv, root=None):
    return _main("update", argv, root)
