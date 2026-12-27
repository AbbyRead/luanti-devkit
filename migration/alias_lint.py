#!/usr/bin/env python3
"""Lint item aliases, from a /dump_registry file or (fallback) from source.

Dump mode (DUMP given) reads the runtime alias table, so aliases made by
loops and helpers are included. Reports:
  chains and cycles            alias whose target is itself an alias
  missing targets              final target is not a registered item
  old name still registered    alias shadowed by a real registration
  aliases to air / empty       destroys items held in inventories
  dropped names                alias whose old name or target a `dropped` entry names
  register_alias_force uses    git grep over mods/
Static mode (no DUMP) greps register_alias calls and checks literal
problems only. Loop-registered targets are NOT checked in that mode.
Both modes read mods/*/migrations.lua: static mode adds the manifest aliases
to the literal ones; dump mode reports how many dump aliases a manifest
manages. Manifests gated by `when_setting` are skipped unless --gates-on.

Markdown goes to stdout. Exit codes: 0 clean, 1 findings, 2 bad input.
"""

import argparse
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bake  # noqa: E402
import manifest  # noqa: E402
import devroot  # noqa: F401,E402
import paths  # noqa: E402

ITEM_KEYS = ("nodes", "craftitems", "tools", "other_items")
# Engine legacy aliases that map to the empty name on purpose.
BUILTIN_EMPTY = {"CraftItem", "MBOItem", "MaterialItem", "MaterialItem2", "MaterialItem3", "NodeItem", "ToolItem", "craft", "node", "tool"}

STR = r"""(?:"((?:[^"\\\n]|\\.)*)"|'((?:[^'\\\n]|\\.)*)')"""
ALIAS_LIT = re.compile(r"\b(?:core|minetest)\.register_alias\s*\(\s*" + STR + r"\s*,\s*" + STR + r"\s*\)")
ALIAS_ANY = re.compile(r"\b(?:core|minetest)\.register_alias\s*\(")
REG_LIT = re.compile(r"\b(?:core|minetest)\.register_(?:node|craftitem|tool|item)\s*\(\s*" + STR)
FORCE_RE = r"register_alias_force"
SKIP_PREFIX = "mods/migrate/tools/tests/"  # fixtures, not game code


def norm(name):
    return name[1:] if name.startswith(":") else name


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict) or not isinstance(data.get("aliases"), dict):
            raise ValueError("not a /dump_registry file (no 'aliases' table)")
    except (OSError, ValueError) as err:
        sys.exit("alias_lint: %s: %s" % (path, err))
    return data


def lua_files(root):
    for base, dirs, files in os.walk(os.path.join(root, "mods")):
        dirs[:] = [d for d in dirs if d != ".git"]
        for fn in sorted(files):
            if not fn.endswith(".lua"):
                continue
            path = os.path.join(base, fn)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            if not rel.startswith(SKIP_PREFIX):
                yield path


def grep_force(root):
    """Return [(path, lineno, text)] for register_alias_force in mods/."""
    out = []
    try:
        res = subprocess.run(
            ["git", "-C", root, "grep", "-n", "-E", FORCE_RE, "--", "mods"],
            capture_output=True, text=True, check=False,
        )
        if res.returncode in (0, 1) and not res.stderr:
            for line in res.stdout.splitlines():
                path, no, text = line.split(":", 2)
                out.append((path, int(no), text.strip()))
            return out, "git grep"
    except OSError:
        pass
    for path in lua_files(root):
        with open(path, encoding="utf-8", errors="replace") as f:
            for no, text in enumerate(f, 1):
                if re.search(FORCE_RE, text):
                    out.append((os.path.relpath(path, root).replace(os.sep, "/"), no, text.strip()))
    return out, "file scan (no git repo)"


def real_force_uses(hits):
    """Drop hits that are only in a Lua line comment."""
    keep = []
    for path, no, text in hits:
        if path.startswith(SKIP_PREFIX):
            continue
        code = text.split("--", 1)[0]
        if re.search(FORCE_RE, code):
            keep.append((path, no, text))
    return keep


def resolve(name, aliases):
    """Follow alias hops. Return (hops after name, final, looped)."""
    seen = [name]
    cur = aliases[name]
    while cur in aliases and cur not in seen:
        seen.append(cur)
        cur = aliases[cur]
    return seen[1:], cur, cur in seen


