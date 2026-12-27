#!/usr/bin/env python3
"""Build the markdown headless report from load.sh output (suite `load`).

    load_report.py DIR [--date YYYY-MM-DD] > reports/headless_<date>.md

DIR holds <tag>_<off|on>/run<N>.json, extras_<off|on>.json and
dump_<off|on>.json (see headless/load.sh). Python 3 stdlib only.
Exit: 0 all checks pass, 1 a check failed, 2 missing input.
"""

import argparse
import datetime
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dumplib  # noqa: E402
import devroot  # noqa: F401,E402
import repostamp  # noqa: E402

SETTINGS = ("off", "on")


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def runs_of(d, tag, setting):
    out = []
    i = 0
    while True:
        r = load(os.path.join(d, "%s_%s" % (tag, setting), "run%d.json" % i))
        if r is None:
            break
        out.append(r)
        i += 1
    return out


def find_tags(d):
    """Release tags with a <tag>_<off|on> run directory in DIR, oldest first."""
    try:
        names = os.listdir(d)
    except OSError:
        return []
    found = set()
    for name in names:
        m = re.match(r"(.+)_(?:off|on)$", name)
        if m and os.path.isdir(os.path.join(d, name)):
            found.add(m.group(1))
    return sorted(found, key=lambda t: (dumplib.version_key(t) is None, dumplib.version_key(t) or (), t))


def res(run):
    return run.get("results") or {}


def final(run):
    r = res(run)
    return r.get("final") or r.get("replay") or {}


def counts(run):
    return (final(run).get("entities") or {}).get("counts") or {}


def mark(ok):
    return "PASS" if ok else "FAIL"


def diff_dict(a, b):
    """Return (only_a, only_b, changed) key lists for two dicts."""
    ka, kb = set(a), set(b)
    changed = sorted(k for k in ka & kb if a[k] != b[k])
    return sorted(ka - kb), sorted(kb - ka), changed


