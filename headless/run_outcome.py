#!/usr/bin/env python3
"""Classify one headless suite run: exactly one of ok, unsupported, unbootable, error.

    run_outcome.py --ref REF --run-output FILE [--out DIR]

FILE is the output of run.sh (stdout plus stderr). Prints "REF: OUTCOME -
reason (engine VERSION)"; writes DIR/REF.outcome.json when --out is given (empty
kind and reason are left out). The engine is run.sh's "engine:" line (the
binary's --version), so runs without a result file have it too. Exit status: 0 ok, 1 unsupported, 2 unbootable, 70 error.

  ok          the game booted, the suite passed and the server shut down cleanly
  unsupported the game booted, the suite or the server failed; kind says why:
                devkit        injected helper missing or failing
                missing_data  injected dump/dependency data unusable
                suite         any other suite error
                checks        suite ran, a check failed
                crash         suite passed, then the server failed: non-zero exit
                              status, or a fatal shutdown error with status 0
                hang          suite passed, then the server ran into the timeout
  unbootable  the game itself did not start; kind: missing_deps, setup
              (run.sh refused its arguments), hang, crash
  error       the tool failed, not the ref; kind: tool (run.sh stopped before
              launching: binary missing or unstartable, missing libs; it prints
              "run.sh: tool error: MSG"), bind (the server could not bind its
              port). Callers must not record it as a result for the ref.

A devkit failure is never unbootable: the suite only runs after a boot.
Suites tag ctx.fail() messages with "devkit:" or "missing data:" prefixes.
Headless result only: it does not show what a player sees.
"""

import argparse
import json
import os
import re
import subprocess
import sys

# Bump when a change here can alter a verdict: recorded passes are then run again.
RULES = 2
EXIT = {"ok": 0, "unsupported": 1, "unbootable": 2, "error": 70}
PREFIX_KINDS = (("devkit:", "devkit"), ("missing data:", "missing_data"))
FATAL_RE = re.compile(r"FATAL|ModError|Lua error|Runtime error from mod|AsyncErr: Lua")
# The engine logs these from the server destructor and still exits 0.
SHUTDOWN_ERROR_RE = re.compile(r"ERROR\[\w+\]: (?:Server: new AsyncErr during shutdown|ModError while shutting down)")
# Marks the end of a suite in the log.
SUITE_END = "[devkit_selftest] "
TOOL_ERROR_RE = re.compile(r"^run\.sh: tool error: (.*)$", re.M)
BIND_RE = re.compile(r"Failed to bind socket|Address already in use")
LOG_PREFIX_RE = re.compile(r"^.*?ERROR\[\w+\]: ")
TIMESTAMP_RE = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d: ")
RUNTIME_RE = re.compile(r"^(?:ModError: |(?P<server>ServerError: ))?(?:AsyncErr: )?(?:Lua: )?"
                        r"Runtime error from mod '(?P<mod>[^']*)' in callback (?P<callback>[^:]+): (?P<msg>.*)$")
# The "PATH:LINE: " that starts a Lua error message; PATH may be shortened to "...tail".
LOCATION_RE = re.compile(r"^(?P<path>(?:/|\.\.\.|[A-Za-z]:|mods/).*?\.lua):(?P<line>\d+): ")
VERSION_RE = re.compile(r"(?:Luanti|Minetest) (\S+)")
MORE_RE = re.compile(r" \(\+\d+ more\)$")
# Lua shortens a long chunk name to "...tail".
TAIL_RE = re.compile(r"\.\.\.([^\s:'\"<>]*?/)(?=(?:world|games)/)")


def parse_run_output(text):
    """Return the key/value lines run.sh prints."""
    info = {}
    for line in text.splitlines():
        m = re.match(r"^(engine|label|run dir|log|console|result|exit status): (.*)$", line)
        if m:
            info[m.group(1)] = m.group(2).strip()
    return info


def read_text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def more(total, shown):
    """Return the " (+N more)" note for a list cut from TOTAL to SHOWN items."""
    return " (+%d more)" % (total - shown) if total > shown else ""


def clip(text, limit):
    """Cut TEXT to LIMIT characters, keeping a trailing "(+N more)"."""
    if len(text) <= limit:
        return text
    m = MORE_RE.search(text)
    tail = m.group(0) if m else ""
    return text[:limit - len(tail)] + tail


def strip_run_dir(text, run_dir):
    """Drop RUN_DIR from the paths in TEXT, also from "...tail" forms."""
    if not run_dir:
        return text
    root = run_dir.rstrip("/") + "/"
    return TAIL_RE.sub(lambda m: "" if root.endswith(m.group(1)) else m.group(0), text.replace(root, ""))


