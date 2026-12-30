#!/usr/bin/env python3
"""Inventory migration compat code: LBMs, stub entities, join-time sweeps.

Reads one or more /dump_registry files and scans mods/**/*.lua. Dumps are
identified by `meta.label` (file name stem when absent), never `game_version`,
and ordered by version (1 < 2 < 2.1 < 10, HEAD last; see dumplib.py). The
order given is kept with --keep-order or when a label is not a version. The last
dump must be the version checked out in --game-repo. Lists:
  LBMs             name, targets, run_at_every_load, idempotent-looking
  stub entities    removed-on-activate stubs and legacy-namespace entities
  join sweeps      on_joinplayer handlers that rewrite inventories
  migrate section  the dump's `migrate` block (alias_owner, entries, dropped),
                   cross-checked against itself and the manifests
and flags the risky ones (see docs/migration/LINT.md). LBM renames, removals and re-adds are tracked
in every consecutive pair of dumps plus oldest -> newest. Entity properties come
from the dump when it carries them (newer dumps), else from source.
Markdown goes to stdout.

Manifests (mods/*/migrations.lua) are read too: LBMs named `migrate:...`
are versioned once-LBMs made by the API, so they replace the idempotence
guess; entities declared by a `swap` (expanded to `replace_entity` / `rename_entity`) are stubs whose
properties are known; `adopt` and every other entry are listed in their own
section (`dropped` entries show the reason and whether a dump still has the name).
Manifests gated by `when_setting` are skipped unless --gates-on.

Source analysis is a text scan, not a Lua parser. Registrations made with
computed names are listed as "not matched", never guessed.

Exit codes: 0 no flags, 1 flags raised, 2 bad input.
"""

import argparse
import difflib
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bake  # noqa: E402
import dumplib  # noqa: E402
import manifest  # noqa: E402
import devroot  # noqa: F401,E402
import paths  # noqa: E402

ITEM_KEYS = ("nodes", "craftitems", "tools", "other_items")
ENTITY_KEYS = ("entities", "pipeworks_entities")
# Same stub test as registry_diff.py.
STUB_CALLBACKS = {"on_activate", "on_deactivate", "on_step", "get_staticdata"}
QUIET_CALLBACKS = {"on_activate", "on_deactivate", "get_staticdata"}
SKIP_DIRS = {".git", "node_modules", "tests", "test", "spec", "lua_ls"}
# Renamed LBM = same mod, overlapping targets, name similarity at least this.
RENAME_RATIO = 0.5
PROPS = ("physical", "pointable", "is_visible")

STR = r"""(?:"((?:[^"\\\n]|\\.)*)"|'((?:[^'\\\n]|\\.)*)')"""
STR_FULL = re.compile(r"^\s*" + STR + r"\s*$")
STR_ANY = re.compile(STR)
NAME_LIT = re.compile(r"^:?[a-z0-9_]+:[a-z0-9_]+$")
IDENT = re.compile(r"^[A-Za-z_][\w.]*$")

# Negative: running twice gives a different result.
NEGATIVE = re.compile(
    r"\b(add_item|add_entity|item_drop|remove_item|random|PcgRandom)\b"
    r"|get_(?:int|float)\s*\([^()]*\)\s*[-+*/]"
)
# Absolute writes: running twice gives the same result.
WRITES = re.compile(
    r"\b(swap_node|set_node|remove_node|bulk_set_node|set_string|set_int|set_float|set_size|"
    r"set_list|set_lists|set_stack|set_name|set_param2|from_table)\b|[:.]remove\s*\(\s*\)"
)
INV_READ = re.compile(r"\b(get_lists?|get_stack|contains_item)\b")
INV_WRITE = re.compile(r"\b(set_stack|set_lists?|add_item|remove_item)\b")
META_MIGRATE = re.compile(r"(?i)\b\w*(legacy|migrat)\w*\b")
GUARD = re.compile(r"\b(get_objects_inside_radius|get_objects_in_area|get_luaentity)\b|remove_\w*entit\w*|[:.]remove\s*\(\s*\)")
DEPTH_TOK = re.compile(r"\b(?:function|if|do|repeat|end|until)\b|[:.]remove\s*\(\s*\)")
CALL_NAME = re.compile(r"(?<![\w.:])([A-Za-z_][\w.]*)\s*\(")
LUA_WORDS = {"if", "function", "and", "or", "not", "return", "for", "while", "elseif", "until", "in"}

OPENERS = {"function", "if", "do", "repeat"}
CLOSERS = {"end", "until"}
BR = re.compile(r"[(){}\[\]]")
BLK = re.compile(r"\b(?:function|if|do|repeat|end|until)\b")
SCAN = re.compile(r"[(){}\[\],;]|\b(?:function|if|do|repeat|end|until)\b")
FIELD = re.compile(r"\s*([A-Za-z_]\w*)\s*=(?!=)")
LONG_OPEN = re.compile(r"--\[(=*)\[|--[^\n]*|\[(=*)\[|\"|'")


# ---------------------------------------------------------------- Lua text

def mask_lua(text):
    """Return text of equal length with comments blanked and string bodies as '_'."""
    out = list(text)
    n = len(text)

    def fill(a, b, ch):
        for k in range(a, b):
            if out[k] != "\n":
                out[k] = ch

    i = 0
    while i < n:
        m = LONG_OPEN.search(text, i)
        if not m:
            break
        tok = m.group()
        if m.group(1) is not None:
            close = "]" + m.group(1) + "]"
            end = text.find(close, m.end())
            end = n if end < 0 else end + len(close)
            fill(m.start(), end, " ")
            i = end
        elif tok.startswith("--"):
            fill(m.start(), m.end(), " ")
            i = m.end()
        elif m.group(2) is not None:
            close = "]" + m.group(2) + "]"
            end = text.find(close, m.end())
            end = n if end < 0 else end
            fill(m.end(), end, "_")
            i = min(n, end + len(close))
        else:
            j = m.end()
            while j < n and text[j] != tok and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            j = min(j, n)
            fill(m.end(), j, "_")
            i = j + 1
    return "".join(out)


