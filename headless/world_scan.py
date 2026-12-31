#!/usr/bin/env python3
"""Per-tag test worlds: run suites `world_grid` and `world_reopen` on git refs and index them.

    devkit scan [--game-repo DIR] [--dry-run] [--no-reopen] [--out DIR] [--timeout SEC]
                [--budget SEC] [--force] [--settle SEC] [--scope accessible|all] [REF...]
    devkit scan --match-engine [--luanti DIR] [--window DAYS] [SCAN OPTIONS] [REF...]
    devkit scan index [--game-repo DIR] [--out DIR] [--file PATH] [--luanti DIR] [--window DAYS] [--json]

A scan has two passes. The grid pass runs suite `world_grid` with `--keep-world`
on each ref; the reopen pass then starts each ref from its kept world
(`--from-world`) and counts the placed nodes that persisted (suite
`world_reopen`). `--no-reopen` leaves out the second pass.

Each pass makes one foreground `devkit run` call per ref, in the order oldest,
newest, 2nd oldest, ... so a partial scan covers both ends. It is resumable: the
grid pass skips a ref whose record has the same settle and scope, and a ref is
reopened again only when its world was made again. --force redoes both. Without
REF arguments it takes every git tag; HEAD or a branch name is used only when
named. --budget SEC covers both passes: no ref starts once SEC seconds have
passed (use it to fit one bash call; re-run to continue). A tool failure
(checkout, runner) writes no record, so the ref is retried later.
--timeout SEC is the server limit per ref, with the range of `devkit run`
(10..270, default 200); a value outside it is a usage error before any ref runs.

Records and worlds go to --out DIR (default $TMPDIR/devkit_out/<game>/scan). The former
default, $TMPDIR/world_scan, is not read: pass it to --out to use older records.

Each record stores in `compat` the shims of $DEVKIT_COMPAT that its pass ran
with. The skip rules ignore them: use --force to redo a ref with other shims.

`--dry-run` runs and writes nothing. It prints the pending work of both passes,
`grid REF` and then `reopen REF`, with the defaults and skip rules of a scan. A
reopen that waits for a pending grid run ends in ` (if grid ok)`. It prints
nothing when no work is left.

Scope `all` places every registered placeable node, not only accessible ones. Its
records, worlds and results live in DIR/scope_all so they never replace the
accessible ones. `--settle` is the time (0..30 s) timers, ABMs and LBMs may run
before the final check.

Exactly one outcome per recorded ref: ok, unsupported (booted, helper or suite
failed) or unbootable (game did not start; missing_deps counts here). An error
outcome (tool or port problem, exit 70) is never recorded: the tag is retried. Log
ERROR/WARNING lines and late callback findings are data: the outcome stays ok.
`index` renders the records as markdown ("verified headless"; skipped refs
listed, stamped with the repo HEAD). Its column `engine at release` needs a
Luanti git checkout (--luanti DIR or $DEVKIT_LUANTI). Worlds are never committed. Stdlib only.

Compatibility troubleshooting: `index --window DAYS` also lists the releases,
and the development commit, within DAYS of each ref. It is information only.
`scan --match-engine` opts into running each ref on a matching server that
`devkit engine` has already built: the exact-or-prior release first, then the
candidates of --window (default 30), nearest first. It builds nothing; a ref
without a built match is skipped and the `devkit engine` command is printed.
These records live in DIR/engine_match, so they never replace the others.

SIGINT or SIGTERM during a scan (to scan alone or its process group)
stops the current `devkit run`, waits for its cleanup, starts no further refs,
writes no record for that ref and exits 130. Re-run to continue.

Exit codes of a scan: 0 no tool errors (whatever the recorded
outcomes, also when --budget left refs), 64 usage error, 70 at least one ref hit
a tool error (the other refs are still run), 130 interrupted (wins over 70).
The old words `run`, `reopen` and `list` are usage errors, not refs.
"""

import argparse
import contextlib
import json
import os
import re
import signal
import subprocess
import sys
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
sys.path.insert(0, HERE)
import devkit_engine  # noqa: E402
import devkit_run  # noqa: E402
import luanti_releases  # noqa: E402
import paths  # noqa: E402
import repostamp  # noqa: E402
import run_outcome  # noqa: E402

SUITE = "world_grid"
REOPEN_SUITE = "world_reopen"
SUITES = {"grid": SUITE, "reopen": REOPEN_SUITE}
RECORD_DIRS = {"grid": "records", "reopen": "reopen_records"}
FORMAT = 2
DEFAULT_TIMEOUT = devkit_run.DEFAULT_TIMEOUT
DEFAULT_SETTLE = 2
MAX_SETTLE = 30
SCOPES = ("accessible", "all")
MATCH_DIR = "engine_match"
OUTCOMES = ("ok", "unsupported", "unbootable")
LIST_KEYS = ("skipped", "construct_errors", "vanished", "late_errors", "late_meta")
INT_KEYS = ("accessible", "placed", "occupied", "skipped_count", "construct_error_count", "vanished_count",
            "late_error_count", "late_meta_count", "settle")
REOPEN_INT_KEYS = ("expected", "persisted", "changed", "missing", "positions_file_count", "grid_placed")
REOPEN_LIST_KEYS = ("changed_list", "missing_list")
REASON_MAX = 160
POLL_SEC = 0.2
GRACE_SEC = 60  # cleanup time for a stopped `devkit run` before it is killed
LISTED = 5
# Former subcommands: word -> what to type instead.
REMOVED = {"run": "devkit scan [REF...]", "reopen": "devkit scan [REF...]", "list": "devkit scan --dry-run [REF...]"}


