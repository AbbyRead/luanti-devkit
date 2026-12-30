#!/usr/bin/env python3
"""Read a headless suite result and fail loudly when it is missing or broken.

    parse_result.py RESULT.json|WORLD_DIR [--suite NAME] [--json]

Exit status: 0 suite ok, 1 suite ran but not ok, 2 result missing or invalid.
"""

import argparse
import json
import os
import sys

REQUIRED = ("suite", "ok", "results", "errors", "engine")


def fail(msg, world=None):
    print("PARSE FAILURE: " + msg, file=sys.stderr)
    log = os.path.join(world, "debug.txt") if world else None
    if log and os.path.isfile(log):
        with open(log, encoding="utf-8", errors="replace") as f:
            hits = [ln.rstrip() for ln in f if "ERROR[" in ln or "FATAL" in ln]
        print("-- last ERROR lines in %s --" % log, file=sys.stderr)
        for ln in hits[-15:]:
            print("  " + ln, file=sys.stderr)
        if not hits:
            print("  (no ERROR lines; the server may have hung or been killed)", file=sys.stderr)
    sys.exit(2)


def locate(path, suite):
    if os.path.isdir(path):
        return os.path.join(path, "selftest_%s.json" % suite), path
    return path, os.path.dirname(os.path.abspath(path))


def load(path, world):
    if not os.path.isfile(path):
        fail("result file missing: " + path, world)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as err:
        fail("cannot read %s: %s" % (path, err), world)
    if not isinstance(data, dict):
        fail("result is not a JSON object: " + path, world)
    missing = [k for k in REQUIRED if k not in data]
    if missing:
        fail("result lacks keys %s: %s" % (", ".join(missing), path), world)
    data = fix_empty(data)
    data["results"] = data["results"] or {}
    return data


def fix_empty(node, key=None):
    """Lua writes empty tables as null; list-like keys become [] again."""
    listy = {"errors", "warnings", "mods"}
    if isinstance(node, dict):
        return {k: ([] if v is None and k in listy else fix_empty(v, k)) for k, v in node.items()}
    if isinstance(node, list):
        return [fix_empty(v) for v in node]
    return node


def summary(data):
    lines = []
    lines.append("suite: %s  label: %s" % (data["suite"], data.get("label")))
    res = data["results"]
    empty = " (nothing checked)" if data["ok"] is True and res.get("nothing_checked") else ""
    lines.append("ok: %s%s" % (data["ok"], empty))
    lines.append("engine: %s" % data["engine"])
    lines.append("game: version=%s dev=%s id=%s" % (data.get("game_version"), data.get("game_dev"), data.get("game_id")))
    lines.append("game path: %s" % data.get("game_path"))
    lines.append("seconds: %s" % data.get("seconds"))
    for name, passed in sorted((res.get("checks") or {}).items()):
        lines.append("  check %-24s %s" % (name, "pass" if passed else "FAIL"))
    if res.get("counts"):
        lines.append("counts: " + ", ".join("%s=%s" % kv for kv in sorted(res["counts"].items())))
    log = res.get("log")
    if log:
        lines.append("log: %s errors, %s warnings" % (log.get("error_count"), log.get("warning_count")))
        for ln in (log.get("errors") or [])[:10]:
            lines.append("  ERR " + ln)
    for item in res.get("not_checked") or []:
        lines.append("not checked: " + str(item))
    for err in data["errors"]:
        lines.append("suite error: " + str(err).splitlines()[0])
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path", help="result JSON or world dir")
    ap.add_argument("--suite", default="boot", help="suite name when PATH is a world dir")
    ap.add_argument("--json", action="store_true", help="print the raw JSON instead of a summary")
    args = ap.parse_args()
    path, world = locate(args.path, args.suite)
    data = load(path, world)
    print(json.dumps(data, indent=2, sort_keys=True) if args.json else summary(data))
    sys.exit(0 if data["ok"] is True else 1)


if __name__ == "__main__":
    main()