def match_bracket(m, i):
    depth = 0
    for t in BR.finditer(m, i):
        if t.group() in "({[":
            depth += 1
        else:
            depth -= 1
            if depth == 0:
                return t.start()
    return -1


def split_top(m, a, b):
    """Spans of top-level comma/semicolon separated items in m[a:b]."""
    spans, depth, start = [], 0, a
    for t in SCAN.finditer(m, a, b):
        s = t.group()
        if s in ("(", "{", "[") or s in OPENERS:
            depth += 1
        elif s in (")", "}", "]") or s in CLOSERS:
            depth -= 1
        elif depth == 0:
            spans.append((start, t.start()))
            start = t.end()
    spans.append((start, b))
    return [(x, y) for x, y in spans if m[x:y].strip()]


def function_end(m, start):
    depth = 0
    for t in BLK.finditer(m, start):
        if t.group() in OPENERS:
            depth += 1
        else:
            depth -= 1
            if depth == 0:
                return t.end()
    return len(m)


def strip_span(m, a, b):
    while a < b and m[a].isspace():
        a += 1
    while b > a and m[b - 1].isspace():
        b -= 1
    return a, b


def line_of(text, idx):
    return text.count("\n", 0, idx) + 1


class Source:
    """One Lua file: original text plus masked view (same offsets)."""

    def __init__(self, rel, text):
        self.rel = rel
        self.text = text
        self.m = mask_lua(text)

    def where(self, idx):
        return "%s:%d" % (self.rel, line_of(self.text, idx))

    def literal(self, a, b):
        """String literal for the span, or a local string constant it names, else None."""
        a, b = strip_span(self.m, a, b)
        hit = STR_FULL.match(self.text[a:b])
        if hit:
            return hit.group(1) if hit.group(1) is not None else hit.group(2)
        word = self.m[a:b]
        if re.match(r"^[A-Za-z_]\w*$", word):
            loc = re.search(r"\blocal\s+" + word + r"\s*=\s*" + STR + r"(?=[ \t]*(?:\n|;|--|$))", self.text)
            if loc:
                return loc.group(1) if loc.group(1) is not None else loc.group(2)
        return None

    def find_function(self, name, not_inside=None):
        """Start offset of the `function` keyword that defines `name`, or None."""
        esc = re.escape(name)
        for pat in (r"\bfunction\s+" + esc + r"\s*\(", r"\b" + esc + r"\s*=\s*function\b"):
            for hit in re.finditer(pat, self.m):
                start = self.m.index("function", hit.start())
                if not_inside and not_inside[0] <= start < not_inside[1]:
                    continue
                return start
        return None

    def function_span(self, a, b):
        """Span of the function a value span denotes (inline or by name), else None."""
        a, b = strip_span(self.m, a, b)
        if self.m.startswith("function", a):
            return a, function_end(self.m, a)
        word = self.m[a:b]
        if IDENT.match(word):
            start = self.find_function(word)
            if start is not None:
                return start, function_end(self.m, start)
        return None

    def table_span(self, a, b):
        """Inner span of a table literal (inline, or via X / table.copy(X) naming a local)."""
        a, b = strip_span(self.m, a, b)
        expr = self.m[a:b]
        if expr.startswith("{"):
            end = match_bracket(self.m, a)
            return (a + 1, end) if end > 0 else None
        hit = re.match(r"^table\.copy\s*\(\s*([A-Za-z_]\w*)\s*\)$", expr)
        word = hit.group(1) if hit else expr
        if re.match(r"^[A-Za-z_]\w*$", word):
            d = re.search(r"\b" + word + r"\s*=\s*\{", self.m)
            if d:
                end = match_bracket(self.m, d.end() - 1)
                return (d.end(), end) if end > 0 else None
        return None

    def fields(self, span):
        out = {}
        for x, y in split_top(self.m, span[0], span[1]):
            k = FIELD.match(self.m, x, y)
            if k:
                out[k.group(1)] = (k.end(), y)
        return out

    def calls(self, func):
        """Yield (open_idx, arg_spans) for each call of `func`, skipping definitions."""
        for hit in re.finditer(r"\b" + func + r"\s*\(", self.m):
            head = self.m[max(0, self.text.rfind("\n", 0, hit.start())):hit.start()]
            if re.search(r"\bfunction\s+[\w.:]*$", head):
                continue
            op = hit.end() - 1
            cl = match_bracket(self.m, op)
            if cl < 0:
                continue
            yield hit.start(), split_top(self.m, op + 1, cl)


def removes_unconditionally(m, a, b):
    """True when a :remove() call sits at the top block level of the function in m[a:b]."""
    depth = 0
    for t in DEPTH_TOK.finditer(m, a, b):
        word = t.group()
        if word in OPENERS:
            depth += 1
        elif word in CLOSERS:
            depth -= 1
        elif depth == 1:
            return True
    return False