def fmt_list(items, limit=12):
    items = list(items)
    s = ", ".join("`%s`" % i for i in items[:limit])
    return s + (" (+%d more)" % (len(items) - limit) if len(items) > limit else "")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("dir")
    ap.add_argument("--date", default=datetime.date.today().isoformat())
    a = ap.parse_args()
    tags = find_tags(a.dir)
    if not tags:
        print("missing runs: no <tag>_<off|on> directory in %s" % a.dir, file=sys.stderr)
        return 2

    out, failures = [], []
    w = out.append

    def check(name, ok, note=""):
        w("| %s | %s | %s |" % (name, mark(ok), note))
        if not ok:
            failures.append(name)

    w("# Headless load report, %s" % a.date)
    w("")
    w("Suite `load` at HEAD (`mods/migrate/tools/headless/load.sh`), Luanti 5.18.0. Each fixture")
    w("world (tags %s) is replayed with `migrate_ported_manifests` off and on," % ", ".join(tags))
    w("then reloaded 3 times (run0 = first load at HEAD). Verified headless only.")
    w("")
    w("## Pass/fail")
    w("")
    w("| Check | Result | Note |")
    w("|---|---|---|")

    summary = {}
    for tag in tags:
        for s in SETTINGS:
            runs = runs_of(a.dir, tag, s)
            if not runs:
                print("missing runs: %s %s" % (tag, s), file=sys.stderr)
                return 2
            summary[(tag, s)] = runs
            first = res(runs[0])
            r0 = first.get("replay") or {}
            nodes = r0.get("nodes") or {}
            n_nodes = sum((nodes.get("node_names") or {}).values())
            check(
                "%s %s: all runs pass suite checks" % (tag, s),
                all(bool(r.get("ok")) and all((res(r).get("checks") or {}).values()) for r in runs),
                "first load: %d nodes, %d changed, %d stack entries, %d unknown stacks, %d log errors, %d stub objects"
                % (
                    n_nodes,
                    len(nodes.get("node_changes") or []),
                    nodes.get("stack_entries", 0),
                    len(nodes.get("unknown_stacks") or []),
                    (first.get("log") or {}).get("n_errors", 0),
                    (r0.get("entities") or {}).get("stub_objects", 0),
                ),
            )
            # Idempotence: later reloads may not change anything. run0 -> run1 may
            # gain entities that an LBM only makes on the next load (listed).
            base = counts(runs[1]) if len(runs) > 1 else {}
            stable = all(counts(r) == base for r in runs[1:])
            first_c = counts(runs[0])
            gained = {k: base[k] - first_c.get(k, 0) for k in base if base[k] != first_c.get(k, 0)}
            lost = {k: first_c[k] - base.get(k, 0) for k in first_c if k not in base or base[k] < first_c[k]}
            node_stable = all(
                (final(r).get("nodes") or {}).get("node_names") == (final(runs[1]).get("nodes") or {}).get("node_names")
                and (final(r).get("nodes") or {}).get("stack_names") == (final(runs[1]).get("nodes") or {}).get("stack_names")
                for r in runs[1:]
            )
            note = "reloads %d" % (len(runs) - 1)
            if gained:
                note += "; run0->run1 gained %s" % ", ".join("%s +%d" % (k, v) for k, v in sorted(gained.items()))
            if lost:
                note += "; run0->run1 LOST %s" % ", ".join("%s -%d" % (k, v) for k, v in sorted(lost.items()))
            check("%s %s: reload idempotent (entities, nodes, stacks)" % (tag, s), stable and node_stable and not lost, note)
    for s in SETTINGS:
        ex = load(os.path.join(a.dir, "extras_%s.json" % s))
        if ex is None:
            print("missing extras_%s.json" % s, file=sys.stderr)
            return 2
        r = res(ex)
        fp = r.get("failure_path") or []
        bad = [x for x in fp if not x.get("pass")]
        check("extras %s: failure-path entities" % s, not bad, "%d cases%s" % (len(fp), "; failing: " + ", ".join("%s/%s" % (x["name"], x["data"] or "empty") for x in bad) if bad else ""))
        rc = r.get("recipes") or {}
        missing = rc.get("missing") or []
        check("extras %s: recipes registered" % s, not missing, "%d engine crafts, %d adapter crafts%s" % (rc.get("crafts", 0), rc.get("custom", 0), "; " + "; ".join(missing[:5]) if missing else ""))
        check("extras %s: no log errors" % s, (r.get("checks") or {}).get("no_log_errors", False))

    w("")
    w("## Entities by name and count (runs 0..3)")
    w("")
    w("Counts inside radius 80 of the fixture after settling. Seeded extras (screen, sign, smartshop,")
    w("garbage-staticdata meteorite) are placed in run0 and counted from run0 on.")
    w("")
    for (tag, s), runs in sorted(summary.items()):
        names = sorted(set().union(*[set(counts(r)) for r in runs]))
        w("**%s %s**" % (tag, s))
        w("")
        w("| entity | " + " | ".join("run%d" % i for i in range(len(runs))) + " |")
        w("|---|" + "---|" * len(runs))
        for n in names:
            w("| `%s` | " % n + " | ".join(str(counts(r).get(n, 0)) for r in runs) + " |")
        w("")

    w("## Setting off vs on")
    w("")
    w("| Tag | Nodes | Stacks | Entities | Result |")
    w("|---|---|---|---|---|")
    for tag in tags:
        f_off, f_on = final(summary[(tag, "off")][0]), final(summary[(tag, "on")][0])
        n_same = (f_off.get("nodes") or {}).get("node_names") == (f_on.get("nodes") or {}).get("node_names")
        s_same = (f_off.get("nodes") or {}).get("stack_names") == (f_on.get("nodes") or {}).get("stack_names")
        e_same = counts(summary[(tag, "off")][0]) == counts(summary[(tag, "on")][0])
        w("| %s | %s | %s | %s | %s |" % (tag, "same" if n_same else "DIFF", "same" if s_same else "DIFF", "same" if e_same else "DIFF", mark(n_same and s_same and e_same)))
        if not (n_same and s_same and e_same):
            failures.append("%s off vs on" % tag)
    w("")
    d_off = load(os.path.join(a.dir, "dump_off.json"))
    d_on = load(os.path.join(a.dir, "dump_on.json"))
    if d_off is None or d_on is None:
        print("missing dump_off/on.json", file=sys.stderr)
        return 2
    w("Registry dump fields, off vs on (name sets, then changed entries):")
    w("")
    w("| Field | Only off | Only on | Changed |")
    w("|---|---|---|---|")
    notes = []
    for key in sorted(set(d_off) | set(d_on)):
        va, vb = d_off.get(key), d_on.get(key)
        if key == "meta":
            continue
        if isinstance(va, dict) and isinstance(vb, dict):
            oa, ob, ch = diff_dict(va, vb)
        elif isinstance(va, list) and isinstance(vb, list):
            sa = {json.dumps(x, sort_keys=True) for x in va}
            sb = {json.dumps(x, sort_keys=True) for x in vb}
            oa, ob, ch = sorted(sa - sb), sorted(sb - sa), []
        else:
            oa, ob, ch = [], [], (["value"] if va != vb else [])
        w("| %s | %d | %d | %d |" % (key, len(oa), len(ob), len(ch)))
        if oa or ob or ch:
            notes.append((key, oa, ob, ch, va, vb))
    w("")
    for key, oa, ob, ch, va, vb in notes:
        w("- `%s`: only off %s; only on %s; changed %s" % (key, fmt_list([x[:80] for x in oa]) or "none", fmt_list([x[:80] for x in ob]) or "none", fmt_list(ch) or "none"))
    if not notes:
        w("- no differences in any field")
    else:
        w("")
        w("Expected: with the setting on, the old entity names are stubs owned by `migrate` (invisible,")
        w("`get_staticdata` kept) and the manifest entry count rises; replayed worlds end identical either way.")
    w("")
    w("## Still to check by eye (user)")
    w("")
    w("- Real player join: on-join inventory sweep, stamp in player meta, no repeat, overflow.")
    w("- Look and feel of converted meteorites (asteroids in flight), drawer visuals, attractor entities, retired items.")
    w("- Entities here are checked by name, count and staticdata, not appearance.")
    w("")
    w("## Method notes")
    w("")
    w("- Asteroids keep their velocity across reloads and fly out of a loaded block; the harness forceloads a")
    w("  2-block margin and raises `max_forceloaded_blocks` so they stay counted (earlier 'asteroid loss' was this).")
    w("- Seeded extras (screen, sign, smartshop nodes, garbage-staticdata meteorite) exist from run0 to exercise the")
    w("  every-load LBMs; the smartshop sprite entity appears on the first reload (made by its LBM), then stays at 1.")
    w("- Failure path uses `core.add_entity` with explicit staticdata (empty, garbage, a real `matter_blob`), so the")
    w("  case of legacy entity spawns without persisted staticdata is covered by direct spawns; stored fixture")
    w("  entities for `emerging_meteorite` and `smartshop:item` stay as recorded in the manifests.")
    w("- The seeded garbage meteorite is expected to stay as an inert stub (setting on) and is excluded from the")
    w("  stub-leak check. Not covered: player join sweep, entities of mods outside the fixture, empty-staticdata defaults.")
    sys.stdout.write(repostamp.stamp_md("\n".join(out) + "\n"))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
