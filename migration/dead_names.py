#!/usr/bin/env python3
"""List names that existed in some release and have no outcome at HEAD ("dead").

    python3 <devkit>/migration/dead_names.py                 # writes reports/dead_names.{md,json}
    python3 <devkit>/migration/dead_names.py --stdout        # markdown to stdout, no files
    python3 <devkit>/migration/dead_names.py --head FILE     # use a fresh HEAD dump

Snapshots are the dumps read by history_names.py (HEAD last). `--head` replaces
the HEAD snapshot with a fresh runtime dump (label HEAD). Names without a
`mod:name` shape and builtin names are skipped. Items and entities are separate
namespaces.

State at HEAD, first match wins:
  registered  registered in the HEAD dump
  retired     registered in HEAD with group `legacy` (migrate retire)
  stub        entity registered in HEAD and declared by an active stub manifest entry
  dropped     a `dropped` entry (active manifest or the dump's migrate.dropped)
  alias       alias key in HEAD (flags: chain, loop, target_missing, empty_target)
  converter   exact-name LBM, or an active convert_item entry
  NONE        none of the above: the name is dead

Notes:
- LBMs match unknown nodes by exact name only; `group:` patterns need a
  registered definition, so they never count.
- Manifests count only when active at runtime (gates off) unless `--gates-on`.
  A dead name that a gated manifest would cover is flagged `gated`.
- Dead excludes names only ever registered by dev or test mods (`--dev-mods`).
- Chains and broken aliases keep state `alias` and are listed separately.

Exit codes: 0 ok, 1 dead names found (with --strict), 2 bad input.
"""

import argparse
import json
import os
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import history_names  # noqa: E402
import manifest  # noqa: E402
import devroot  # noqa: F401,E402
import paths  # noqa: E402
import registry_diff  # noqa: E402
import repostamp  # noqa: E402

DEV_MODS = ("sbz_devtools", "sbz_selftest", "migrate_selftest", "devkit_selftest")  # sbz_selftest: old dumps
STATES = ["registered", "retired", "stub", "dropped", "alias", "converter", "NONE"]


def fail(msg):
    sys.stderr.write("dead_names: %s\n" % msg)
    sys.exit(2)


def collect(snaps):
    """name key -> info dict with snapshot indexes, kinds and mods seen."""
    recs = {}
    bare = history_names.bare_names(snaps)
    for i, s in enumerate(snaps):
        rows = [("item", n, k, m) for n, (k, m) in s.items.items()]
        rows += [("entity", n, "entity", m) for n, m in s.entities.items()]
        for ns, name, kind, mod in rows:
            if not history_names.KEY_RE.match(name) or mod == "*builtin*":
                continue
            r = recs.setdefault((ns, name), {"reg": [], "ali": [], "kind": "", "mods": [], "mod": ""})
            r["reg"].append(i)
            r["kind"] = kind
            if mod:
                r["mod"] = mod
                if mod not in r["mods"]:
                    r["mods"].append(mod)
        for old in s.aliases:
            if history_names.NAME_RE.match(old) or old in bare:
                recs.setdefault(("item", old), {"reg": [], "ali": [], "kind": "", "mods": [], "mod": ""})["ali"].append(i)
    for (_, name), r in recs.items():
        if not r["mod"]:
            r["mod"] = name.split(":")[0]
        if not r["kind"]:
            r["kind"] = "alias only"
    return recs


def converter_names(entries):
    """name -> Entry for convert_item names."""
    out = {}
    for e in entries:
        if e.kind == "convert_item":
            for n in manifest.as_list(e.get("names")):
                out.setdefault(n, e)
    return out


def declared(entries):
    """Name -> (state, Entry) for everything a manifest declares, any mechanism."""
    out = {}
    for n, e in manifest.dropped_names(entries).items():
        out.setdefault(n, ("dropped", e))
    for n, e in manifest.declared_items(entries).items():
        out.setdefault(n, ("retired" if e.kind == "retire" else "alias", e))
    for n, e in manifest.declared_entities(entries).items():
        out.setdefault(n, ("stub", e))
    for n, e in converter_names(entries).items():
        out.setdefault(n, ("converter", e))
    return out


def exact_lbm(name, lbms):
    for lbm in lbms:
        if name in lbm.get("nodenames", []):
            return lbm.get("name") or "(unnamed)"
    return None


