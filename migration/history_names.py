#!/usr/bin/env python3
"""List every name that ever existed in the tag history and its status in HEAD.

    devkit migration manifest --history
    devkit migration manifest --history --all # also list registered names
    devkit migration manifest --help

Snapshots are the full dumps (`dumps/registry_<label>.json`) and the compact
files (`dumps/history/<tag>.json`) from older runs, ordered by version and
git ancestry, HEAD last (see dumplib.py). A name is "existing" at a snapshot when it is registered (item,
node, tool, craftitem or entity) or, for items, an alias key. Items and
entities are separate namespaces. Names without a `mod:name` shape and
builtin names are skipped (engine legacy aliases, `air`, `ignore`).

Class in HEAD, first match wins:
  registered   still registered in the HEAD dump
  dropped      a `dropped` manifest entry names it (mods/*/migrations.lua)
  alias to X   alias key in HEAD whose direct target X is registered (or
               empty). UNCOVERED for a chain, a loop or a missing target: the
               engine resolves one hop
  LBM          an HEAD LBM nodenames entry names it (or a group it satisfies,
               only judged for names seen in a full dump)
  declared     an active manifest entry names it (alias kinds, entities,
               retire, adopt), though the dump shows no trace
  UNCOVERED    none of the above

Exit codes: 0 nothing UNCOVERED, 1 something UNCOVERED, 2 bad input.
"""

import argparse
import glob
import json
import os
import re
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dumplib  # noqa: E402
import manifest  # noqa: E402
import devroot  # noqa: F401,E402
import paths  # noqa: E402
import releases  # noqa: E402
import registry_diff  # noqa: E402
import repostamp  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ITEM_KEYS = {"nodes": "node", "craftitems": "craftitem", "tools": "tool", "other_items": "other"}
ENTITY_KEYS = {"entities": "entity", "pipeworks_entities": "entity"}
NAME_RE = re.compile(r"^[^:\s]+:[^:\s]+$")
# Also matches names a mod registered without its prefix.
KEY_RE = re.compile(r"^(?:[^:\s]+:)?[^:\s]+$")
DUMP_HINT = "run `devkit migration dump HEAD`"
STATUSES = ["UNCOVERED", "dropped", "declared", "alias", "LBM", "registered"]


def fail(msg):
    sys.stderr.write("history_names: %s\n" % msg)
    sys.exit(2)


class Snapshot:
    """One dump reduced to what this script needs."""

    def __init__(self, label, commit, items, entities, aliases, full, lbms=(), groups=None):
        self.label, self.commit, self.full = label, commit, full
        self.tag, self.path = "", ""
        key = dumplib.version_key(label)
        self.version = (key and key[1]) or None  # None for HEAD and names without a number
        self.items = items  # name -> (kind, modname)
        self.entities = entities  # name -> modname
        self.aliases = aliases  # old -> new
        self.lbms = list(lbms)
        self.lua_entities = set()  # full dumps: without pipeworks_entities
        self.groups = groups or {}  # name -> groups (full dumps only)