def analyze(src, a, b):
    """Idempotence guess for the code span plus helpers it calls. Return (verdict, evidence)."""
    body = src.m[a:b]
    helpers = []
    for name in dict.fromkeys(CALL_NAME.findall(body)):
        if name in LUA_WORDS:
            continue
        start = src.find_function(name, not_inside=(a, b))
        if start is not None:
            helpers.append((name, start, function_end(src.m, start)))
    extra = "".join(src.m[s:e] for _, s, e in helpers)
    code = body + "\n" + extra
    neg = sorted(set(m.group(0).split("(")[0].strip() for m in NEGATIVE.finditer(code)))
    wr = sorted(set(m.group(0).strip(":.( )") for m in WRITES.finditer(code)))
    via = " via " + ",".join(h[0] for h in helpers) if helpers else ""
    if neg == ["add_entity"] and GUARD.search(code):
        return "unclear", "spawns an entity but looks up or removes existing ones first, check%s" % via, code
    if neg:
        return "no", "not repeatable: %s%s" % (", ".join(neg[:3]), via), code
    if wr:
        return "yes", "absolute writes: %s%s" % (", ".join(wr[:3]), via), code
    return "unclear", "no writes seen%s" % via, code


def prop_value(src, fields, key):
    """'true', 'false', 'expr' or None for a property field."""
    if key not in fields:
        return None
    a, b = strip_span(src.m, *fields[key])
    word = src.m[a:b]
    return word if word in ("true", "false") else "expr"


# ----------------------------------------------------------------- scanning

def lua_file_list(game_repo):
    """Return (list of repo-relative paths under mods/, how)."""
    try:
        res = subprocess.run(
            ["git", "-C", game_repo, "ls-files", "-z", "--", "mods"],
            capture_output=True, text=True, check=False,
        )
        if res.returncode == 0 and res.stdout and not res.stderr:
            return [p for p in res.stdout.split("\0") if p.endswith(".lua") and "/migrate/tools/" not in p], "git ls-files"
    except OSError:
        pass
    out = []
    base_dir = os.path.join(game_repo, "mods")
    for base, dirs, files in os.walk(base_dir):
        dirs[:] = sorted(d for d in dirs if d != ".git" and not (d == "tools" and os.path.basename(base) == "migrate"))
        for fn in sorted(files):
            if fn.endswith(".lua"):
                out.append(os.path.relpath(os.path.join(base, fn), game_repo).replace(os.sep, "/"))
    return out, "file scan (no git repo)"


def load_sources(game_repo, skip_dirs):
    paths, how = lua_file_list(game_repo)
    srcs = []
    for rel in paths:
        if any(part in skip_dirs for part in rel.split("/")[:-1]):
            continue
        try:
            with open(os.path.join(game_repo, rel), encoding="utf-8", errors="replace") as f:
                srcs.append(Source(rel, f.read()))
        except OSError:
            continue
    return srcs, how


def scan_lbms(srcs):
    found = []
    for src in srcs:
        for idx, args in src.calls("register_lbm"):
            rec = {"file": src.rel, "where": src.where(idx), "name": None, "targets": None,
                   "every": None, "verdict": "unknown", "evidence": "def not a literal table"}
            tbl = src.table_span(*args[0]) if args else None
            if tbl:
                f = src.fields(tbl)
                if "name" in f:
                    rec["name"] = src.literal(*f["name"])
                if "nodenames" in f:
                    a, b = f["nodenames"]
                    rec["targets"] = [x or y for x, y in STR_ANY.findall(src.text[a:b])]
                if "run_at_every_load" in f:
                    a, b = strip_span(src.m, *f["run_at_every_load"])
                    word = src.m[a:b]
                    rec["every"] = {"true": True, "false": False}.get(word)
                else:
                    rec["every"] = False
                span = src.function_span(*f["action"]) if "action" in f else None
                if span:
                    rec["verdict"], rec["evidence"], _ = analyze(src, *span)
                else:
                    rec["evidence"] = "action not found in this file"
            found.append(rec)
    return found


def scan_entities(srcs):
    found = []
    for src in srcs:
        for idx, args in src.calls("register_entity"):
            name = src.literal(*args[0]) if args else None
            rec = {"file": src.rel, "where": src.where(idx), "name": name.lstrip(":") if name else None,
                   "colon": bool(name and name.startswith(":")), "props": None, "removes": None}
            tbl = src.table_span(*args[1]) if len(args) > 1 else None
            if tbl:
                f = src.fields(tbl)
                ip = src.table_span(*f["initial_properties"]) if "initial_properties" in f else None
                inner = src.fields(ip) if ip else {}
                rec["props"] = {}
                for key in PROPS:
                    val = prop_value(src, inner, key)
                    rec["props"][key] = val if val is not None else prop_value(src, f, key)
                span = src.function_span(*f["on_activate"]) if "on_activate" in f else None
                if span:
                    rec["removes"] = removes_unconditionally(src.m, *span)
                rec["callbacks"] = sorted(
                    k for k, (a, b) in f.items() if src.m.startswith("function", strip_span(src.m, a, b)[0])
                )
            found.append(rec)
    return found


def scan_joins(srcs):
    sweeps, other = [], 0
    for src in srcs:
        for idx, args in src.calls("register_on_joinplayer"):
            span = src.function_span(*args[0]) if args else None
            if not span:
                other += 1
                continue
            verdict, evidence, code = analyze(src, *span)
            handler = src.m[span[0]:span[1]]
            expanded = code
            kind = None
            if (
                "get_inventory" in handler or "get_inventory" in expanded
            ) and INV_WRITE.search(expanded) and INV_READ.search(expanded) \
                    and "create_detached_inventory" not in expanded:
                kind = "inventory sweep"
            elif META_MIGRATE.search(expanded) and "get_meta" in expanded:
                kind = "player meta migration (looks like)"
            if not kind:
                other += 1
                continue
            names = []
            for x, y in STR_ANY.findall(src.text[span[0]:span[1]]):
                lit = x or y
                if NAME_LIT.match(lit) and lit not in names:
                    names.append(lit)
            sweeps.append({"kind": kind, "where": src.where(idx), "names": names,
                           "verdict": verdict, "evidence": evidence})
    return sweeps, other


# --------------------------------------------------------------------- dumps

