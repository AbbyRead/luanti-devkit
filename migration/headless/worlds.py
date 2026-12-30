#!/usr/bin/env python3
"""Legacy worlds for the checks that replay them.

    worlds.py [--game-repo DIR] [--refs A,B | --worlds DIR] [--jobs N] [--budget SEC]

By default the world of every release (git tags that read as versions, oldest
first) comes from `devkit fixture`, which builds it inside that release and
caches it outside git. --refs (or $MIGRATE_WORLD_REFS) takes a subset.
--worlds (or $MIGRATE_WORLDS) replays a folder of saved worlds instead.
--jobs (or $MIGRATE_WORLD_JOBS) builds that many at a time.

Prints `label<TAB>world dir` per world. Every release without a world is named
on stderr with the reason. Exit 0 ok; 2 when a world could not be made for a
tool or setup reason, --budget left releases out, or releases exist but none
has a world. A release whose own code cannot build a world is reported only.
"""
import argparse
import glob
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import dumplib  # noqa: E402
import devroot  # noqa: F401,E402
import paths  # noqa: E402
import releases  # noqa: E402
import runner  # noqa: E402


class WorldsError(Exception):
    """No worlds can be listed at all."""


def add_arguments(ap):
    """The world options, for scripts that replay worlds."""
    ap.add_argument("--refs", help="comma list of releases (default: every version tag)")
    ap.add_argument("--worlds", help="replay the saved worlds in this folder instead")
    ap.add_argument("--jobs", type=int, help="worlds built at a time")
    ap.add_argument("--budget", type=int, metavar="SEC", help="start no build after SEC seconds")


def world_label(ref):
    """File-safe label of REF: load.sh and probe.sh name folders with it."""
    if ref.startswith(releases.COMMIT_PREFIX):
        ref = ref[len(releases.COMMIT_PREFIX):]
    return ref if dumplib.is_head(ref) else releases.file_label(ref)


def folder_worlds(folder):
    """(label, dir) of each world in FOLDER, version names first and in order."""
    if not os.path.isdir(folder):
        raise WorldsError("no such worlds folder: %s" % folder)
    found = [(os.path.basename(os.path.dirname(p)), os.path.dirname(p))
             for p in glob.glob(os.path.join(os.path.abspath(folder), "*", "world.mt"))]
    return sorted(found, key=lambda w: (dumplib.version_key(w[0]) is None, dumplib.version_key(w[0]) or (), w[0]))


def split_results(data):
    """(worlds, skipped, failed) of a `devkit fixture --json` report; the last two are (ref, reason)."""
    worlds, skipped, failed = [], [], []
    for r in data.get("results") or []:
        if r.get("world"):
            worlds.append((world_label(r["ref"]), r["world"]))
        elif r.get("outcome") == "unsupported":
            skipped.append((r["ref"], r.get("reason", "")))
        else:
            failed.append((r["ref"], "%s: %s" % (r.get("outcome"), r.get("reason", ""))))
    failed += [(ref, "not built: --budget ran out, run again") for ref in data.get("left") or []]
    return worlds, skipped, failed


def fixture_worlds(game_repo, refs=None, jobs=1, budget=None):
    """split_results() of `devkit fixture` for REFS (default: every release) of GAME_REPO."""
    if not refs:
        tags, odd = dumplib.release_tags(game_repo)
        if odd:
            sys.stderr.write("not version tags (ignored): %s\n" % ", ".join(odd))
        if not tags:
            sys.stderr.write("no release tags in %s: no worlds to replay\n" % game_repo)
            return [], [], []
    env = runner.runner_env(os.environ, game_repo)
    with tempfile.TemporaryDirectory(prefix="migrate_worlds.") as tmp:
        report = os.path.join(tmp, "fixtures.json")
        cmd = [sys.executable, runner.ENTRY, "--game-repo", game_repo, "fixture",
               "--json", report, "--jobs", str(jobs)]
        cmd += ["--budget", str(budget)] if budget is not None else []
        cmd += list(refs) if refs else ["--all-tags"]
        # devkit's own report goes to stderr: stdout is the world list.
        code = subprocess.run(cmd, env=env, stdout=sys.stderr).returncode
        try:
            with open(report, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            raise WorldsError("devkit fixture failed (exit %d) and wrote no report" % code)
    return split_results(data)


def resolve(game_repo, refs=None, folder=None, jobs=None, budget=None):
    """(worlds, skipped, failed) as the options and $MIGRATE_WORLD* ask."""
    refs = refs or os.environ.get("MIGRATE_WORLD_REFS")
    folder = folder or os.environ.get("MIGRATE_WORLDS")
    jobs = jobs or int(os.environ.get("MIGRATE_WORLD_JOBS") or 1)
    names = [r for r in (refs or "").split(",") if r]
    if folder:
        found = folder_worlds(folder)
        if names:
            have = dict(found)
            missing = [(n, "no world in %s" % folder) for n in names if world_label(n) not in have]
            picked = [world_label(n) for n in names]
            return [(n, have[n]) for n in picked if n in have], [], missing
        return found, [], []
    return fixture_worlds(game_repo, names, jobs, budget)


def report(worlds, skipped, failed, out=None):
    """Name every release without a world; return the exit status."""
    out = out or sys.stderr
    for ref, reason in skipped + failed:
        out.write("no world: %s: %s\n" % (ref, reason))
    out.write("worlds: %d, without a world: %d\n" % (len(worlds), len(skipped) + len(failed)))
    return 2 if failed or (skipped and not worlds) else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--game-repo", "--root", help="game repo (default: found)")
    add_arguments(ap)
    a = ap.parse_args(argv)
    try:
        worlds, skipped, failed = resolve(paths.resolve_game_repo(a.game_repo), a.refs, a.worlds, a.jobs, a.budget)
    except (WorldsError, dumplib.DumpError, OSError, ValueError) as err:
        sys.stderr.write("worlds.py: %s\n" % err)
        return 2
    for label, path in worlds:
        print("%s\t%s" % (label, path))
    return report(worlds, skipped, failed)


if __name__ == "__main__":
    sys.exit(main())