def version_key(tag):
    """Sort key for tags like 45.1_hotfix_release: numeric parts first."""
    return [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.split(r"[._-]", re.sub(r"^v(?=\d+\.)", "", tag))]


def order_ends(tags):
    """Oldest, newest, 2nd oldest, 2nd newest, ... (a partial scan covers both ends)."""
    left = sorted(tags, key=version_key)
    out = []
    while left:
        out.append(left.pop(0))
        if left:
            out.append(left.pop())
    return out


def _check_ints(out, keys):
    for key in keys:
        if not isinstance(out.get(key), int) or isinstance(out.get(key), bool):
            raise ValueError("summary field %s is not an integer" % key)


def _check_lists(out, keys):
    # core.write_json turns empty Lua lists into null.
    for key in keys:
        if out.get(key) is None:
            out[key] = []
        if not isinstance(out[key], list):
            raise ValueError("summary field %s is not a list" % key)


def parse_summary(data):
    """Return the normalized world_grid summary dict; raise ValueError on a bad shape."""
    if not isinstance(data, dict):
        raise ValueError("summary is not a table")
    if data.get("format") != FORMAT:
        raise ValueError("unknown summary format: %r" % (data.get("format"),))
    out = dict(data)
    _check_ints(out, INT_KEYS)
    if out.get("scope") not in SCOPES:
        raise ValueError("summary field scope is not one of %s" % ", ".join(SCOPES))
    _check_lists(out, LIST_KEYS)
    return out


def parse_reopen(data):
    """Return the normalized world_reopen summary dict; raise ValueError on a bad shape."""
    if not isinstance(data, dict):
        raise ValueError("summary is not a table")
    if data.get("format") != FORMAT:
        raise ValueError("unknown summary format: %r" % (data.get("format"),))
    out = dict(data)
    _check_ints(out, REOPEN_INT_KEYS)
    _check_lists(out, REOPEN_LIST_KEYS)
    return out


def parse_summary_for(mode, data):
    return parse_reopen(data) if mode == "reopen" else parse_summary(data)


def short(text):
    text = " ".join(str(text or "").split())
    return text if len(text) <= REASON_MAX else text[: REASON_MAX - 3] + "..."


def build_record(tag, res, summary=None, seconds=0.0, world_bytes=0, log="", settle=DEFAULT_SETTLE,
                 scope="accessible", run_id=None, grid_run_id=None):
    """Map one devkit_run result dict to the record of a ref, or None for a tool error.

    `log` is the boot log text; its ERROR/WARNING counts come from run_outcome.log_counts.
    """
    outcome, kind = res.get("outcome"), res.get("kind") or ""
    if outcome == "missing_deps":
        outcome, kind = "unbootable", "missing_deps"
    elif outcome == "missing_data":
        outcome, kind = "unsupported", "missing_data"
    if outcome in ("error", "interrupted"):
        return None  # tool or port problem: says nothing about the ref
    if outcome not in OUTCOMES:
        return None
    reason = short(res.get("reason"))
    if outcome == "ok" and summary is None:
        outcome, kind = "unsupported", "suite"
        reason = "suite passed without a summary"
    counts = run_outcome.log_counts(log or "")
    return {
        "tag": tag,
        "commit": res.get("commit", ""),
        "engine": res.get("engine") or "unknown",
        "outcome": outcome,
        "kind": kind if kind != outcome else "",
        "rules": run_outcome.RULES,
        "reason": reason,
        "summary": summary,
        "seconds": round(seconds, 1),
        "world_bytes": world_bytes,
        "settle": (summary or {}).get("settle", settle),
        "scope": (summary or {}).get("scope", scope),
        "compat": sorted({n.strip() for n in (res.get("compat") or "").split(",") if n.strip()}),
        "log_errors": counts["errors"],
        "log_warnings": counts["warnings"],
        "first_errors": counts["first_errors"],
        "run_id": run_id if run_id is not None else uuid.uuid4().hex,  # a timestamp can repeat
        "grid_run_id": grid_run_id,
    }


def safe_name(ref):
    return re.sub(r"[^A-Za-z0-9_.-]", "_", ref)


def work_dir(out, scope):
    """Return the directory that holds the records, worlds and results of a scope."""
    return out if scope == "accessible" else os.path.join(out, "scope_" + scope)


def record_path(out, tag, mode="grid"):
    return os.path.join(out, RECORD_DIRS[mode], safe_name(tag) + ".json")


def load_records(out, mode="grid"):
    """Return {ref: record} for every readable record of a mode in DIR."""
    found = {}
    d = os.path.join(out, RECORD_DIRS[mode])
    for name in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        try:
            with open(os.path.join(d, name), encoding="utf-8") as f:
                rec = json.load(f)
            if rec.get("outcome") in OUTCOMES and rec.get("tag"):
                found[rec["tag"]] = rec
        except (OSError, ValueError):
            continue
    return found


def stale_pass(rec):
    """Tell whether REC passed under older verdict rules; it may be a false pass."""
    return rec.get("outcome") == "ok" and rec.get("rules") != run_outcome.RULES