def die(msg):
    sys.stderr.write("compat_inventory: %s\n" % msg)
    sys.exit(2)


def check_dump(data):
    if "nodes" not in data or not isinstance(data.get("lbms"), list):
        raise ValueError("not a /dump_registry file (need 'nodes' and 'lbms')")


def load_dumps(paths, keep_order, game_repo=None):
    """Load and order dumps by label. Each gets `_label` (also `_short`). Returns (dumps, why order was kept)."""
    try:
        dumps, why = dumplib.load_ordered(paths, keep_order, check_dump, game_repo)
    except dumplib.DumpError as err:
        die(str(err))
    for d in dumps:
        d["_short"] = d["_label"]
    return dumps, why


def dump_entities(dump):
    out = {}
    for key in ENTITY_KEYS:
        out.update(dump.get(key, {}))
    return out


def target_hits(pat, nodes):
    if pat.startswith("group:"):
        want = pat[6:].split(",")
        return any(all((d.get("groups") or {}).get(g, 0) for g in want) for d in nodes.values())
    return pat in nodes


def lbm_map(dump):
    return {l["name"]: l for l in dump.get("lbms", []) if l.get("name")}


def lbm_pairs(n):
    """Index pairs to compare: every consecutive pair, then oldest -> newest (when that is a different pair)."""
    return [(i, i + 1) for i in range(n - 1)] + ([(0, n - 1)] if n >= 3 else [])


def once_legacy(dumps):
    """{once-LBM of the newest dump: labels of older dumps that lack it while one of its targets exists}."""
    out = {}
    for name, lbm in lbm_map(dumps[-1]).items():
        if lbm.get("run_at_every_load"):
            continue
        targets = lbm.get("nodenames", [])
        labels = [d["_label"] for d in dumps[:-1]
                  if name not in lbm_map(d) and any(target_hits(t, d.get("nodes", {})) for t in targets)]
        if labels:
            out[name] = labels
    return out


def readded_lbms(dumps):
    """Return {name: (dump it was missing in, dump it is back in)} over consecutive pairs.

    A name registered, absent from the next dump and registered again later has
    lost its stored run time, so a once-LBM runs again on every block.
    """
    maps = [lbm_map(d) for d in dumps]
    out = {}
    for i in range(1, len(dumps) - 1):
        for name in maps[i + 1]:
            if name not in maps[i] and any(name in m for m in maps[:i]):
                out.setdefault(name, (dumps[i]["_label"], dumps[i + 1]["_label"]))
    return out


def compare_lbms(dumps):
    """Return (renames [dict], removed [dict]) over every consecutive pair and oldest -> newest.

    A pair that repeats a finding of an earlier pair adds its span to that row. In the
    oldest -> newest pair, an LBM already reported as renamed or removed by a consecutive
    pair is not reported again as removed. Needs the oldest dump to be the first one.
    """
    n = len(dumps)
    renames, removed = [], []
    rename_rows, removed_rows = {}, {}
    handled = set()
    for i, j in lbm_pairs(n):
        a, b = dumps[i], dumps[j]
        ends = n >= 3 and (i, j) == (0, n - 1)
        span = "%s -> %s" % (a["_label"], b["_label"])
        la, lb = lbm_map(a), lbm_map(b)
        nodes_a = a.get("nodes", {})
        gone = {name: l for name, l in la.items() if name not in lb}
        cands = []
        for name, lbm in lb.items():
            if name in la or lbm.get("run_at_every_load"):
                continue
            targets = lbm.get("nodenames", [])
            for old, ol in gone.items():
                if ol.get("modname") != lbm.get("modname") or not set(ol.get("nodenames", [])) & set(targets):
                    continue
                ratio = difflib.SequenceMatcher(None, old.split(":")[-1], name.split(":")[-1]).ratio()
                if ratio >= RENAME_RATIO:
                    cands.append((ratio, old, name, sorted(ol.get("nodenames", [])) == sorted(targets)))
        taken, used = set(), set()
        for ratio, old, name, same in sorted(cands, reverse=True):
            if old in taken or name in used:
                continue
            taken.add(old)
            used.add(name)
            row = rename_rows.get((old, name))
            if row:
                row["spans"].append(span)
            else:
                row = {"old": old, "new": name, "exact": same, "spans": [span]}
                rename_rows[(old, name)] = row
                renames.append(row)
        for old, ol in gone.items():
            if old in taken or (ends and old in handled):
                continue
            row = removed_rows.get(old)
            if row:
                row["spans"].append(span)
            else:
                row = {"name": old, "spans": [span], "targets": ol.get("nodenames", [])}
                removed_rows[old] = row
                removed.append(row)
        if not ends:
            handled |= set(gone)
    # A name that a later pair pairs with a successor (oldest -> newest can see a rename that no
    # consecutive pair does) is a rename, not a loss.
    renamed_old = {r["old"] for r in renames}
    removed = [r for r in removed if r["name"] not in renamed_old]
    for row in renames + removed:
        row["span"] = "; ".join(row["spans"])
    return renames, removed


# ------------------------------------------------------------------- report

def cell(s):
    return str(s).replace("|", "\\|").replace("\n", " ")


def table(head, rows):
    out = ["| " + " | ".join(head) + " |", "| " + " | ".join("---" for _ in head) + " |"]
    out += ["| " + " | ".join(cell(c) for c in r) + " |" for r in rows]
    return out


def short_list(items, limit=4):
    text = ", ".join(items[:limit])
    return text + (" (+%d more)" % (len(items) - limit) if len(items) > limit else "")


def dump_aliases(dump):
    return dump.get("aliases") or {}