def find_cycles(aliases):
    cycles = {}
    for start in aliases:
        seen = []
        cur = start
        while cur in aliases and cur not in seen:
            seen.append(cur)
            cur = aliases[cur]
        if cur in seen:
            loop = seen[seen.index(cur):]
            i = loop.index(min(loop))
            loop = loop[i:] + loop[:i]
            cycles[tuple(loop)] = None
    return [list(c) for c in sorted(cycles)]


def check_graph(aliases):
    """Checks shared by both modes: chains, cycles, air/empty targets."""
    findings = {"chain": [], "cycle": [], "air": []}
    for loop in find_cycles(aliases):
        findings["cycle"].append("`%s`" % " -> ".join(loop + [loop[0]]))
    for name in sorted(aliases):
        if aliases[name] in aliases:
            hops, final, looped = resolve(name, aliases)
            if looped:
                continue
            path = " -> ".join([name] + hops + [final])
            findings["chain"].append("`%s` (point it at `%s`)" % (path, final))
        target = aliases[name]
        if target == "air":
            findings["air"].append("`%s` -> `air`" % name)
        elif target == "" and name not in BUILTIN_EMPTY:
            findings["air"].append("`%s` -> (empty name)" % name)
    return findings


def check_dropped(aliases, entries):
    """Aliases whose old name or target (any hop) is declared dropped."""
    dropped = manifest.dropped_names(entries)
    rows = []
    for name in sorted(aliases):
        if name in dropped:
            rows.append("`%s` -> `%s`: old name is dropped by %s" % (name, aliases[name], dropped[name].label))
            continue
        hops, final, _ = resolve(name, aliases)
        for hit in [aliases[name]] + hops + [final]:
            if hit in dropped:
                rows.append("`%s` -> `%s`: target `%s` is dropped by %s" % (name, aliases[name], hit, dropped[hit].label))
                break
    return rows


def check_dump(dump, entries=()):
    aliases = {k: v for k, v in dump["aliases"].items() if isinstance(v, str)}
    registered = set()
    for key in ITEM_KEYS:
        registered.update(dump.get(key, {}))
    findings = check_graph(aliases)
    findings["missing"] = []
    findings["shadowed"] = []
    findings["dropped"] = check_dropped(aliases, entries)
    for name in sorted(aliases):
        if name in registered:
            findings["shadowed"].append("`%s` -> `%s`" % (name, aliases[name]))
        if aliases[name] == "" or aliases[name] == "air":
            continue
        hops, final, looped = resolve(name, aliases)
        if looped or final == "" or final in registered:
            continue
        via = " (via %s)" % ", ".join("`%s`" % h for h in hops) if hops else ""
        findings["missing"].append("`%s` -> `%s`%s" % (name, final, via))
    managed = {n for e in entries if e.spec["mech"] == "alias" for n in e.froms()}
    findings["_managed"] = len(managed & set(aliases))
    findings["_declared_only"] = sorted(managed - set(aliases))
    return findings, len(aliases)


def scan_static(root):
    """Return (literal alias list, non-literal call sites, literal registrations)."""
    lits, dynamic, regs = [], [], {}
    for path in lua_files(root):
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
        # Blank out line comments so commented-out calls are ignored.
        text = re.sub(r"--[^\n]*", lambda m: " " * len(m.group(0)), text)
        line = lambda pos: text.count("\n", 0, pos) + 1  # noqa: E731
        literal_starts = set()
        for m in ALIAS_LIT.finditer(text):
            literal_starts.add(m.start())
            old = norm(m.group(1) if m.group(1) is not None else m.group(2))
            new = norm(m.group(3) if m.group(3) is not None else m.group(4))
            lits.append((old, new, "%s:%d" % (rel, line(m.start()))))
        for m in ALIAS_ANY.finditer(text):
            if m.start() not in literal_starts:
                dynamic.append("%s:%d" % (rel, line(m.start())))
        for m in REG_LIT.finditer(text):
            name = norm(m.group(1) if m.group(1) is not None else m.group(2))
            regs.setdefault(name, "%s:%d" % (rel, line(m.start())))
    return lits, dynamic, regs


def manifest_aliases(entries):
    """[(old, new, where)] for alias kinds in active manifest entries."""
    out = []
    for e in entries:
        if e.spec["mech"] == "alias":
            for old in e.froms():
                out.append((old, e.to(), e.where()))
    return out