def pending(tags, records, force=False, settle=None, scope=None, engines=None):
    """Return the refs still to run, in scan order.

    A record is redone when it is a stale pass. It counts only when its settle and scope equal the requested ones,
    and, with ENGINES, when it ran on the engine now matched to the ref.
    """
    def current(tag, rec):
        if stale_pass(rec):
            return False
        if engines is not None and (rec.get("matched") or {}).get("commit") != engines[tag]["commit"]:
            return False
        return (settle is None or rec.get("settle") == settle) and (scope is None or rec.get("scope") == scope)
    return [t for t in order_ends(tags) if force or t not in records or not current(t, records[t])]


def pending_reopen(tags, grid, reopen, force=False):
    """Return (todo, no_world): refs to reopen and refs without a usable grid world.

    A ref is redone when its grid world was made again (run_id changed) or its
    record is a stale pass.
    """
    usable = [t for t in tags if t in grid and grid[t]["outcome"] == "ok"]
    no_world = [t for t in order_ends(tags) if t not in usable]
    todo = [t for t in order_ends(usable)
            if force or t not in reopen or stale_pass(reopen[t])
            or reopen[t].get("grid_run_id") != grid[t].get("run_id")]
    return todo, no_world


def dir_bytes(path):
    total = 0
    for base, _, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(base, name))
            except OSError:
                pass
    return total


def git_tags(game_repo):
    proc = subprocess.run(["git", "tag"], cwd=game_repo, capture_output=True, text=True, check=False)
    return [t for t in proc.stdout.split() if t]


def bad_ref_text(game_repo, refs):
    """Return the usage error for the first named ref git cannot resolve, else an empty string."""
    for ref in refs:
        if not devkit_run.REF_RE.match(ref):
            return "bad ref: %s" % ref
        rc, _ = devkit_run.git(game_repo, "rev-parse", "--verify", "--quiet", ref + "^{commit}")
        if rc != 0:
            return devkit_run.unknown_ref_text(ref)
    return ""


def run_child(cmd, cwd, limit, stop=None, grace=GRACE_SEC):
    """Run CMD until it exits; on stop() or after LIMIT s, SIGTERM it once and let it clean up.

    The child gets its own session, so only this function signals it: a second
    signal (Ctrl-C reaching the whole group) would cut its cleanup short.
    Raises subprocess.TimeoutExpired when LIMIT passed.
    """
    p = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    deadline = time.monotonic() + limit
    sent = expired = False
    try:
        while p.poll() is None:
            stopped = bool(stop and stop())
            late = time.monotonic() > deadline
            if sent and late:
                break  # cleanup hung
            if not sent and (stopped or late):
                expired = not stopped
                sent = True
                deadline = time.monotonic() + grace
                try:
                    os.killpg(p.pid, signal.SIGTERM)
                except OSError:
                    pass
            try:
                p.wait(POLL_SEC)
            except subprocess.TimeoutExpired:
                pass
    finally:
        if p.poll() is None:
            devkit_run.kill_tree(p.pid)
            p.wait()
    if expired:
        raise subprocess.TimeoutExpired(cmd, limit)


@contextlib.contextmanager
def server_binary(path):
    """Set LUANTI_BIN to PATH for the child run; leave it alone without PATH."""
    if not path:
        yield
        return
    saved = os.environ.get("LUANTI_BIN")
    os.environ["LUANTI_BIN"] = path
    try:
        yield
    finally:
        if saved is None:
            del os.environ["LUANTI_BIN"]
        else:
            os.environ["LUANTI_BIN"] = saved