def migrate_checks(dump, manifests, entries, gates_on):
    """Summarize and cross-check the dump's `migrate` section.

    Returns (summary lines, check rows [(check, result)], flags). `manifests` is every manifest
    found under --game-repo (or None with --no-manifests). A manifest counts as active in the dump
    when it has no gate or the dump's own `gates` list says the gate was on; a dump without a
    `gates` list falls back to --gates-on.
    """
    migrate = dump.get("migrate")
    if not isinstance(migrate, dict):
        return ["The last dump has no `migrate` section (older dump)."], [], []
    if not migrate.get("present"):
        return ["The last dump says migrate was not loaded (`migrate.present` is false)."], [], []
    d_entries = [e for e in migrate.get("entries") or [] if isinstance(e, dict)]
    labels = {e.get("label") for e in d_entries}
    kinds = {}
    for e in d_entries:
        kinds[e.get("kind", "?")] = kinds.get(e.get("kind", "?"), 0) + 1
    d_dropped = [r for r in migrate.get("dropped") or [] if isinstance(r, dict)]
    owners = migrate.get("alias_owner") or {}
    aliases = dump_aliases(dump)
    managed = {k: v for k, v in owners.items() if v != "unmanaged"}
    counts = migrate.get("counts") or {}
    gates = [g for g in migrate.get("gates") or [] if isinstance(g, dict)]
    summary = [
        "Dump `migrate` section (%s): %d entries (%s), %d dropped names, %d of %d aliases owned by a manifest or "
        "code entry, %d error(s), %d warning(s); %d gated manifest(s), %d on." % (
            dump["_label"], len(d_entries), ", ".join("%s %d" % kv for kv in sorted(kinds.items())) or "none",
            len(d_dropped), len(managed), len(owners), counts.get("errors", 0), counts.get("warnings", 0),
            len(gates), sum(1 for g in gates if g.get("on"))),
    ]
    rows, flags = [], []

    def check(name, bad, ok_text, bad_text, flag):
        rows.append([name, bad_text if bad else ok_text])
        if bad:
            flags.append("%s (%s)" % (flag, bad_text))

    errs = counts.get("errors", 0)
    check("migrate errors", errs > 0, "0", "%d error(s) reported by the game at load" % errs, "MIGRATE-ERRORS")
    check("counts.entries", counts.get("entries") is not None and counts.get("entries") != len(d_entries),
          "matches the entries list (%d)" % len(d_entries),
          "counts.entries %s but %d listed" % (counts.get("entries"), len(d_entries)), "MIGRATE-COUNT")
    # A baked mod owns its aliases, and the live manifests it replaces register nothing.
    baked = bool(migrate.get("baked"))
    skips = baked and not d_entries
    unknown = sorted(set(managed.values()) - labels - ({"baked"} if baked else set()))
    check("alias_owner -> entries", bool(unknown), "every owner is a listed entry",
          "owner without entry: %s" % short_list(unknown), "ALIAS-OWNER-UNKNOWN-ENTRY")
    no_owner = sorted(set(aliases) - set(owners))
    check("aliases with an owner", bool(no_owner), "all %d aliases have an alias_owner row" % len(aliases),
          "%d alias(es) without alias_owner: %s" % (len(no_owner), short_list(no_owner)), "ALIAS-OWNER-MISSING")
    stale = sorted(set(owners) - set(aliases))
    check("alias_owner keys", bool(stale), "all are aliases of the dump",
          "%d owner row(s) for a name that is not an alias: %s" % (len(stale), short_list(stale)), "ALIAS-OWNER-STALE")
    live = set()
    for key in ITEM_KEYS + ENTITY_KEYS:
        live |= set(dump.get(key) or {})
    d_names = sorted(r.get("name") for r in d_dropped if r.get("name") in live or r.get("name") in aliases)
    check("dropped names", bool(d_names), "none is registered or aliased in the dump",
          "still registered or aliased: %s" % short_list(d_names), "DROPPED-STILL-PRESENT")
    if manifests is None:
        rows.append(["manifest cross-check", "skipped (--no-manifests)"])
        return summary, rows, flags
    gate_on = {g.get("mod") for g in gates if g.get("on")}
    expected = []
    for m in manifests:
        if not m.gate or (m.mod in gate_on if gates else gates_on):
            expected += m.entries
    exp_labels = {e.label for e in expected}
    all_labels = {e.label for m in manifests for e in m.entries}
    missing = sorted(exp_labels - labels)
    if skips:
        rows.append(["manifest entries in dump", "not compared (baked mod: live manifests skip)"])
    else:
        check("manifest entries in dump", bool(missing), "all %d active manifest entries are in the dump" % len(exp_labels),
              "in the repo's manifests but not in the dump (stale dump?): %s" % short_list(missing), "MIGRATE-ENTRY-MISSING")
    extra = sorted(e.get("label") for e in d_entries
                   if e.get("label") not in all_labels and str(e.get("source", "")).endswith("migrations.lua"))
    check("dump entries in manifests", bool(extra), "every manifest-sourced dump entry is in the repo's manifests",
          "in the dump but not in the repo's manifests: %s" % short_list(extra), "MIGRATE-ENTRY-UNKNOWN")
    if skips:
        rows.append(["dropped names vs manifests", "not compared (baked mod: live manifests skip)"])
        return summary, rows, flags
    want = {n for e in expected for n in e.dropped()}
    have = {r.get("name") for r in d_dropped}
    diff = sorted(want ^ have)
    check("dropped names vs manifests", bool(diff), "the same %d names" % len(want),
          "differ: %s" % short_list(["%s (%s)" % (n, "manifest only" if n in want else "dump only") for n in diff]),
          "MIGRATE-DROPPED-MISMATCH")
    return summary, rows, flags


