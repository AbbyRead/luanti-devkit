#!/usr/bin/env python3
"""Remove or refresh what `release` made: `devkit remove`, `devkit update`.

    devkit remove [--game-repo DIR] [--luanti-root DIR] [--tag-format FORMAT]
                  [--dry-run] [--yes] (--all | REF...)
    devkit update [--game-repo DIR] [--luanti-root DIR] [--tag-format FORMAT] [--all | REF...]
    devkit update --rebuild [--game-repo DIR] [--luanti-root DIR] [--tag-format FORMAT] REF...

DIR is the Luanti user folder given to `release` (holds games/ and worlds/);
--luanti-root defaults to $LUANTI_ROOT ($DEVKIT_INTO, the old name, still wins
over it). Without any of these, `remove` uses the folder `release` would and
prints it; `update` stops.

`remove` deletes, for each REF, the game, world (including everything built in
it) and failed build that `release` made in DIR. Everything found for a REF is
checked first, under any zero-padding; if anything is not its own, nothing of that REF is deleted. REF
need not exist in git any more. Close the world first.

`remove --all` does the same for every install `release` made for this game in
DIR, after listing them and asking. --yes skips the question, and is required
when stdin is not a terminal. --dry-run (with REFs too) only lists.

`update` replaces the showcase worldmod of release worlds with the current one
(all of them with --all or no REF). Maps and games are not touched, and no
server runs. Close the world first.

`update --rebuild` makes the game and world of each REF again, as `release`
does, with the options the world was built with. EVERYTHING BUILT IN THE WORLD
IS DELETED. The old install is replaced only once the new one has built. It
needs a Luanti server, as `release` does, and at least one REF.

Exit codes: 0 ok, 1 a ref failed or had nothing to remove, 64 bad usage,
70 --rebuild lacks a tool, 130 interrupted.
"""

import os
import shlex
import shutil
import subprocess
import sys
import tarfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import devkit_icon  # noqa: E402
import devkit_profile  # noqa: E402
import devkit_release as rel  # noqa: E402
import devkit_run as dr  # noqa: E402
import paths  # noqa: E402

EXIT = dr.EXIT
REMOVE_USAGE = ("devkit remove [--game-repo DIR] [--luanti-root DIR] [--tag-format FORMAT] "
                "[--dry-run] [--yes] (--all | REF...)")
UPDATE_USAGE = ("devkit update [--game-repo DIR] [--luanti-root DIR] [--tag-format FORMAT] "
                "([--all | REF...] | --rebuild REF...)")


def release_problem(path, name, ref, ours, profile):
    """Why the release folder PATH must not be deleted, or None."""
    if not os.path.islink(path) and ours(path, name, profile):
        return None
    return "not made by `devkit release %s`" % ref


def plan(into, ref, profile, tags=(), names=None):
    """Sort what exists for REF in INTO, deleting nothing.

    NAMES overrides the install suffixes looked up for REF. Return (folders,
    problems, looked): what to delete, why to refuse, and every path considered."""
    if names is None:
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


def checked_plan(into, ref, profile, err, tags=()):
    """The folders to delete for REF, or None after saying why not."""
    try:
        folders, problems, looked = plan(into, ref, profile, tags)
    except OSError as e:
        print("%s: FAIL nothing removed: %s" % (ref, e), file=err, flush=True)
        return None
    if problems:
        print("%s: FAIL nothing removed:\n  %s" % (ref, "\n  ".join(problems)), file=err, flush=True)
        return None
    if not folders:
        print("%s: FAIL nothing to remove (looked for %s)" % (ref, ", ".join(looked)),
              file=err, flush=True)
        hint = installed_text(into, profile)
        if ref == "all":
            hint += "\nTo remove every release install, use --all."
        print(hint, file=err, flush=True)
        return None
    return folders


def delete(ref, folders, out, err):
    """Delete the checked FOLDERS of REF; return an exit code."""
    with dr.deferred_signals():  # a half-deleted install would fail the checks next time
        for folder in folders:
            try:
                shutil.rmtree(folder)
            except OSError as e:
                print("%s: FAIL stopped at %s: %s" % (ref, folder, e), file=err, flush=True)
                return EXIT["unsupported"]
            print("%s: removed %s" % (ref, folder), file=out, flush=True)
    return EXIT["ok"]