def run_tag(game_repo, tag, out, timeout, runner=None, mode="grid", settle=DEFAULT_SETTLE, scope="accessible",
            grid_run_id=None, stop=None, binary=None):
    """Run a suite on one ref (results under work_dir(out, scope)); return (record or None, error text)."""
    base = work_dir(out, scope)
    suite = SUITES[mode]
    stem = safe_name(tag) + "." + suite
    world = os.path.join(base, "worlds", safe_name(tag) + "." + SUITE)
    cmd = [sys.executable, os.path.join(TOOLS, "devkit.py"), "run", "--timeout", str(timeout), "--out", base]
    if mode == "grid":
        cmd += ["--keep-world", os.path.join(base, "worlds"), tag, suite, "settle=%d" % settle, "scope=%s" % scope]
    else:
        cmd += ["--from-world", world, tag, suite]
    started = time.time()
    try:
        with server_binary(binary):
            if runner:
                runner(cmd)
            else:
                run_child(cmd, game_repo, timeout + 60, stop)
    except subprocess.TimeoutExpired:
        return None, "driver timeout"
    try:
        with open(os.path.join(base, stem + ".outcome.json"), encoding="utf-8") as f:
            res = json.load(f)
    except (OSError, ValueError):
        return None, "no outcome file"
    summary = None
    try:
        with open(os.path.join(base, stem + ".result.json"), encoding="utf-8") as f:
            summary = parse_summary_for(mode, json.load(f)["results"]["summary"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    log = run_outcome.read_text(os.path.join(base, stem + ".log.txt"))
    size = dir_bytes(world) if mode == "grid" and os.path.isdir(world) else 0
    rec = build_record(tag, res, summary, time.time() - started, size, log, settle, scope,
                       grid_run_id=grid_run_id)
    if rec is None:
        return None, "%s: %s" % (res.get("outcome"), short(res.get("reason")))
    return rec, ""


def scan(game_repo, tags, out, timeout=DEFAULT_TIMEOUT, budget=None, force=False, runner=None, log=print,
         mode="grid", settle=DEFAULT_SETTLE, scope="accessible", stop=None, started=None, engines=None):
    """Run pending refs; return {"done": [...], "errors": {ref: text}, "left": [...], "no_world": [...],
    "interrupted": bool}. stop() true ends the scan; the ref being run stays in "left".
    The budget counts from `started` (default now), so passes can share it.
    `engines` maps each ref to its matched engine (match_engines)."""
    base = work_dir(out, scope)
    os.makedirs(os.path.join(base, RECORD_DIRS[mode]), exist_ok=True)
    grid = load_records(base)
    no_world = []
    if mode == "grid":
        todo = pending(tags, grid, force, settle, scope, engines)
    else:
        todo, no_world = pending_reopen(tags, grid, load_records(base, "reopen"), force)
    started = time.time() if started is None else started
    result = {"done": [], "errors": {}, "left": [], "no_world": no_world, "interrupted": False}
    for i, tag in enumerate(todo):
        if stop and stop():
            result["interrupted"], result["left"] = True, todo[i:]
            break
        if budget is not None and time.time() - started > budget:
            result["left"] = todo[i:]
            break
        rec, err = run_tag(game_repo, tag, out, timeout, runner, mode, settle, scope,
                           grid_run_id=grid[tag].get("run_id") if mode == "reopen" else None, stop=stop,
                           binary=engines[tag]["binary"] if engines else None)
        if stop and stop():  # whatever the child reported, the ref was interrupted
            result["interrupted"], result["left"] = True, todo[i:]
            break
        if rec:
            if engines:
                rec["matched"] = {k: engines[tag][k] for k in ("tag", "commit")}
            with open(record_path(base, tag, mode), "w", encoding="utf-8") as f:
                json.dump(rec, f, indent=1, sort_keys=True)
            result["done"].append(tag)
            log("%s: %s%s%s" % (tag, rec["outcome"], " - " + rec["reason"] if rec["reason"] else "",
                                run_outcome.engine_note(rec["engine"])))
        else:
            result["errors"][tag] = err
            log("%s: tool error, will retry (%s)" % (tag, err))
    return result


def match_engines(game_repo, refs, luanti, window, env=None):
    """Return ({ref: engine}, {ref: hint}) for REFS of the game repo GAME_REPO.

    An engine is a preference() entry plus `binary`, its built server. A ref
    without one gets a hint that says what to do.
    """
    commits = {}
    for ref in refs:
        rc, text = devkit_run.git(game_repo, "rev-parse", "--verify", "--quiet", ref + "^{commit}")
        if rc == 0:
            commits[ref] = text.strip()
    times = luanti_releases.commit_times(game_repo, set(commits.values()))
    found, missing, built = {}, {}, {}
    for ref in refs:
        when = times.get(commits.get(ref))
        options = [] if when is None else luanti_releases.preference(luanti, when, window)
        for item in options:
            commit = item["commit"]
            if commit not in built:
                built[commit] = devkit_engine.cached_binary(commit, env)
            if built[commit]:
                found[ref] = dict(item, binary=built[commit])
                break
        else:
            if options:
                best = options[0]
                missing[ref] = "no built engine; to build %s: devkit engine %s" % (
                    luanti_releases.engine_name(best), best["tag"] or best["commit"])
            elif when is None:
                missing[ref] = "no commit time for this ref"
            else:
                missing[ref] = "no release or commit found within %d days" % window
    return found, missing


def plan(base, tags, force=False, settle=DEFAULT_SETTLE, scope="accessible", engines=None):
    """Return (grid refs, reopen refs) that a scan of work directory BASE has to do."""
    grid = load_records(base)
    todo = pending(tags, grid, force, settle, scope, engines)
    # Assume each pending grid run succeeds and so makes a new world.
    after = {**grid, **{t: {"outcome": "ok", "run_id": object()} for t in todo}}
    return todo, pending_reopen(tags, after, load_records(base, "reopen"), force)[0]


def cell(rec):
    s = rec.get("summary")
    if not s:
        return "-", "-", "-"
    return "%d / %d" % (s["placed"], s["accessible"]), str(s["skipped_count"]), str(s["construct_error_count"])


def reopen_cell(rec):
    """Return the reopen column text for a reopen record (or None)."""
    if rec is None:
        return "-"
    s = rec.get("summary")
    if rec["outcome"] != "ok" or not s:
        return rec["outcome"]
    text = "%d / %d" % (s["persisted"], s["expected"])
    if s["changed"] or s["missing"]:
        text += " (%d changed, %d missing)" % (s["changed"], s["missing"])
    return text


def shim_cell(rec):
    """Return the shim column text for a record (or None).

    A record without the field predates it, so its shims are unknown, not none.
    """
    if rec is None:
        return "-"
    shims = rec.get("compat")
    if shims is None:
        return "unknown"
    return ",".join(shims) or "none"


def stale_reopen(grid_rec, reopen_rec):
    """True when the reopen used a world from an earlier grid run."""
    return reopen_rec.get("grid_run_id") != grid_rec.get("run_id")


def shim_mismatches(grid, reopen):
    """Return the refs whose reopen ran with other shims than the grid run that made its world."""
    return [t for t in sorted(grid, key=version_key)
            if grid[t]["outcome"] == "ok" and t in reopen and not stale_reopen(grid[t], reopen[t])
            and None not in (grid[t].get("compat"), reopen[t].get("compat"))
            and grid[t]["compat"] != reopen[t]["compat"]]


def rule_word(rec):
    rule = (rec.get("summary") or {}).get("accessibility_rule", "")
    return rule.split(":")[0] if rule else "-"


def first_engine(records):
    for rec in records.values():
        engine = (rec.get("summary") or {}).get("engine") or rec.get("engine")
        if engine and engine != "unknown":
            return engine
    return ""


def label(ref, all_tags):
    """Return the table label of a ref; refs that are not git tags say so."""
    return ref if ref in all_tags else "%s (not a tag)" % ref


def names(items, limit=LISTED):
    shown = ", ".join("`%s`" % i for i in items[:limit])
    return shown + (" (+%d more)" % (len(items) - limit) if len(items) > limit else "")


def late_sections(records, all_tags):
    """Return the markdown lines on log errors, late errors, late meta and vanished nodes."""
    tags = sorted(records, key=version_key)
    lines = ["", "## Tags With Log Errors", ""]
    rows = [t for t in tags if records[t].get("log_errors")]
    if rows:
        lines.append("Boot log `ERROR` lines per tag (suite outcome is unchanged; first line shown):")
        lines.append("")
        for t in rows:
            first = (records[t].get("first_errors") or [""])[0].replace("|", "/")
            lines.append("- %s: %d errors, %d warnings; `%s`" % (label(t, all_tags), records[t]["log_errors"],
                                                                records[t]["log_warnings"], first))
    else:
        lines.append("- none")
    lines += ["", "## Late Callbacks", ""]
    late = []
    for t in tags:
        s = records[t].get("summary") or {}
        if s.get("late_error_count") or s.get("late_meta_count") or s.get("vanished_count"):
            late.append((t, s))
    if late:
        lines.append("Findings after placement, within the settle time of the tag (data, not failures):")
        lines.append("")
        for t, s in late:
            bits = []
            if s["late_error_count"]:
                first = s["late_errors"][0].replace("|", "/") if s["late_errors"] else ""
                bits.append("%d new ERROR lines (first: `%s`)" % (s["late_error_count"], first))
            if s["late_meta_count"]:
                bits.append("meta/inventory appeared late on %s" % names([m["name"] for m in s["late_meta"]]))
            if s["vanished_count"]:
                gone = ["%s -> %s%s" % (v["name"], v["to"], "" if v.get("early") else " (during settle)")
                        for v in s["vanished"]]
                bits.append("changed or vanished: %s" % names(gone))
            lines.append("- %s (settle %d s): %s" % (label(t, all_tags), s["settle"], "; ".join(bits)))
    else:
        lines.append("- none found")
    return lines


def probe_section(probes, all_tags):
    """Return the markdown lines of the scope=all probe table (empty list without probes)."""
    if not probes:
        return []
    lines = ["", "## Scope All Probes", "",
             "Every registered placeable node, not only accessible ones (`scope=all`). A node counts as",
             "vanished when its name differs after the settle time; `early` = already gone when placement ended.",
             "The cause of a vanish is recorded only where a probe shows it; otherwise it is unknown.", "",
             "| tag | outcome | shims | placed / registered | vanished | late errors | log ERROR | vanished nodes |",
             "|---|---|---|---|---|---|---|---|"]
    for t in sorted(probes, key=version_key):
        rec = probes[t]
        s = rec.get("summary")
        if not s:
            lines.append("| %s | %s | %s | - | - | - | %d | %s |" % (
                label(t, all_tags), rec["outcome"], shim_cell(rec), rec["log_errors"],
                rec.get("reason", "").replace("|", "/")))
            continue
        gone = ["%s -> %s (%s)" % (v["name"], v["to"], "early" if v.get("early") else "late") for v in s["vanished"]]
        lines.append("| %s | %s | %s | %d / %d | %d | %d | %d | %s |" % (
            label(t, all_tags), rec["outcome"], shim_cell(rec), s["placed"], s["accessible"], s["vanished_count"],
            s["late_error_count"], rec["log_errors"], names(gone) if gone else "-"))
    return lines


def match_cell(rec, reopen_rec):
    """Return the text of a matched-engine rerun (grid record, reopen record or None)."""
    if not rec or not rec.get("matched"):
        return "-"
    text = "%s on %s" % (rec["outcome"], luanti_releases.engine_name(rec["matched"]))
    if reopen_rec and rec["outcome"] == "ok" and not stale_reopen(rec, reopen_rec):
        text += ", reopened %s" % reopen_cell(reopen_rec)
    return text


def render_index(records, all_tags, engine="", reopen=None, probes=None, luanti=None, dated=None,
                 window=None, near=None, matched=None, matched_reopen=None):
    """Return the markdown index text (without the repo stamp line)."""
    reopen = reopen or {}
    engine = engine or first_engine(records)
    tags = sorted(records, key=version_key)
    counts = {o: sum(1 for r in records.values() if r["outcome"] == o) for o in OUTCOMES}
    missing = [t for t in sorted(all_tags, key=version_key) if t not in records]
    settles = {}
    for r in records.values():
        settles[r.get("settle")] = settles.get(r.get("settle"), 0) + 1
    settle_text = ", ".join("%s s on %d" % (k, v) for k, v in sorted(settles.items(), key=lambda kv: str(kv[0])))
    matched, matched_reopen = matched or {}, matched_reopen or {}
    # Without --window the table keeps its usual columns.
    extra_head = "" if window is None else " engine candidates | matched rerun |"
    notes = [] if window is None else [
        "Column `engine candidates`: releases within %d days of the commit of the ref, and the development" % window,
        "commit (`dev`) current then, with short hashes and days before (-) or after (+). Information only.",
        "Column `matched rerun`: the result of `devkit scan --match-engine`, else `-`.",
        "Matched reruns without a row here (no baseline record): %s."
        % (", ".join(sorted(set(matched) - set(records), key=version_key)) or "none"),
    ]
    reopened = [r for r in reopen.values() if r["outcome"] == "ok"]
    mixed = shim_mismatches(records, reopen)
    lines = [
        "# Per-Tag Worlds Index",
        "",
        "Status: **verified headless** (Luanti %s, no client). Results say what the engine and the" % (engine or "server"),
        "game code did, not what a player sees. Suites `world_grid` and `world_reopen`",
        "(`headless/devkit_suites/`), driver `headless/world_scan.py`",
        "(`devkit scan`), one fresh singlenode world per tag.",
        "",
        "%d refs recorded: %d ok, %d unsupported, %d unbootable. %d tags not recorded. Settle time: %s."
        % (len(records), counts["ok"], counts["unsupported"], counts["unbootable"], len(missing), settle_text or "-"),
        "%d worlds reopened with the same ref (%d ok)." % (len(reopen), len(reopened)),
        "Reopened with other shims than the grid run: %s."
        % (", ".join(label(t, all_tags) for t in mixed) or "none known"),
        "",
        "## Tags",
        "",
        "Column `reopened`: nodes that persisted / nodes placed after the world was started again.",
        "Columns `shims` and `reopen shims`: the compat shims of each pass. A pass with a shim means \"runs",
        "with help\". `unknown`: recorded before scan stored shims. `(older world)`: the reopen used the world",
        "of an earlier grid run.",
        "Column `engine at release`: the latest stable Luanti release on or before the commit time of the tag",
        "(UTC; releases of the same day are all listed). It is not the engine the tag ran on here.",
        luanti_note(luanti),
        *notes,
        "",
        "| tag | outcome | shims | placed / accessible | skipped nodes | on_construct errors | vanished | settle | late errors"
        " | late meta | reopened | reopen shims | log ERROR | log WARNING | rule | engine at release |%s reason |"
        % extra_head,
        "|---" * (17 if window is None else 19) + "|",
    ]
    for tag in tags:
        rec = records[tag]
        s = rec.get("summary")
        placed, skipped, errs = cell(rec)
        reason = ("[%s] " % rec["kind"] if rec.get("kind") else "") + rec.get("reason", "")
        again = reopen.get(tag) if rec["outcome"] == "ok" else None
        again_shims = shim_cell(again)
        if again and stale_reopen(rec, again):
            again_shims += " (older world)"
        extra = ""
        if window is not None:
            found = (near or {}).get(tag)
            extra = " %s | %s |" % ("unknown" if found is None else luanti_releases.candidates_cell(found),
                                    match_cell(matched.get(tag), matched_reopen.get(tag)))
        lines.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %d | %d | %s | %s |%s %s |" % (
            label(tag, all_tags), rec["outcome"], shim_cell(rec), placed, skipped, errs,
            s["vanished_count"] if s else "-", "%d s" % s["settle"] if s else "-",
            s["late_error_count"] if s else "-", s["late_meta_count"] if s else "-",
            reopen_cell(again), again_shims,
            rec.get("log_errors", 0), rec.get("log_warnings", 0), rule_word(rec),
            luanti_releases.cell((dated or {}).get(tag)), extra, reason.replace("|", "/")))
    lines += late_sections(records, all_tags)
    lines += probe_section(probes, all_tags)
    lines += ["", "## Skipped Tags", ""]
    lines += ["- `%s`: not recorded (not run yet or tool error)" % t for t in missing] or ["- none"]
    lines += ["", "## Skipped Nodes", ""]
    reasons = {}
    for tag in tags:
        for s in (records[tag].get("summary") or {}).get("skipped", []):
            entry = reasons.setdefault(s["reason"], {"names": set(), "tags": []})
            entry["names"].add(s["name"])
            entry["tags"].append(tag)
    if reasons:
        lines.append("Accessible nodes the grid cannot place, by reason (lists are capped per tag):")
        lines.append("")
        for reason in sorted(reasons):
            entry = reasons[reason]
            lines.append("- %s: %s; tags %s" % (reason, names(sorted(entry["names"])), ", ".join(entry["tags"])))
    else:
        lines.append("- none listed")
    lines += [
        "",
        "## Unchecked",
        "",
        "- In-engine look of any placed node.",
        "- Callbacks: only timers, ABMs and LBMs that fire within the settle time on an otherwise empty world;",
        "  anything needing a player, a neighbor change or a longer wait is unverified.",
        "- Column `rule`: `adapter` uses the project dump adapter's accessibility list, `core` the engine-only",
        "  fallback; accessible counts are not comparable across rules.",
        "- Reopen covers node names only (not meta, inventories or timers) and only in the ref that made the world.",
        "- World directories are not committed; see the archive offered with the delivery, if any.",
        "",
    ]
    return "\n".join(lines)