def lbm_rows(dumps, lbm_src, args):
    adopt_lbms = manifest.adopted_names(args.entries, "lbm")
    last = dumps[-1] if dumps else None
    once = once_legacy(dumps) if len(dumps) > 1 else {}
    renames, removed = compare_lbms(dumps) if len(dumps) > 1 else ([], [])
    readded = readded_lbms(dumps)
    new_names = {r["new"]: r for r in renames}
    by_name = {}
    for rec in lbm_src:
        if rec["name"]:
            by_name.setdefault(rec["name"], rec)
    if last:
        entries = [(l["name"], l.get("modname", "?"), l.get("nodenames", []), l.get("run_at_every_load", False))
                   for l in last.get("lbms", []) if l.get("name")]
    else:
        entries = [(r["name"], r["file"].split("/")[1], r["targets"] or ["(not literal)"], bool(r["every"]))
                   for r in lbm_src if r["name"]]
    nodes = last.get("nodes", {}) if last else {}
    aliases = last.get("aliases", {}) if last else {}
    rows = []
    for name, mod, targets, every in sorted(entries):
        src = by_name.get(name)
        flags = []
        if not every:
            if len(dumps) < 2:
                flags.append("ONCE?")
            elif name in once:
                flags.append("ONCE-LEGACY (targets existed in %s)" % short_list(once[name], 5))
        if name in readded:
            flags.append("READDED (missing in %s, back in %s: runs again on every block)" % readded[name])
        if name in new_names:
            r = new_names[name]
            flags.append("RENAMED from %s%s" % (r["old"], "" if r["exact"] else " (targets overlap)"))
        verdict = src["verdict"] if src else "unknown"
        managed = name.startswith("migrate:")
        adopted = adopt_lbms.get(name)
        if managed:
            verdict = "yes"
        if every and verdict == "no":
            flags.append("EVERYLOAD-NONIDEM")
        if last:
            for t in targets:
                if t.startswith("group:") or t in nodes or t == "(not literal)":
                    if t.startswith("group:") and not target_hits(t, nodes):
                        flags.append("TARGET-UNREGISTERED %s (matches nothing)" % t)
                    continue
                flags.append("TARGET-UNREGISTERED %s (%s)" % (t, "aliased" if t in aliases else "missing"))
        if managed:
            idem = "yes (migrate versioned LBM, runs once per block)"
        else:
            idem = verdict + (" (%s)" % src["evidence"] if src else " (no literal register_lbm)")
        if adopted:
            idem += "; adopted by %s" % adopted.label
        rows.append({
            "cells": [name, mod, short_list(targets), "true" if every else "false", idem,
                      src["where"] if src else "-", "; ".join(flags) or "-"],
            "flags": flags,
        })
    return rows, renames, removed, readded


def entity_rows(dumps, ent_src, strict_physical, decl=None):
    decl = decl or {}
    last = dumps[-1] if dumps else None
    src_by = {}
    for rec in ent_src:
        if rec["name"]:
            src_by.setdefault(rec["name"], rec)
    if last:
        cur = dump_entities(last)
    else:
        cur = {n: {"callbacks": r.get("callbacks", []), "modname": "?"} for n, r in src_by.items()}
    earlier = [dump_entities(d) for d in dumps[:-1]]
    rows = []
    for name, ent in sorted(cur.items()):
        cbs = set(ent.get("callbacks", []))
        src = src_by.get(name)
        how = []
        stubby = False
        if cbs <= STUB_CALLBACKS and any(
            name in e and not set(e[name].get("callbacks", [])) <= STUB_CALLBACKS for e in earlier
        ):
            how.append("callbacks shrank between dumps")
            stubby = True
        if src and src["removes"]:
            how.append("on_activate removes the object at top level")
            stubby = True
        managed = decl.get(name)
        if managed is not None:
            how.append("declared by %s (%s)" % (managed.label, managed.kind))
            stubby = True
        mod = ent.get("modname", "?")
        prefix = name.split(":")[0]
        foreign = (last is not None and mod not in ("?", "builtin", "*builtin*") and prefix != mod) or bool(src and src["colon"])
        if foreign and managed is None:
            how.append("registered in another mod's namespace (%s)" % (("by " + mod) if mod != "?" else "leading ':'"))
        if not how and not src and cbs and cbs <= QUIET_CALLBACKS:
            how.append("only %s (no source found, possible stub)" % ",".join(sorted(cbs)))
            stubby = True
        if not how:
            continue
        is_stub = stubby
        flags = []
        if foreign and not is_stub:
            flags.append("FULL-COPY (legacy name carries a full entity, not a stub)")
        props = None
        origin = ""
        if is_stub:
            props = src["props"] if src else None
            if managed is not None and managed.spec["mech"] == "stub":
                props = {k: "false" for k in PROPS}  # fixed by migrate register.lua
            # Newer dumps hold the registered values, engine defaults included.
            from_dump = {k: "true" if ent[k] else "false" for k in PROPS if isinstance(ent.get(k), bool)}
            if from_dump:
                props = dict(props) if props else {k: None for k in PROPS}
                props.update(from_dump)
                origin = "dump" if len(from_dump) == len(PROPS) else "dump+source"
            if props is None:
                flags.append("PROPS-UNKNOWN (no literal register_entity)")
            else:
                for key in PROPS:
                    val = props.get(key)
                    if key == "physical" and val is None and not strict_physical:
                        continue
                    if val is None:
                        flags.append("%s!=false (unset, engine default %s)" % (key, "false" if key == "physical" else "true"))
                    elif val == "true":
                        flags.append("%s!=false (true)" % key)
                    elif val == "expr":
                        flags.append("%s!=false (not a literal, check)" % key)
        pshow = "-" if props is None else " ".join("%s=%s" % (k, props[k] if props[k] else "unset") for k in PROPS)
        if origin and props is not None:
            pshow += " (%s)" % origin
        kind = "stub" if is_stub else "legacy-namespace entity"
        rows.append({
            "cells": [name, kind, "; ".join(how), ",".join(sorted(cbs)) or "-", pshow,
                      src["where"] if src else "-", "; ".join(flags) or "-"],
            "flags": flags,
        })
    return rows


