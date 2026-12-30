#!/usr/bin/env python3
"""Remove or refresh what `release` made: `devkit remove`, `devkit update`.

    devkit remove [--game-repo DIR] [--into DIR] [--tag-format FORMAT] REF...
    devkit update [--game-repo DIR] [--into DIR] [--tag-format FORMAT] [REF...]

DIR is the Luanti user folder given to `release` (holds games/ and worlds/);
--into defaults to $DEVKIT_INTO, else $LUANTI_ROOT, and one of the three is
required. Unlike `release`, these change what exists, so no folder is guessed.

`remove` deletes, for each REF, the game, world (including everything built in
it) and failed build that `release` made in DIR. Everything found for a REF is
checked first, under any zero-padding; if anything is not its own, nothing of that REF is deleted. REF
need not exist in git any more. Close the world first.

`update` replaces the showcase worldmod of release worlds with the current one
(all of them when no REF is given). Maps and games are not touched, and no
server runs. Close the world first.

Exit codes: 0 ok, 1 a ref failed or had nothing to remove, 64 bad usage,
130 interrupted.
"""

import os
import shlex
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import devkit_profile  # noqa: E402
import devkit_release as rel  # noqa: E402
import devkit_run as dr  # noqa: E402
import paths  # noqa: E402

EXIT = dr.EXIT
REMOVE_USAGE = "devkit remove [--game-repo DIR] [--into DIR] [--tag-format FORMAT] REF..."
UPDATE_USAGE = "devkit update [--game-repo DIR] [--into DIR] [--tag-format FORMAT] [REF...]"


def release_problem(path, name, ref, ours, profile):
    """Why the release folder PATH must not be deleted, or None."""
    if not os.path.islink(path) and ours(path, name, profile):
        return None
    return "not made by `devkit release %s`" % ref


def plan(into, ref, profile, tags=()):
    """Sort what exists for REF in INTO, deleting nothing.

    Return (folders, problems, looked): what to delete, why to refuse, and
    every path considered."""
    names = devkit_profile.matching_names(ref, rel.installed_suffixes(into, profile), profile, tags)
    names = names or [devkit_profile.install_name(ref, profile)]
    folders, problems, looked = [], [], []
    for name in names:
        for path, ours in zip(rel.install_paths(into, name, profile),
                              (rel.is_release_game, rel.is_release_world)):
            looked.append(path)
            if not os.path.lexists(path):
                continue
            problem = release_problem(path, name, ref, ours, profile)
            if problem:
                problems.append("%s: %s" % (path, problem))
            else:
                folders.append(path)

    for name in names:
        stage = os.path.join(into, rel.STAGING, name)  # left by a failed build
        if os.path.islink(stage):
            problems.append("%s: a link, not a build folder" % stage)
        elif os.path.isdir(stage):
            folders.append(stage)
    return folders, problems, looked


def remove_ref(into, ref, profile, out=None, err=None, tags=()):
    """Remove everything made for REF; return an exit code."""
    out, err = out or sys.stdout, err or sys.stderr
    try:
        folders, problems, looked = plan(into, ref, profile, tags)
    except OSError as e:
        print("%s: FAIL nothing removed: %s" % (ref, e), file=err, flush=True)
        return EXIT["unsupported"]
    if problems:
        print("%s: FAIL nothing removed:\n  %s" % (ref, "\n  ".join(problems)), file=err, flush=True)
        return EXIT["unsupported"]
    if not folders:
        print("%s: FAIL nothing to remove (looked for %s)" % (ref, ", ".join(looked)),
              file=err, flush=True)
        return EXIT["unsupported"]
    with dr.deferred_signals():  # a half-deleted install would fail the checks next time
        for folder in folders:
            try:
                shutil.rmtree(folder)
            except OSError as e:
                print("%s: FAIL stopped at %s: %s" % (ref, folder, e), file=err, flush=True)
                return EXIT["unsupported"]
            print("%s: removed %s" % (ref, folder), file=out, flush=True)
    return EXIT["ok"]


def git_tags(game_repo):
    """GAME_REPO's tags, or none: removing does not need git."""
    rc, text = dr.git(game_repo, "tag")
    return text.split() if rc == 0 else []


