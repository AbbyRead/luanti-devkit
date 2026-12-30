"""Run every migration check of a game in order: `devkit migration check`.

Steps: manifest, lbm_ledger, registry_coverage, history_coverage, index, bake,
python_tests (the game's project_tests), lua_specs (<mods_dir>/*/spec),
devkit_specs (only for a game with specs in devkit's games/<name>/spec),
report_stamps, then the lints aliases, leftovers, converters and compat.

The first failing step stops the run; --keep-going runs them all. Names that
history_coverage finds UNCOVERED, stale report stamps and converter findings are
only reported; --strict makes them fail. --engine adds a last step: the suite
boot_ported on a real server, on a copy of the game without the baked mod
(LUANTI_BIN names the server).

Env: BUSTED (default busted).
Exit codes: 0 passed, 1 findings, 2 a step could not run, 64 usage error.
"""

import argparse
import contextlib
import glob
import io
import os
import re
import shlex
import shutil
import sys

import devkit_run as dr
import paths

from . import devroot, lint_cmd, steps, verify

USAGE = "devkit migration check [--game-repo DIR] [--strict] [--engine] [--keep-going] [options]"
TAIL = 25


def manifest(game, opts):
    dumps = [w for old in game.files[:-1] for w in ("--old", old)]
    dumps += ["--new", game.files[-1]] if game.files else []
    return steps.judged(game.tool("manifest", "--game-repo", game.game_repo, *dumps), lambda out: steps.line(out, "Findings:"))


def lbm_ledger(game, opts):
    return steps.judged(game.tool("manifest", "--game-repo", game.game_repo, "--ledger", "check"),
                        lambda out: steps.line(out, "Ledger"))


def registry_coverage(game, opts):
    if len(game.files) < 2:
        return steps.skipped("needs two dumps in %s" % game.dumps)
    return steps.judged(game.tool("registry_diff", "--keep-order", *game.files, "--game-repo", game.game_repo),
                        lambda out: next((x for x in out.splitlines() if x.startswith(
                            ("Summary:", "Removed or stubbed", "Changed names"))), ""))


def history_coverage(game, opts):
    rc, out, err = game.tool("history_names", "--game-repo", game.game_repo, "--dumps", game.dumps)
    result = steps.judged((rc, out, err), lambda text: "")
    if result.code == steps.ERROR:
        return result
    found = re.search(r"UNCOVERED \d+", out)
    result.detail = found.group() if found else "no UNCOVERED"
    if result.code and not opts.strict:
        result.code, result.state = steps.OK, "info"
        result.detail += " (--strict fails)"
    return result


def index(game, opts):
    import migrate
    import migration_index

    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err):
            why = migration_index.staleness(migrate.Ctx(game.game_repo, game.dumps))
    except SystemExit as e:  # Ctx exits on bad input
        return steps.Step(steps.ERROR, err.getvalue().strip() or str(e.code))
    if why:
        return steps.Step(steps.FINDINGS, why + "; run `devkit migration manifest --index`", state="STALE")
    return steps.Step(steps.OK, game.proj.rel(migration_index.index_paths(game.game_repo)[0]))


def bake_state(game, opts):
    """Is the baked mod current, and are its LBM names in the ledger?"""
    import bake

    baked = bake.read(game.game_repo)
    if baked is None:
        return steps.Step(steps.OK, "no baked mod")
    reasons, warns = bake.staleness(game.game_repo, baked), []
    if baked.marker:
        try:
            found = bake.manifest.find_manifests(game.game_repo)
            plan = bake.plan(game.game_repo, found, game.proj.baked_glue)
            names = bake.baked_lbm_names(plan, found) | set(baked.marker["lbms"])
        except bake.BakeError:
            found, names = [], set(baked.marker["lbms"])
        reasons += bake.ledger_problems(game.proj.lbm_ledger, names)
        warns = bake.same_rev_warnings(game.game_repo, found, game.proj.lbm_ledger, baked)
    out = "".join("warn: %s\n" % w for w in warns)
    n = len(baked.marker["names"]) if baked.marker else 0
    detail = "%s: %d names" % (baked.mod, n)
    if reasons:
        detail += "; %s; run `devkit migration manifest --bake`" % "; ".join(reasons)
        return steps.Step(steps.FINDINGS, detail, out, state="STALE")
    return steps.Step(steps.OK, detail + ", source_hash matches", out)