def render(args, dumps, how, nfiles, lbm_src, ent_src, sweeps, other_joins):
    lrows, renames, removed, readded = lbm_rows(dumps, lbm_src, args)
    stub_decl = {n: e for n, e in manifest.declared_entities(args.entries).items() if e.spec["mech"] == "stub"}
    erows = entity_rows(dumps, ent_src, args.strict_physical, stub_decl)
    flagged_l = sum(1 for r in lrows if r["flags"])
    flagged_e = sum(1 for r in erows if r["flags"])
    flagged_s = sum(1 for s in sweeps if s["verdict"] == "no")
    m_summary, m_rows, m_flags = migrate_checks(dumps[-1], args.manifests, args.entries, args.gates_on) if dumps else (
        ["No dump given: the `migrate` section is not checked."], [], [])
    total = flagged_l + flagged_e + flagged_s + len(m_flags)
    out = ["# Compat inventory", ""]
    if dumps:
        out.append("Dumps (oldest first, last = current): " + ", ".join(d["_label"] for d in dumps) + ".")
        if args.order_note:
            out.append("Dump order kept as given (%s)." % args.order_note)
    else:
        out.append("Dumps: none. Source-only mode: no dump flags, targets and callbacks come from source.")
    out.append("Source: %d Lua files under mods/ (%s); skipped directories named %s." % (
        nfiles, how, ", ".join(sorted(args.skip))))
    every = sum(1 for r in lrows if r["cells"][3] == "true")
    out.append("Summary: LBMs %d (every load %d, once %d), flagged %d | stub/legacy entities %d, flagged %d | "
               "join sweeps %d, not repeatable %d | LBM renames %d, LBMs removed %d, LBMs re-added %d | migrate checks flagged %d" % (
                   len(lrows), every, len(lrows) - every, flagged_l, len(erows), flagged_e,
                   len(sweeps), flagged_s, len(renames), len(removed), len(readded), len(m_flags)))
    out.append("")

    out.append("## LBMs")
    out.append("")
    if lrows:
        out += table(["Name", "Mod", "Targets", "Every load", "Idempotent-looking", "Source", "Flags"],
                     [r["cells"] for r in lrows])
    else:
        out.append("None found.")
    out.append("")

    out.append("## LBM names that changed between dumps")
    out.append("")
    if len(dumps) < 2:
        out.append("Needs two or more dumps; only %d given." % len(dumps))
    elif not renames and not removed and not readded:
        out.append("No renamed, removed or re-added LBMs.")
    else:
        if renames:
            out.append("A renamed once-LBM runs again on every block that already ran the old one. "
                       "Pairs share a mod and at least one target and have similar names.")
            out.append("")
            out += table(["Old name", "New name", "Match", "Dumps"],
                         [[r["old"], r["new"], "same targets" if r["exact"] else "targets overlap", r["span"]]
                          for r in renames])
            out.append("")
        if removed:
            out.append("Removed with no matching new LBM (old blocks lose that conversion; check it is not needed):")
            out.append("")
            out += table(["Name", "Targets", "Dumps"],
                         [[r["name"], ", ".join(r["targets"]), r["span"]] for r in removed])
            out.append("")
        if readded:
            out.append("Removed in one dump and registered again under the same name later. Removing an LBM clears "
                       "its stored run time, so it runs again on every block (use a new name for a deliberate re-run):")
            out.append("")
            out += table(["Name", "Missing in", "Back in"], [[n, g, b] for n, (g, b) in sorted(readded.items())])
    out.append("")

    out.append("## Stub and legacy-namespace entities")
    out.append("")
    if erows:
        out += table(["Name", "Kind", "Detected by", "Callbacks", "Properties", "Source", "Flags"],
                     [r["cells"] for r in erows])
    else:
        out.append("None found.")
    out.append("")

    out.append("## on_joinplayer sweeps")
    out.append("")
    if sweeps:
        out += table(["Kind", "Where", "Names touched", "Idempotent-looking"],
                     [[s["kind"], s["where"],
                       ", ".join(s["names"][:4]) + (" +%d" % (len(s["names"]) - 4) if len(s["names"]) > 4 else "") or "-",
                       "%s (%s)" % (s["verdict"], s["evidence"])] for s in sweeps])
    else:
        out.append("None found.")
    out.append("")
    out.append("%d other on_joinplayer handlers are not sweeps and are not listed." % other_joins)
    out.append("")

    out.append("## Dump migrate section")
    out.append("")
    out += m_summary
    if m_rows:
        out.append("")
        out += table(["Check", "Result"], m_rows)
    if m_flags:
        out.append("")
        out += ["- FLAG " + f for f in m_flags]
    out.append("")

    out.append("## Manifest declarations")
    out.append("")
    if args.entries:
        dump_l_names = {l.get("name") for l in (dumps[-1].get("lbms", []) if dumps else [])}
        dump_e_names = set(dump_entities(dumps[-1])) if dumps else set()
        rows = []
        for e in args.entries:
            if e.kind == "dropped":
                names = e.dropped()
                if dumps:
                    items, ents = manifest.dump_names(dumps[-1])
                    live = items | ents | set(dumps[-1].get("aliases", {}))
                    seen = "still in dump" if any(n in live for n in names) else "absent"
                else:
                    seen = "no dump"
                rows.append([e.label, e.kind, short_list(names), cell(e.get("reason", "").strip() or "(no reason)"), seen, e.where()])
            elif e.kind in ("replace_entity", "rename_entity", "adopt", "convert_item"):
                names = e.froms() or manifest.as_list(e.get("names"))
                if e.kind == "convert_item":
                    lbm = manifest.lbm_name(e.mod, e.key, e.get("rev", 1))
                    seen = ("in dump" if lbm in dump_l_names else "not in dump") if dumps else "no dump"
                    names = [lbm] + names
                elif e.kind == "adopt" and e.get("outcome") == "lbm":
                    seen = ("in dump" if all(n in dump_l_names for n in names) else "not in dump") if dumps else "no dump"
                elif e.spec["ns"] == "entity" or (e.kind == "adopt" and e.get("outcome") == "stub"):
                    seen = ("in dump" if all(n in dump_e_names for n in names) else "not in dump") if dumps else "no dump"
                else:
                    seen = "-"
                detail = e.get("outcome") or e.get("discard") and "discard" or e.get("to") or "-"
                rows.append([e.label, e.kind, short_list(names), cell(str(detail)), seen, e.where()])
        out += table(["Entry", "Kind", "Names", "Outcome or target", "Dump", "Where"], rows) if rows else ["None."]
    else:
        out.append("No active manifest entries (none found, gated off, or --no-manifests).")
    out.append("")

    out.append("## Source not matched to a dump entry")
    out.append("")
    dump_l = {l.get("name") for d in dumps[-1:] for l in d.get("lbms", [])}
    dump_e = set(dump_entities(dumps[-1])) if dumps else set()
    loose = []
    if dumps:
        loose += ["LBM `%s` in source (%s), not in the last dump (conditional registration?)" % (r["name"], r["where"])
                  for r in lbm_src if r["name"] and r["name"] not in dump_l]
    loose += ["`register_lbm` at %s: name is not a literal (loop or helper); its LBMs show as `no literal register_lbm`" % r["where"]
              for r in lbm_src if not r["name"]]
    loose += ["`register_entity` at %s: name is not a literal" % r["where"] for r in ent_src if not r["name"]]
    if dumps:
        loose += ["Entity `%s` in source (%s), not in the last dump" % (r["name"], r["where"])
                  for r in ent_src if r["name"] and r["name"] not in dump_e]
    out += ["- " + x for x in loose[:60]] or ["None."]
    if len(loose) > 60:
        out.append("- ... %d more" % (len(loose) - 60))
    out.append("")

    out.append("## Not verified")
    out.append("")
    out += [
        "- Idempotence is a keyword guess: `no` = adds/removes items, spawns, random, or counter arithmetic; "
        "`yes` = only absolute writes (set_node, set_string, set_stack, ...); `unclear` = neither seen. "
        "Helpers defined in the same file are followed one level; calls into other files are not.",
        "- `ONCE-LEGACY` / `ONCE?` follow Luanti's rule that a run_at_every_load=false LBM runs once per mapblock "
        "per LBM name. Nodes that appear in a block after its pass (old items placed later, pasted schematics) are not revisited. "
        "Real worlds were not loaded here.",
        "- Entity properties come from the last dump when it has them (newer dumps: the registered values, engine "
        "defaults included, shown as `(dump)`), else from source (`initial_properties`, then top-level fields). "
        "With the dump, an unset `pointable` or `is_visible` shows as `true`. `physical` unset is not flagged "
        "from source unless `--strict-physical` (engine default is false).",
        "- Whether an LBM fires for an aliased or unregistered node name is not verified here. Needs in-engine test.",
    ]
    return "\n".join(out) + "\n", total


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Inventory LBMs, stub entities and on_joinplayer inventory sweeps; flag risky ones. "
        "Markdown report on stdout; exit 1 when flags are raised.",
        epilog="example: compat_inventory.py util/migration/dumps (all dumps, ordered by label) or "
        "compat_inventory.py dumps/registry_OLD.json dumps/registry_HEAD.json",
    )
    ap.add_argument("dumps", nargs="*", help="registry_<label>.json files or a directory of them; ordered by label "
                    "(HEAD last), which must match --game-repo")
    ap.add_argument("--keep-order", action="store_true",
                    help="keep the given order instead of sorting by label (also kept when a label is not a version)")
    ap.add_argument("--game-repo", "--root", default=None, help="game repo holding mods/ (default: .)")
    ap.add_argument("--exclude", action="append", default=[], metavar="DIR",
                    help="extra directory name to skip while scanning (repeatable)")
    ap.add_argument("--include-tests", action="store_true",
                    help="also scan directories named tests, test, spec, lua_ls")
    manifest.add_manifest_args(ap)
    ap.add_argument("--strict-physical", action="store_true",
                    help="flag stubs that do not set physical = false explicitly")
    args = ap.parse_args(argv)
    args.game_repo = paths.resolve_game_repo(args.game_repo)

    if not os.path.isdir(os.path.join(args.game_repo, "mods")):
        die("no mods/ directory under %s (run from the game repo or use --game-repo)" % args.game_repo)
    args.skip = set(SKIP_DIRS) | set(args.exclude)
    if args.include_tests:
        args.skip -= {"tests", "test", "spec", "lua_ls"}
    dumps, args.order_note = load_dumps(args.dumps, args.keep_order, args.game_repo)
    args.manifests = None if args.no_manifests else manifest.find_manifests(args.game_repo)
    args.entries = [] if args.no_manifests else bake.with_managed(args.game_repo, manifest.active(args.manifests, args.gates_on))

    srcs, how = load_sources(args.game_repo, args.skip)
    sweeps, other = scan_joins(srcs)
    text, total = render(args, dumps, how, len(srcs), scan_lbms(srcs), scan_entities(srcs), sweeps, other)
    sys.stdout.write(text)
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