def luanti_note(luanti):
    """Return the index line that says when the engine column reads `unknown`."""
    if luanti is None or luanti.problem:
        return "`unknown`: %s." % (luanti.problem if luanti else "no Luanti checkout read")
    return ("`unknown`: not a tag, older than the first Luanti release, or newer than the newest one in the"
            " checkout, %s." % luanti.newest())


def near_engines(game_repo, records, luanti, window):
    """Return {ref: candidates} by the commit each record ran; None where unknown."""
    times = luanti_releases.commit_times(game_repo, {r.get("commit") for r in records.values() if r.get("commit")})
    return {ref: None if luanti.problem or rec.get("commit") not in times
            else luanti.candidates(times[rec["commit"]], window) for ref, rec in records.items()}


def build_index(game_repo, out, luanti=None, window=None):
    """Return the stamped index text for the records under DIR."""
    luanti = luanti or luanti_releases.Releases()
    records = load_records(out)
    text = render_index(records, git_tags(game_repo), reopen=load_records(out, "reopen"),
                        probes=load_records(work_dir(out, "all")), luanti=luanti,
                        dated=luanti_releases.at_release(game_repo, records, luanti), window=window,
                        near=None if window is None else near_engines(game_repo, records, luanti, window),
                        matched=load_records(os.path.join(out, MATCH_DIR)),
                        matched_reopen=load_records(os.path.join(out, MATCH_DIR), "reopen"))
    return repostamp.stamp_md(text, game_repo)