def error_reason(errors, run_dir, limit=160):
    """Return the reason text for a suite's error list: first lines of the first two."""
    lines = [clip(strip_run_dir((str(e).splitlines() or [""])[0], run_dir), limit) for e in errors[:2]]
    return "; ".join(lines) + more(len(errors), len(lines))


def is_error_line(line):
    """Tell whether a log line is an error (the one definition for counters)."""
    return "ERROR[" in line or "FATAL" in line or "Lua error" in line


def log_counts(log):
    """Return {errors, warnings, first_errors} for a boot log text."""
    lines = log.splitlines()
    errs = [ln.strip() for ln in lines if is_error_line(ln)]
    return {
        "errors": len(errs),
        "warnings": sum(1 for ln in lines if "WARNING[" in ln),
        "first_errors": [e[:200] for e in errs[:3]],
    }


def clean_error(line):
    """Return LINE with the message first: drop the log prefix and Lua error wrappers."""
    line = TIMESTAMP_RE.sub("", LOG_PREFIX_RE.sub("", line))
    m = RUNTIME_RE.match(line)
    if not m:
        return line
    msg, where = m.group("msg"), m.group("callback")
    at = LOCATION_RE.match(msg)
    if at:
        msg = msg[at.end():]
        # A builtin location says nothing about the game; one in a mod does.
        start = at.group("path").rfind("mods/")
        if start >= 0:
            where += " at %s:%s" % (at.group("path")[start:], at.group("line"))
    if m.group("mod"):
        where = "mod %s, %s" % (m.group("mod"), where)
    return "%s%s (%s)" % (m.group("server") or "", msg, where)


def fatal_reason(text):
    """Return the first fatal error line, or empty; other ERROR lines may be harmless."""
    lines = [ln.strip() for ln in text.splitlines()]
    for i, ln in enumerate(lines):
        if not FATAL_RE.search(ln):
            continue
        # ModError names only the script; the message is on the next line.
        if "ModError" in ln and ln.endswith(":") and i + 1 < len(lines):
            detail = LOG_PREFIX_RE.sub("", lines[i + 1])
            return "ModError: " + re.sub(r"^/.*?/(?=mods/)", "", detail)
        return clean_error(ln)
    return ""


def server_failure(status, log, console):
    """Return (kind, reason) when the server failed although the suite passed, else None.

    ERROR lines alone are no failure: only the exit status and SHUTDOWN_ERROR_RE count.
    """
    if status in ("124", "137"):
        return "hang", "server did not shut down after the suite passed: killed by timeout (status %s)" % status
    fatal = [ln.strip() for ln in (log + "\n" + console).splitlines() if SHUTDOWN_ERROR_RE.search(ln)]
    if status in (None, "0") and not fatal:
        return None
    # Only what follows the suite can have ended the server; console has no marker.
    after = log[log.rfind(SUITE_END):] if SUITE_END in log else log
    lines = after.splitlines() + console.splitlines()
    error = (next((ln for ln in fatal), "")
             or next((ln.strip() for ln in lines if "ERROR[" in ln and "ServerError: " in ln), "")
             or fatal_reason(after) or fatal_reason(console))
    note = "server exit status %s after the suite passed" % status
    if not error:
        return "crash", note
    error = clean_error(error)
    return "crash", "%s (%s)" % (clip(error, 200), note)


def tool_error(run_text):
    """Return the message of run.sh's "tool error" marker, or empty."""
    m = TOOL_ERROR_RE.search(run_text)
    return m.group(1).strip() if m else ""


def bind_failure(text):
    """Return the first log line that says the server could not bind, or empty."""
    for ln in text.splitlines():
        if BIND_RE.search(ln):
            return LOG_PREFIX_RE.sub("", ln.strip())
    return ""


def boot_failure(log, console, status):
    """Return (kind, reason) for a run that wrote no result file.

    Kind bind means the port was taken: a tool-side error, not a verdict on the ref.
    """
    text = log + "\n" + console
    if "unsatisfied dependencies" in text or "Missing dependencies" in text:
        miss = re.findall(r" - ([\w-]+) is missing: ([^\n]+)", text)
        detail = "; ".join("%s needs %s" % (a, b.strip()) for a, b in miss[:2]) + more(len(miss), 2)
        return "missing_deps", clip("unsatisfied dependencies: " + detail if detail else "unsatisfied dependencies", 200)
    bound = bind_failure(text)
    if bound:
        return "bind", ("server could not bind its port: " + bound)[:200]
    if status in ("124", "137"):
        return "hang", "killed by timeout (status %s)" % status
    reason = fatal_reason(text)
    if reason:
        return "crash", reason[:200]
    return "crash", "no result file was written (exit status %s)" % status


