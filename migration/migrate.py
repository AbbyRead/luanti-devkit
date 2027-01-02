#!/usr/bin/env python3
"""Per-name views of the dumps and manifests: todo, why, status and the index.

Run them through `devkit migration manifest`.
"""

import argparse
import difflib
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import history_names  # noqa: E402
import manifest  # noqa: E402
import devroot  # noqa: F401,E402
import paths  # noqa: E402
import migration_index  # noqa: E402
import registry_diff  # noqa: E402

GATE_SETTING_RE = r"^%s\s+\(.*?\)\s+bool\s+(\S+)"
REGEN_HINT = "regenerate dumps (devkit migration dump HEAD)"
def fail(msg):
    sys.stderr.write("migrate: %s\n" % msg)
    sys.exit(2)


class Ctx:
    """Dumps, manifests and per-name rows, loaded once."""

    def __init__(self, game_repo, dumps):
        if not os.path.isdir(os.path.join(game_repo, "mods")):
            fail("no mods/ under --game-repo " + game_repo)
        if not os.path.isdir(dumps):
            fail("dump directory not found: %s; %s" % (dumps, history_names.DUMP_HINT))
        self.game_repo = game_repo
        self.dumps = dumps
        self.snaps = history_names.load_snapshots(dumps, game_repo)
        self.head = self.snaps[-1]
        self.recs, _ = history_names.collect(self.snaps)
        self.manifests = manifest.find_manifests(game_repo)
        self.entries = manifest.active(self.manifests, gates_on=True)
        self.args = argparse.Namespace(game_repo=game_repo, no_manifests=False, gates_on=False)
        self.rows = history_names.build_rows(self.snaps, self.recs, self.args)
        on = argparse.Namespace(game_repo=game_repo, no_manifests=False, gates_on=True)
        self.rows_on = {(r["ns"], r["name"]): r for r in history_names.build_rows(self.snaps, self.recs, on)}
        self.by_key = {(r["ns"], r["name"]): r for r in self.rows}
        self.declared = {
            "item": manifest.declared_items(self.entries),
            "entity": manifest.declared_entities(self.entries),
        }
        self.dropped = manifest.dropped_names(self.entries)

    def gate_default(self, setting):
        """Default of a bool setting from settingtypes.txt, or None."""
        try:
            with open(os.path.join(self.game_repo, "settingtypes.txt"), encoding="utf-8") as f:
                for line in f:
                    m = re.match(GATE_SETTING_RE % re.escape(setting), line)
                    if m:
                        return m.group(1)
        except OSError:
            pass
        return None