def test_command(game):
    where = game.proj.project_tests
    return [sys.executable, "-m", "unittest", "discover", "-s", where, "-t", where, "-p", "test_*.py"]


def test_path():
    """Python path entries for the game's tests, which may import devkit's tools."""
    return [steps.HERE, os.path.dirname(steps.HERE)]


def python_tests(game, opts):
    if opts.no_tests:
        return steps.skipped("--no-tests")
    where = game.proj.project_tests
    if not glob.glob(os.path.join(glob.escape(where), "**", "test_*.py"), recursive=True):
        return steps.skipped("no tests in %s" % game.proj.rel(where))
    found = test_path() + [os.environ.get("PYTHONPATH")]
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(x for x in found if x), DEVKIT=devroot.DEVKIT)
    rc, out, err = game.run(test_command(game), env)
    ran = steps.line(err, "Ran ")
    if rc == 5:  # Python 3.12: no tests ran
        return steps.skipped("no tests in %s" % game.proj.rel(where))
    code = rc if rc in (0, 1) else steps.ERROR
    return steps.Step(code, ran, out, err)


def spec_command(game):
    """The busted command line, or None when the game has no specs."""
    found = sorted(glob.glob(os.path.join(glob.escape(game.proj.mods_dir), "*", "spec")))
    if not found and not any(os.path.exists(os.path.join(game.game_repo, x)) for x in (".busted", "spec")):
        return None
    return [os.environ.get("BUSTED") or "busted"] + [game.proj.rel(d) for d in found]


def lua_specs(game, opts):
    if opts.no_lua:
        return steps.skipped("--no-lua")
    cmd = spec_command(game)
    if not cmd:
        return steps.skipped("no specs")
    return busted(game, cmd, dict(os.environ, DEVKIT=devroot.DEVKIT))


def overlay_specs(game):
    """devkit's specs for this game, games/<name>/spec, or None."""
    if not game.proj.overlay:
        return None
    where = os.path.join(game.proj.overlay, "spec")
    return where if os.path.isdir(where) else None


def overlay_spec_env(game):
    return {"MIGRATE_SRC": devroot.mod_dir(game.game_repo)}


def devkit_specs(game, opts):
    if opts.no_lua:
        return steps.skipped("--no-lua")
    # Run beside the specs so the game's .busted does not apply.
    return busted(game, [os.environ.get("BUSTED") or "busted", "spec"],
                  dict(os.environ, **overlay_spec_env(game)), game.proj.overlay)


def busted(game, cmd, env=None, cwd=None):
    if not shutil.which(cmd[0]):
        return steps.Step(steps.ERROR, "'%s' not found (install it or pass --no-lua)" % cmd[0])
    rc, out, err = game.run(cmd, env, cwd)
    found = re.search(r"\d+ success.*", out)
    code = steps.ERROR if rc < 0 or rc in (126, 127) else min(rc, steps.FINDINGS)
    return steps.Step(code, found.group() if found else "exit %d" % rc, out, err)


def report_stamps(game, opts):
    mode = [] if opts.strict else ["--warn-only"]
    result = steps.judged(game.tool("report_freshness", "--repo", game.game_repo, "--reports", game.proj.reports, *mode),
                          lambda out: steps.line(out, "Report stamps:"))
    if result.code == steps.OK and re.search(r"^(STALE|WARNING)", result.out, re.M):
        result.state = "warn"
    return result


def converters(game, opts):
    result = lint_cmd.converters(game, opts)
    # Live converters work, so these block only a bake.
    if not opts.strict and result.code != steps.ERROR and "Findings: 0 errors, 0 warnings" not in result.out:
        result.code, result.state = steps.OK, "warn"
        result.detail += " (--strict fails)"
    return result


