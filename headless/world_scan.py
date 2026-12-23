#!/usr/bin/env python3
"""Per-tag test worlds: run suites `world_grid` and `world_reopen` on git refs and index them.

    devkit scan [--root DIR] [--dry-run] [--no-reopen] [--out DIR] [--timeout SEC]
                [--budget SEC] [--force] [--settle SEC] [--scope accessible|all] [REF...]
    devkit scan index [--root DIR] [--out DIR] [--file PATH]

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

Records and worlds go to --out DIR (default $TMPDIR/devkit_out/scan). The former
default, $TMPDIR/world_scan, is not read: pass it to --out to use older records.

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
listed, stamped with the repo HEAD). Worlds are never committed. Stdlib only.

SIGINT or SIGTERM during a scan (to scan alone or its process group)
stops the current `devkit run`, waits for its cleanup, starts no further refs,
writes no record for that ref and exits 130. Re-run to continue.

Exit codes of a scan: 0 no tool errors (whatever the recorded
outcomes, also when --budget left refs), 64 usage error, 70 at least one ref hit
a tool error (the other refs are still run), 130 interrupted (wins over 70).
The old words `run`, `reopen` and `list` are usage errors, not refs.
"""

import argparse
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
import devkit_run  # noqa: E402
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
    return [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.split(r"[._-]", tag)]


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
        "outcome": outcome,
        "kind": kind if kind != outcome else "",
        "reason": reason,
        "summary": summary,
        "seconds": round(seconds, 1),
        "world_bytes": world_bytes,
        "settle": (summary or {}).get("settle", settle),
        "scope": (summary or {}).get("scope", scope),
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


def pending(tags, records, force=False, settle=None, scope=None):
    """Return the refs still to run, in scan order.

    A record counts only when its settle and scope equal the requested ones.
    """
    def current(rec):
        return (settle is None or rec.get("settle") == settle) and (scope is None or rec.get("scope") == scope)
    return [t for t in order_ends(tags) if force or t not in records or not current(records[t])]


def pending_reopen(tags, grid, reopen, force=False):
    """Return (todo, no_world): refs to reopen and refs without a usable grid world.

    A ref is redone only when its grid world was made again (run_id changed).
    """
    usable = [t for t in tags if t in grid and grid[t]["outcome"] == "ok"]
    no_world = [t for t in order_ends(tags) if t not in usable]
    todo = [t for t in order_ends(usable)
            if force or t not in reopen or reopen[t].get("grid_run_id") != grid[t].get("run_id")]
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


def git_tags(root):
    proc = subprocess.run(["git", "tag"], cwd=root, capture_output=True, text=True, check=False)
    return [t for t in proc.stdout.split() if t]


def bad_ref_text(root, refs):
    """Return the usage error for the first named ref git cannot resolve, else an empty string."""
    for ref in refs:
        if not devkit_run.REF_RE.match(ref):
            return "bad ref: %s" % ref
        rc, _ = devkit_run.git(root, "rev-parse", "--verify", "--quiet", ref + "^{commit}")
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


def run_tag(root, tag, out, timeout, runner=None, mode="grid", settle=DEFAULT_SETTLE, scope="accessible",
            grid_run_id=None, stop=None):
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
        if runner:
            runner(cmd)
        else:
            run_child(cmd, root, timeout + 60, stop)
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