def head_state(ns, name, head, ctx):
    """Return (state, detail, flags) for one name at HEAD."""
    if name in (head.items if ns == "item" else head.entities):
        if ns == "item" and head.groups.get(name, {}).get("legacy"):
            return "retired", "group legacy", []
        if ns == "entity" and name in ctx["stubs"]:
            return "stub", "%s at %s" % (ctx["stubs"][name].label, ctx["stubs"][name].where()), []
        return "registered", "", []
    if name in ctx["dropped"]:
        return "dropped", ctx["dropped"][name], []
    if ns == "item" and name in head.aliases:
        final, hops, looped = registry_diff.resolve(name, head.aliases)
        flags = []
        if looped:
            flags.append("loop")
        elif final == "":
            flags.append("empty_target")
        else:
            if hops:
                flags.append("chain")
            if final not in head.items:
                flags.append("target_missing")
        return "alias", "to %s" % (final or "(empty)") + (" via %s" % ", ".join(hops) if hops else ""), flags
    lbm = exact_lbm(name, head.lbms) if ns == "item" else None
    if lbm:
        return "converter", "LBM %s" % lbm, []
    if ns == "item" and name in ctx["converters"]:
        e = ctx["converters"][name]
        return "converter", "%s %s at %s" % (e.kind, e.label, e.where()), []
    return "NONE", "", []


def build(snaps, head_raw, entries_rt, entries_all, dev_mods):
    head = snaps[-1]
    dropped = {}
    for row in (head_raw.get("migrate") or {}).get("dropped") or []:
        if isinstance(row, dict) and row.get("name"):
            dropped[row["name"]] = "%s: %s" % (row.get("label", "?"), row.get("reason", "")) 
    for n, e in manifest.dropped_names(entries_rt).items():
        dropped.setdefault(n, "%s at %s: %s" % (e.label, e.where(), e.get("reason", "")))
    ctx = {
        "dropped": dropped,
        "stubs": manifest.declared_entities(entries_rt),
        "converters": converter_names(entries_rt),
    }
    gated = declared(entries_all)
    rows = []
    excluded = []
    for (ns, name), r in collect(snaps).items():
        state, detail, flags = head_state(ns, name, head, ctx)
        span = r["reg"] or r["ali"]
        row = {
            "name": name,
            "ns": ns,
            "kind": r["kind"],
            "mod": r["mod"],
            "first": snaps[span[0]].label,
            "last": snaps[span[-1]].label,
            "state": state,
            "detail": detail,
            "flags": flags,
        }
        if state == "NONE":
            if name in gated:
                row["flags"].append("gated")
                row["detail"] = "%s by gated %s %s" % (gated[name][0], gated[name][1].kind, gated[name][1].label)
            mods = r["mods"] or [r["mod"]]
            if all(m in dev_mods for m in mods):
                excluded.append(row)
                continue
        rows.append(row)
    at = {s.label: i for i, s in enumerate(snaps)}
    key = lambda x: (at[x["last"]], x["name"])  # noqa: E731
    rows.sort(key=key)
    excluded.sort(key=key)
    return rows, excluded


def render(snaps, rows, excluded, dead, flagged, args):
    labels = [s.label for s in snaps]
    counts = Counter(r["state"] for r in rows)
    out = ["# Dead names", ""]
    out.append("Written by `python3 <devkit>/migration/dead_names.py`. Do not edit.")
    out.append("")
    out.append("Snapshots: %d (%s to %s), HEAD `%s`. Engine %s." % (len(snaps), labels[0], labels[-1], snaps[-1].commit[:8] or "?", args.engine))
    out.append("")
    out.append("## Summary")
    out.append("")
    out.append("- Names that ever existed (nodes, craftitems, tools, entities, alias keys): %d." % len(rows))
    out.append("- State at HEAD: " + ", ".join("%s %d" % (s, counts[s]) for s in STATES) + ".")
    out.append("- Dead (state NONE): %d." % len(dead))
    kinds = Counter(r["kind"] for r in dead)
    out.append("- Dead by kind: " + (", ".join("%s %d" % kv for kv in sorted(kinds.items())) or "none") + ".")
    out.append("- Excluded from dead (only ever registered by %s): %d." % (", ".join(args.dev_mods), len(excluded)))
    out.append("- Aliases with a flag (chain, loop, target_missing, empty_target): %d." % len(flagged))
    out.append("- Dead names a gated manifest would cover: %d." % sum(1 for r in dead if "gated" in r["flags"]))
    out.append("- Names declared `dropped` have state `dropped`, so they are not dead.")
    out.append("- Dead names by owning mod: " + (", ".join("%s %d" % kv for kv in Counter(r["mod"] for r in dead).most_common()) or "none") + ".")
    out.append("")

    def table(title, items, cols):
        out.append("## %s (%d)" % (title, len(items)))
        out.append("")
        if not items:
            out.extend(["None.", ""])
            return
        out.append("| " + " | ".join(h for h, _ in cols) + " |")
        out.append("|" + " --- |" * len(cols))
        for x in items:
            out.append("| " + " | ".join(str(f(x)).replace("|", "/") for _, f in cols) + " |")
        out.append("")

    table(
        "Dead names",
        dead,
        [
            ("Name", lambda x: "`%s`" % x["name"]),
            ("Kind", lambda x: x["kind"]),
            ("First..last tag", lambda x: "%s..%s" % (x["first"], x["last"])),
            ("Owning mod at last tag", lambda x: x["mod"]),
            ("Note", lambda x: ", ".join(x["flags"] + ([x["detail"]] if x["detail"] else []))),
        ],
    )
    table(
        "Flagged aliases",
        flagged,
        [
            ("Name", lambda x: "`%s`" % x["name"]),
            ("Kind", lambda x: x["kind"]),
            ("First..last tag", lambda x: "%s..%s" % (x["first"], x["last"])),
            ("Flags", lambda x: ", ".join(x["flags"])),
            ("Detail", lambda x: x["detail"]),
        ],
    )
    return "\n".join(out)


