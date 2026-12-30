"""Static lints that need no server and no mod: `devkit migration lint [NAME...]`.

  aliases     the alias table of the newest dump, else a scan of the sources
  leftovers   references to old names that aliases do not rewrite. Names come
              from the newest dump, the manifests, UNCOVERED names between the
              dumps, and names.txt next to the ignore file. The dumps and the
              baked mod are not searched
  converters  converter files that cannot be baked
  compat      LBMs, stub entities and join sweeps that look risky
  reports     generated reports stamped with another commit

All run when none is named. One NAME prints its full report; several print a
table and write the reports to --out. A lint with nothing to look at is skipped.
--strict: converter warnings and unstamped reports are findings too.

Exit codes: 0 clean, 1 findings, 2 a lint could not run, 64 usage error.
"""

import argparse
import os
import re
import sys
import tempfile

import devkit_run as dr
import paths

from . import steps

USAGE = "devkit migration lint [--game-repo DIR] [options] [aliases|leftovers|converters|compat|reports]..."


def _gates(opts):
    return ["--gates-on"] if opts.gates_on else []


def _headings(out):
    """The `## Title (n)` headings with n > 0."""
    found = [m.group(1) for m in re.finditer(r"^## (.*\((?!0\))\d+\).*)$", out, re.M)]
    return "; ".join(found) or "no findings"


def aliases(game, opts):
    newest = game.files[-1:]
    result = steps.judged(game.tool("alias_lint", *newest, "--game-repo", game.game_repo, *_gates(opts)), _headings)
    if not newest and result.code != steps.ERROR:
        result.detail = "static (no dump): " + result.detail
    return result


def _uncovered(game, opts):
    """(names registry_diff calls UNCOVERED, failed Step or None)."""
    if len(game.files) < 2:
        return [], None
    result = steps.judged(game.tool("registry_diff", "--keep-order", *game.files, "--game-repo", game.game_repo,
                                    *_gates(opts)), lambda out: "")
    if result.code == steps.ERROR:
        return [], result
    found = re.findall(r"^\| UNCOVERED \| `([a-z0-9_]+:[a-z0-9_]+)` \| (\w+)", result.out, re.M)
    return _unregistered(found, game.files[-1]), None


def _unregistered(rows, newest):
    """Names of (name, kind) ROWS that the dump NEWEST does not register as that kind.

    A name missing from a middle release only is not an old name.
    """
    import dumplib
    import registry_diff

    dump = dumplib.read_json(newest)
    items, entities = registry_diff.flat_items(dump), registry_diff.flat_entities(dump)
    return sorted({name for name, kind in rows if name not in (entities if kind == "entity" else items)})


def _data_dirs(game):
    """--exclude words for folders that name old things by design: the dumps and any baked mod."""
    import bake

    # Find the baked mod by its marker: `--bake --mod` may have put it elsewhere.
    found = [game.dumps] + [folder for _, folder in bake.find_marker_dirs(game.game_repo)]
    words = []
    for path in found:
        rel = os.path.relpath(path, game.game_repo)
        if rel.split(os.sep)[0] == "..":
            # The two may spell one folder differently through a symlink (macOS /var).
            rel = os.path.relpath(os.path.realpath(path), os.path.realpath(game.game_repo))
        if rel != "." and rel.split(os.sep)[0] != "..":
            words += ["--exclude", rel]
    return words


def leftovers(game, opts):
    import leftover_names

    names, failed = _uncovered(game, opts)
    if failed:
        return failed
    extra = os.path.join(os.path.dirname(game.proj.ignore), "names.txt")
    if os.path.isfile(extra):
        with open(extra, encoding="utf-8", errors="replace") as f:
            names += f.read().splitlines()
    with tempfile.TemporaryDirectory(prefix="devkit_lint.") as tmp:
        inputs = game.files[-1:]
        if names:
            listed = os.path.join(tmp, "names.txt")
            with open(listed, "w", encoding="utf-8") as f:
                f.write("\n".join(names) + "\n")
            inputs.append(listed)
        try:
            known = leftover_names.load_names(inputs)[0] or leftover_names.manifest_names(game.game_repo, opts.gates_on)
        except SystemExit:
            known = True  # let the tool report the bad input
        if not known:
            return steps.skipped("no old names (no manifests, aliases or names.txt)")
        return steps.judged(game.tool("leftover_names", "--manifests", *inputs, "--game-repo", game.game_repo, *_data_dirs(game),
                                      *_gates(opts)),
                            lambda out: "; ".join(x for x in (steps.line(out, "Names checked:"),
                                                              steps.line(out, "References:")) if x))


