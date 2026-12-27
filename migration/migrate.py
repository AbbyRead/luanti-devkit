#!/usr/bin/env python3
"""One front door for the migration scripts. Run from the repo root.

    mods/migrate/tools/migrate todo            UNCOVERED names by mod, with a suggested outcome
    mods/migrate/tools/migrate why NAME        full story for one name, both directions
    mods/migrate/tools/migrate add rename FROM TO   declare FROM as an alias of TO (--since, --dry-run)
    mods/migrate/tools/migrate add swap NAME --inert   inert stand-in; look from the newest full dump (--as, --since, --mod, --dry-run)
    mods/migrate/tools/migrate add swap NAME --gone REASON   dropped, registers nothing (--decided, --since, --mod, --dry-run)
    mods/migrate/tools/migrate add swap NAME --convert ID   convert item NAME in place (--as item, --since, --rev, --guard-meta-*, --mod)
    mods/migrate/tools/migrate add draft       entries for UNCOVERED names in tag dumps (--tag, --guesses, --write)
    mods/migrate/tools/migrate index           write MIGRATION_INDEX.md/.json into index_dir (--check: only report if stale)
    mods/migrate/tools/migrate check           manifest lint + history names + index freshness + report stamps + unit tests, one screen
    mods/migrate/tools/migrate status          dump age vs HEAD, gated manifests, counts per kind
    mods/migrate/tools/migrate devkit COMMAND ...   run the external devkit (run, suites, fixture, play, release, remove,
                                            update, scan, sync, help); see `devkit help` and external_devkit.py
    mods/migrate/tools/migrate bake            write the baked mod: aliases, inert, entity stubs (--mod, --game-version, --no-guard, --allow-partial, --dry-run)

`why NAME` shows what happened to NAME and which old names point to it. The
"covers" line follows from the declared kind and the headless probes in
`reports/engine_probes.md`; nothing here is verified with a real player.

Options: --root DIR (repo root, default .), --dumps DIR (default:
the project's `dumps`, migration/dumps under --root). Exit codes: 0 clean, 1 findings (`why`:
name unknown), 2 bad input or a step could not run.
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
import bake  # noqa: E402
import converter_lint  # noqa: E402
import external_devkit  # noqa: E402
import history_names  # noqa: E402
import manifest  # noqa: E402
import paths  # noqa: E402
import migration_index  # noqa: E402
import registry_diff  # noqa: E402
import report_freshness  # noqa: E402

GATE_SETTING_RE = r"^%s\s+\(.*?\)\s+bool\s+(\S+)"
REGEN_HINT = "regenerate dumps (mods/migrate/tools/headless/README.md)"
def fail(msg):
    sys.stderr.write("migrate: %s\n" % msg)
    sys.exit(2)


class Ctx:
    """Dumps, manifests and per-name rows, loaded once."""

    def __init__(self, root, dumps):
        if not os.path.isdir(os.path.join(root, "mods")):
            fail("no mods/ under --root " + root)
        if not os.path.isdir(dumps):
            fail("dump directory not found: " + dumps)
        self.root = root
        self.dumps = dumps
        self.snaps = history_names.load_snapshots(dumps)
        self.head = self.snaps[-1]
        self.recs, _ = history_names.collect(self.snaps)
        self.manifests = manifest.find_manifests(root)
        self.entries = manifest.active(self.manifests, gates_on=True)
        self.args = argparse.Namespace(root=root, no_manifests=False, gates_on=False)
        self.rows = history_names.build_rows(self.snaps, self.recs, self.args)
        on = argparse.Namespace(root=root, no_manifests=False, gates_on=True)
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
            with open(os.path.join(self.root, "settingtypes.txt"), encoding="utf-8") as f:
                for line in f:
                    m = re.match(GATE_SETTING_RE % re.escape(setting), line)
                    if m:
                        return m.group(1)
        except OSError:
            pass
        return None


def git(root, *args):
    """Stdout of a git command, or None when git or the repo is unavailable."""
    try:
        res = subprocess.run(["git", "-C", root] + list(args), capture_output=True, text=True, timeout=30)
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
    """Part after the colon; None for names without one (builtins)."""
    return name.split(":", 1)[1] if ":" in name else None


def same_base(ctx, name):
    """Unique HEAD item with the same base name in another mod, or None."""
    base = base_of(name)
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
    print("Details for one name: migrate why NAME")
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
    if not manifest.NAME_PAT.match(name):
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


# ---------------------------------------------------------------- add


def cmd_add(ctx, args):
    import migrate_add

    return migrate_add.main(ctx, args, sys.modules[__name__])


# ---------------------------------------------------------------- index


def cmd_index(ctx, args):
    if args.check:
        why = migration_index.staleness(ctx)
        print(why + "; run `mods/migrate/tools/migrate index`" if why else "Migration index is up to date.")
        return 1 if why else 0
    n = migration_index.write(ctx, git(ctx.root, "rev-parse", "HEAD"))
    md, js = (paths.load(root=ctx.root).rel(p) for p in migration_index.index_paths(ctx.root))
    print("Wrote %s and %s (%d rows)." % (md, js, n))
    return 0


# ---------------------------------------------------------------- check


def run(root, argv, timeout=300):
    """Run a script under the repo root; return (rc, stdout, stderr)."""
    try:
        res = subprocess.run([sys.executable] + argv, cwd=root, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as err:
        return 2, "", str(err)
    return res.returncode, res.stdout, res.stderr


def line_with(text, prefix):
    for line in text.splitlines():
        if line.startswith(prefix):
            return line
    return ""


def cmd_check(ctx, args):
    root = ctx.root
    migrate = HERE + os.sep
    failed = findings = 0
    print("%-14s %-9s %s" % ("step", "result", "detail"))

    rc, out, err = run(root, [migrate + "manifest.py", "--root", root])
    if rc >= 2 or err.strip():
        failed += 1
        print("%-14s %-9s %s" % ("manifest", "ERROR", (err.strip() or "exit %d" % rc).splitlines()[0]))
    else:
        findings += rc
        print("%-14s %-9s %s" % ("manifest", "FINDINGS" if rc else "ok", line_with(out, "Findings:") or line_with(out, "Entries:")))

    unc = sum(1 for r in ctx.rows if r["class"] == "UNCOVERED")
    state = "FINDINGS" if unc and args.strict else "info"
    findings += 1 if unc and args.strict else 0
    print("%-14s %-9s %d UNCOVERED of %d names (migrate todo)%s" % ("history names", state, unc, len(ctx.rows), "" if unc else "; none"))

    found = converter_lint.lint(root)
    errs = sum(1 for r in found if r["severity"] == "error")
    # Bake-readiness only: live converters work, so only --strict fails the run.
    state = "warn" if found and not args.strict else ("FINDINGS" if found else "ok")
    findings += 1 if found and args.strict else 0
    print("%-14s %-9s %d errors, %d warnings%s" % ("converters", state, errs, len(found) - errs, "; run converter_lint.py" if found else ""))

    baked = bake.read(root)
    if baked is None:
        print("%-14s %-9s %s" % ("bake", "ok", "no baked mod"))
    else:
        reasons = bake.staleness(root, baked)
        warns = []
        if baked.marker:
            proj = paths.load(root=root)
            try:
                mfs = bake.manifest.find_manifests(root)
                names = bake.baked_lbm_names(bake.plan(root, mfs, proj.baked_glue), mfs) | set(baked.marker["lbms"])
            except bake.BakeError:
                names = set(baked.marker["lbms"])
            reasons += bake.ledger_problems(proj.lbm_ledger, names)
            warns = bake.same_rev_warnings(root, mfs, proj.lbm_ledger, baked)
        findings += 1 if reasons else 0
        n = len(baked.marker["names"]) if baked.marker else 0
        state = "STALE" if reasons else "ok"
        print("%-14s %-9s %s: %d names%s" % ("bake", state, baked.mod, n, "; " + "; ".join(reasons) + "; run `migrate bake`" if reasons else ", source_hash matches"))
        for w in warns:
            print("%-14s %-9s %s" % ("", "warn", w))

    why = migration_index.staleness(ctx)
    findings += 1 if why else 0
    print("%-14s %-9s %s" % ("index", "STALE" if why else "ok", why + "; run `migrate index`" if why else paths.load(root=ctx.root).rel(migration_index.index_paths(ctx.root)[0])))

    stamps = report_freshness.scan(root)
    if stamps["head"] is None or not stamps["entries"]:
        print("%-14s %-9s %s" % ("report stamps", "skipped", "no git HEAD or no reports here"))
    else:
        c = report_freshness.counts(stamps)
        stale = c["stale"] > 0
        findings += 1 if stale and args.strict else 0
        state = "ok" if not (stale or c["missing"] or c["unverifiable"]) else ("STALE" if stale and args.strict else "warn")
        print("%-14s %-9s %s" % ("report stamps", state, report_freshness.summary(stamps) + ("" if state == "ok" else "; run report_freshness.py")))

    if args.no_tests:
        print("%-14s %-9s %s" % ("unit tests", "skipped", "--no-tests"))
    else:
        rc, out, err = run(root, ["-m", "unittest", "discover", "-s", migrate + "tests", "-p", "test_*.py"])
        tail = (err or out).strip().splitlines()
        ran = next((x for x in tail if x.startswith("Ran ")), "")
        verdict = tail[-1] if tail else "no output"
        if rc == 0:
            print("%-14s %-9s %s" % ("unit tests", "ok", ran))
        else:
            findings += 1
            print("%-14s %-9s %s; %s" % ("unit tests", "FAILED", ran, verdict))
            for line in tail:
                if line.startswith(("FAIL:", "ERROR:")):
                    print("    " + line)
    print()
    print("Result: %d with findings, %d failed to run." % (findings, failed))
    if failed:
        return 2
    return 1 if findings else 0


# ---------------------------------------------------------------- status


def dump_age(ctx):
    commit = ctx.head.commit
    here = git(ctx.root, "rev-parse", "HEAD")
    if not commit or here is None:
        return "unknown (no commit in the HEAD dump, or git unavailable)"
    if here.startswith(commit[:8]) or commit.startswith(here[:8]):
        return "HEAD dump matches the repo HEAD (%s)" % here[:8]
    behind = git(ctx.root, "rev-list", "--count", "%s..%s" % (commit, here))
    if behind is None:
        return "HEAD dump commit %s is not in this repo; %s" % (commit[:8], REGEN_HINT)
    changed = git(ctx.root, "diff", "--name-only", commit, here, "--", "mods") or ""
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
        print("%-10s %d manifest parse/schema errors: run manifest.py" % ("errors", errs))
    return 0


# ---------------------------------------------------------------- main


def split_devkit(argv):
    """Split ARGV after a `devkit` subcommand; the rest goes to devkit untouched."""
    i = 0
    while i < len(argv) and argv[i].startswith("-"):
        word = argv[i]
        # argparse accepts abbreviated options, so match prefixes.
        takes_value = len(word) > 2 and any(o.startswith(word) for o in ("--root", "--dumps"))
        i += 2 if takes_value else 1
    if argv[i:i + 1] == ["devkit"]:
        return argv[:i + 1], argv[i + 1:]
    return argv, []


def main(argv=None, replace=False):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__.split("\n", 1)[1])
    ap.add_argument("--root", default=None, help="repo root that holds mods/ (default .)")
    ap.add_argument("--dumps", help="dump directory (default: the project's `dumps` key, else migration/dumps)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("todo", help="UNCOVERED names by mod with a suggested outcome")
    why = sub.add_parser("why", help="full story for one name")
    why.add_argument("name", metavar="NAME", help="mod:name")
    add = sub.add_parser("add", help="scaffold manifest entries (rename, swap, draft)")
    addsub = add.add_subparsers(dest="add_cmd", required=True)
    ren = addsub.add_parser("rename", help="append a rename entry to the manifest of TO's mod")
    ren.add_argument("frm", metavar="FROM", help="old mod:name")
    ren.add_argument("to", metavar="TO", help="registered mod:name at HEAD")
    ren.add_argument("--since", type=int, help="release that shipped the rename (default: last seen + 1)")
    ren.add_argument("--dry-run", action="store_true", help="print the diff and lint, write nothing")
    sw = addsub.add_parser("swap", help="append an inert, gone or convert swap entry to the manifest of NAME's mod")
    sw.add_argument("name", metavar="NAME", help="old mod:name")
    sw.add_argument("--inert", action="store_true", help="keep NAME as an inert stand-in")
    sw.add_argument("--gone", metavar="REASON", help="declare NAME dropped for REASON (registers nothing)")
    sw.add_argument("--convert", metavar="ID", help="convert item NAME in place with converter ID (needs --since; --as item without a dump)")
    sw.add_argument("--rev", type=int, help="converter revision for --convert (default 1; a bump re-runs it)")
    sw.add_argument("--guard-meta-missing", metavar="KEY", help="for --convert: run only while the stack lacks meta KEY")
    sw.add_argument("--guard-meta-present", metavar="KEY", help="for --convert: run only while the stack has meta KEY")
    sw.add_argument("--decided", metavar="DATE", help="decision date for --gone (default: today)")
    sw.add_argument("--as", dest="as_kind", choices=("node", "item"), help="kind of the old definition (default: from the full dump; --convert takes item only)")
    sw.add_argument("--since", type=int, help="release that shipped the change (default: last seen + 1)")
    sw.add_argument("--mod", help="mod whose manifest takes the entry (default: NAME's mod)")
    sw.add_argument("--dry-run", action="store_true", help="print the diff and lint, write nothing")
    dr = addsub.add_parser("draft", help="rename entries for UNCOVERED names (preview unless --write)")
    dr.add_argument("--tag", action="append", metavar="TAG", help="only names seen in this dump label (repeatable; default all)")
    dr.add_argument("--guesses", action="store_true", help="also draft same-base-name guesses, marked GUESS")
    dr.add_argument("--write", action="store_true", help="write the manifests (default: preview)")
    idx = sub.add_parser("index", help="write MIGRATION_INDEX.md and .json into index_dir")
    idx.add_argument("--check", action="store_true", help="write nothing; exit 1 if the files are stale")
    check = sub.add_parser("check", help="manifest lint, history names, unit tests")
    check.add_argument("--no-tests", action="store_true", help="skip the python unit tests")
    check.add_argument("--strict", action="store_true", help="UNCOVERED names and STALE report stamps count as findings")
    sub.add_parser("status", help="dump age, gated manifests, counts")
    sub.add_parser("devkit", help="run the external devkit: devkit COMMAND ... (`devkit help` lists them)", add_help=False)
    bk = sub.add_parser("bake", help="generate the baked mod and its marker")
    bk.add_argument("--mod", help="baked mod dir, relative to the root (default: baked_mod in migrate_project.json)")
    bk.add_argument("--game-version", type=int, help="release the bake targets (default: read game_version_file)")
    bk.add_argument("--no-guard", action="store_true", help="plain core.register_* calls, no reference to migrate (cannot be replaced)")
    bk.add_argument("--allow-partial", action="store_true", help="bake the aliases although other entries cannot be baked yet")
    bk.add_argument("--dry-run", action="store_true", help="check and report, write nothing")
    head, words = split_devkit(list(sys.argv[1:] if argv is None else argv))
    args = ap.parse_args(head)
    if args.cmd == "devkit":
        return external_devkit.run(words, root=args.root, replace=replace)
    args.root = paths.resolve_root(args.root)
    if args.cmd == "bake":
        return bake.run(args.root, args)
    dumps = args.dumps or paths.load(root=args.root).dumps
    ctx = Ctx(args.root, dumps)
    return {"todo": cmd_todo, "why": cmd_why, "add": cmd_add, "index": cmd_index, "check": cmd_check, "status": cmd_status}[args.cmd](ctx, args)


if __name__ == "__main__":
    try:
        sys.exit(main(replace=True))
    except BrokenPipeError:
        sys.stderr.close()
        sys.exit(0)
