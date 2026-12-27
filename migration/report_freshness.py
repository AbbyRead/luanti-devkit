#!/usr/bin/env python3
"""Detect generated reports produced from a different repo revision.

    python3 mods/migrate/tools/report_freshness.py [--strict | --warn-only] [--exact]
                                               [--repo DIR] [--reports DIR]

Reads the stamp that repostamp.py wrote into each report (`Repo HEAD:` line in
reports/*.md, `repo_head` in reports/*.json) and compares it with the HEAD of
the repo. Read-only: never writes or regenerates a report.

Per report:
  current       stamp equals HEAD (or only report-only commits came after it)
  STALE         stamp is a valid hash that differs from HEAD
  NO STAMP      the report carries no stamp (generated before stamping existed)
  UNVERIFIABLE  stamp is `unavailable`/null or malformed; nothing to compare

A report committed on top of its source carries the parent hash. So a stamp
that differs from HEAD only by commits touching nothing outside the reports
directory counts as current; --exact turns that off (hash equality only).

Exit: 0 no STALE report (NO STAMP/UNVERIFIABLE only warn); 1 a STALE report,
or with --strict any NO STAMP/UNVERIFIABLE too; 2 bad usage or HEAD unknown.
--warn-only never exits 1, and an unknown HEAD only warns (exit 0).

Python 3 stdlib only.
"""

import argparse
import fnmatch
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import paths  # noqa: E402
import repostamp  # noqa: E402

# Hand-written reports have no generator, so no stamp is expected.
HAND_WRITTEN = ("audit_*.md", "craft_diff_7h.md", "dump_crosscheck.md")

# Stamped generated files that live beside the reports dir, relative to its parent.
EXTRA = ("worlds_index.md",)

# Regeneration commands in dependency order: (glob, command, needs engine).
REGEN = (
    ("history_dumps.md", "python3 util/migration/dump_history.py", True),
    ("history_coverage.md", "python3 mods/migrate/tools/history_coverage.py", False),
    ("history_names.md", "python3 mods/migrate/tools/history_names.py > util/migration/reports/history_names.md", False),
    ("dead_names.*", "python3 mods/migrate/tools/dead_names.py", False),
    ("abandoned.md", "python3 util/migration/abandoned_report.py report", False),
    ("revival_candidates.*", "python3 util/migration/revival_candidates.py", False),
    ("inventory_nodes.*", "mods/migrate/tools/headless/run.sh . - census 200, then python3 util/migration/inventory_census.py RESULT.json", True),
    ("engine_probes.md", "mods/migrate/tools/headless/probe.sh, then python3 mods/migrate/tools/probe_report.py RESULT_DIR", True),
    ("habitat_probe.md", "two headless habitat runs, then python3 util/migration/habitat_report.py OLD.json NEW.json", True),
    ("legacy_tooltips.md", "mods/migrate/tools/headless/legacy_tips.sh", True),
    ("worlds_index.md", "mods/migrate/tools/migrate devkit scan run|reopen (see tools README), then devkit scan index --file util/migration/worlds_index.md", True),
    ("headless_*.md", "mods/migrate/tools/headless/load.sh, then python3 mods/migrate/tools/load_report.py DIR > util/migration/reports/headless_<date>.md", True),
)

LABEL = {"current": "current", "stale": "STALE", "missing": "NO STAMP", "unverifiable": "UNVERIFIABLE"}


def _read_stamp(path):
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError) as e:
        return "malformed", "unreadable: %s" % e
    if path.endswith(".json"):
        try:
            return repostamp.read_json(json.loads(text))
        except ValueError as e:
            return "malformed", "invalid JSON: %s" % e
    return repostamp.read_md(text)


def _relation(repo, recorded, head, prefix):
    """Return (kind, detail) for a recorded hash that differs from HEAD.

    kind: "unknown" (not in this repo), "diverged" (not an ancestor),
    "behind" (ancestor; detail = commits behind), "report_only".
    """
    g = repostamp.run_git
    if g(repo, "rev-parse", "--verify", "-q", recorded + "^{commit}") is None:
        return "unknown", None
    if g(repo, "merge-base", "--is-ancestor", recorded, head) is None:
        return "diverged", None
    n = g(repo, "rev-list", "--count", "%s..%s" % (recorded, head))
    names = g(repo, "diff", "--name-only", recorded, head)
    changed = [x for x in (names or "").split("\n") if x]
    if names is not None and all(x.startswith(prefix) for x in changed):
        return "report_only", n
    return "behind", n


