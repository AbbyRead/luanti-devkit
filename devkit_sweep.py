#!/usr/bin/env python3
"""Run suites boot and mapgen on every release tag and print one table: `devkit sweep`.

    devkit sweep [--game-repo DIR] [--compat NAMES] [--budget SEC] [--force]
                 [--timeout SEC] [--out DIR] [REF...]

Without REF it takes every git tag that parses as a version, oldest first, and
lists the tags that do not parse. mapgen runs only when boot passed. Progress
goes to stderr, the table to stdout.

--compat NAMES (default $DEVKIT_COMPAT) adds a second try: each ref runs without
shims first, and only a ref with a failed suite runs again with them. A cell
marked `+shim` needed help: it says "runs with help", not "runs".

Results are recorded per ref, suite and shims under --out DIR (default
$TMPDIR/devkit_out/<game>/sweep) and reused until the commit, the shims, the engine
binary, --timeout or the suite files and settings change; --force runs again.
--budget SEC starts no run after SEC seconds; run again to continue. One run can
take up to --timeout plus 25 s, so leave that much below a tool-call limit.

A tool error (missing submodules, no engine, ...) says nothing about the ref: it
shows as `error` and is not recorded. Nothing is fetched; see `devkit fetch`.

Exit codes: 130 interrupted, else 70 a tool error, else the first of 2
unbootable, 3 missing data, 4 missing deps, 1 (a suite failed, or --budget left
runs), else 0 (also when some refs passed only with shims). 64 usage error.
3 also when GAME_REPO has no version tags.
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import devkit_compat  # noqa: E402
import devkit_fixture  # noqa: E402
import devkit_run as dr  # noqa: E402
import paths  # noqa: E402
import releases  # noqa: E402

EXIT = dr.EXIT
SUITES = ("boot", "mapgen")
USAGE = "devkit sweep [--game-repo DIR] [options] [REF...]"
# Outcomes that describe the ref; "error" and "interrupted" do not.
VERDICTS = ("ok", "unsupported", "unbootable", "missing_data", "missing_deps")
HEADER = ("tag", "boot", "mapgen", "shims used", "biomes seen", "short reason")
REASON_MAX = 80
MARK = "+shim"
TRY = "try --compat "


def build_parser():
    ap = dr._Parser(prog="devkit sweep", usage=USAGE, description=__doc__.split("\n")[0])
    ap.add_argument("refs", metavar="REF", nargs="*", help="branch, tag or commit (default: every version tag)")
    ap.add_argument("--all", action="store_true", help="every version tag (same as no REF)")
    ap.add_argument("--compat", metavar="NAMES", help="shims to retry a failed ref with: %s (default $DEVKIT_COMPAT)"
                    % ", ".join(devkit_compat.available()))
    ap.add_argument("--budget", type=int, metavar="SEC", help="start no run after SEC seconds")
    ap.add_argument("--force", action="store_true", help="ignore recorded results")
    ap.add_argument("--timeout", type=int, default=dr.DEFAULT_TIMEOUT, metavar="SEC",
                    help="server limit per run, %d..%d s (default %%(default)s)" % (dr.MIN_TIMEOUT, dr.MAX_TIMEOUT))
    ap.add_argument("--out", metavar="DIR", help="records and logs (default $TMPDIR/devkit_out/<game>/sweep)")
    ap.add_argument_group("game selection", paths.GAME_REPO_NOTE)
    return ap


def parse_args(argv, env):
    """Return the validated namespace, args.compat as a list; raise UsageError."""
    args = build_parser().parse_args(list(argv))
    if args.all and args.refs:
        raise dr.UsageError("give REFs or --all, not both")
    for ref in args.refs:
        if not dr.REF_RE.match(ref):
            raise dr.UsageError("bad ref: %s" % ref)
    if not dr.MIN_TIMEOUT <= args.timeout <= dr.MAX_TIMEOUT:
        raise dr.UsageError("--timeout must be %d..%d" % (dr.MIN_TIMEOUT, dr.MAX_TIMEOUT))
    try:
        args.compat = devkit_compat.parse(env.get(devkit_compat.ENV) if args.compat is None else args.compat)
    except ValueError as e:
        raise dr.UsageError(str(e))
    return args


def inputs_hash(project, env):
    """Hash the suite files and settings of a run."""
    h = hashlib.sha256(devkit_fixture.suite_hash(project, env).encode())
    # suite_hash() covers the fixture suites only; add the devkit ones run here.
    for name in ("mapgen.lua", "mapgen_defs.lua"):
        with open(os.path.join(dr.DEVKIT_SUITES, name), "rb") as f:
            h.update(hashlib.sha256(f.read()).digest())
    return h.hexdigest()


def shim_bytes(names):
    """The names and code of the shims, for the record key."""
    parts = []
    for name in names:
        with open(os.path.join(devkit_compat.DIR, name + ".lua"), "rb") as f:
            parts.append(name.encode() + b"\0" + f.read())
    return b"\0".join(parts)


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def biomes_seen(path):
    """Return the biome count in a mapgen result file, or None."""
    try:
        return int(read_json(path)["results"]["seen"]["biomes"])
    except (KeyError, TypeError, ValueError):
        return None


class Sweep:
    """Run or reuse single (ref, suite, shims) results within one budget."""

    def __init__(self, game_repo, out, project, env, timeout, budget, force, run_fn, git_fn, clock, log):
        self.game_repo, self.out, self.project = game_repo, out, project
        self.timeout, self.budget, self.force = timeout, budget, force
        self.run_fn, self.git_fn, self.clock, self.log = run_fn, git_fn, clock, log
        # Shims are passed per run, so the environment's own never leak into the plain try.
        self.env = {k: v for k, v in env.items() if k != devkit_compat.ENV}
        self.engine = devkit_fixture.engine_id(self.env)
        self.inputs = "%s %d" % (inputs_hash(project, self.env), timeout)
        self.started = clock()

    def commit_of(self, ref):
        rc, out = self.git_fn(self.game_repo, "rev-parse", "--verify", "--quiet", ref + "^{commit}")
        if rc != 0:
            raise dr.UsageError(dr.unknown_ref_text(ref))
        return out.strip()

    def result(self, ref, commit, suite, shims):
        """Return the record of one run, or None when the budget forbids it."""
        label = "compat-" + "+".join(shims) if shims else "plain"
        stem = dr.safe_stem(ref, suite)
        path = os.path.join(self.out, "records", "%s.%s.json" % (stem, label))
        key = devkit_fixture.cache_key(commit, shim_bytes(shims), self.inputs, self.engine)
        what = "%s %s%s" % (ref, suite, " with " + ",".join(shims) if shims else "")
        old = None if self.force else read_json(path)
        if old and old.get("key") == key and old.get("ref") == ref and old.get("outcome") in VERDICTS:
            self.log("%s: %s (recorded)" % (what, old["outcome"]))
            return old
        if self.budget is not None and self.clock() - self.started >= self.budget:
            return None
        if os.path.exists(path):
            os.remove(path)  # a tool error below must not leave the old result
        env = dict(self.env)
        if shims:
            env[devkit_compat.ENV] = ",".join(shims)
        runs = os.path.join(self.out, "runs", label)
        self.log("%s: running" % what)
        res = self.run_fn(self.game_repo, ref, suite, (), self.timeout, runs, env=env, project=self.project)
        rec = {"key": key, "ref": ref, "commit": commit, "outcome": res["outcome"], "reason": res.get("reason", ""),
               "engine": res.get("engine", "unknown"), "hint": res.get("compat_hint", ""),
               "biomes": biomes_seen(os.path.join(runs, stem + ".result.json")) if suite == "mapgen" else None}
        self.log("%s: %s" % (what, rec["outcome"]))
        if rec["outcome"] in VERDICTS:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(rec, f, indent=1, sort_keys=True)
            os.replace(path + ".tmp", path)
        return rec

    def attempt(self, ref, commit, shims, got):
        """Fill GOT with {suite: record}: boot, then mapgen if boot passed.

        A record of None means the run is left: by the budget or an interrupt.
        """
        for suite in SUITES:
            got[suite] = None  # stays if interrupted
            got[suite] = self.result(ref, commit, suite, shims)
            if not got[suite] or got[suite]["outcome"] != "ok":
                break
        return got


def failed(got):
    """True when a suite of the attempt has a verdict other than ok."""
    return any(r and r["outcome"] in VERDICTS and r["outcome"] != "ok" for r in got.values())


def pick(plain, helped, suite):
    """Return (record, needed shims) to show for SUITE.

    A plain pass always wins. Shim results show only when they pass, or when the
    plain try never reached the suite.
    """
    bare, shim = plain.get(suite), helped.get(suite)
    if bare and bare["outcome"] == "ok":
        return bare, False
    if shim and shim["outcome"] in VERDICTS and (shim["outcome"] == "ok" or suite not in plain):
        return shim, True
    return bare, False


def short(text, limit=REASON_MAX):
    text = " ".join(str(text or "").split()).replace("|", "/")
    # Drop install and checkout folders so the message itself fits.
    text = re.sub(r"/\S*/(?=(?:builtin|mods)/)", "", text)
    # The full submodule list and fetch command are too long for a cell.
    if "submodule(s) not available locally" in text:
        text = text.split(":")[0]
    return text if len(text) <= limit else text[:limit - 3] + "..."


def make_row(ref, plain, helped, shims):
    """Return the table row of REF and the exit codes it stands for."""
    cells, used, reason, codes, biomes = [], False, "", [], "-"
    for suite in SUITES:
        if suite not in plain and suite not in helped:
            # Not reached: boot failed, or the budget left boot itself.
            cells.append("pending" if cells[-1] == "pending" else "-")
            continue
        rec, shimmed = pick(plain, helped, suite)
        if rec is None:
            cells.append("pending")
            codes.append(1)
            continue
        cells.append(rec["outcome"] + (MARK if shimmed else ""))
        used = used or shimmed
        codes.append(EXIT[rec["outcome"]])
        if rec["outcome"] != "ok" and not reason:
            reason = rec["reason"]
        if suite == "mapgen" and rec.get("biomes") is not None:
            biomes = str(rec["biomes"])
    shim_error = [r for r in helped.values() if r and r["outcome"] == "error"]
    if shim_error:
        codes.append(EXIT["error"])
        reason = "shim retry error: " + shim_error[0]["reason"]
    elif failed(plain) and any(r is None for r in helped.values()):
        codes.append(1)
        reason = "shim retry pending; " + reason
    elif used:
        first = next(r for r in (plain.get(s) for s in SUITES) if r and r["outcome"] != "ok")
        reason = "%swithout shims: %s" % (reason + "; " if reason else "", first["reason"])
    elif failed(helped):
        note = " (shims did not help)"
        reason = short(reason, REASON_MAX - len(note)) + note
    elif not shims and reason:
        hint = next((r["hint"] for r in plain.values() if r and r.get("hint")), "")
        if hint:
            reason = "%s%s; %s" % (TRY, hint, reason)
    if "pending" in cells and not reason:
        reason = "not run yet"
    row = (ref, cells[0], cells[1], ",".join(shims) if used else "-", biomes, short(reason) or "-")
    return row, codes


def render(rows):
    """Return the rows as an aligned Markdown table."""
    widths = [max(len(r[i]) for r in [HEADER] + rows) for i in range(len(HEADER))]

    def line(cells):
        return "| %s |" % " | ".join(c.ljust(w) for c, w in zip(cells, widths))
    return "\n".join([line(HEADER), line(["-" * w for w in widths])] + [line(r) for r in rows])


def exit_code(codes):
    for code in (EXIT["interrupted"], EXIT["error"], EXIT["unbootable"], EXIT["missing_data"],
                 EXIT["missing_deps"], EXIT["unsupported"]):
        if code in codes:
            return code
    return 0


def footer(rows, game_repo, engine):
    """Return the lines below the table."""
    passed = [r for r in rows if r[1] == "ok" and r[2] == "ok"]
    helped = [r for r in rows if r[3] != "-" and all(c in ("ok", "ok" + MARK) for c in r[1:3])]
    errors = [r for r in rows if "error" in (r[1], r[2]) or r[5].startswith("shim retry error")]
    pending = [r for r in rows if r not in errors and ("pending" in r[1:3] or r[5].startswith("shim retry pending"))]
    failures = len(rows) - len(passed) - len(helped) - len(errors) - len(pending)
    lines = ["", "%d refs: %d pass, %d pass only with shims, %d fail, %d error, %d pending"
             % (len(rows), len(passed), len(helped), failures, len(errors), len(pending))]
    if engine:
        lines.append("engine: %s (verified headless)" % engine)
    if any(r[3] != "-" for r in rows):
        lines.append("%s: needed a compat shim; it runs with help, not as released." % MARK)
    if errors:
        lines.append("error: a tool failure, says nothing about the ref. For missing submodules run "
                     "`devkit fetch --game-repo %s --all` (uses the network), then sweep again." % game_repo)
    if pending:
        lines.append("pending: run the same command again to continue.")
    hinted = {name for r in rows if r[5].startswith(TRY) for name in r[5][len(TRY):].split(";")[0].split(",")}
    version = devkit_compat.older_engine(sorted(hinted))
    if version:
        lines.append("older engine: instead of --compat, rerun with %s in front of the command."
                     % devkit_compat.engine_prefix(version))
    return lines


def main(argv, game_repo=None, run_fn=dr.run, git_fn=dr.git, env=None, project=None, clock=time.monotonic):
    """CLI entry; return the exit code."""
    env = dict(os.environ if env is None else env)
    try:
        args = parse_args(argv, env)
    except SystemExit as e:  # --help
        return e.code
    except dr.UsageError as e:
        print("devkit sweep: %s\nusage: %s" % (e, USAGE), file=sys.stderr)
        return EXIT["usage"]
    game_repo = os.path.abspath(paths.resolve_game_repo(game_repo))
    out = os.path.abspath(args.out or os.path.join(dr.default_out_dir(game_repo), "sweep"))
    restore = dr.install_handlers()
    done, interrupted, engine = {}, False, ""
    refs = list(dict.fromkeys(args.refs))
    try:
        if not refs:
            refs, unparsed = releases.release_tags(game_repo)
            if unparsed:
                print(releases.warn_text(unparsed), file=sys.stderr)
            if not refs:
                print("devkit sweep: no version tags in %s" % game_repo, file=sys.stderr)
                return EXIT["missing_data"]
        dr.sweep_stale(game_repo, git_fn)
        sweep = Sweep(game_repo, out, project or paths.load(game_repo=game_repo), env, args.timeout, args.budget, args.force,
                      run_fn, git_fn, clock, lambda line: print(line, file=sys.stderr, flush=True))
        commits = [sweep.commit_of(ref) for ref in refs]  # a bad REF fails before any run
        for ref, commit in zip(refs, commits):
            got = done[ref] = ({}, {})
            plain = sweep.attempt(ref, commit, [], got[0])
            # Retry only a real failure: a tool error says nothing a shim could change.
            if args.compat and failed(plain) and not any(r and r["outcome"] == "error" for r in plain.values()):
                sweep.attempt(ref, commit, args.compat, got[1])
            engine = next((r["engine"] for r in plain.values() if r and r.get("engine", "unknown") != "unknown"), engine)
    except dr.UsageError as e:
        print("devkit sweep: %s" % e, file=sys.stderr)
        return EXIT["usage"]
    except OSError as e:
        print("devkit sweep: %s" % e, file=sys.stderr)
        return EXIT["error"]
    except KeyboardInterrupt:
        interrupted = True
    finally:
        restore()
    rows, codes = [], [EXIT["interrupted"]] if interrupted else []
    for ref in refs:
        plain, helped = done.get(ref, ({}, {}))
        plain = plain or {"boot": None}  # never started
        row, more = make_row(ref, plain, helped, args.compat)
        rows.append(row)
        codes += more
    print("\n".join([render(rows)] + footer(rows, game_repo, engine)))
    if interrupted:
        print("devkit sweep: interrupted; run again to continue", file=sys.stderr)
    return exit_code(codes)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