def git(game_repo, *args):
    """Stdout of a git command, or None when git or the repo is unavailable."""
    try:
        res = subprocess.run(["git", "-C", game_repo] + list(args), capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return res.stdout.strip() if res.returncode == 0 else None


def span(snaps, idx):
    """'first seen A, last seen B' for snapshot indexes (empty list: None)."""
    if not idx:
        return None
    return "first seen %s, last seen %s" % (snaps[idx[0]].label, snaps[idx[-1]].label)


# ---------------------------------------------------------------- suggestions


def old_alias_target(ctx, rec):
    """Final target the name had as an alias in its last alias snapshot, if registered at HEAD."""
    for i in reversed(rec.ali):
        snap = ctx.snaps[i]
        final = registry_diff.resolve(rec.name, snap.aliases)[0]
        if final in ctx.head.items:
            return final, snap.label
    return None, None


def base_of(name):
    """Part after the colon; None for names without one."""
    return name.split(":", 1)[1] if ":" in name else None


def same_base(ctx, name):
    """Unique HEAD item with the same base name in another mod, or None."""
    base = base_of(name)
    if base is None:
        return None
    found = [n for n in ctx.head.items if n != name and base_of(n) == base]
    return found[0] if len(found) == 1 else None


def suggest(ctx, row):
    """One line: the most likely outcome for an UNCOVERED row."""
    key = (row["ns"], row["name"])
    on = ctx.rows_on.get(key)
    if on and on["class"] != "UNCOVERED":
        return "covered only by a gated manifest (%s); move it to an ungated one" % on["detail"]
    if row["ns"] == "entity":
        return "entity swap stub (`swap` with `to` or `discard`), or dropped (write a reason)"
    rec = ctx.recs[key]
    target, label = old_alias_target(ctx, rec)
    if target:
        return "rename -> %s (was an alias to it in tag %s)" % (target, label)
    if ":" not in row["name"]:
        return "alias in code, core.register_alias(%r, TARGET): manifests need mod:name" % row["name"]
    target = same_base(ctx, row["name"])
    if target:
        return "rename -> %s? (same base name; check the texture and recipe)" % target
    return "retire, rename or dropped (see mods/migrate/docs/POLICY.md)"


# ---------------------------------------------------------------- todo


def cmd_todo(ctx, args):
    todo = [r for r in ctx.rows if r["class"] == "UNCOVERED"]
    if not todo:
        print("Nothing UNCOVERED.")
        return 0
    by_mod = defaultdict(list)
    for r in todo:
        by_mod[r["mod"]].append(r)
    print("UNCOVERED: %d names in %d mods (dumps up to %s)\n" % (len(todo), len(by_mod), ctx.head.label))
    for mod in sorted(by_mod):
        rows = by_mod[mod]
        print("%s (%d)" % (mod, len(rows)))
        for r in rows:
            seen = span(ctx.snaps, r["present"]).replace("first seen ", "").replace(", last seen ", "-")
            print("  %-46s %-10s %-8s %s" % (r["name"], r["kind"], seen, suggest(ctx, r)))
        print()
    print("Details for one name: devkit migration manifest --why NAME")
    return 0


# ---------------------------------------------------------------- why

COVERS = {
    "alias": "stacks yes, placed nodes yes (alias, one hop)",
    "retire": "stacks yes, placed nodes yes (inert piece registered)",
    "stub": "entity objects replaced on load",
}


def covers(ctx, row, entry):
    """Coverage text from the outcome kind; None when nothing covers the name."""
    mech = entry.spec["mech"] if entry else None
    if row["class"] == "registered":
        return None
    if row["class"] == "dropped":
        return "nothing: declared dropped, it registers nothing"
    if row["class"] == "UNCOVERED":
        return "nothing: held stacks and saved nodes show as unknown"
    if row["class"] == "LBM":
        return "placed nodes only (LBM); stacks untested"
    text = COVERS.get(mech, "alias in the HEAD dump" if row["class"] == "alias" else "see the entry")
    if row["kind"] == "node" or (mech == "retire" and entry.get("as") == "node"):
        text += ", node inventories untested"
    return text


def why_item(ctx, name, ns):
    key = (ns, name)
    row = ctx.by_key.get(key)
    rec = ctx.recs.get(key)
    out = []
    kind = row["kind"] if row else "unknown"
    out.append("%s %s%s" % (name, kind, "" if ns == "item" else " (entity)"))
    if rec is None:
        out.append("%-9s %s" % ("history", "never seen in the %d dumps" % len(ctx.snaps)))
        return out, row, None
    idx = rec.present()
    out.append("%-9s %s (tag dumps)" % ("history", span(ctx.snaps, idx)))
    if rec.reg and rec.ali:
        out.append("%-9s registered %s; alias key %s" % ("", history_names.ranges(ctx.snaps, rec.reg), history_names.ranges(ctx.snaps, rec.ali)))
    elif len(idx) > 1 and idx[-1] - idx[0] + 1 != len(idx):
        out.append("%-9s present %s" % ("", history_names.ranges(ctx.snaps, idx)))
    reg = name in (ctx.head.items if ns == "item" else ctx.head.entities)
    out.append("%-9s %s" % ("HEAD", "registered" if reg else "not registered"))
    entry = ctx.declared[ns].get(name)
    dropped = ctx.dropped.get(name)
    entry = entry or dropped
    return out, row, entry


def outcome_lines(ctx, row, entry, ns, name):
    """The outcome, declared-in, ACTIVE? and covers/next lines for a name."""
    out = []
    cls = row["class"] if row else "UNCOVERED"
    gate = entry.gated if entry else None
    alias_live = ns == "item" and name in ctx.head.aliases
    if cls == "registered":
        out.append("%-9s %s" % ("outcome", "registered at HEAD, no migration needed"))
        return out, None
    if entry is not None:
        to = entry.to()
        since = " (since %s)" % entry.since if entry.since else ""
        out.append("%-9s %s%s%s" % ("outcome", entry.kind, " -> %s" % to if to else "", since))
        out.append("%-9s %s" % ("declared", "in " + entry.where()))
        if entry.get("lossy"):
            out.append("%-9s %s" % ("lossy", entry.get("lossy")))
        if entry.get("reason"):
            out.append("%-9s %s" % ("reason", entry.get("reason")))
    elif alias_live:
        final, hops, looped = registry_diff.resolve(name, ctx.head.aliases)
        out.append("%-9s alias -> %s" % ("outcome", final or "(empty)"))
        out.append("%-9s %s" % ("declared", "no manifest entry (literal register_alias in code)"))
        if hops or looped:
            out.append("%-9s CHAIN via %s: the engine resolves one hop, point it at the final name" % ("warning", ", ".join(hops)))
    elif cls == "UNCOVERED":
        out.append("%-9s none" % "outcome")
    if cls in ("alias", "LBM"):
        active = "YES - in the HEAD dump"
    elif entry is None:
        active = "n/a" if cls == "UNCOVERED" else "YES - in the HEAD dump"
    elif gate and not alias_live:
        default = ctx.gate_default(gate)
        active = "NO - manifest is gated by `%s` (default %s)" % (gate, default or "?")
    elif gate:
        active = "YES - live in the HEAD dump, though the manifest is gated by `%s`" % gate
    else:
        active = "YES - manifest is ungated"
    out.append("%-9s %s" % ("ACTIVE?", active))
    return out, entry


def next_step(ctx, row, entry, name, ns):
    cls = row["class"] if row else "UNCOVERED"
    if cls == "registered":
        return None
    if cls == "dropped":
        return "none; dropped names are never re-proposed"
    if cls == "UNCOVERED" and row is not None:
        return suggest(ctx, row)
    if entry is not None and entry.gated and not (ns == "item" and name in ctx.head.aliases):
        return "ungate: move the entry to an ungated manifest (the mod that owns the new name)"
    if row and row["kind"] == "node":
        return "check node inventories in a real world"
    return "check held stacks with a real player join"


def old_names(ctx, name):
    """Old names that point at NAME: {old: [how, ...]}."""
    found = defaultdict(list)
    for old in ctx.head.aliases:
        final = registry_diff.resolve(old, ctx.head.aliases)[0]
        if final == name:
            found[old].append("alias in the HEAD dump")
    for e in ctx.entries:
        if e.to() != name:
            continue
        for old in e.froms():
            tag = " (gated by `%s`)" % e.gated if e.gated else ""
            found[old].append("%s %s at %s%s" % (e.kind, e.label, e.where(), tag))
    return found


def cmd_why(ctx, args):
    name = args.name
    if not manifest.NAME_PAT.match(name) and name not in history_names.bare_names(ctx.snaps):
        fail("not a mod:name string: " + name)
    blocks, known = [], False
    for ns in ("item", "entity"):
        if (ns, name) not in ctx.recs and (ns, name) not in ctx.by_key:
            continue
        known = True
        lines, row, entry = why_item(ctx, name, ns)
        more, entry = outcome_lines(ctx, row, entry, ns, name)
        lines += more
        cov = covers(ctx, row, entry)
        if cov:
            lines.append("%-9s %s" % ("covers", cov))
        step = next_step(ctx, row, entry, name, ns)
        if step:
            lines.append("%-9s %s" % ("next step", step))
        blocks.append(lines)
    pointing = old_names(ctx, name)
    if pointing:
        known = True
    if not known:
        print("%s: never seen in the %d dumps, no declaration, no alias." % (name, len(ctx.snaps)))
        pool = list(ctx.head.items) + list(ctx.head.entities) + list(ctx.head.aliases)
        near = difflib.get_close_matches(name, pool, n=5, cutoff=0.7)
        base = base_of(name)
        near += [n for n in pool if base_of(n) == base and n not in near][:5]
        if near:
            print("Similar names: " + ", ".join(near))
        return 1
    for lines in blocks:
        print("\n".join(lines))
        print()
    if pointing:
        print("Old names pointing to %s (%d):" % (name, len(pointing)))
        for old in sorted(pointing):
            print("  %-46s %s" % (old, "; ".join(pointing[old])))
    elif blocks and ctx.by_key.get(("item", name), {}).get("class") == "registered":
        print("No old names point to %s." % name)
    return 0


# ---------------------------------------------------------------- index


def cmd_index(ctx, args):
    if args.check:
        why = migration_index.staleness(ctx)
        print(why + "; run `devkit migration manifest --index`" if why else "Migration index is up to date.")
        return 1 if why else 0
    n = migration_index.write(ctx, git(ctx.game_repo, "rev-parse", "HEAD"))
    md, js = (paths.load(game_repo=ctx.game_repo).rel(p) for p in migration_index.index_paths(ctx.game_repo))
    print("Wrote %s and %s (%d rows)." % (md, js, n))
    return 0


# ---------------------------------------------------------------- status


def dump_age(ctx):
    commit = ctx.head.commit
    here = git(ctx.game_repo, "rev-parse", "HEAD")
    if not commit or here is None:
        return "unknown (no commit in the HEAD dump, or git unavailable)"
    if here.startswith(commit[:8]) or commit.startswith(here[:8]):
        return "HEAD dump matches the repo HEAD (%s)" % here[:8]
    behind = git(ctx.game_repo, "rev-list", "--count", "%s..%s" % (commit, here))
    if behind is None:
        return "HEAD dump commit %s is not in this repo; %s" % (commit[:8], REGEN_HINT)
    changed = git(ctx.game_repo, "diff", "--name-only", commit, here, "--", "mods") or ""
    mods = {p.split("/")[1] for p in changed.splitlines() if p.count("/") >= 1}
    hint = "; %s" % REGEN_HINT if int(behind) and changed else ""
    return "repo HEAD %s is %s commits ahead of the HEAD dump (%s); %d mods touched%s" % (
        here[:8], behind, commit[:8], len(mods), hint)


def cmd_status(ctx, args):
    labels = [s.label for s in ctx.snaps]
    counts = Counter(r["class"] for r in ctx.rows)
    kinds = Counter(e.kind for e in ctx.entries)
    gated = [m for m in ctx.manifests if m.gate]
    gated_only = history_names.gated_only(ctx.snaps, ctx.recs, ctx.args, ctx.rows)
    print("%-10s %d snapshots (%s .. %s)" % ("dumps", len(labels), labels[0], labels[-1]))
    print("%-10s %s" % ("age", dump_age(ctx)))
    print("%-10s %d files, %d entries: %s" % (
        "manifests", len(ctx.manifests), len(ctx.entries), ", ".join("%s %d" % (k, kinds[k]) for k in sorted(kinds))))
    for gate in sorted({m.gate for m in gated}):
        mf = [m for m in gated if m.gate == gate]
        n = sum(len(m.entries) for m in mf)
        print("%-10s %s: %d entries in %s; default %s (inactive unless on)" % (
            "gated", gate, n, ", ".join(m.mod for m in mf), ctx.gate_default(gate) or "?"))
    print("%-10s %d ever: %s" % ("names", len(ctx.rows), ", ".join("%s %d" % (c, counts[c]) for c in history_names.STATUSES)))
    if gated_only:
        print("%-10s %d names are covered only by gated manifests" % ("gate-only", len(gated_only)))
    errs = sum(len(m.errors) for m in ctx.manifests)
    if errs:
        print("%-10s %d manifest parse/schema errors: run devkit migration manifest --check" % ("errors", errs))
    return 0