def build_index_json(game_repo, out, luanti=None, window=None):
    """Return the index as JSON text: the records, each with its tag date and engine at release."""
    luanti = luanti or luanti_releases.Releases()
    records = load_records(out)
    dated = luanti_releases.at_release(game_repo, records, luanti)
    rows = []
    for tag in sorted(records, key=version_key):
        info = dated[tag]
        rows.append(dict(records[tag], tag_date=info["date"], engine_at_release=info["releases"],
                         engine_at_release_unknown=info["reason"]))
    data = {
        "repo_head": repostamp.head(game_repo),
        "luanti": {"checkout": luanti.path, "newest_release": luanti.newest(), "problem": luanti.problem},
        "records": rows,
        "reopen_records": load_records(out, "reopen"),
        "probe_records": load_records(work_dir(out, "all")),
        "not_recorded": [t for t in sorted(git_tags(game_repo), key=version_key) if t not in records],
    }
    if window is not None:
        near = near_engines(game_repo, records, luanti, window)
        for row in rows:
            row["engine_candidates"] = near[row["tag"]] or []
        data["window_days"] = window
        data["matched_records"] = load_records(os.path.join(out, MATCH_DIR))
        data["matched_reopen_records"] = load_records(os.path.join(out, MATCH_DIR), "reopen")
    return json.dumps(data, indent=1, sort_keys=True) + "\n"