def load_snapshot(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        meta = data["meta"]
    except (OSError, ValueError, KeyError) as err:
        fail("%s: %s" % (path, err))
    label = meta.get("label")
    if not isinstance(label, str):
        fail("%s: meta.label missing" % path)
    items, entities, groups = {}, {}, {}
    if "names" in data:  # compact form
        for row in data["names"]:
            name, kind, mod = row
            if kind in ("entity", "pipeworks_entity"):
                entities[name] = mod
            else:
                items[name] = (kind, mod)
        snap = Snapshot(label, meta.get("commit", ""), items, entities, data.get("aliases", {}), False)
        snap.tag = meta.get("tag", "")
        return snap
    if not isinstance(data.get("nodes"), dict):
        fail("%s: neither a full dump (nodes) nor a history file (names)" % path)
    for key, kind in ITEM_KEYS.items():
        for name, d in data.get(key, {}).items():
            items[name] = (kind, d.get("modname", ""))
            groups[name] = d.get("groups", {})
    for key in ENTITY_KEYS:
        for name, d in data.get(key, {}).items():
            entities[name] = d.get("modname", "")
    snap = Snapshot(label, meta.get("commit", ""), items, entities, data.get("aliases", {}), True, data.get("lbms", []), groups)
    snap.lua_entities = set(data.get("entities", {}))
    snap.tag = meta.get("tag", "")
    return snap


def load_snapshots(dumps_dir, game_repo=None):
    """The snapshots of DUMPS_DIR, oldest first, HEAD last (see dumplib.order_snapshots).

    A snapshot of a tag is labelled with the tag name, not its file-safe form.
    """
    try:
        registry = dumplib.dump_files(dumps_dir)
    except dumplib.DumpError as err:
        fail(str(err))
    paths = sorted(registry + glob.glob(os.path.join(dumps_dir, "history", "*.json")))
    snaps = {}
    for path in paths:
        snap = load_snapshot(path)
        if snap.label in snaps:
            fail("label %s appears twice (%s)" % (snap.label, path))
        snap.path = path
        snaps[snap.label] = snap
    if "HEAD" not in snaps:
        fail("no HEAD dump (registry_HEAD.json with meta.label HEAD) in %s; %s" % (dumps_dir, DUMP_HINT))
    found = [snaps[k] for k in sorted(snaps)]
    scheme = releases.scheme(game_repo)
    for snap in found:
        name = dumplib.dump_name(snap.label, {"tag": snap.tag})
        if not dumplib.is_head(name):
            snap.label = name
            key = dumplib.version_key(name, scheme)
            snap.version = key[1] if key else None
    try:
        order = dumplib.order_snapshots([(s.label, s.label, s.commit) for s in found], game_repo)
    except dumplib.DumpError as err:
        fail(str(err))
    return [found[i] for i in order]


def dropped_names(entries):
    """name -> (entry label, reason, where) for `dropped` manifest entries."""
    return {n: (e.label, e.get("reason", ""), e.where()) for n, e in manifest.dropped_names(entries).items()}


class Record:
    """Everything known about one (namespace, name)."""

    def __init__(self, ns, name):
        self.ns, self.name = ns, name
        self.reg = []  # snapshot indexes where registered
        self.ali = []  # snapshot indexes where an alias key
        self.kinds = []  # (index, kind)
        self.mod = ""
        self.groups = {}  # from the latest full dump that has the name

    def present(self):
        return sorted(set(self.reg) | set(self.ali))

    def alias_only(self):
        return not self.reg


def bare_names(snaps):
    """Names without `mod:` that some snapshot registers from a mod."""
    found = set()
    for s in snaps:
        rows = [(n, m) for n, (_, m) in s.items.items()] + list(s.entities.items())
        found.update(n for n, mod in rows if ":" not in n and KEY_RE.match(n) and mod != "*builtin*")
    return found


def collect(snaps):
    recs = {}

    def rec(ns, name):
        return recs.setdefault((ns, name), Record(ns, name))

    skipped = set()
    bare = bare_names(snaps)
    for i, s in enumerate(snaps):
        for name, (kind, mod) in s.items.items():
            if not KEY_RE.match(name) or mod == "*builtin*":
                skipped.add(name)
                continue
            r = rec("item", name)
            r.reg.append(i)
            r.kinds.append((i, kind))
            r.mod = mod or r.mod
            if name in s.groups:
                r.groups = s.groups[name]
        for name, mod in s.entities.items():
            if not KEY_RE.match(name) or mod == "*builtin*":
                skipped.add(name)
                continue
            r = rec("entity", name)
            r.reg.append(i)
            r.kinds.append((i, "entity"))
            r.mod = mod or r.mod
        for old in s.aliases:
            if not (NAME_RE.match(old) or old in bare):
                skipped.add(old)
                continue
            rec("item", old).ali.append(i)
    for r in recs.values():
        if not r.mod:
            r.mod = r.name.split(":")[0]
    return recs, skipped


def ranges(snaps, idx):
    """Compress snapshot indexes to 'a-b, c' using labels, runs by snapshot order."""
    out, start, prev = [], None, None
    for i in idx:
        if start is None:
            start = prev = i
        elif i == prev + 1:
            prev = i
        else:
            out.append((start, prev))
            start = prev = i
    if start is not None:
        out.append((start, prev))
    return ", ".join(snaps[a].label if a == b else "%s-%s" % (snaps[a].label, snaps[b].label) for a, b in out)


def status_of(r, head, declared_items, declared_ents, dropped):
    """Return (class, detail) for the HEAD state of record r."""
    name = r.name
    registered = name in (head.items if r.ns == "item" else head.entities)
    if registered:
        return "registered", ""
    if name in dropped:
        ident, reason, where = dropped[name]
        return "dropped", "%s at %s: %s" % (ident, where, reason)
    if r.ns == "item" and name in head.aliases:
        covered, detail = registry_diff.alias_cover(name, head.aliases, head.items)
        if not covered:
            return "UNCOVERED", detail
        return "alias", "to %s" % (detail or "(empty target)")
    if r.ns == "item":
        lbm = registry_diff.lbm_match(name, r.groups, head.lbms)
        if lbm:
            return "LBM", lbm
    entry = (declared_items if r.ns == "item" else declared_ents).get(name)
    if entry is not None:
        target = entry.to()
        return "declared", "%s %s%s at %s" % (entry.kind, entry.label, " to " + target if target else "", entry.where())
    return "UNCOVERED", "no alias, no LBM, no declaration" if r.ns == "item" else "entity gone, no stub"


def declarations(game_repo, gates_on=False, no_manifests=False):
    """(declared items, declared entities, dropped) from GAME_REPO's manifests."""
    entries = []
    if not no_manifests:
        entries = manifest.active(manifest.find_manifests(game_repo), gates_on)
    return manifest.declared_items(entries), manifest.declared_entities(entries), dropped_names(entries)


def build_rows(snaps, recs, args):
    head = snaps[-1]
    declared_items, declared_ents, dropped = declarations(args.game_repo, args.gates_on, args.no_manifests)

    rows = []
    for r in recs.values():
        cls, detail = status_of(r, head, declared_items, declared_ents, dropped)
        idx = r.present()
        notes = []
        if cls == "registered":
            kinds = []
            for _, k in r.kinds:
                if not kinds or kinds[-1] != k:
                    kinds.append(k)
            if len(kinds) > 1:
                notes.append("kind " + "->".join(kinds))
        if len(r.reg) > 1 and r.reg[-1] - r.reg[0] + 1 != len(r.reg):
            notes.append("present " + ranges(snaps, r.reg))
        kind = r.kinds[-1][1] if r.kinds else "alias only"
        # Alias-only names use the alias range, registered ones the registered range.
        span = r.reg if r.reg else r.ali
        rows.append(
            {
                "name": r.name,
                "ns": r.ns,
                "kind": kind,
                "mod": r.mod,
                "first": span[0],
                "last": span[-1],
                "class": cls,
                "detail": "; ".join(x for x in [detail] + notes if x),
                "was_alias": bool(r.ali) and bool(r.reg),
                "present": idx,
            }
        )
    rows.sort(key=lambda x: (x["last"], x["name"]))
    return rows


def gated_only(snaps, recs, args, rows):
    """Names UNCOVERED now that a gated manifest would cover (inactive by gate)."""
    if args.no_manifests or args.gates_on:
        return []
    on = argparse.Namespace(**vars(args))
    on.gates_on = True
    now = {r["name"] for r in rows if r["class"] == "UNCOVERED"}
    return sorted(r["name"] for r in build_rows(snaps, recs, on) if r["name"] in now and r["class"] != "UNCOVERED")


def render(snaps, rows, skipped, args, gated=()):
    head = snaps[-1]
    labels = [s.label for s in snaps]
    by = defaultdict(list)
    for row in rows:
        by[row["class"]].append(row)
    counts = Counter(row["class"] for row in rows)
    ever_reg = sum(1 for row in rows if row["kind"] != "alias only")
    out = ["# History names", ""]
    dumps = paths.load(game_repo=args.game_repo).rel(args.dumps)
    out.append("Written by `devkit migration manifest --history` from `%s/`." % dumps.rstrip("/"))
    out.append("")
    out.append(
        "Names across %d snapshots (%s). HEAD is `%s`." % (len(snaps), ", ".join(labels), head.commit[:8] or "?")
    )
    out.append("")
    out.append("- Names that ever existed: %d (%d ever registered, %d only ever alias keys)." % (len(rows), ever_reg, len(rows) - ever_reg))
    out.append("- Class in HEAD: " + ", ".join("%s %d" % (c, counts[c]) for c in STATUSES) + ".")
    if gated:
        out.append("- Covered only by gated manifests (inactive unless the gate is on): %d. See `--gates-on`." % len(gated))
    out.append("- Skipped: %d builtin names (engine legacy aliases, `air`, `ignore`, `__builtin:*`)." % len(skipped))
    out.append(
        "- Snapshots with groups (for `group:` LBM matching): %s. Others match LBMs by exact name only."
        % ", ".join(s.label for s in snaps if s.full)
    )
    out.append("- `First` and `Last` are snapshot labels: registered range, or alias range for `alias only` names.")
    if not args.all:
        out.append("- Registered names are summarized (counts, kind changes, gaps); `--all` lists them.")
    out.append("")

    def table(title, items, with_detail=True, empty="None."):
        out.append("## %s (%d)" % (title, len(items)))
        out.append("")
        if not items:
            out.extend([empty, ""])
            return
        out.append("| Name | Kind | Mod | First | Last | Detail |")
        out.append("| --- | --- | --- | --- | --- | --- |")
        for x in items:
            out.append(
                "| `%s` | %s | %s | %s | %s | %s |"
                % (x["name"], x["kind"], x["mod"], labels[x["first"]], labels[x["last"]], x["detail"].replace("|", "/") if with_detail else "")
            )
        out.append("")

    table("UNCOVERED", by["UNCOVERED"], empty="None.")
    table("Dropped (declared)", by["dropped"], empty="None declared yet (no `dropped` manifest entries).")
    table("Declared by a manifest", by["declared"], empty="None (manifests are gated off by default; `--gates-on` reads them).")
    table("LBM only", by["LBM"], empty="None.")
    table("Alias in HEAD", by["alias"])

    reg = by["registered"]
    changed = [x for x in reg if "kind " in x["detail"] or "present " in x["detail"]]
    table("Registered in HEAD with a kind change or a gap", changed, empty="None.")

    out.append("## Per snapshot")
    out.append("")
    out.append("Registered names (any kind) added and no longer registered compared with the previous snapshot.")
    out.append("")
    out.append("| Snapshot | Registered | Added | Gone | Alias keys |")
    out.append("| --- | --- | --- | --- | --- |")
    bare = bare_names(snaps)
    prev = set()
    for i, s in enumerate(snaps):
        cur = {("item", n) for n in s.items} | {("entity", n) for n in s.entities}
        cur = {k for k in cur if KEY_RE.match(k[1]) and (s.items.get(k[1], ("", ""))[1] if k[0] == "item" else s.entities.get(k[1])) != "*builtin*"}
        out.append("| %s | %d | %d | %d | %d |" % (s.label, len(cur), len(cur - prev), len(prev - cur) if i else 0, sum(1 for a in s.aliases if NAME_RE.match(a) or a in bare)))
        prev = cur
    out.append("")

    if args.all:
        table("Registered in HEAD", sorted(reg, key=lambda x: (x["first"], x["name"])))
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dumps", default=None, help="dump directory (default: the project's `dumps`)")
    ap.add_argument("--all", action="store_true", help="also list names registered in HEAD")
    ap.add_argument("--game-repo", "--root", default=None, help="game repo that holds mods/ (default .)")
    manifest.add_manifest_args(ap)
    args = ap.parse_args(argv)
    args.game_repo = paths.resolve_game_repo(args.game_repo)
    proj = paths.load(game_repo=args.game_repo)
    args.dumps = args.dumps or proj.dumps
    if not os.path.isdir(args.dumps):
        fail("dump directory not found: %s; %s" % (args.dumps, DUMP_HINT))
    if not args.no_manifests and not os.path.isdir(os.path.join(args.game_repo, "mods")):
        fail("no mods/ under --game-repo " + args.game_repo)
    snaps = load_snapshots(args.dumps, args.game_repo)
    recs, skipped = collect(snaps)
    rows = build_rows(snaps, recs, args)
    gated = gated_only(snaps, recs, args, rows)
    sys.stdout.write(repostamp.stamp_md(render(snaps, rows, skipped, args, gated), repo=args.game_repo) + "\n")
    return 1 if any(r["class"] == "UNCOVERED" for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