def scan(repo=None, reports_dir=None, exact=False):
    """Check every report; return a dict with `head`, `entries`, `skipped`.

    `head` is None when the repo HEAD cannot be determined (entries empty).
    Each entry: name, state (current/stale/missing/unverifiable), detail,
    recorded (hash or None).
    """
    repo = os.path.realpath(repo or repostamp.DEFAULT_REPO)
    reports_dir = os.path.realpath(reports_dir or paths.load(root=repo).reports)
    res = {"head": repostamp.head(repo), "entries": [], "skipped": [], "reports_dir": reports_dir}
    if res["head"] is None or not os.path.isdir(reports_dir):
        return res
    rel = os.path.relpath(reports_dir, repo).replace(os.sep, "/")
    prefix = "" if rel == "." else rel.rstrip("/") + "/"
    parent = os.path.dirname(reports_dir)
    extras = [x for x in EXTRA if os.path.isfile(os.path.join(parent, x))]
    if prefix:  # commits touching only an extra file are report-only too
        prefix = (prefix,) + tuple(os.path.relpath(os.path.join(parent, x), repo).replace(os.sep, "/") for x in extras)
    cache = {}
    for name in sorted(os.listdir(reports_dir)) + extras:
        path = os.path.join(parent if name in extras else reports_dir, name)
        if not os.path.isfile(path) or not name.endswith((".md", ".json")):
            continue
        if any(fnmatch.fnmatch(name, pat) for pat in HAND_WRITTEN):
            res["skipped"].append(name)
            continue
        kind, val = _read_stamp(path)
        ent = {"name": name, "recorded": val if kind == "hash" else None}
        if kind == "missing":
            ent.update(state="missing", detail="no stamp line or repo_head field")
        elif kind == "unavailable":
            ent.update(state="unverifiable", detail="stamp is unavailable (generated without git)")
        elif kind == "malformed":
            ent.update(state="unverifiable", detail="malformed stamp: %s" % str(val)[:60])
        elif val == res["head"]:
            ent.update(state="current", detail="")
        else:
            if val not in cache:
                cache[val] = _relation(repo, val, res["head"], prefix)
            rk, n = cache[val]
            short = val[:8]
            if rk == "report_only" and not exact:
                ent.update(state="current", detail="%s, %s report-only commit(s) behind" % (short, n))
            elif rk in ("report_only", "behind"):
                ent.update(state="stale", detail="recorded %s, %s commit(s) behind HEAD" % (short, n))
            elif rk == "diverged":
                ent.update(state="stale", detail="recorded %s is not an ancestor of HEAD" % short)
            else:
                ent.update(state="stale", detail="recorded %s is not a commit of this repo" % short)
        res["entries"].append(ent)
    return res


def counts(res):
    c = {k: 0 for k in LABEL}
    for e in res["entries"]:
        c[e["state"]] += 1
    return c


def summary(res):
    c = counts(res)
    return "%d current, %d stale, %d no stamp, %d unverifiable (HEAD %s, %d reports)" % (
        c["current"], c["stale"], c["missing"], c["unverifiable"], res["head"][:8], len(res["entries"]),
    )


def regen_hints(entries):
    """Return (command, needs_engine) pairs covering `entries`, in run order."""
    out = []
    for pat, cmd, engine in REGEN:
        if any(fnmatch.fnmatch(e["name"], pat) for e in entries):
            out.append((cmd, engine))
    return out


def render(res, strict=False):
    out = ["Report stamps: " + summary(res)]
    groups = (
        ("stale", "STALE: recorded revision differs from HEAD; the report may describe old code"),
        ("missing", "WARNING, NO STAMP: cannot tell which revision these came from"),
        ("unverifiable", "WARNING, UNVERIFIABLE: stamp exists but cannot be compared"),
    )
    for state, title in groups:
        ents = [e for e in res["entries"] if e["state"] == state]
        if not ents:
            continue
        out += ["", "%s (%d)" % (title, len(ents))]
        out += ["  %-28s %s" % (e["name"], e["detail"]) for e in ents]
    bad = [e for e in res["entries"] if e["state"] != "current"]
    if bad:
        out += ["", "Regenerate (nothing was changed by this check; run in this order, then commit the reports alone):"]
        hints = regen_hints(bad)
        for cmd, engine in hints:
            out.append("  %s%s" % (cmd, "   [needs the headless engine]" if engine else ""))
        if not hints:
            out.append("  (no known generator for these files; see mods/migrate/tools/README.md)")
        out.append("  (re-run this check afterwards: mods/migrate/tools/report_freshness.py%s)" % (" --strict" if strict else ""))
    if res["skipped"]:
        out += ["", "Not stamped by design (hand-written): " + ", ".join(res["skipped"])]
    return "\n".join(out)


def exit_code(res, strict=False, warn_only=False):
    c = counts(res)
    if warn_only:
        return 0
    if c["stale"] or (strict and (c["missing"] or c["unverifiable"])):
        return 1
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Compare report stamps with the repo HEAD (read-only).")
    ap.add_argument("--repo", default=None, help="repo root (default: this checkout)")
    ap.add_argument("--reports", default=None, help="report dir (default: util/migration/reports)")
    ap.add_argument("--exact", action="store_true", help="hash equality only; no report-only-commit tolerance")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--strict", action="store_true", help="NO STAMP and UNVERIFIABLE fail too")
    mode.add_argument("--warn-only", action="store_true", help="report only; never exit 1")
    args = ap.parse_args(argv)

    res = scan(args.repo, args.reports, args.exact)
    if res["head"] is None:
        msg = "Report stamps: cannot determine the repo HEAD (no git, no commit, or not a repo root); nothing compared."
        print(msg)
        return 0 if args.warn_only else 2
    if not os.path.isdir(res["reports_dir"]):
        print("Report stamps: no report directory at %s; nothing to check." % res["reports_dir"])
        return 0
    print(render(res, args.strict))
    return exit_code(res, args.strict, args.warn_only)


if __name__ == "__main__":
    sys.exit(main())
