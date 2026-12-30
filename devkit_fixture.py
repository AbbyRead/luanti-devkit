#!/usr/bin/env python3
"""Build and verify legacy-world fixtures of any git refs: `devkit fixture`.

    devkit fixture [--game-repo DIR] [options] REF...
    devkit fixture [--game-repo DIR] [options] --all-tags

--all-tags takes every git tag that parses as a version, oldest first, and
lists the tags that do not parse.

A world is built by headless/fixture.sh in a throwaway worktree of REF and kept
in a cache outside git: --cache DIR, else $DEVKIT_CACHE, else
$XDG_CACHE_HOME/devkit, else ~/.cache/devkit. The cache key covers the commit of
REF, the name list, the suite and runner files, the project's adapter and
server settings, and the engine binary. --rebuild ignores the cache. Tool
errors are never cached.

The name list comes from the committed `dumps/registry_<REF>.json` when it was
made at REF's commit, else from a fresh `dump` run of REF, plus the committed
HEAD dump (dumped for the run when missing).

Expected gaps and drifts per ref are read from `fixture_expected.json` in the
folder above the project's suites. Differences are listed and fail the run.
--record writes what was observed into that file instead.

--jobs N builds N refs at a time. --budget SEC starts no ref after SEC seconds
(run again to continue: finished refs come from the cache). --json FILE writes
every result. --timeout SEC limits one fixture.sh run (10..270, default 250).

Exit codes as `devkit run`: 0 ok, 1 a fixture suite failed or a ref differs from
its record (also: refs left by --budget), 2 setup failed or unbootable, 3 missing
data, 4 missing deps, 64 usage, 70 tool error, 130. With several refs, the
highest of 70, 2, 3, 4, 1 seen is returned.
"""

import argparse
import concurrent.futures
import contextlib
import glob
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import devkit_compat  # noqa: E402
import devkit_run as dr  # noqa: E402
import devkit_submodules  # noqa: E402
import fixture_names  # noqa: E402
import paths  # noqa: E402
import releases  # noqa: E402

EXIT = dr.EXIT
# Above the shared default: fixture.sh runs two 120 s server steps in this one limit.
DEFAULT_TIMEOUT = 250
DUMP_TIMEOUT = 60
USAGE = "devkit fixture [--game-repo DIR] [options] (--all-tags | REF...)"
FIXTURE_SH = os.path.join(HERE, "headless", "fixture.sh")
EXPECTED = "fixture_expected.json"
CACHED = ("ok", "unsupported")
RECORDED = ("outcome", "build", "verify", "gaps", "drifts", "mismatches")


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise dr.UsageError(message)


def parse_args(argv):
    ap = _Parser(prog="devkit fixture", usage=USAGE, description=__doc__.split("\n")[0])
    ap.add_argument("refs", metavar="REF", nargs="*", help="branch, tag or commit")
    ap.add_argument("--all-tags", action="store_true", help="every version tag")
    ap.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, metavar="SEC", help="fixture.sh limit, %d..%d s (default %%(default)s)" % (dr.MIN_TIMEOUT, dr.MAX_TIMEOUT))
    ap.add_argument("--cache", metavar="DIR", help="world cache (default $DEVKIT_CACHE or ~/.cache/devkit)")
    ap.add_argument("--rebuild", action="store_true", help="ignore cached worlds")
    ap.add_argument("--jobs", type=int, default=1, metavar="N", help="refs built at a time")
    ap.add_argument("--budget", type=int, metavar="SEC", help="start no ref after SEC seconds")
    ap.add_argument("--json", metavar="FILE", help="write the results as JSON")
    ap.add_argument("--record", action="store_true", help="write observed gaps and drifts to " + EXPECTED)
    ap.add_argument_group("game selection", paths.GAME_REPO_NOTE)
    args = ap.parse_args(list(argv))
    if bool(args.refs) == args.all_tags:
        raise dr.UsageError("give REF... or --all-tags")
    for ref in args.refs:
        if not dr.REF_RE.match(ref):
            raise dr.UsageError("bad ref: %s" % ref)
    if not dr.MIN_TIMEOUT <= args.timeout <= dr.MAX_TIMEOUT:
        raise dr.UsageError("--timeout must be %d..%d" % (dr.MIN_TIMEOUT, dr.MAX_TIMEOUT))
    if args.jobs < 1:
        raise dr.UsageError("--jobs must be 1 or more")
    return args


def tag_of(ref):
    """File-safe tag for REF: names file, world dir and fixture.sh TAG."""
    return re.sub(r"[^A-Za-z0-9_.-]", "_", ref)