def converters(game, opts):
    strict = ["--strict"] if opts.strict else []
    return steps.judged(game.tool("converter_lint", "--game-repo", game.game_repo, *strict),
                        lambda out: steps.line(out, "Findings:"))


def compat(game, opts):
    return steps.judged(game.tool("compat_inventory", "--keep-order", *game.files, "--game-repo", game.game_repo, *_gates(opts)),
                        lambda out: steps.line(out, "Summary:"))


def reports(game, opts):
    if not os.path.isdir(game.proj.reports):
        return steps.skipped("no report directory")
    strict = ["--strict"] if opts.strict else []
    return steps.judged(game.tool("report_freshness", "--repo", game.game_repo, "--reports", game.proj.reports, *strict),
                        lambda out: steps.line(out, "Report stamps:"))


LINTS = {"aliases": aliases, "leftovers": leftovers, "converters": converters, "compat": compat, "reports": reports}


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise dr.UsageError(message)


def build_parser():
    ap = _Parser(prog="devkit migration lint", usage=USAGE, description=__doc__,
                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("names", nargs="*", metavar="NAME", help=", ".join(LINTS))
    ap.add_argument("--dumps", metavar="DIR", help="dump directory (default: the project's)")
    ap.add_argument("--gates-on", action="store_true", help="count gated manifests as active")
    ap.add_argument("--strict", action="store_true", help="converter warnings and unstamped reports fail")
    ap.add_argument("--out", metavar="DIR", help="write <NAME>.md reports here")
    ap.add_argument_group("game selection", paths.GAME_REPO_NOTE)
    return ap


def write_report(folder, name, result):
    with open(os.path.join(folder, name + ".md"), "w", encoding="utf-8") as f:
        f.write(result.out + result.err)


def run(game, opts, names):
    """Run the lints NAMES; return the worst exit code."""
    single = len(names) == 1
    out = opts.out
    if not out and not single:
        out = os.path.join(tempfile.gettempdir(), "devkit_lint_" + os.path.basename(game.game_repo))
    if out:
        out = os.path.abspath(out)
        os.makedirs(out, exist_ok=True)
    worst = steps.OK
    for name in names:
        result = LINTS[name](game, opts)
        worst = max(worst, result.code)
        if out and result.state != "skipped":
            write_report(out, name, result)
        if not single:
            print("%-11s %-9s %s" % (name, result.state, result.detail))
        elif result.state == "skipped":
            print("%s: skipped (%s)" % (name, result.detail))
        else:
            sys.stdout.write(result.out)
            sys.stdout.flush()
            sys.stderr.write(result.err)
    if not single:
        print("Reports: %s" % out)
    return worst


def main(argv, game_repo=None):
    """CLI entry; return the exit code."""
    try:
        opts = build_parser().parse_intermixed_args(list(argv))
        bad = [n for n in opts.names if n not in LINTS]
        if bad:
            raise dr.UsageError("unknown lint: %s" % bad[0])
        game = steps.Game(os.path.abspath(paths.resolve_game_repo(game_repo)), opts.dumps)
        return run(game, opts, list(dict.fromkeys(opts.names)) or list(LINTS))
    except dr.UsageError as e:
        print("devkit migration lint: %s\nusage: %s" % (e, USAGE), file=sys.stderr)
        return dr.EXIT["usage"]
    except (steps.dumplib.DumpError, OSError) as e:
        print("devkit migration lint: %s" % e, file=sys.stderr)
        return steps.ERROR
    except SystemExit as e:  # --help
        return e.code