def boot_ported(game, opts):
    """Runs in this process, so the server's result prints above the step line."""
    sys.stdout.flush()
    rc = verify.main(["boot", "--ported"], game_repo=game.game_repo)
    code = rc if rc in (0, 1) else steps.ERROR
    return steps.Step(code, "exit %d" % rc)


def needs_game_repo(game_repo):
    """Would a rerun from here miss the game at GAME_REPO without --game-repo?"""
    # devkit exports the variable for a named game repo, so it cannot tell a flag from the caller's setting.
    return bool(paths.env_game_repo()) or os.path.realpath(paths.resolve_game_repo()) != os.path.realpath(game_repo)


# name, function, the command that shows the step alone
def plan(game, opts):
    game_repo = ["--game-repo", game.game_repo] if needs_game_repo(game.game_repo) else []
    dumps = ["--dumps", game.dumps] if opts.dumps else []
    strict = ["--strict"] if opts.strict else []  # for converters; `lint --strict reports` is stricter than the step

    def devkit(*words):
        return shlex.join(["devkit"] + game_repo + ["migration"] + list(words))

    def in_game_repo(cmd, env=""):
        # Test and spec commands depend on the working folder.
        here = os.path.realpath(os.getcwd()) == os.path.realpath(game.game_repo)
        line = env + shlex.join(cmd)
        return line if here else "cd %s && %s" % (shlex.quote(game.game_repo), line)

    pypath = "DEVKIT=%s PYTHONPATH=%s${PYTHONPATH:+:$PYTHONPATH} " % (
        shlex.quote(devroot.DEVKIT), shlex.quote(os.pathsep.join(test_path())))
    check = ["manifest", "--check"]
    check += [w for old in game.files[:-1] for w in ("--old", old)]
    check += ["--new", game.files[-1]] if game.files else []
    specs = spec_command(game)
    # --diff takes two dumps; --history reads them all.
    coverage = (devkit("manifest", "--diff", *game.files) if len(game.files) == 2
                else devkit("manifest", *dumps, "--history"))
    rows = [
        ("manifest", manifest, devkit(*check)),
        ("lbm_ledger", lbm_ledger, devkit("manifest", "--ledger", "check")),
        ("registry_coverage", registry_coverage, coverage),
        ("history_coverage", history_coverage, devkit("manifest", *dumps, "--history")),
        ("index", index, devkit("manifest", *dumps, "--index", "--check")),
        ("bake", bake_state, devkit("manifest", "--baked-check")),
        ("python_tests", python_tests, in_game_repo(test_command(game), pypath)),
        ("lua_specs", lua_specs, in_game_repo(specs, "DEVKIT=%s " % shlex.quote(devroot.DEVKIT)) if specs else ""),
        ("report_stamps", report_stamps, devkit("lint", "reports")),
        ("aliases", lint_cmd.aliases, devkit("lint", *dumps, "aliases")),
        ("leftovers", lint_cmd.leftovers, devkit("lint", *dumps, "leftovers")),
        ("converters", converters, devkit("lint", *strict, "converters")),
        ("compat", lint_cmd.compat, devkit("lint", *dumps, "compat")),
    ]
    if overlay_specs(game):
        env = "".join("%s=%s " % (k, shlex.quote(v)) for k, v in overlay_spec_env(game).items())
        at = next(n for n, row in enumerate(rows) if row[0] == "lua_specs") + 1
        rows.insert(at, ("devkit_specs", devkit_specs,
                         "cd %s && %sbusted spec" % (shlex.quote(game.proj.overlay), env)))
    if opts.engine:
        rows.append(("boot_ported", boot_ported, devkit("verify", "boot", "--ported")))
    return rows


def uncovered_rows(report):
    """The names that fail a registry diff REPORT, one line each.

    Those are UNCOVERED rows of pairs that end at the newest dump, and rows
    marked still UNCOVERED in the consecutive-pairs table. Earlier rows that
    were covered later do not fail, so leave them out.
    """
    title = re.search(r"^# Registry diff: .*-> (\S+)$", report, re.M)
    if not title:
        return []
    newest, at_newest, found = title.group(1), True, {}
    for row in report.splitlines():
        if row.startswith("## Pair ("):
            at_newest = row.endswith("-> " + newest)
        cells = [c.strip() for c in row.split("|")[1:-1]]
        if len(cells) == 5 and cells[4].startswith("**UNCOVERED**"):
            found.setdefault(cells[1], "%s (%s) %s" % (cells[1], cells[2], cells[0]))
        elif len(cells) == 4 and cells[0] == "UNCOVERED" and at_newest:
            found.setdefault(cells[1], "%s (%s): %s" % (cells[1], cells[2], cells[3]))
    return list(found.values())