def would_remove(ref, folders, out):
    for folder in folders:
        print("%s: would remove %s" % (ref, folder), file=out, flush=True)


def remove_ref(into, ref, profile, out=None, err=None, tags=(), dry_run=False):
    """Remove everything made for REF; return an exit code."""
    out, err = out or sys.stdout, err or sys.stderr
    folders = checked_plan(into, ref, profile, err, tags)
    if folders is None:
        return EXIT["unsupported"]
    if dry_run:
        would_remove(ref, folders, out)
        return EXIT["ok"]
    return delete(ref, folders, out, err)


def own_stage(into, name, profile):
    """True when the failed build NAME is of this game; all games share the folder."""
    stage = os.path.join(into, rel.STAGING, name)
    return not os.path.islink(stage) and any(
        os.path.isdir(os.path.join(stage, sub, os.path.basename(path)))
        for sub, path in zip(("games", "worlds"), rel.install_paths(into, name, profile)))


def owned_installs(into, profile):
    """Suffixes of the installs and failed builds of this game in INTO."""
    owned = []
    for name in sorted(rel.installed_suffixes(into, profile)):
        game, world = rel.install_paths(into, name, profile)
        if (rel.is_release_game(game, name, profile) and not os.path.islink(game)
                or rel.is_release_world(world, name, profile) and not os.path.islink(world)
                or own_stage(into, name, profile)):
            owned.append(name)
    return owned


def installed_text(into, profile):
    """One line naming what `release` installed in INTO."""
    try:
        names = owned_installs(into, profile)
    except OSError as e:
        return "cannot list %s: %s" % (into, e)
    return "installed in %s: %s" % (into, ", ".join(names) or "nothing from `release`")


def confirm(count):
    try:
        answer = input("Delete these %d folders, including everything built in the worlds? [y/N] " % count)
    except EOFError:
        return False
    return answer.strip().lower() in ("y", "yes")


def remove_all(into, profile, out, err, dry_run=False, yes=False):
    """`devkit remove --all`: return the exit code."""
    status, plans = EXIT["ok"], []
    for name in owned_installs(into, profile):
        # Exact name only: other spellings get their own turn.
        try:
            folders, problems, _ = plan(into, name, profile, names=[name])
        except OSError as e:
            folders, problems = [], [str(e)]
        if problems:
            print("%s: FAIL nothing removed:\n  %s" % (name, "\n  ".join(problems)), file=err, flush=True)
            status = EXIT["unsupported"]
        else:
            stage = os.path.join(into, rel.STAGING, name)
            plans.append((name, [f for f in folders if f != stage or own_stage(into, name, profile)]))
    if not plans:
        if status == EXIT["ok"]:
            print("devkit remove: nothing from `release` in %s" % into, file=err)
        return EXIT["unsupported"]
    if dry_run or not yes:
        for name, folders in plans:
            would_remove(name, folders, out)
        if dry_run:
            return status
        if not sys.stdin.isatty():
            raise dr.UsageError("--all needs --yes when stdin is not a terminal; nothing removed")
        if not confirm(sum(len(folders) for _, folders in plans)):
            print("devkit remove: nothing removed", file=err)
            return EXIT["unsupported"]
    for name, folders in plans:
        status = max(status, delete(name, folders, out, err))
    return status


def git_tags(game_repo):
    """GAME_REPO's tags, or none: removing does not need git."""
    rc, text = dr.git(game_repo, "tag")
    return text.split() if rc == 0 else []


def remove(game_repo, into, refs, out=None, err=None, tag_format=None, every=False, dry_run=False,
           yes=False):
    """`devkit remove`: each REF on its own, or EVERY install; return the exit code."""
    out, err = out or sys.stdout, err or sys.stderr
    profile = rel.load_profile(os.path.abspath(game_repo), tag_format)
    if every:
        return remove_all(into, profile, out, err, dry_run, yes)
    tags = git_tags(os.path.abspath(game_repo))
    return max([remove_ref(into, ref, profile, out, err, tags, dry_run) for ref in refs])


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
        print("%s: updated dev tools only; game and map not rebuilt" % name, flush=True)
    return failed


