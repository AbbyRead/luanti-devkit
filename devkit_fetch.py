"""`devkit fetch`: cache the submodule commits that refs need. Uses the network.

The commits go to devkit's cache ($DEVKIT_CACHE, else ~/.cache/devkit), never
into GAME_REPO, so `run`, `release` and the rest work offline afterwards.
"""

import argparse
import sys
import textwrap

import devkit_run as dr
import devkit_submodules
import paths

USAGE = "devkit fetch [--game-repo DIR] [--jobs N] (--all | REF...)"


def parse_args(argv):
    ap = dr._Parser(prog="devkit fetch", usage=USAGE, description=__doc__.strip(),
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog="game selection:\n" + textwrap.fill(
                                     paths.GAME_REPO_NOTE, 78, initial_indent="  ", subsequent_indent="  ",
                                     break_on_hyphens=False))
    ap.add_argument("refs", nargs="*", metavar="REF", help="tags, branches or commits")
    ap.add_argument("--all", action="store_true", help="every git tag, plus HEAD")
    ap.add_argument("--jobs", type=int, default=8, metavar="N", help="fetches at once (default 8)")
    args = ap.parse_args(argv)
    if bool(args.refs) == args.all:
        ap.error("name refs or give --all")
    return args


def main(argv, game_repo):
    try:
        args = parse_args(argv)
    except SystemExit as e:  # --help
        return e.code
    except dr.UsageError as e:
        print("devkit fetch: %s\nusage: %s" % (e, USAGE), file=sys.stderr)
        return dr.EXIT["usage"]
    refs = args.refs
    if args.all:
        rc, out = dr.git(game_repo, "tag")
        if rc != 0:
            print("devkit fetch: git tag failed: %s" % out.strip())
            return dr.EXIT["error"]
        refs = out.split() + ["HEAD"]
    commits = []
    for ref in refs:
        rc, out = dr.git(game_repo, "rev-parse", "--verify", "--quiet", ref + "^{commit}")
        if rc != 0:
            print("devkit fetch: %s" % dr.unknown_ref_text(ref, takes_all=True))
            return dr.EXIT["usage"]
        commits.append(out.strip())
    needed, local, fetched, failures = devkit_submodules.fetch(game_repo, commits, args.jobs)
    for line in failures:
        print("FAIL " + line)
    print("devkit fetch: %d ref(s), %d submodule commit(s): %d already local, %d fetched, %d failed"
          % (len(refs), needed, local, fetched, len(failures)))
    return dr.EXIT["error"] if failures else 0