def scan(root, tags, out, timeout=DEFAULT_TIMEOUT, budget=None, force=False, runner=None, log=print,
         mode="grid", settle=DEFAULT_SETTLE, scope="accessible", stop=None, started=None):
    """Run pending refs; return {"done": [...], "errors": {ref: text}, "left": [...], "no_world": [...],
    "interrupted": bool}. stop() true ends the scan; the ref being run stays in "left".
    The budget counts from `started` (default now), so passes can share it."""
    base = work_dir(out, scope)
    os.makedirs(os.path.join(base, RECORD_DIRS[mode]), exist_ok=True)
    grid = load_records(base)
    no_world = []
    if mode == "grid":
        todo = pending(tags, grid, force, settle, scope)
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
        rec, err = run_tag(root, tag, out, timeout, runner, mode, settle, scope,
                           grid_run_id=grid[tag].get("run_id") if mode == "reopen" else None, stop=stop)
        if stop and stop():  # whatever the child reported, the ref was interrupted
            result["interrupted"], result["left"] = True, todo[i:]
            break
        if rec:
            with open(record_path(base, tag, mode), "w", encoding="utf-8") as f:
                json.dump(rec, f, indent=1, sort_keys=True)
            result["done"].append(tag)
            log("%s: %s%s" % (tag, rec["outcome"], " - " + rec["reason"] if rec["reason"] else ""))
        else:
            result["errors"][tag] = err
            log("%s: tool error, will retry (%s)" % (tag, err))
    return result


def plan(base, tags, force=False, settle=DEFAULT_SETTLE, scope="accessible"):
    """Return (grid refs, reopen refs) that a scan of work directory BASE has to do."""
    grid = load_records(base)
    todo = pending(tags, grid, force, settle, scope)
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


def rule_word(rec):
    rule = (rec.get("summary") or {}).get("accessibility_rule", "")
    return rule.split(":")[0] if rule else "-"


def first_engine(records):
    for rec in records.values():
        engine = (rec.get("summary") or {}).get("engine")
        if engine:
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
             "| tag | outcome | placed / registered | vanished | late errors | log ERROR | vanished nodes |",
             "|---|---|---|---|---|---|---|"]
    for t in sorted(probes, key=version_key):
        rec = probes[t]
        s = rec.get("summary")
        if not s:
            lines.append("| %s | %s | - | - | - | %d | %s |" % (label(t, all_tags), rec["outcome"], rec["log_errors"],
                                                                 rec.get("reason", "").replace("|", "/")))
            continue
        gone = ["%s -> %s (%s)" % (v["name"], v["to"], "early" if v.get("early") else "late") for v in s["vanished"]]
        lines.append("| %s | %s | %d / %d | %d | %d | %d | %s |" % (
            label(t, all_tags), rec["outcome"], s["placed"], s["accessible"], s["vanished_count"],
            s["late_error_count"], rec["log_errors"], names(gone) if gone else "-"))
    return lines


def render_index(records, all_tags, engine="", reopen=None, probes=None):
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
    reopened = [r for r in reopen.values() if r["outcome"] == "ok"]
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
        "",
        "## Tags",
        "",
        "Column `reopened`: nodes that persisted / nodes placed after the world was started again.",
        "",
        "| tag | outcome | placed / accessible | skipped nodes | on_construct errors | vanished | settle | late errors"
        " | late meta | reopened | log ERROR | log WARNING | rule | reason |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for tag in tags:
        rec = records[tag]
        s = rec.get("summary")
        placed, skipped, errs = cell(rec)
        reason = ("[%s] " % rec["kind"] if rec.get("kind") else "") + rec.get("reason", "")
        lines.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %d | %d | %s | %s |" % (
            label(tag, all_tags), rec["outcome"], placed, skipped, errs,
            s["vanished_count"] if s else "-", "%d s" % s["settle"] if s else "-",
            s["late_error_count"] if s else "-", s["late_meta_count"] if s else "-",
            reopen_cell(reopen.get(tag)) if rec["outcome"] == "ok" else "-",
            rec.get("log_errors", 0), rec.get("log_warnings", 0), rule_word(rec), reason.replace("|", "/")))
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
        "- Column `rule`: `adapter` uses the SBZ dump adapter's accessibility list, `core` the engine-only",
        "  fallback; accessible counts are not comparable across rules.",
        "- Reopen covers node names only (not meta, inventories or timers) and only in the ref that made the world.",
        "- World directories are not committed; see the archive offered with the delivery, if any.",
        "",
    ]
    return "\n".join(lines)


