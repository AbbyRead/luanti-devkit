"""Read and write the game's manifests: `devkit migration manifest`.

Modes (default --check):
  --check         lint every mods/**/migrations.lua
  --status        dump age, gated manifests, counts
  --todo          UNCOVERED names by mod, with a suggested outcome
  --why NAME      full story for one name, both directions
  --history       every name that ever existed and its status in HEAD
  --diff OLD NEW  compare two dump files or git refs
  --add rename|swap|draft ...
                  append manifest entries; `--add KIND --help` lists options.
                  Takes every later word, so put --dumps before it.
  --index         write the migration index into <index_dir>
  --index --check write nothing; exit 1 if the index is stale
  --ledger [check|write]
                  check (default) or extend the LBM ledger, <lbm_ledger>
  --scaffold      print an empty manifest with comments
  --import MOD    draft a manifest for MOD from its aliases and the dumps
  --bake          write the baked mod and its marker. Options: --mod DIR,
                  --game-version N, --no-guard, --allow-partial, --dry-run.
                  Needs a migrate with a supported api_version in the game.
  --baked-check   show the marker state and compare its source hash
                  (--hash: print the current source hash only)

--status, --todo, --why, --history, --add, --index and --import read the dumps,
HEAD included. --diff dumps a ref first unless <dumps> holds one of the same
commit; only HEAD and release tags are saved there. <name> is the project key
of that name.

--add rename and swap write unless --dry-run; --add draft previews unless
--write. --scaffold and --import print unless --out; --force overwrites.

Exit codes: 0 clean, 1 findings (--why: name unknown), 2 bad input, 64 usage
error. A failed dump exits with the code of `devkit migration dump`.
"""

import argparse
import contextlib
import json
import os
import sys
import tempfile

import devkit_run as dr
import paths
import releases

from . import dump, dumplib

HERE = os.path.dirname(os.path.abspath(__file__))
USAGE = "devkit migration manifest [--game-repo DIR] [MODE] [options]"
# modes besides --check, which --index also takes; "import" is stored as import_mod
MODES = ("status", "todo", "why", "history", "diff", "add", "index", "ledger", "scaffold", "import",
         "bake", "baked_check")
DEST = {"import": "import_mod"}
# option: modes that take it
TAKES = {
    "version": ("check",),
    "old": ("check",),
    "new": ("check", "import"),
    "dumps": ("status", "todo", "why", "history", "add", "index", "import"),
    "out": ("scaffold", "import"),
    "force": ("scaffold", "import"),
    "all": ("history",),
    "gates_on": ("check", "history", "diff"),
    "no_manifests": ("history", "diff"),
    "strict_desc": ("diff",),
    "max_changed": ("diff",),
    "mod": ("bake",),
    "game_version": ("bake",),
    "no_guard": ("bake",),
    "allow_partial": ("bake",),
    "dry_run": ("bake",),
    "hash": ("baked_check",),
}


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise dr.UsageError(message)