def add_common(p):
    p.add_argument("--out", metavar="DIR", help="records and worlds (default $TMPDIR/devkit_out/<game>/scan)")


def scan_out(out, game_repo):
    """OUT made absolute, else the game's default scan folder."""
    return os.path.abspath(out or os.path.join(devkit_run.default_out_dir(game_repo), "scan"))


def settle_arg(text):
    value = int(text)
    if not 0 <= value <= MAX_SETTLE:
        raise argparse.ArgumentTypeError("must be 0..%d" % MAX_SETTLE)
    return value


def window_arg(text):
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return value


USAGE = "devkit scan [--game-repo DIR] [--dry-run] [--no-reopen] [--match-engine] [OPTIONS] [REF...]"
INDEX_USAGE = ("devkit scan index [--game-repo DIR] [--out DIR] [--file PATH] [--luanti DIR] [--window DAYS]"
               " [--json]")


def scan_parser():
    ap = argparse.ArgumentParser(
        prog="devkit scan", usage=USAGE, description=__doc__.split("\n")[0],
        epilog="`%s` writes a table of the records." % INDEX_USAGE)
    ap.add_argument("refs", nargs="*", metavar="REF", help="refs to scan (default: every tag)")
    ap.add_argument("--all", action="store_true", help="every tag (same as no REF)")
    ap.add_argument("--dry-run", action="store_true", help="run nothing; list the pending work")
    ap.add_argument("--no-reopen", action="store_true", help="skip the reopen pass")
    add_common(ap)
    ap.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, metavar="SEC",
                    help="server limit per ref, %d..%d (default %%(default)s)"
                    % (devkit_run.MIN_TIMEOUT, devkit_run.MAX_TIMEOUT))
    ap.add_argument("--budget", type=int, metavar="SEC", help="start no ref after SEC seconds (both passes)")
    ap.add_argument("--force", action="store_true", help="redo recorded refs")
    ap.add_argument("--settle", type=settle_arg, default=DEFAULT_SETTLE, metavar="SEC",
                    help="time for timers, ABMs and LBMs, 0..%d s (default %%(default)s)" % MAX_SETTLE)
    ap.add_argument("--scope", choices=SCOPES, default="accessible",
                    help="which placeable nodes to place (default %(default)s)")
    ap.add_argument("--match-engine", action="store_true",
                    help="troubleshoot: run each ref on a built engine from around its commit time")
    ap.add_argument("--luanti", metavar="DIR",
                    help="Luanti checkout for --match-engine (default $%s)" % luanti_releases.ENV)
    ap.add_argument("--window", type=window_arg, metavar="DAYS",
                    help="days around the commit that --match-engine searches (default %d)"
                    % luanti_releases.DEFAULT_WINDOW)
    ap.add_argument_group("game selection", paths.GAME_REPO_NOTE)
    return ap


def removed_word(word):
    print("devkit scan: `%s` was removed; use `%s` (for a ref of that name, write heads/%s or tags/%s)"
          % (word, REMOVED[word], word, word), file=sys.stderr)
    return devkit_run.EXIT["usage"]