def update(game_repo, into, refs, tag_format=None):
    """`devkit update`: return the exit code."""
    profile = rel.load_profile(os.path.abspath(game_repo), tag_format)
    names = update_names(into, refs, profile, git_tags(os.path.abspath(game_repo))) if refs else showcase_worlds(into, profile)
    if not names:
        print("devkit update: no showcase worlds in %s" % into, file=sys.stderr)
        return EXIT["usage"]
    failed = update_worlds(into, names, profile)
    if len(failed) < len(names):
        print("To rebuild a game and world as `release` would now (DELETES what you built there):\n"
              "  devkit update --rebuild --game-repo %s --luanti-root %s%s REF"
              % (shlex.quote(os.path.abspath(game_repo)), shlex.quote(into),
                 " --tag-format %s" % shlex.quote(tag_format) if tag_format else ""), flush=True)
    return EXIT["unsupported"] if failed else EXIT["ok"]


def rebuild_problem(into, name, ref, profile):
    """Why the install NAME must not be replaced, or None."""
    game, world = rel.install_paths(into, name, profile)
    if not os.path.lexists(world):
        return "no showcase world at %s" % world
    for path, ours in ((game, rel.is_release_game), (world, rel.is_release_world)):
        if os.path.lexists(path):
            problem = release_problem(path, name, ref, ours, profile)
            if problem:
                return "%s: %s" % (path, problem)
    return None


def rebuild(game_repo, into, refs, tag_format=None):
    """`devkit update --rebuild`: return the exit code."""
    game_repo = os.path.abspath(game_repo)
    profile = rel.load_profile(game_repo, tag_format)
    tags = git_tags(game_repo)
    for ref in refs:  # fail before any build
        if dr.git(game_repo, "rev-parse", "--verify", "--quiet", ref + "^{commit}")[0]:
            raise dr.UsageError(dr.unknown_ref_text(ref))
    magick = None
    if any(devkit_profile.version_of(ref, profile) for ref in refs):
        magick = devkit_icon.find_magick()
        if not magick:
            print("devkit update: %s" % devkit_icon.install_help(), file=sys.stderr)
            return EXIT["error"]
    binary = rel.find_server()
    if not binary:
        print("devkit update: no Luanti server found (set LUANTI_BIN or LUANTI_ROOT)", file=sys.stderr)
        return EXIT["error"]
    flag = rel.server_flag(binary)
    failed, done = False, set()
    for ref in refs:
        for name in update_names(into, [ref], profile, tags):
            if name in done:
                continue
            done.add(name)
            result = rebuild_one(game_repo, into, name, ref, profile, binary, flag, magick, tag_format)
            print("%s: %s" % (name, result), flush=True)
            failed = failed or not result.startswith("OK")
    try:
        os.rmdir(os.path.join(into, rel.STAGING))  # only when empty
    except OSError:
        pass
    return EXIT["unsupported"] if failed else EXIT["ok"]


def rebuild_one(game_repo, into, name, ref, profile, binary, flag, magick, tag_format):
    """Replace the install NAME with a new build of REF; return the report line."""
    problem = rebuild_problem(into, name, ref, profile)
    if problem:
        return "FAIL %s" % problem
    try:
        record = rel.read_record(rel.install_paths(into, name, profile)[1])
        if record is None:
            print("%s: no record of its release options, using the defaults" % name, flush=True)
            record = rel.default_record()
        line = rel.build(game_repo, ref, into, binary, flag, record["center"], dr.DEFAULT_TIMEOUT,
                         layout=record["layout"], options=record["options"], magick=magick,
                         mapgen=record["mapgen"], name=name, semver=record["semver"],
                         tag_format=tag_format, compat=record["compat"], replace=True,
                         exec_fn=dr.exec_runner)
    except (OSError, ValueError, subprocess.CalledProcessError, tarfile.TarError) as e:
        line = "FAIL %s" % e
    if not line.startswith("OK"):
        return line + "\n  the old game and world are unchanged"
    return line + " (rebuilt)"