def load_result(info):
    path = info.get("result", "")
    if not path or path.startswith("MISSING"):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def error_kind(errors):
    """Return the kind of the first tagged error, else 'suite'."""
    for err in errors:
        for prefix, kind in PREFIX_KINDS:
            if str(err).startswith(prefix):
                return kind
    return "suite"


def engine_of(info, result=None):
    """Return the engine version of a run, or "unknown"."""
    engine = info.get("engine", "")
    if engine in ("", "unknown"):
        engine = (result or {}).get("engine") or "unknown"
    return engine


def binary_engine(binary, env=None):
    """Return the version BINARY reports, as run.sh reads it, or "unknown"."""
    if not binary:
        return "unknown"
    try:
        out = subprocess.run([binary, "--version"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             timeout=30, env=env).stdout
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    m = VERSION_RE.match(out.decode("utf-8", "replace"))
    return m.group(1) if m else "unknown"


def engine_note(engine):
    """Return the engine suffix of a result line."""
    return " (engine %s)" % (engine or "unknown")


def classify_failure(info, run_text):
    """Return (outcome, kind, reason) for a run.sh output with no result file."""
    msg = tool_error(run_text)
    if msg:
        return "error", "tool", msg[:200]
    if "exit status" not in info:
        lines = [ln for ln in run_text.strip().splitlines() if not ln.startswith("engine: ")]
        return "unbootable", "setup", (lines or ["setup failed"])[-1][:200]
    log = read_text(info.get("log", ""))
    console = read_text(info.get("console", ""))
    kind, reason = boot_failure(log, console, info["exit status"])
    return ("error" if kind == "bind" else "unbootable"), kind, reason


def classify_run(run_text):
    """Return {outcome, kind, reason, engine, boots, result} for one run.sh output."""
    info = parse_run_output(run_text)
    out = {"label": info.get("label", ""), "kind": "", "reason": "", "boots": False, "result": None}
    result = load_result(info)
    out["engine"] = engine_of(info, result)
    if result is None:
        out["outcome"], out["kind"], out["reason"] = classify_failure(info, run_text)
        return out

    out["boots"] = True
    out["result"] = result
    res = result.get("results") or {}
    if res.get("not_checked"):
        out["not_checked"] = [str(item) for item in res["not_checked"]]
        out["nothing_checked"] = res.get("nothing_checked") is True
    errors = result.get("errors") or []
    if errors:
        out["outcome"], out["kind"] = "unsupported", error_kind(errors)
        out["reason"] = error_reason(errors, info.get("run dir", ""))
        return out
    if result.get("ok") is not True:
        checks = (result.get("results") or {}).get("checks") or {}
        failed = sorted(k for k, v in checks.items() if v is not True)
        out["outcome"], out["kind"] = "unsupported", "checks"
        out["reason"] = ("failed checks: " + (", ".join(failed) or "unknown") if checks
                         else "suite returned false without a checks table")
        return out
    failure = server_failure(info.get("exit status"), read_text(info.get("log", "")),
                             read_text(info.get("console", "")))
    if failure:
        out["outcome"], (out["kind"], out["reason"]) = "unsupported", failure
        return out
    out["outcome"] = "ok"
    return out


def outcome_doc(row):
    """Return ROW as stored in outcome.json: omit empty kind and reason."""
    return {k: v for k, v in row.items() if v or k not in ("kind", "reason")}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ref", required=True)
    ap.add_argument("--run-output", required=True)
    ap.add_argument("--out")
    args = ap.parse_args(argv)

    row = classify_run(read_text(args.run_output))
    row["ref"] = args.ref
    if args.out:
        os.makedirs(args.out, exist_ok=True)
        slim = {k: v for k, v in row.items() if k != "result"}
        with open(os.path.join(args.out, args.ref + ".outcome.json"), "w", encoding="utf-8") as f:
            json.dump(outcome_doc(slim), f, indent=1, sort_keys=True)
    kind = " [%s]" % row["kind"] if row["kind"] else ""
    print("%s: %s -%s %s%s" % (args.ref, row["outcome"], kind, row["reason"] or "suite passed",
                             engine_note(row["engine"])))
    return EXIT[row["outcome"]]


if __name__ == "__main__":
    sys.exit(main())