def index_main(argv, game_repo):
    ap = argparse.ArgumentParser(prog="devkit scan index", usage=INDEX_USAGE,
                                 description="Write a table of the scan records (Markdown, or JSON).")
    add_common(ap)
    ap.add_argument("--file", metavar="PATH", help="write here instead of stdout")
    ap.add_argument("--luanti", metavar="DIR", default=os.environ.get(luanti_releases.ENV),
                    help="Luanti git checkout with full history and tags, for engine-at-release"
                    " (default $%s)" % luanti_releases.ENV)
    ap.add_argument("--window", type=window_arg, metavar="DAYS",
                    help="also list engines within DAYS of each ref, and matched reruns")
    ap.add_argument("--json", action="store_true", help="write JSON instead of Markdown")
    ap.add_argument_group("game selection", paths.GAME_REPO_NOTE)
    args = ap.parse_args(argv)
    try:
        luanti = luanti_releases.Releases(args.luanti)
    except OSError as e:
        print("devkit scan index: --luanti: %s" % e, file=sys.stderr)
        return devkit_run.EXIT["usage"]
    build = build_index_json if args.json else build_index
    text = build(os.path.abspath(game_repo or os.getcwd()), scan_out(args.out, game_repo), luanti, args.window)
    if args.file:
        with open(args.file, "w", encoding="utf-8") as f:
            f.write(text)
    else:
        sys.stdout.write(text)
    return 0


def main(argv=None, game_repo=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["index"]:
        return index_main(argv[1:], game_repo)
    if argv and argv[0] in REMOVED:  # before argparse, so their old options do not matter
        return removed_word(argv[0])
    args = scan_parser().parse_args(argv)
    if args.all and args.refs:
        print("devkit scan: give REFs or --all, not both", file=sys.stderr)
        return devkit_run.EXIT["usage"]
    for ref in args.refs:
        if ref in REMOVED:
            return removed_word(ref)
    # Check here: a child's usage error would look like a tool error on every ref.
    low, high = devkit_run.MIN_TIMEOUT, devkit_run.MAX_TIMEOUT
    if not low <= args.timeout <= high:
        print("devkit scan: --timeout must be %d..%d" % (low, high), file=sys.stderr)
        return devkit_run.EXIT["usage"]
    got = []  # a flag, not an exception: scan must outlive the child's cleanup
    restore = devkit_run.install_handlers(lambda signum, frame: got.append(signum))
    try:
        return command(args, game_repo, lambda: bool(got))
    finally:
        restore()


def command(args, game_repo, stop):
    """Carry out a parsed scan or dry run; return the exit code."""
    game_repo = os.path.abspath(game_repo or os.getcwd())
    out = scan_out(args.out, game_repo)
    if args.refs:
        problem = bad_ref_text(game_repo, args.refs)
        # A group signal kills the check's `git` too: report the interrupt instead.
        if problem and not stop():
            print("devkit scan: %s" % problem, file=sys.stderr)
            return devkit_run.EXIT["usage"]
    refs = args.refs or git_tags(game_repo)
    engines = None
    if args.match_engine:
        try:
            luanti = luanti_releases.Releases(args.luanti or os.environ.get(luanti_releases.ENV))
            if luanti.problem:
                raise OSError(luanti.problem)
            window = luanti_releases.DEFAULT_WINDOW if args.window is None else args.window
            engines, missing = match_engines(game_repo, refs, luanti, window)
        except OSError as e:
            print("devkit scan: --match-engine: %s" % e, file=sys.stderr)
            return devkit_run.EXIT["usage"]
        for ref in order_ends(missing):
            print("skip %s: %s" % (ref, missing[ref]))
        refs = [r for r in refs if r in engines]
        out = os.path.join(out, MATCH_DIR)
    elif args.luanti is not None or args.window is not None:
        print("devkit scan: --luanti and --window need --match-engine", file=sys.stderr)
        return devkit_run.EXIT["usage"]

    def on_engine(ref):
        return " [engine %s]" % luanti_releases.engine_name(engines[ref]) if engines else ""

    if args.dry_run:
        grid, reopen = plan(work_dir(out, args.scope), refs, args.force, args.settle, args.scope, engines)
        for ref in grid:
            print("grid %s%s" % (ref, on_engine(ref)))
        for ref in [] if args.no_reopen else reopen:
            print("reopen %s%s%s" % (ref, " (if grid ok)" if ref in grid else "", on_engine(ref)))
        return 0
    for ref in order_ends(engines or ()):
        print("match %s:%s" % (ref, on_engine(ref)))
    started = time.time()
    failed = {}  # refs with a tool error
    for mode in ("grid",) if args.no_reopen else ("grid", "reopen"):
        # After a failed grid run an older world may be partly overwritten: do not reopen it.
        res = scan(game_repo, [r for r in refs if r not in failed], out, args.timeout, args.budget, args.force, mode=mode, settle=args.settle,
                   scope=args.scope, stop=stop, started=started, engines=engines,
                   log=lambda line, mode=mode: print("%s %s" % (mode, line)))
        counts = "%s: done %d, tool errors %d, left %d%s" % (
            mode, len(res["done"]), len(res["errors"]), len(res["left"]),
            ", no world %d" % len(res["no_world"]) if mode == "reopen" else "")
        if stop():
            print("devkit scan: interrupted; %s (re-run to continue)" % counts, file=sys.stderr)
            return devkit_run.EXIT["interrupted"]
        print(counts)
        failed.update(res["errors"])
    return devkit_run.EXIT["error"] if failed else 0


if __name__ == "__main__":
    sys.exit(main())