def build_index(root, out):
    """Return the stamped index text for the records under DIR."""
    text = render_index(load_records(out), git_tags(root), reopen=load_records(out, "reopen"),
                        probes=load_records(work_dir(out, "all")))
    return repostamp.stamp_md(text, root)


def add_common(p):
    p.add_argument("--out", metavar="DIR", default=os.path.join(devkit_run.default_out_dir(), "scan"),
                   help="records and worlds (default $TMPDIR/devkit_out/scan)")


def settle_arg(text):
    value = int(text)
    if not 0 <= value <= MAX_SETTLE:
        raise argparse.ArgumentTypeError("must be 0..%d" % MAX_SETTLE)
    return value


USAGE = "devkit scan [--root DIR] [--dry-run] [--no-reopen] [OPTIONS] [REF...]"
INDEX_USAGE = "devkit scan index [--root DIR] [--out DIR] [--file PATH]"


def scan_parser():
    ap = argparse.ArgumentParser(
        prog="devkit scan", usage=USAGE, description=__doc__.split("\n")[0],
        epilog="`devkit scan index [--out DIR] [--file PATH]` writes a Markdown table of the records.")
    ap.add_argument("refs", nargs="*", metavar="REF", help="refs to scan (default: every tag)")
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
    ap.add_argument_group("game selection", paths.ROOT_NOTE)
    return ap


def removed_word(word):
    print("devkit scan: `%s` was removed; use `%s` (for a ref of that name, write heads/%s or tags/%s)"
          % (word, REMOVED[word], word, word), file=sys.stderr)
    return devkit_run.EXIT["usage"]


def index_main(argv, root):
    ap = argparse.ArgumentParser(prog="devkit scan index", usage=INDEX_USAGE,
                                 description="Write a Markdown table of the scan records.")
    add_common(ap)
    ap.add_argument("--file", metavar="PATH", help="write here instead of stdout")
    ap.add_argument_group("game selection", paths.ROOT_NOTE)
    args = ap.parse_args(argv)
    text = build_index(os.path.abspath(root or os.getcwd()), os.path.abspath(args.out))
    if args.file:
        with open(args.file, "w", encoding="utf-8") as f:
            f.write(text)
    else:
        sys.stdout.write(text)
    return 0


def main(argv=None, root=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["index"]:
        return index_main(argv[1:], root)
    if argv and argv[0] in REMOVED:  # before argparse, so their old options do not matter
        return removed_word(argv[0])
    args = scan_parser().parse_args(argv)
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
        return command(args, root, lambda: bool(got))
    finally:
        restore()


def command(args, root, stop):
    """Carry out a parsed scan or dry run; return the exit code."""
    root = os.path.abspath(root or os.getcwd())
    out = os.path.abspath(args.out)
    if args.refs:
        problem = bad_ref_text(root, args.refs)
        # A group signal kills the check's `git` too: report the interrupt instead.
        if problem and not stop():
            print("devkit scan: %s" % problem, file=sys.stderr)
            return devkit_run.EXIT["usage"]
    refs = args.refs or git_tags(root)
    if args.dry_run:
        grid, reopen = plan(work_dir(out, args.scope), refs, args.force, args.settle, args.scope)
        for ref in grid:
            print("grid %s" % ref)
        for ref in [] if args.no_reopen else reopen:
            print("reopen %s%s" % (ref, " (if grid ok)" if ref in grid else ""))
        return 0
    started = time.time()
    failed = {}  # refs with a tool error
    for mode in ("grid",) if args.no_reopen else ("grid", "reopen"):
        # After a failed grid run an older world may be partly overwritten: do not reopen it.
        res = scan(root, [r for r in refs if r not in failed], out, args.timeout, args.budget, args.force, mode=mode, settle=args.settle,
                   scope=args.scope, stop=stop, started=started,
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