def excerpt(result):
    """The lines that explain a failed step: the UNCOVERED names, else the end of the output."""
    names = uncovered_rows(result.out)
    if names:
        more = ["... %d more" % (len(names) - TAIL)] if len(names) > TAIL else []
        return ["UNCOVERED against the newest dump: %d" % len(names)] + names[:TAIL] + more
    table = re.search(r"^## UNCOVERED.*?(?=^## |\Z)", result.out, re.M | re.S)
    if table:
        return table.group().splitlines()[:TAIL]
    return (result.out + result.err).splitlines()[-TAIL:]


def run(game, opts):
    for note in steps.dumplib.tag_gaps(game.game_repo, game.dumps) if game.files else []:
        print("note: %s" % note)
    rows = plan(game, opts)
    codes, nskip = [], 0
    for n, (name, step, rerun) in enumerate(rows, 1):
        try:
            result = step(game, opts)
        except Exception as e:  # one broken step must not end a --keep-going run
            result = steps.Step(steps.ERROR, "%s: %s" % (type(e).__name__, e))
        print("[%d/%d] %-18s %-8s %s" % (n, len(rows), name, result.state, result.detail), flush=True)
        codes.append(result.code)
        nskip += result.state == "skipped"
        # Warnings stay visible on a step that passes.
        shown = excerpt(result) if result.code else [
            x for x in result.out.splitlines() if x.startswith(("warn:", "WARNING", "STALE"))]
        for text in shown:
            print("    " + text)
        if result.code:
            print("  rerun: %s" % rerun)
            if not opts.keep_going:
                print("Stopped at step %d (%s); later steps not run." % (n, name))
                return result.code
    findings, failed = codes.count(steps.FINDINGS), codes.count(steps.ERROR)
    print("Result: %d with findings, %d failed to run, %d skipped." % (findings, failed, nskip))
    return max(codes)


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise dr.UsageError(message)


def build_parser():
    ap = _Parser(prog="devkit migration check", usage=USAGE, description=__doc__,
                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--strict", action="store_true", help="UNCOVERED names, stale stamps and converter findings fail")
    ap.add_argument("--engine", action="store_true", help="also boot_ported on a real server")
    ap.add_argument("--keep-going", action="store_true", help="run every step, even after a failure")
    ap.add_argument("--no-tests", action="store_true", help="skip the game's python tests")
    ap.add_argument("--no-lua", action="store_true", help="skip the Lua specs")
    ap.add_argument("--dumps", metavar="DIR", help="dump directory (default: the project's)")
    ap.add_argument_group("game selection", paths.GAME_REPO_NOTE)
    return ap


def main(argv, game_repo=None):
    """CLI entry; return the exit code."""
    try:
        opts = build_parser().parse_args(list(argv))
        opts.gates_on = False
        game_repo = os.path.abspath(paths.resolve_game_repo(game_repo))
        if not os.path.isdir(paths.load(game_repo=game_repo).mods_dir):
            print("devkit migration check: no mods directory in %s" % game_repo, file=sys.stderr)
            return steps.ERROR
        return run(steps.Game(game_repo, opts.dumps), opts)
    except dr.UsageError as e:
        print("devkit migration check: %s\nusage: %s" % (e, USAGE), file=sys.stderr)
        return dr.EXIT["usage"]
    except (steps.dumplib.DumpError, OSError) as e:
        print("devkit migration check: %s" % e, file=sys.stderr)
        return steps.ERROR
    except SystemExit as e:  # --help and bad project files
        if isinstance(e.code, str):
            print(e.code, file=sys.stderr)
            return steps.ERROR
        return e.code