def remove(game_repo, into, refs, out=None, err=None, tag_format=None):
    """`devkit remove`: each REF on its own; return the exit code."""
    out, err = out or sys.stdout, err or sys.stderr
    profile = rel.load_profile(os.path.abspath(game_repo), tag_format)
    tags = git_tags(os.path.abspath(game_repo))
    return max([remove_ref(into, ref, profile, out, err, tags) for ref in refs])


def showcase_worlds(into, profile):
    worlds = os.path.join(into, "worlds")
    names = os.listdir(worlds) if os.path.isdir(worlds) else []
    prefix = profile.world_prefix
    return sorted(n[len(prefix):] for n in names
                  if n.startswith(prefix) and rel.is_showcase_world(os.path.join(worlds, n)))


def update_names(into, refs, profile, tags=()):
    """World suffixes `update` touches for REFS: every installed spelling."""
    names = []
    for ref in refs:
        found = devkit_profile.matching_names(ref, rel.installed_suffixes(into, profile), profile, tags)
        have = [n for n in found if os.path.lexists(rel.install_paths(into, n, profile)[1])]
        names += [n for n in have or [devkit_profile.install_name(ref, profile)] if n not in names]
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


def update(game_repo, into, refs, tag_format=None):
    """`devkit update`: return the exit code."""
    profile = rel.load_profile(os.path.abspath(game_repo), tag_format)
    names = update_names(into, refs, profile, git_tags(os.path.abspath(game_repo))) if refs else showcase_worlds(into, profile)
    if not names:
        print("devkit update: no showcase worlds in %s" % into, file=sys.stderr)
        return EXIT["usage"]
    return EXIT["unsupported"] if update_worlds(into, names, profile) else EXIT["ok"]


def parse_args(command, argv):
    """Return the validated namespace for `remove` or `update`; raise UsageError."""
    usage = REMOVE_USAGE if command == "remove" else UPDATE_USAGE
    about = {"remove": "delete what release made for each REF",
             "update": "refresh the dev tools of release worlds"}[command]
    ap = dr._Parser(prog="devkit " + command, usage=usage, description=about)
    ap.add_argument("--into", metavar="DIR",
                    help="Luanti user folder, holds games/, worlds/ (default $%s or $%s; one is required)"
                    % (rel.INTO_ENV, paths.LUANTI_ENV))
    ap.add_argument("--tag-format", metavar="FORMAT", help="as given to release")
    ap.add_argument("refs", metavar="REF", nargs="*", help="tags, branches or commits"
                    + (" (default: every release world)" if command == "update" else ""))
    ap.add_argument_group("game selection", paths.GAME_REPO_NOTE)
    args = ap.parse_args(list(argv))
    for ref in args.refs:
        if not dr.REF_RE.match(ref):
            raise dr.UsageError("bad ref: %s" % ref)
    if command == "remove" and not args.refs:
        raise dr.UsageError("missing REF")
    if args.tag_format:
        try:
            devkit_profile.releases.format_regex(args.tag_format)
        except ValueError as e:
            raise dr.UsageError(str(e))
    args.into = rel.resolve_into(args.into)
    if not args.into:
        raise dr.UsageError("missing --into DIR (or set $%s or $%s)"
                            % (rel.INTO_ENV, paths.LUANTI_ENV))
    if not os.path.isdir(args.into):
        raise dr.UsageError("no such folder: %s" % shlex.quote(args.into))
    return args


def _main(command, argv, game_repo):
    usage = REMOVE_USAGE if command == "remove" else UPDATE_USAGE
    try:
        args = parse_args(command, argv)
        game_repo = paths.resolve_game_repo(game_repo)
        restore = dr.install_handlers()
        try:
            if command == "remove":
                return remove(game_repo, args.into, args.refs, tag_format=args.tag_format)
            return update(game_repo, args.into, args.refs, args.tag_format)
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


def remove_main(argv, game_repo=None):
    return _main("remove", argv, game_repo)


def update_main(argv, game_repo=None):
    return _main("update", argv, game_repo)