cache_dir = paths.cache_dir


def find_binary(env):
    """The server binary, as run.sh picks it; None when there is none."""
    if env.get("LUANTI_BIN"):
        return env["LUANTI_BIN"]
    if paths.luanti_server(env):
        return paths.luanti_server(env)
    d = os.path.join(HERE, "headless")
    while d != os.path.dirname(d):
        cand = os.path.join(d, "bin", "luantiserver")
        if os.access(cand, os.X_OK):
            return cand
        d = os.path.dirname(d)
    return shutil.which("luantiserver", path=env.get("PATH"))


def engine_id(env):
    """Hash of the engine binary and its version text ("none" without a binary)."""
    binary = find_binary(env)
    if not binary or not os.path.isfile(binary):
        return "none"
    h = hashlib.sha256(env.get("DEVKIT_COMPAT", "").encode())
    with open(binary, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    try:
        out = subprocess.run([binary, "--version"], capture_output=True, timeout=30, env=env).stdout
    except (OSError, subprocess.TimeoutExpired):
        out = b""
    h.update(out)
    return h.hexdigest()


def _files(path):
    """(relative name, path) of PATH, or of every file below it."""
    if os.path.isfile(path):
        return [(os.path.basename(path), path)]
    out = []
    for base, dirs, names in os.walk(path):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        out += [(os.path.relpath(os.path.join(base, n), path), os.path.join(base, n)) for n in sorted(names)]
    return out


def suite_hash(project, env):
    """Hash of every file and setting a fixture run is made from."""
    inputs = [os.path.join(HERE, "headless", "selftest"), os.path.join(HERE, "headless", "run.sh"),
              FIXTURE_SH, os.path.join(HERE, "dump.lua"), os.path.join(HERE, "node_grid.lua"),
              project.headless_suites, project.headless_adapter, project.headless_conf]
    for name in ("DEVKIT_SUITES_PATH", "DEVKIT_DUMP_EXTRA"):
        inputs += [p for p in env.get(name, "").split(":") if p]
    inputs += [project.overlay_headless[k] for k in sorted(project.overlay_headless)]
    h = hashlib.sha256()
    for i, item in enumerate(inputs):
        for rel, path in _files(item):
            with open(path, "rb") as f:
                h.update(("%d %s\0" % (i, rel)).encode() + hashlib.sha256(f.read()).digest())
    h.update(b"rules %d\0" % dr.run_outcome.RULES)
    h.update((env.get("DEVKIT_HEADLESS_CONF") or env.get("MIGRATE_HEADLESS_CONF") or "").encode())
    return h.hexdigest()


def cache_key(commit, names_bytes, suites, engine):
    h = hashlib.sha256()
    for part in (commit.encode(), names_bytes, suites.encode(), engine.encode()):
        h.update(hashlib.sha256(part).digest())
    return h.hexdigest()


def committed_dump(project, ref, commit):
    """The committed dump of REF when it was made at COMMIT, else None."""
    path = os.path.join(project.dumps, "registry_%s.json" % ref)
    try:
        with open(path, encoding="utf-8") as f:
            made_at = json.load(f).get("meta", {}).get("commit")
    except (OSError, ValueError, AttributeError):
        return None
    return path if made_at == commit else None


def make_names(game_repo, ref, tag, commit, project, work, run_fn, **kw):
    """Make <work>/names/<tag>.json; return (path, failed_result)."""
    def dump(of, sub):
        out = os.path.join(work, sub)
        res = run_fn(game_repo, of, "dump", (), DUMP_TIMEOUT, out, project=project, **kw)
        if res["outcome"] != "ok":
            return None, dict(res, reason="dump of %s: %s" % (of, res["reason"]))
        found = glob.glob(os.path.join(out, dr.safe_stem(of, "dump") + ".files", "registry_*.json"))
        if len(found) != 1:
            return None, {"outcome": "error", "reason": "dump run left %d registry files, need 1" % len(found)}
        return found[0], None

    found = committed_dump(project, ref, commit)
    if not found:
        found, bad = dump(ref, "dump_out")
        if bad:
            return None, bad
    head = os.path.join(project.dumps, "registry_HEAD.json")
    if not os.path.isfile(head):  # no committed dump: make one for this run
        head, bad = dump("HEAD", "head_out")
        if bad:
            return None, bad
    dumps = os.path.join(work, "dumps")
    os.makedirs(dumps)
    shutil.copyfile(found, os.path.join(dumps, "registry_%s.json" % tag))
    names_dir = os.path.join(work, "names")
    err = io.StringIO()
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            fixture_names.main([tag, "--dumps", dumps, "--head", head, "--game-repo", game_repo, "--out-dir", names_dir])
    except SystemExit as e:
        return None, {"outcome": "error", "reason": "fixture_names failed (exit %s): %s" % (e.code, _last_line(err.getvalue()))}
    return os.path.join(names_dir, tag + ".json"), None


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _norm(lines, *subs):
    out = set()
    for line in lines or []:  # Lua writes an empty table as null
        for pat, repl in subs:
            line = re.sub(pat, repl, line)
        out.add(line)
    return sorted(out)


def observed(build_json, verify_json):
    """Gaps, drifts and mismatches of the two suite results, without positions and counts."""
    build = build_json.get("results") or {}
    verify = verify_json.get("results") or {}
    gaps = _norm(build.get("gaps"), (r" \(.*$", ""))
    errors = _norm(build.get("construct_errors"), (r"^(\S+): .*$", r"construct error: \1"))
    mismatches = _norm(verify.get("mismatches"), (r" at -?\d+,-?\d+,-?\d+", ""),
                       (r"(entity \S+): want \d+, got \d+", r"\1: count differs"))
    mismatches += ["item not stored: " + n for n in sorted(build.get("skipped_items") or [])]
    drifts = _norm(verify.get("drifts"), (r" at -?\d+,-?\d+,-?\d+", ""), (r"(entity \S+): gap .*$", r"\1: count differs"))
    return {"gaps": gaps + errors, "drifts": drifts, "mismatches": mismatches}


def expected_path(project):
    return os.path.join(os.path.dirname(project.headless_suites), EXPECTED)


def recorded_path(project):
    """The record to read: the game's, else the one beside devkit's games/ suites."""
    own = expected_path(project)
    base = project.overlay_headless.get("headless_suites")
    if base and not os.path.isfile(own):
        other = os.path.join(os.path.dirname(base), EXPECTED)
        if os.path.isfile(other):
            return other
    return own


def compare(record, res):
    """Differences between a recorded entry and a result."""
    out = []
    for key in RECORDED:
        want, got = record.get(key), res.get(key)
        if isinstance(want, list) or isinstance(got, list):
            out += ["%s: new %s" % (key, x) for x in got or [] if x not in (want or [])]
            out += ["%s: no longer %s" % (key, x) for x in want or [] if x not in (got or [])]
        elif want != got:
            out.append("%s: recorded %s, got %s" % (key, want, got))
    return out


def record_results(path, results, source=None):
    data = _read_json(source or path)
    for r in results:
        if r["outcome"] in CACHED:
            data[r["ref"]] = {k: r.get(k) for k in RECORDED}
    order = releases.split(data)
    out = {k: data[k] for k in order[0] + order[1]}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
        f.write("\n")


def run(game_repo, ref, timeout=DEFAULT_TIMEOUT, cache=None, rebuild=False, git_fn=dr.git,
        exec_fn=dr.exec_runner, env=None, project=None, run_fn=dr.run):
    """Return the fixture of REF from the cache, or build and verify it.

    Result keys: ref, commit, outcome, reason, exit, world ("" when the build
    failed), build, verify, cached, gaps, drifts, mismatches, log.
    """
    game_repo = os.path.abspath(game_repo)
    project = project or paths.load(game_repo=game_repo)
    env = dict(os.environ if env is None else env)
    rc, out = git_fn(game_repo, "rev-parse", "--verify", "--quiet", ref + "^{commit}")
    if rc != 0:
        raise dr.UsageError(dr.unknown_ref_text(ref))
    commit = out.strip()
    tag = tag_of(ref)
    store = os.path.join(cache_dir(cache, env), "fixtures")
    os.makedirs(store, exist_ok=True)
    res = {"ref": ref, "commit": commit, "outcome": "error", "reason": "", "world": "", "build": None,
           "verify": None, "cached": False, "gaps": [], "drifts": [], "mismatches": [], "log": "",
           "exit": EXIT["error"],
           "engine": dr.run_outcome.binary_engine(find_binary(env), env)}
    work = tempfile.mkdtemp(prefix="devkit_fixture.")
    base = game = stage = ""
    added = False
    try:
        names, bad = make_names(game_repo, ref, tag, commit, project, work, run_fn, git_fn=git_fn,
                                exec_fn=exec_fn, env=env)
        if bad:
            res.update(outcome=bad["outcome"], reason=bad["reason"])
            if bad.get("compat_hint"):  # the dump run already looked
                res["compat_hint"] = bad["compat_hint"]
            return res
        with open(names, "rb") as f:
            names_bytes = f.read()
        key = cache_key(commit, names_bytes, suite_hash(project, env), engine_id(env))
        entry = os.path.join(store, "%s-%s" % (tag, key[:16]))
        old = _read_json(os.path.join(entry, "result.json"))
        if old and not rebuild and (not old.get("world") or os.path.isfile(os.path.join(old["world"], "world.mt"))):
            res.update(old, ref=ref, cached=True)
            return res

        base = tempfile.mkdtemp(prefix="devkit_run.")
        dr.mark_owner(base)
        game = dr.checkout_path(base)
        added = True
        rc, out = git_fn(game_repo, "worktree", "add", "--detach", "--force", game, ref)
        if rc != 0:
            res["reason"] = "cannot check out %s: %s" % (ref, _last_line(out))
            return res
        missing = devkit_submodules.populate(game_repo, commit, game)
        if missing:
            res["reason"] = devkit_submodules.missing_text(game_repo, ref, missing)
            return res
        stage = tempfile.mkdtemp(prefix=".stage.", dir=store)
        shutil.copyfile(names, os.path.join(stage, "names.json"))
        run_env = dict(env, TMPDIR=base, DEVKIT_FIXTURE_NAMES=names, **paths.game_repo_vars(game_repo))
        log = os.path.join(stage, "fixture.txt")
        try:
            code = exec_fn([FIXTURE_SH, tag, game, stage], run_env, game_repo, timeout, log)
        except subprocess.TimeoutExpired:
            res["reason"] = "fixture.sh exceeded %d s" % timeout
            return res
        text = dr.run_outcome.read_text(log)
        for step in ("build", "verify"):
            m = re.search(r"^%s: (ok|failed)$" % step, text, re.M)
            res[step] = m.group(1) if m else None
        res.update(observed(_read_json(os.path.join(stage, tag + ".build.json")),
                            _read_json(os.path.join(stage, tag + ".verify.json"))))
        if code == 0:
            res.update(outcome="ok", reason="built and verified")
        elif code == 1:
            why = res["mismatches"][:3] or [ln for ln in text.splitlines() if ln.startswith("fixture.sh:")][-1:] or [_last_line(text)]
            step = "build" if res["build"] == "failed" else "verify"
            res.update(outcome="unsupported", reason="%s failed: %s" % (step, "; ".join(why)[:300]))
        else:
            res.update(outcome={EXIT["missing_data"]: "missing_data", EXIT["error"]: "error"}.get(code, "unbootable"),
                       reason=_last_line(text))
        if res["outcome"] not in ("ok", "error"):
            hint = devkit_compat.suggest(_server_logs(base) + text, env.get(devkit_compat.ENV))
            if hint:
                res["compat_hint"] = hint
        if res["outcome"] not in CACHED:
            res["log"] = os.path.join(store, "%s.failed.txt" % tag)
            shutil.copyfile(log, res["log"])
            return res
        world = os.path.join(stage, tag)
        res["world"] = os.path.join(entry, tag) if os.path.isfile(os.path.join(world, "world.mt")) else ""
        res["log"] = os.path.join(entry, "fixture.txt")
        res["exit"] = EXIT[res["outcome"]]
        with open(os.path.join(stage, "result.json"), "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1)
        shutil.rmtree(entry, ignore_errors=True)
        os.rename(stage, entry)
        stage = ""
        return res
    finally:
        with dr.deferred_signals():  # a second signal must not cut cleanup short
            if added:
                dr.drop_worktree(game_repo, base, game, git_fn)
            elif base:
                shutil.rmtree(base, ignore_errors=True)
            shutil.rmtree(work, ignore_errors=True)
            if stage:
                shutil.rmtree(stage, ignore_errors=True)
        res["exit"] = EXIT.get(res["outcome"], EXIT["error"])


def _server_logs(base):
    """Text of the server logs of the runs under BASE. The console copy stays
    when fixture.sh has stripped a world's debug.txt."""
    runs = os.path.join(glob.escape(base), "devkit_headless.*")
    found = glob.glob(os.path.join(runs, "console.txt")) + glob.glob(os.path.join(runs, "world", "debug.txt"))
    return "".join(dr.run_outcome.read_text(p) + "\n" for p in sorted(found))


def _last_line(text):
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return (lines[-1] if lines else "no output")[:160]


def child_run(game_repo, ref, args):
    """run() in a child process, so refs can build at the same time."""
    with tempfile.TemporaryDirectory(prefix="devkit_fixture_child.") as tmp:
        out = os.path.join(tmp, "r.json")
        cmd = [sys.executable, os.path.join(HERE, "devkit.py"), "--game-repo", game_repo, "fixture",
               "--timeout", str(args.timeout), "--json", out, ref]
        cmd += ["--cache", args.cache] if args.cache else []
        cmd += ["--rebuild"] if args.rebuild else []
        for attempt in (1, 2):  # concurrent `git worktree add` can lose a lock once
            p = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL)
            data = _read_json(out)
            if data and data["results"][0]["outcome"] != "error":
                break
        if data:
            return data["results"][0]
        return {"ref": ref, "outcome": "error", "reason": _last_line(p.stderr), "world": "", "exit": EXIT["error"]}


def worst(codes):
    for code in (EXIT["interrupted"], EXIT["error"], EXIT["unbootable"], EXIT["missing_data"], EXIT["missing_deps"], 1):
        if code in codes:
            return code
    return 0


def report_line(r):
    extra = " (cached)" if r.get("cached") else ""
    engine = dr.run_outcome.engine_note(r.get("engine"))
    lines = ["%s fixture: %s - %s%s%s (verified headless)" % (r["ref"], r["outcome"], r["reason"], engine, extra)]
    if r.get("world"):
        lines.append("  world: %s" % r["world"])
    if r["outcome"] != "ok" and r.get("log"):
        lines.append("  log: %s" % r["log"])
    if r.get("compat_hint"):
        lines.append("  " + devkit_compat.hint_text(
            r["compat_hint"], os.environ.get(devkit_compat.ENV), "set " + devkit_compat.ENV + "="))
    lines += ["  differs from record: " + d for d in r.get("differs", [])]
    return "\n".join(lines)


def main(argv, game_repo=None, **kw):
    """CLI entry; return the exit code."""
    try:
        args = parse_args(argv)
    except SystemExit as e:  # --help
        return e.code
    except dr.UsageError as e:
        print("devkit fixture: %s\nusage: %s" % (e, USAGE), file=sys.stderr)
        return EXIT["usage"]
    game_repo = os.path.abspath(paths.resolve_game_repo(game_repo))
    restore = dr.install_handlers()
    results, unparsed, left = [], [], []
    try:
        refs = args.refs
        if args.all_tags:
            refs, unparsed = releases.release_tags(game_repo)
            if unparsed:
                print(releases.warn_text(unparsed))
            if not refs:
                print("devkit fixture: no version tags in %s" % game_repo, file=sys.stderr)
                return EXIT["missing_data"]
        dr.sweep_stale(game_repo)
        project = kw.get("project") or paths.load(game_repo=game_repo)
        expected = {} if args.record else _read_json(recorded_path(project))
        start = time.monotonic()

        def one(ref):
            if args.budget is not None and time.monotonic() - start >= args.budget:
                return None
            if args.jobs == 1:
                return run(game_repo, ref, args.timeout, args.cache, args.rebuild, **kw)
            return child_run(game_repo, ref, args)

        with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
            jobs = map(one, refs) if args.jobs == 1 else pool.map(one, refs)
            for ref, r in zip(refs, jobs):
                if r is None:
                    left.append(ref)
                    continue
                if ref in expected and r["outcome"] in CACHED:
                    r["differs"] = compare(expected[ref], r)
                    if r["differs"]:
                        r["exit"] = r["exit"] or 1
                results.append(r)
                print(report_line(r), flush=True)
        if args.record:
            record_results(expected_path(project), results, recorded_path(project))
            print("recorded: %s" % expected_path(project))
    except dr.UsageError as e:
        print("devkit fixture: %s" % e, file=sys.stderr)
        return EXIT["usage"]
    except OSError as e:
        print("devkit fixture: %s" % e, file=sys.stderr)
        return EXIT["error"]
    except KeyboardInterrupt:
        print("devkit fixture: interrupted; temp worktree removed", file=sys.stderr)
        return EXIT["interrupted"]
    finally:
        restore()
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump({"results": results, "unparsed": unparsed, "left": left}, f, indent=1)
            f.write("\n")
    if len(refs) > 1:
        bad = [r["ref"] for r in results if r["outcome"] != "ok"]
        no_world = [r["ref"] for r in results if not r.get("world")]
        print("%d refs: %d ok, %d not ok%s; no world: %s" % (
            len(refs), len(results) - len(bad), len(bad), " (%s)" % ", ".join(bad) if bad else "",
            ", ".join(no_world) or "none"))
    if left:
        print("left by --budget (run again): %s" % ", ".join(left))
    return worst([r["exit"] for r in results] + ([1] if left else []))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