def check_static(root, entries=()):
    lits, dynamic, regs = scan_static(root)
    lits = lits + manifest_aliases(entries)
    aliases, where, conflicts = {}, {}, []
    for old, new, loc in lits:
        if old in aliases and aliases[old] != new:
            conflicts.append("`%s`: `%s` (%s) vs `%s` (%s)" % (old, aliases[old], where[old], new, loc))
        aliases[old] = new
        where[old] = loc
    findings = check_graph(aliases)
    findings["conflict"] = conflicts
    findings["dropped"] = check_dropped(aliases, entries)
    findings["shadowed"] = ["`%s` -> `%s` (alias %s, registered %s)" % (n, aliases[n], where[n], regs[n]) for n in sorted(aliases) if n in regs]
    return findings, len(lits), dynamic


SECTIONS = [
    ("cycle", "Alias cycles", "The engine cannot resolve these."),
    ("chain", "Alias chains", "Alias target is itself an alias. Point the old name at the final target."),
    ("missing", "Alias targets that do not exist", "Final target is not a registered item."),
    ("shadowed", "Old name still registered", "The alias is ignored or shadowed while the real item exists."),
    ("air", "Aliases to air / empty name", "Items in inventories vanish. Nodes in the world turn to air. Confirm this is intended."),
    ("dropped", "Aliases that involve a dropped name", "A dropped name must not be an alias key or target. Remove the alias or the `dropped` entry."),
    ("conflict", "Conflicting aliases", "Same old name aliased to different targets (static mode)."),
]


def render(mode, count, findings, dynamic, force, force_how):
    out = ["# Alias lint", "", "Mode: %s. Aliases examined: %d." % (mode, count), ""]
    total = 0
    if "_managed" in findings:
        out.append("Managed by manifests: %d of %d (unmanaged: %d)." % (findings["_managed"], count, count - findings["_managed"]))
        gone = findings["_declared_only"]
        if gone:
            out.append("Manifest aliases not in this dump (gated off, or the dump is older): %d." % len(gone))
        out.append("")
    for key, title, hint in SECTIONS:
        rows = findings.get(key)
        if rows is None:
            continue
        out.append("## %s (%d)" % (title, len(rows)))
        out.append("")
        if rows:
            out.append(hint)
            out.append("")
            out.extend("- " + r for r in rows)
        else:
            out.append("None.")
        out.append("")
        total += len(rows)
    out.append("## register_alias_force uses (%d)" % len(force))
    out.append("")
    if force:
        out.append("Force-aliases rewrite names that are still registered (%s)." % force_how)
        out.append("")
        out.extend("- `%s:%d`: `%s`" % h for h in force)
    else:
        out.append("None (%s)." % force_how)
    out.append("")
    total += len(force)
    if dynamic is not None:
        out.append("## Not checked")
        out.append("")
        out.append(
            "Static mode checks literal `register_alias(\"a\", \"b\")` calls only. "
            "Loop-registered and helper-registered targets were NOT checked, and no "
            "alias target was checked for existence. Run `/dump_registry` and pass "
            "the JSON for the full lint."
        )
        out.append("")
        out.append("Alias calls with non-literal arguments (%d):" % len(dynamic))
        out.append("")
        out.extend("- `%s`" % d for d in dynamic)
        out.append("")
    out.append("Findings: %d." % total)
    out.append("")
    return "\n".join(out), total


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Lint aliases from a /dump_registry JSON (full) or from a grep of "
        "register_alias calls (static fallback, literal problems only). "
        "Markdown report on stdout; exit 1 on findings.",
        epilog="example: alias_lint.py util/migration/dumps/registry_48.json",
    )
    ap.add_argument("dump", nargs="?", help="registry_<label>.json; omit for static mode")
    ap.add_argument("--root", default=None, help="repo root holding mods/ (default: .)")
    manifest.add_manifest_args(ap)
    args = ap.parse_args(argv)
    args.root = paths.resolve_root(args.root)

    if not os.path.isdir(os.path.join(args.root, "mods")):
        sys.exit("alias_lint: no mods/ directory under %s (run from the repo root or use --root)" % args.root)

    entries = [] if args.no_manifests else bake.with_managed(args.root, manifest.active(manifest.find_manifests(args.root), args.gates_on))
    hits, force_how = grep_force(args.root)
    force = real_force_uses(hits)
    if args.dump:
        findings, count = check_dump(load(args.dump), entries)
        text, total = render("dump (%s)" % os.path.basename(args.dump), count, findings, None, force, force_how)
    else:
        findings, count, dynamic = check_static(args.root, entries)
        text, total = render("static (no dump)", count, findings, dynamic, force, force_how)
    sys.stdout.write(text)
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