def parse_args(command, argv):
    """Return the validated namespace for `remove` or `update`; raise UsageError."""
    usage = REMOVE_USAGE if command == "remove" else UPDATE_USAGE
    about = {"remove": "delete what release made for each REF",
             "update": "refresh the dev tools of release worlds, or rebuild them"}[command]
    ap = dr._Parser(prog="devkit " + command, usage=usage, description=about)
    fallback = "else Luanti's own" if command == "remove" else "which is then required"
    rel.add_root_argument(ap, "Luanti user folder, holds games/, worlds/ "
                          "(default $%s, %s; old name: --into)" % (paths.LUANTI_ENV, fallback))
    ap.add_argument("--tag-format", metavar="FORMAT", help="as given to release")
    ap.add_argument("refs", metavar="REF", nargs="*", help="tags, branches or commits"
                    + (" (default: every release world)" if command == "update" else ""))
    ap.add_argument("--all", action="store_true", help="every release install of this game"
                    if command == "remove" else "every release world (same as no REF)")
    if command == "remove":
        ap.add_argument("-n", "--dry-run", action="store_true", help="list what would be deleted")
        ap.add_argument("-y", "--yes", action="store_true", help="with --all: do not ask")
    else:
        ap.add_argument("--rebuild", action="store_true", help="make the game and world of each REF "
                        "again; DELETES what you built there")
    ap.add_argument_group("game selection", paths.GAME_REPO_NOTE)
    args = ap.parse_args(list(argv))
    for ref in args.refs:
        if not dr.REF_RE.match(ref):
            raise dr.UsageError("bad ref: %s" % ref)
    if args.all and args.refs:
        raise dr.UsageError("give REFs or --all, not both")
    if command == "update" and args.rebuild and not args.refs:
        raise dr.UsageError("--rebuild deletes worlds, so name each REF")
    if args.tag_format:
        try:
            devkit_profile.releases.format_regex(args.tag_format)
        except ValueError as e:
            raise dr.UsageError(str(e))
    args.into = rel.resolve_into(args.into)
    if not args.into and command == "remove":  # where `release` would have installed
        args.into = paths.luanti_root()
        print("devkit remove: using %s (change with %s or $%s)"
              % (args.into, rel.ROOT_FLAG, paths.LUANTI_ENV), file=sys.stderr, flush=True)
    if not args.into:
        raise dr.UsageError(missing_root_text())
    if not os.path.isdir(args.into):
        raise dr.UsageError("no such folder: %s" % shlex.quote(args.into))
    return args


def missing_root_text():
    """Never guess a folder to change, but show the one `release` would use."""
    text = "missing %s DIR (or set $%s)" % (rel.ROOT_FLAG, paths.LUANTI_ENV)
    guess = paths.luanti_root()
    if os.path.isdir(guess):
        text += "\n`release` would use this one; if it is the right folder, add:\n  %s %s" % (
            rel.ROOT_FLAG, shlex.quote(guess))
    return text


def require_refs(args, game_repo):
    """`remove` without REF or --all: say what there is to remove."""
    if not (args.refs or args.all):
        profile = rel.load_profile(os.path.abspath(game_repo), args.tag_format)
        raise dr.UsageError("missing REF (or --all)\n%s" % installed_text(args.into, profile))


def _main(command, argv, game_repo):
    usage = REMOVE_USAGE if command == "remove" else UPDATE_USAGE
    try:
        args = parse_args(command, argv)
        game_repo = paths.resolve_game_repo(game_repo)
        restore = dr.install_handlers()
        try:
            if command == "remove":
                require_refs(args, game_repo)
                return remove(game_repo, args.into, args.refs, tag_format=args.tag_format,
                              every=args.all, dry_run=args.dry_run, yes=args.yes)
            run = rebuild if args.rebuild else update
            return run(game_repo, args.into, args.refs, args.tag_format)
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
