#!/usr/bin/env python3
"""Classify devkit probe runs and build the compatibility table (Phase 0).

    devkit_probe.py classify --ref REF --run-output FILE --out DIR
    devkit_probe.py table DIR

classify reads the run.sh output of one ref, writes DIR/REF.json and prints
"REF: OUTCOME - reason". Outcomes (exactly one per run):
  ok          the game booted and every probe section passed
  unsupported the game booted, a probe section failed (reason recorded)
  unbootable  the game itself did not start; kind says why
              (missing_deps, setup, hang, crash)
  error       the tool failed, not the ref (kind tool or bind, see
              run_outcome.py): no DIR/REF.json is written, so the table keeps
              any earlier row of REF; classify exits 70
"""

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from run_outcome import EXIT, classify_failure, error_reason, parse_run_output, read_text  # noqa: E402

SECTIONS = ("grid", "dump_extra", "emerge", "swap")


def section_ok(section):
    return isinstance(section, dict) and section.get("ok") is True


def classify(ref, run_text):
    """Build the row dict for one ref from the run.sh output."""
    info = parse_run_output(run_text)
    row = {"ref": ref, "label": info.get("label", ref), "sections": {}}
    result_path = info.get("result", "")
    result = None
    if result_path and not result_path.startswith("MISSING"):
        try:
            with open(result_path, encoding="utf-8") as f:
                result = json.load(f)
        except (OSError, ValueError):
            result = None

    if result is None:
        row["boots"] = False
        row["outcome"], row["kind"], row["reason"] = classify_failure(info, run_text)
        return row

    row["boots"] = True
    row["engine"] = result.get("engine")
    row["seconds"] = result.get("seconds")
    sections = result.get("results") or {}
    if result.get("errors"):
        row["outcome"] = "unsupported"
        row["reason"] = "probe suite failed: " + error_reason(result["errors"], info.get("run dir", ""), 120)
        return row
    reasons = []
    for name in SECTIONS:
        sec = sections.get(name)
        row["sections"][name] = sec
        if not section_ok(sec):
            why = sec.get("reason") if isinstance(sec, dict) else None
            reasons.append("%s: %s" % (name, why or "no result"))
    api = sections.get("api") or {}
    row["api_missing"] = api.get("missing") or []
    row["nodes"] = api.get("nodes")
    row["outcome"] = "unsupported" if reasons else "ok"
    row["reason"] = "; ".join(reasons)
    return row


def cell(row, name):
    if not row.get("boots"):
        return "-"
    sec = row["sections"].get(name)
    return "ok" if section_ok(sec) else "FAIL"


def ref_key(ref):
    """Sort key: versions first, HEAD last."""
    return (ref == "HEAD", [int(p) for p in re.findall(r"\d+", ref)], ref)


def row_line(r):
    boots = "yes" if r.get("boots") else "NO"
    reason = (r.get("reason") or "").replace("|", "/")
    if r.get("kind"):
        reason = "[%s] %s" % (r["kind"], reason)
    return "| %s | %s | %s | %s | %s | %s | %s | %s |" % (
        r["ref"], boots, cell(r, "grid"), cell(r, "dump_extra"),
        cell(r, "emerge"), cell(r, "swap"), r["outcome"], reason)


def parse_table_rows(text):
    """Return {ref: line} for the data rows of the probe table in `text` (order kept)."""
    found = {}
    for line in text.splitlines():
        m = re.match(r"^\| ([^|]+?) \| (yes|NO) \|", line)
        if m:
            found[m.group(1)] = line.rstrip()
    return found


def table(rows, kept=None):
    """Markdown table, one row per ref, sorted by version.

    `kept` is {ref: line} of existing rows; a probed ref replaces its kept row.
    """
    lines_by_ref = dict(kept or {})
    for r in rows:
        lines_by_ref[r["ref"]] = row_line(r)
    head = "| tag | boots | pure grid | dump_extra | emerge_area | swap_node | outcome | reason |"
    return "\n".join([head, "|---|---|---|---|---|---|---|---|"]
                     + [lines_by_ref[ref] for ref in sorted(lines_by_ref, key=ref_key)])


def load_rows(directory):
    rows = []
    for name in sorted(os.listdir(directory)):
        if name.endswith(".json") and not name.endswith(".raw.json"):
            with open(os.path.join(directory, name), encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and "outcome" in data:
                rows.append(data)
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("classify")
    c.add_argument("--ref", required=True)
    c.add_argument("--run-output", required=True)
    c.add_argument("--out", required=True)
    t = sub.add_parser("table")
    t.add_argument("dir")
    t.add_argument("--keep", metavar="FILE", help="markdown file whose probe-table rows are kept")
    args = ap.parse_args(argv)

    if args.cmd == "classify":
        row = classify(args.ref, read_text(args.run_output))
        print("%s: %s - %s" % (args.ref, row["outcome"], row.get("reason") or "all probes passed"))
        if row["outcome"] == "error":
            return EXIT["error"]  # says nothing about the ref: record nothing
        with open(os.path.join(args.out, args.ref + ".json"), "w", encoding="utf-8") as f:
            json.dump(row, f, indent=1, sort_keys=True)
        return 0
    kept = None
    if args.keep:
        with open(args.keep, encoding="utf-8") as f:
            kept = parse_table_rows(f.read())
    print(table(load_rows(args.dir), kept))
    return 0


if __name__ == "__main__":
    sys.exit(main())