def load_head_raw(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as err:
        fail("%s: %s" % (path, err))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dumps", default=None, help="dump directory (default: util/migration/dumps)")
    ap.add_argument("--head", help="fresh HEAD dump to use instead of the one in --dumps")
    ap.add_argument("--game-repo", "--root", default=None, help="game repo that holds mods/ (default .)")
    ap.add_argument("--out-dir", default=None, help="where dead_names.{md,json} go")
    ap.add_argument("--dev-mods", default=",".join(DEV_MODS), help="mods whose names are never dead (comma list)")
    ap.add_argument("--stdout", action="store_true", help="print markdown, write no files")
    ap.add_argument("--strict", action="store_true", help="exit 1 when dead names exist")
    manifest.add_manifest_args(ap)
    args = ap.parse_args(argv)
    args.game_repo = paths.resolve_game_repo(args.game_repo)
    proj = paths.load(game_repo=args.game_repo)
    args.dumps = args.dumps or proj.dumps
    args.out_dir = args.out_dir or proj.reports
    args.dev_mods = [m for m in args.dev_mods.split(",") if m]
    if not os.path.isdir(args.dumps):
        fail("dump directory not found: " + args.dumps)
    if not args.no_manifests and not os.path.isdir(os.path.join(args.game_repo, "mods")):
        fail("no mods/ under --game-repo " + args.game_repo)

    snaps = history_names.load_snapshots(args.dumps, args.game_repo)
    head_path = args.head or os.path.join(args.dumps, "registry_HEAD.json")
    if args.head:
        fresh = history_names.load_snapshot(args.head)
        if fresh.label != "HEAD":
            fail("%s: meta.label is %r, expected HEAD" % (args.head, fresh.label))
        snaps[-1] = fresh
    head_raw = load_head_raw(head_path) if os.path.exists(head_path) else {}
    args.engine = (head_raw.get("meta") or {}).get("engine", "?")

    mfs = [] if args.no_manifests else manifest.find_manifests(args.game_repo)
    entries_rt = manifest.active(mfs, args.gates_on)
    entries_all = manifest.active(mfs, True)
    rows, excluded = build(snaps, head_raw, entries_rt, entries_all, args.dev_mods)

    dead = [r for r in rows if r["state"] == "NONE"]
    flagged = [r for r in rows if r["state"] == "alias" and r["flags"]]
    md = repostamp.stamp_md(render(snaps, rows, excluded, dead, flagged, args), args.game_repo)
    result = {
        "meta": {
            "snapshots": [s.label for s in snaps],
            "head_commit": snaps[-1].commit,
            "repo_head": repostamp.head(args.game_repo),
            "engine": args.engine,
            "gates_on": bool(args.gates_on),
            "dev_mods": args.dev_mods,
        },
        "summary": {
            "names": len(rows),
            "states": {s: sum(1 for r in rows if r["state"] == s) for s in STATES},
            "dead": len(dead),
            "flagged_aliases": len(flagged),
            "excluded_dev": len(excluded),
        },
        "dead": dead,
        "flagged_aliases": flagged,
        "excluded_dev": [r["name"] for r in excluded],
        "names": rows,
    }
    if args.stdout:
        sys.stdout.write(md + "\n")
    else:
        os.makedirs(args.out_dir, exist_ok=True)
        with open(os.path.join(args.out_dir, "dead_names.md"), "w", encoding="utf-8", newline="\n") as f:
            f.write(md + "\n")
        with open(os.path.join(args.out_dir, "dead_names.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(result, f, indent=1, sort_keys=True)
            f.write("\n")
    return 1 if (args.strict and dead) else 0


if __name__ == "__main__":
    sys.exit(main())