def build_parser():
    ap = _Parser(prog="devkit migration manifest", usage=USAGE, description=__doc__,
                 formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group()
    ap.add_argument("--check", action="store_true", help="lint (the default); with --index: only report if stale")
    for name in ("status", "todo", "history", "index", "scaffold", "bake", "baked-check"):
        mode.add_argument("--" + name, action="store_true")
    mode.add_argument("--why", metavar="NAME", help="mod:name")
    mode.add_argument("--diff", nargs=2, metavar=("OLD", "NEW"), help="dump files or git refs (hashes as commit:HASH)")
    mode.add_argument("--add", nargs=argparse.REMAINDER, metavar="WORD", help="rename, swap or draft, and options")
    mode.add_argument("--ledger", nargs="?", const="check", choices=("check", "write"))
    mode.add_argument("--import", dest="import_mod", metavar="MOD")
    ap.add_argument("--version", type=int, help="--check: current game version")
    ap.add_argument("--old", action="append", metavar="DUMP", help="--check: older dump (repeatable)")
    ap.add_argument("--new", metavar="DUMP", help="--check: newest dump; --import: the dump to read")
    ap.add_argument("--out", metavar="FILE", help="--scaffold, --import: write here")
    ap.add_argument("--force", action="store_true", help="let --out overwrite a file")
    ap.add_argument("--dumps", metavar="DIR", help="dump directory (default: the project's)")
    ap.add_argument("--all", action="store_true", help="--history: list registered names too")
    ap.add_argument("--gates-on", action="store_true", help="count gated manifests as active")
    ap.add_argument("--no-manifests", action="store_true", help="--history, --diff: skip the manifests")
    ap.add_argument("--strict-desc", action="store_true", help="--diff: compare mod-label lines too")
    ap.add_argument("--max-changed", type=int, metavar="N", help="--diff: cap the changed list (0: none)")
    ap.add_argument("--mod", metavar="DIR", help="--bake: baked mod, relative to the game repo (default: the project's)")
    ap.add_argument("--game-version", type=int, metavar="N", help="--bake: target release (default: the game's)")
    ap.add_argument("--no-guard", action="store_true", help="--bake: no reference to migrate (cannot be replaced)")
    ap.add_argument("--allow-partial", action="store_true", help="--bake: bake even if some entries cannot be")
    ap.add_argument("--dry-run", action="store_true", help="--bake: check and report, write nothing")
    ap.add_argument("--hash", action="store_true", help="--baked-check: print the current source_hash only")
    ap.add_argument_group("game selection", paths.GAME_REPO_NOTE)
    return ap


def parse_args(argv):
    """Return the namespace with `mode` set; raise UsageError."""
    args = build_parser().parse_args(list(argv))
    args.mode = next((m for m in MODES if getattr(args, DEST.get(m, m)) not in (None, False)), "check")
    if args.check and args.mode not in ("check", "index"):
        raise dr.UsageError("--check does not go with --%s" % args.mode.replace("_", "-"))
    for name, modes in TAKES.items():
        if getattr(args, name) not in (None, False) and args.mode not in modes:
            raise dr.UsageError("--%s does not go with --%s" % (name.replace("_", "-"), args.mode.replace("_", "-")))
    return args


def parse_add(words):
    """Parse the words after --add."""
    import migrate_add

    ap = _Parser(prog="devkit migration manifest --add")
    migrate_add.add_commands(ap.add_subparsers(dest="add_cmd", required=True))
    return ap.parse_args(words)


def options(args, *names):
    """The given options among NAMES, as command-line words."""
    words = []
    for name in names:
        value = getattr(args, name)
        flag = "--" + ("import" if name == "import_mod" else name.replace("_", "-"))
        if value is True:
            words.append(flag)
        elif isinstance(value, list):
            words += [word for item in value for word in (flag, item)]
        elif value not in (None, False):
            words += [flag, str(value)]
    return words


def commit_of(path):
    """meta.commit of the dump at PATH, or None."""
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)["meta"]["commit"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def is_release(ref, tag, scheme):
    """True when REF's dump belongs in <dumps>: HEAD or a release tag."""
    return dumplib.is_head(ref) or bool(tag and dumplib.is_versioned(tag, scheme))


def dump_paths(game_repo, words, dump_fn, git_fn, scratch=None):
    """Return (dump files for WORDS, exit code); dump the refs that need it.

    Other refs go into SCRATCH: every registry_*.json in <dumps> counts as a
    release snapshot.
    """
    for word in words:
        if word.endswith(".json") and not os.path.isfile(word):
            raise dr.UsageError("no such dump file: %s (`devkit migration dump REF` writes one)" % word)
    refs = [w for w in words if not os.path.isfile(w)]
    found, stale, extra, folder = {}, [], [], None
    if refs:
        folder = paths.load(game_repo=game_repo).dumps
        scheme = releases.scheme(game_repo)
        for ref, label, tag, commit, _ in dump.resolve(game_repo, refs, git_fn):
            found[ref] = dumplib.dump_path(folder, label)
            if commit_of(found[ref]) == commit:
                continue
            if scratch is None or is_release(ref, tag, scheme):
                stale.append(ref)
            else:
                found[ref] = dumplib.dump_path(scratch, label)
                extra.append(ref)
    code = 0
    for group, target in ((stale, folder), (extra, scratch)):
        if group and not code:
            project = paths.load(game_repo=game_repo)
            project.dumps = target
            with contextlib.redirect_stdout(sys.stderr):  # keep stdout for the report
                code = dump_fn(group, game_repo=game_repo, project=project)
    return [found.get(w, w) for w in words], code


def run(game_repo, args, dump_fn, git_fn):
    """Hand the mode to the module that implements it; return the exit code."""
    if HERE not in sys.path:
        sys.path.append(HERE)
    if args.mode == "check":
        import manifest

        return manifest.main(["--game-repo", game_repo] + options(args, "version", "old", "new", "gates_on"))
    if args.mode == "history":
        import history_names

        return history_names.main(["--game-repo", game_repo] + options(args, "dumps", "all", "gates_on", "no_manifests"))
    if args.mode in ("scaffold", "import", "ledger"):
        import manifest

        names = {"scaffold": ("scaffold", "out", "force"), "ledger": ("ledger",),
                 "import": ("import_mod", "dumps", "new", "out", "force")}[args.mode]
        return manifest.main(["--game-repo", game_repo] + options(args, *names))
    if args.mode in ("add", "index"):
        add = parse_add(args.add) if args.mode == "add" else None  # reject bad words first
        import migrate
        import migrate_add

        ctx = migrate.Ctx(game_repo, args.dumps or paths.load(game_repo=game_repo).dumps)
        if add:
            return migrate_add.main(ctx, add, migrate)
        return migrate.cmd_index(ctx, args)
    if args.mode in ("bake", "baked_check"):
        import bake

        if args.mode == "bake":
            return bake.run(game_repo, args)
        return bake.main(["--game-repo", game_repo] + options(args, "hash"))
    if args.mode == "diff":
        import registry_diff

        with tempfile.TemporaryDirectory(prefix="devkit_diff_") as scratch:
            files, code = dump_paths(game_repo, args.diff, dump_fn, git_fn, scratch)
            if code:
                return code
            return registry_diff.main(files + ["--keep-order", "--game-repo", game_repo]
                                      + options(args, "gates_on", "no_manifests", "strict_desc", "max_changed"))
    import migrate

    ctx = migrate.Ctx(game_repo, args.dumps or paths.load(game_repo=game_repo).dumps)
    command = {"status": migrate.cmd_status, "todo": migrate.cmd_todo, "why": migrate.cmd_why}[args.mode]
    args.name = args.why
    return command(ctx, args)


def main(argv, game_repo=None, dump_fn=dump.main, git_fn=dr.git):
    """CLI entry; return the exit code."""
    try:
        args = parse_args(argv)
        game_repo = os.path.abspath(paths.resolve_game_repo(game_repo))
        return run(game_repo, args, dump_fn, git_fn)
    except dr.UsageError as e:
        print("devkit migration manifest: %s\nusage: %s" % (e, USAGE), file=sys.stderr)
        return dr.EXIT["usage"]
    except SystemExit as e:  # --help and the modules' bad-input exits
        if isinstance(e.code, str):
            print(e.code, file=sys.stderr)
            return 1
        return e.code
