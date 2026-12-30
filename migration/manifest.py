#!/usr/bin/env python3
"""Read and lint migrate manifests (mods/*/migrations.lua), no game needed.

Library use (the other scripts import this):
  find_manifests(game_repo)     -> [Manifest]       every migrations.lua under game_repo/mods
  active(manifests, gates_on)   -> [Entry]          entries that register when the game runs
  declared_items(entries)       -> {old name: Entry}
  declared_entities(entries)    -> {old name: Entry}
  dropped_names(entries)        -> {name: Entry}    names of `dropped` entries

Command line: parse every manifest and run the static checks that need no
running game (schema, ids, duplicates, chains, converter ids, optional dump
checks). Markdown goes to stdout. Other modes:
  --scaffold            print an empty valid manifest with comments
  --import MOD          draft a manifest for MOD from its literal register_alias
                        calls plus the dumps (see import_mod)
  --ledger [check|write]  the committed list of migrate LBM names

The grammar is the one in mods/migrate/datafile.lua. The kind table below
mirrors KINDS in mods/migrate/manifest.lua and expand_swap its `swap`
rewrite; keep them in sync.

Exit codes: 0 clean, 1 findings, 2 bad input.
"""

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import devroot  # noqa: F401,E402
import paths  # noqa: E402

NAME_PAT = re.compile(r"^[A-Za-z0-9_]+:[A-Za-z0-9_]+$")
GROUP_PAT = re.compile(r"^group:[A-Za-z0-9_]+$")
ID_PAT = re.compile(r"^[a-z0-9_]+$")

# Entry labels are `<mod>/<key>` (PLAN 3.1). The key is the converter id for an
# item convert, else the first old name; entity, dropped and adopt entries
# prefix it with their word and a space. Entries take no `id` field.
SEP = "/"

# Prefix of a key, to keep it apart from an item entry of the same name.
KEY_PREFIX = {"rename_entity": "entity ", "replace_entity": "entity ", "dropped": "dropped ", "adopt": "adopt "}
ID_REMOVED_MSG = "`id` was removed (PLAN 3.1): the label is `<mod>/<key>`, derived from the entry; delete the field"
ITEM_KEYS = ("nodes", "craftitems", "tools", "other_items")
ENTITY_KEYS = ("entities", "pipeworks_entities")
SCHEMA = 2  # `swap` entries, plus `kind = "adopt"`
MAX_DEPTH = 32


class ManifestError(Exception):
    """Parse error with a line number."""

    def __init__(self, msg, line):
        Exception.__init__(self, "line %d: %s" % (line, msg))
        self.msg, self.line = msg, line


class LList(list):
    line = 0


class LDict(dict):
    line = 0


# ---------------------------------------------------------------- reader


class _Reader:
    ESC = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "f": "\f", "v": "\v", "\\": "\\", '"': '"', "'": "'", "\n": "\n"}
    NUM = re.compile(r"-?(?:0[xX][0-9a-fA-F]+|\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?)")
    LONG = re.compile(r"\[(=*)\[")
    NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

    def __init__(self, text):
        if text.startswith("\ufeff"):
            text = text[1:]
        self.s, self.i, self.line = text, 0, 1

    def fail(self, msg):
        raise ManifestError(msg, self.line)

    def skip(self):
        s = self.s
        while self.i < len(s):
            c = s[self.i]
            if c == "\n":
                self.line += 1
                self.i += 1
            elif c in " \t\r":
                self.i += 1
            elif s.startswith("--", self.i):
                m = self.LONG.match(s, self.i + 2)
                if m:
                    close = "]" + m.group(1) + "]"
                    end = s.find(close, m.end())
                    if end < 0:
                        self.fail("unfinished long comment")
                    self.line += s.count("\n", self.i, end)
                    self.i = end + len(close)
                else:
                    nl = s.find("\n", self.i)
                    self.i = len(s) if nl < 0 else nl
            else:
                break

    def string(self):
        s, q = self.s, self.s[self.i]
        self.i += 1
        out = []
        while True:
            if self.i >= len(s) or s[self.i] == "\n":
                self.fail("unfinished string")
            c = s[self.i]
            if c == q:
                self.i += 1
                return "".join(out)
            if c != "\\":
                out.append(c)
                self.i += 1
                continue
            self.i += 1
            e = s[self.i : self.i + 1]
            if e in self.ESC:
                out.append(self.ESC[e])
                if e == "\n":
                    self.line += 1
                self.i += 1
            elif e.isdigit():
                m = re.compile(r"\d{1,3}").match(s, self.i)
                if int(m.group(0)) > 255:
                    self.fail("decimal escape too large")
                out.append(chr(int(m.group(0))))
                self.i = m.end()
            elif e == "x":
                m = re.compile(r"[0-9a-fA-F]{2}").match(s, self.i + 1)
                if not m:
                    self.fail("bad \\x escape")
                out.append(chr(int(m.group(0), 16)))
                self.i = m.end()
            else:
                self.fail("unknown escape \\" + e)

    def long_string(self, m):
        close = "]" + m.group(1) + "]"
        end = self.s.find(close, m.end())
        if end < 0:
            self.fail("unfinished long string")
        body = self.s[m.end() : end]
        self.line += body.count("\n")
        self.i = end + len(close)
        return body[1:] if body.startswith("\n") else body

    def value(self, depth=0):
        self.skip()
        s = self.s
        if self.i >= len(s):
            self.fail("value expected")
        c = s[self.i]
        if c in "\"'":
            return self.string()
        if c == "{":
            return self.table(depth + 1)
        m = self.LONG.match(s, self.i) if c == "[" else None
        if m:
            return self.long_string(m)
        m = self.NUM.match(s, self.i)
        if m and (c.isdigit() or c in "-."):
            self.i = m.end()
            t = m.group(0)
            neg = t.startswith("-")
            body = t[1:] if neg else t
            v = int(body, 16) if body[:2].lower() == "0x" else float(body)
            if isinstance(v, float) and v == int(v) and re.fullmatch(r"\d+", body):
                v = int(v)
            return -v if neg else v
        m = self.NAME.match(s, self.i)
        if m:
            self.i = m.end()
            if m.group(0) == "true":
                return True
            if m.group(0) == "false":
                return False
            self.fail("'%s' is not allowed (data only: no variables, calls or nil)" % m.group(0))
        self.fail("unexpected '%s'" % c)

    def table(self, depth):
        if depth > MAX_DEPTH:
            self.fail("tables nested too deep")
        start = self.line
        self.i += 1
        pos, keyed = [], {}
        while True:
            self.skip()
            if self.i >= len(self.s):
                self.fail("unfinished table")
            if self.s[self.i] == "}":
                self.i += 1
                break
            key = None
            if self.s[self.i] == "[" and not self.LONG.match(self.s, self.i):
                self.i += 1
                key = self.value(depth)
                self.skip()
                if not isinstance(key, (str, int, float)) or isinstance(key, bool):
                    self.fail("table key must be a string or number")
                if self.s[self.i : self.i + 1] != "]":
                    self.fail("']' expected")
                self.i += 1
                self.skip()
                if self.s[self.i : self.i + 1] != "=":
                    self.fail("'=' expected")
                self.i += 1
            else:
                m = self.NAME.match(self.s, self.i)
                if m:
                    j = m.end()
                    while j < len(self.s) and self.s[j] in " \t\r\n":
                        j += 1
                    if self.s[j : j + 1] == "=" and self.s[j : j + 2] != "==":
                        key = m.group(0)
                        self.line += self.s.count("\n", self.i, j)
                        self.i = j + 1
            v = self.value(depth)
            if key is None:
                pos.append(v)
            else:
                if key in keyed:
                    self.fail("duplicate key '%s'" % key)
                keyed[key] = v
            self.skip()
            c = self.s[self.i : self.i + 1]
            if c in (",", ";"):
                self.i += 1
            elif c != "}":
                self.fail("',' or '}' expected")
        if pos and keyed:
            raise ManifestError("table mixes list items and keys", start)
        out = LDict(keyed) if keyed else LList(pos)
        out.line = start
        return out


def parse(text):
    """Parse a data-only Lua value. Raises ManifestError."""
    r = _Reader(text)
    r.skip()
    m = r.NAME.match(r.s, r.i)
    if m and m.group(0) == "return":
        r.i = m.end()
    v = r.value()
    r.skip()
    if r.s[r.i : r.i + 1] == ";":
        r.i += 1
        r.skip()
    if r.i < len(r.s):
        r.fail("unexpected text after the value")
    return v


# ---------------------------------------------------------------- kinds


def _is_name(v):
    return isinstance(v, str) and NAME_PAT.match(v) is not None


def _names(v, allow_group=False):
    lst = [v] if isinstance(v, str) else v
    if not isinstance(lst, list) or not lst:
        return "must be a name or a non-empty list of names"
    seen = set()
    for s in lst:
        ok = isinstance(s, str) and (_is_name(s) or (allow_group and GROUP_PAT.match(s)))
        if not ok:
            return "entries must be names like mod:item" + (" or group:<name>" if allow_group else "")
        if s in seen:
            return "duplicate '%s'" % s
        seen.add(s)
    return None


def _itemstring(s):
    m = re.match(r"^(\S+)\s*(\d*)$", s) if isinstance(s, str) else None
    return bool(m) and _is_name(m.group(1)) and (m.group(2) == "" or int(m.group(2)) >= 1)


def _outputs(v):
    lst = [v] if isinstance(v, str) else v
    if not isinstance(lst, list) or not lst:
        return "must be an itemstring or a non-empty list of them"
    if not all(_itemstring(s) for s in lst):
        return "entries must look like 'mod:item [count]'"
    return None


def _on_recycle(v):
    """A function id, or a list of itemstrings, components_of and from_recipe entries."""
    if isinstance(v, str):
        return None if ID_PAT.match(v) else "a string is a function id [a-z0-9_]+ (a list holds the itemstrings)"
    if not isinstance(v, list) or not v:
        return "must be a non-empty list or a function id"
    for i, e in enumerate(v, 1):
        if isinstance(e, str):
            if not _itemstring(e):
                return "entry %d must be an itemstring like mod:item [count]" % i
        elif isinstance(e, dict) and set(e) == {"components_of"}:
            if not _is_name(e["components_of"]):
                return "entry %d: components_of must be a name like mod:item" % i
        elif isinstance(e, dict) and set(e) == {"from_recipe"} and isinstance(e["from_recipe"], dict):
            r = e["from_recipe"]
            if set(r) != {"items", "output_count"} or not isinstance(r["items"], list) or not r["items"]:
                return "entry %d: from_recipe needs items (list) and output_count (integer >= 1)" % i
            if _int1(r["output_count"]):
                return "entry %d: from_recipe needs items (list) and output_count (integer >= 1)" % i
            if not all(_itemstring(x) for x in r["items"]):
                return "entry %d: from_recipe items must be itemstrings like mod:item [count]" % i
        else:
            return "entry %d must be an itemstring, { components_of = name } or { from_recipe = {...} }" % i
    return None


def _from_recipe_parts(items, output_count):
    """Mirror migrate retire.lua return_components: (parts, why) for a from_recipe entry."""
    order, totals = [], {}
    for it in items:
        m = re.match(r"^(\S+)\s*(\d*)$", it)
        if not m:
            return None, "bad ingredient '%s'" % it
        name, cnt = m.group(1), int(m.group(2) or 1)
        if name.startswith("group:"):
            return None, "ingredient '%s' is a group, not an item" % name
        if name not in totals:
            totals[name] = 0
            order.append(name)
        totals[name] += cnt
    return [n for n in order if totals[n] // int(output_count) >= 1], None


def _recycle_problems(raw):
    """Static ERRORs for a valid-looking on_recycle (list form must resolve; normal type hands out one item)."""
    rec, outs = raw.get("on_recycle"), raw.get("recycle_outputs")
    rtype = raw.get("recycle_type") or "crushing"
    normal = rtype in ("normal", "regular")
    bad = []
    if isinstance(rec, str):
        if normal:
            bad.append("a function `on_recycle` is ignored with recycle_type '%s'; use a list or a machine type" % rtype)
        n = len(outs) if isinstance(outs, list) else 1
    else:
        n = 0
        for i, e in enumerate(rec, 1):
            if isinstance(e, str):
                n += 1
            elif "from_recipe" in e:
                r = e["from_recipe"]
                parts, why = _from_recipe_parts(r["items"], r["output_count"])
                if parts is None:
                    bad.append("on_recycle entry %d cannot resolve: %s" % (i, why))
                    continue
                n += len(parts)
            else:
                n += 1  # components_of resolves only with the registry
        if n == 0 and not bad:
            bad.append("on_recycle resolves to nothing (every component rounds down to 0)")
    if normal and n > 1:
        bad.append("recycle_type '%s' hands out only the first of %d outputs; use a machine type" % (rtype, n))
    return bad


def _int1(v):
    ok = isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 1 and v == int(v)
    return None if ok else "must be an integer >= 1"


def _pos(v):
    ok = isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0
    return None if ok else "must be a number > 0"


def _str(v):
    return None if isinstance(v, str) and v else "must be a non-empty string"


def _slug(v):
    ok = isinstance(v, str) and re.fullmatch(r"[a-z0-9_]+", v) is not None
    return None if ok else "must match [a-z0-9_]+"


def _bool(v):
    return None if isinstance(v, bool) else "must be true or false"


def _table(v):
    return None if isinstance(v, (LDict, LList)) else "must be a table"


def _reason(v):
    # A blank reason passes here; lint() turns it into a warning.
    return None if isinstance(v, str) else "must be a string"


def _date(v):
    m = re.match(r"^\d{4}-(\d{2})-(\d{2})$", v) if isinstance(v, str) else None
    ok = m is not None and 1 <= int(m.group(1)) <= 12 and 1 <= int(m.group(2)) <= 31
    return None if ok else "must be a date like YYYY-MM-DD"


def _groups(v):
    if isinstance(v, list) and not v:
        return None
    ok = isinstance(v, dict) and all(isinstance(k, str) and isinstance(n, (int, float)) for k, n in v.items())
    return None if ok else "must map group names to numbers"


GUARD_KEYS = ("meta_missing", "meta_present")


def _guard(v):
    # guard = { meta_missing = "key" } or { meta_present = "key" }: exactly one key.
    if not isinstance(v, dict) or not v:
        return "must be a non-empty table"
    for k, val in v.items():
        if k not in GUARD_KEYS:
            return "unknown guard '%s' (use meta_missing or meta_present)" % k
        if not isinstance(val, str) or not val:
            return "guard '%s' must be a non-empty string" % k
    if len(v) > 1:
        return "give exactly one of meta_missing or meta_present"
    return None


def _enum(*allowed):
    return lambda v: None if v in allowed else "must be one of: " + ", ".join(allowed)


def _name1(v):
    return None if _is_name(v) else "must be a name like mod:item (no leading colon)"


def _first_string(v):
    if isinstance(v, str):
        return v
    if isinstance(v, list) and v and isinstance(v[0], str):
        return v[0]
    return None


def raw_key(raw):
    """Key of a raw entry (a `swap` entry or a kind entry); mirror of manifest.lua raw_key.

    Best effort for a `swap` entry that is not expanded yet; "?" when it names nothing.
    """
    if not isinstance(raw, dict):
        return "?"
    kind = raw.get("kind")
    if raw.get("swap") is not None:
        first = _first_string(raw["swap"])
        if raw.get("gone") is not None:
            kind = "dropped"
        elif raw.get("entity") is True or raw.get("as") == "entity":
            kind = "rename_entity"
        elif raw.get("discard") is not None and raw.get("convert") is None and raw.get("ops") is None and raw.get("as") is None:
            kind = "rename_entity"
        elif raw.get("to") is None and raw.get("inert") is None and raw.get("convert") is not None and raw.get("as") != "node":
            kind = "convert_item"
    else:
        first = _first_string(raw.get("from")) or _first_string(raw.get("name")) or _first_string(raw.get("names"))
    if kind == "convert_item":
        return raw["convert"] if isinstance(raw.get("convert"), str) else "?"
    return KEY_PREFIX.get(kind, "") + (first or "?")


def raw_label(raw, mod):
    return "%s%s%s" % (mod, SEP, raw_key(raw))


def lbm_name(mod, key, rev):
    """Name of the LBM a convert_item entry registers: migrate:<mod>_<key>_v<rev>."""
    return "migrate:%s_%s_v%d" % (mod, key, int(rev))


def _many(v):
    return _names(v)


def _targets(v):
    return _names(v, allow_group=True)


COMMON = {"kind": _str, "since": _int1, "last_seen": _int1, "note": _str, "replaces_baked": _bool}

# fields, required, namespace of old names, field naming the survivor.
KINDS = {
    "rename_node": dict(fields={"from": _many, "to": _name1, "lossy": _str}, required=["from", "to"], ns="item", to="to", mech="alias"),
    "rename_item": dict(fields={"from": _many, "to": _name1, "lossy": _str}, required=["from", "to"], ns="item", to="to", mech="alias"),
    "remove_node": dict(fields={"from": _many, "replacement": _name1, "lossy": _str}, required=["from", "replacement"], ns="item", to="replacement", mech="alias"),
    "remove_item": dict(fields={"from": _many, "replacement": _name1, "lossy": _str}, required=["from", "replacement"], ns="item", to="replacement", mech="alias"),
    "rename_entity": dict(fields={"from": _many, "to": _name1}, required=["from", "to"], ns="entity", to="to", mech="stub"),
    "replace_entity": dict(
        fields={"from": _many, "to": _name1, "convert": _slug, "discard": _str, "max_unloaded_time": _pos, "drop_empty": _bool},
        required=["from"], ns="entity", to="to", mech="stub",
    ),
    "retire": dict(
        fields={"name": _name1, "as": _enum("node", "item"), "visual": _table, "description": _str, "groups": _groups, "on_recycle": _on_recycle, "recycle_type": _slug, "recycle_outputs": _outputs},
        required=["name", "as"], ns="item", to=None, mech="retire",
    ),
    "adopt": dict(fields={"outcome": _enum("alias", "lbm", "stub"), "names": _many, "impl": _str}, required=["outcome", "names", "impl"], ns=None, to=None, mech="adopt"),
    "dropped": dict(
        fields={"names": _many, "reason": _reason, "decided": _date},
        required=["names", "reason", "decided"], ns=None, to=None, mech="dropped",
    ),
    "convert_item": dict(
        fields={"names": _many, "rev": _int1, "convert": _slug, "guard": _guard, "containers": _targets},
        required=["names", "convert"], ns=None, to=None, mech="convert_item",
    ),
}


def as_list(v):
    if v is None:
        return []
    return [v] if isinstance(v, str) else list(v)


# ---------------------------------------------------------------- swap (schema 2)

NODE_CONVERT_MSG = (
    "converting a node in place (`convert` or `ops`) is not available: "
    "declare an inert migration node and your own LBM, and list it with `adopt`"
)
SWAP_SHAPES = 'a rename (`to`, or `to` with `removed = true`), `inert = { ... }`, `gone = "reason"`, `discard` or `convert`/`ops`'
AS_KINDS = ("node", "item", "entity")


class _SwapError(Exception):
    def __init__(self, code, msg):
        Exception.__init__(self, msg)
        self.code, self.msg = code, msg


def _infer_kind(name, registry):
    """Kind of a registered name. registry: {nodes, items, entities}, each keyed by name."""
    if registry is None:
        raise _SwapError("swap_target_missing", "no registry to look '%s' up in; give `as`" % name)
    nodes, items, entities = (registry.get(k) or {} for k in ("nodes", "items", "entities"))
    is_node = name in nodes
    is_item = is_node or name in items
    is_entity = name in entities
    if is_entity and is_item:
        raise _SwapError("ambiguous_kind", "'%s' is an entity and an item; give `as` = node, item or entity" % name)
    if is_node:
        return "node"
    if is_entity:
        return "entity"
    if is_item:
        return "item"
    raise _SwapError("swap_target_missing", "'%s' is not registered yet (a target from a later mod needs `as`)" % name)


def _expand(raw, registry):
    def bad(msg, code="schema"):
        raise _SwapError(code, msg)

    def has(key):
        return raw.get(key) is not None

    def rewrite(drop, **fields):
        out = {k: v for k, v in raw.items() if k not in drop}
        out.update(fields)
        return out

    for old_field, use in (("visual", "inert"), ("on_recycle", "recycle")):
        if has(old_field):
            bad("`%s` is not a swap field; use `%s`" % (old_field, use))

    if has("kind"):
        bad("a `swap` entry takes no `kind`; the fields pick the outcome")

    swap = raw.get("swap")
    why = _names(swap)
    if why:
        bad("swap " + why)
    names = as_list(swap)

    as_ = raw.get("as")
    if has("entity"):
        if raw["entity"] is not True:
            bad("entity must be true (or leave it out)")
        if as_ is not None and as_ != "entity":
            bad("`entity = true` conflicts with as = %s" % as_)
        as_ = "entity"
    if as_ is not None and as_ not in AS_KINDS:
        bad("as must be one of: " + ", ".join(AS_KINDS))

    has_to, has_inert, has_discard = has("to"), has("inert"), has("discard")
    has_removed = has("removed")
    if has_removed and raw["removed"] is not True:
        bad("removed must be true (or leave it out)")
    has_change = has("convert") or has("ops")

    if has("gone"):
        if has_to or has_inert or has_change or has_discard or has_removed:
            bad("`gone` stands alone (no to, inert, convert, ops, discard or removed)")
        return rewrite(("swap", "gone", "entity"), kind="dropped", names=swap, reason=raw["gone"])

    if has_inert:
        if has_to or has_change or has_discard or has_removed:
            bad("`inert` cannot be combined with to, convert, ops, discard or removed")
        if len(names) != 1:
            bad("`inert` retires one name; give one entry per name")
        if as_ is None:
            bad('`inert` needs as = "node" or "item" (the kind of the old definition)')
        inert = raw["inert"]
        if inert is not True and not isinstance(inert, (dict, list)):
            bad("inert must be true or a table of visual fields")
        out = rewrite(("swap", "inert", "recycle", "entity"), kind="retire", name=names[0])
        if inert is not True:
            out["visual"] = inert
        out["as"] = as_
        if has("recycle"):
            out["on_recycle"] = raw["recycle"]
        return out

    to_is_old = len(names) == 1 and raw.get("to") == names[0]

    def kind_of(name):
        return as_ or _infer_kind(name, registry)

    if has_to and not to_is_old:
        if as_ is None and not isinstance(raw["to"], str):
            bad("to must be a name like mod:item")
        kind = kind_of(raw.get("to"))
        if has_removed:
            if has_change:
                bad("`removed` cannot be combined with convert or ops")
            if kind == "entity":
                bad("`removed` is for nodes and items; an entity swap is a rename or `discard`")
            return rewrite(("swap", "as", "entity", "to", "removed"), kind="remove_" + kind,
                           replacement=raw["to"], **{"from": swap})
        if not has_change:
            return rewrite(("swap", "as", "entity"), kind="rename_" + kind, **{"from": swap})
        if kind == "entity":
            if has("ops"):
                bad("`ops` does not apply to entities")
            return rewrite(("swap", "as", "entity"), kind="replace_entity", **{"from": swap})
        if kind == "node":
            bad(NODE_CONVERT_MSG, "convert_node_unsupported")
        bad(
            "a %s rename with convert/ops has no single kind yet: "
            "declare the rename and the in-place convert as two entries" % kind,
            "swap_unsupported",
        )

    if has_removed:
        bad("`removed` needs `to`: a removal with nothing behind it is `inert` or `gone`")

    if has_change or has_discard:
        kind = "entity" if as_ is None and has_discard and not has_change else kind_of(names[0])
        if kind == "entity":
            if not has_discard:
                bad("an entity is replaced, not converted in place: give `to`")
            if has_change:
                bad("`discard` cannot be combined with convert or ops")
            return rewrite(("swap", "as", "entity"), kind="replace_entity", **{"from": swap})
        if has_discard:
            bad('`discard` is for entities (as = "entity")')
        drop = ("swap", "as", "entity", "to")
        if kind == "node":
            bad(NODE_CONVERT_MSG, "convert_node_unsupported")
        if has("ops"):
            bad("`ops` is for nodes; an item takes `convert`")
        return rewrite(drop, kind="convert_item", names=swap)

    bad("cannot tell what '%s' becomes; use %s" % (names[0], SWAP_SHAPES), "swap_unclassified")


def expand_swap(raw, registry=None):
    """Rewrite a `swap` entry as the entry of the kind it stands for.

    Returns (entry, None) or (None, (code, msg)). Other fields pass through for
    _normalize to check. registry is only needed to infer a missing `as`.
    """
    try:
        return _expand(raw, registry), None
    except _SwapError as e:
        return None, (e.code, e.msg)


# ---------------------------------------------------------------- manifests


class Entry:
    """One accepted migration declaration."""

    def __init__(self, mod, source, raw, line):
        self.mod, self.source, self.line, self.raw = mod, source, line, raw
        self.key = raw_key(raw)
        self.kind = raw.get("kind")
        self.last_seen = raw.get("last_seen")
        self.since = raw.get("since")
        if self.since is None and self.last_seen is not None:
            self.since = self.last_seen + 1
        self.label = "%s%s%s" % (mod, SEP, self.key)
        self.gated = None  # setting name, set by Manifest
        self.replaces_baked = raw.get("replaces_baked") is True  # also set by the manifest's top-level flag
        self.resolved_to = None  # final target after resolve_chains

    @property
    def spec(self):
        return KINDS[self.kind]

    def get(self, key, default=None):
        return self.raw.get(key, default)

    def froms(self):
        """Old names this entry claims (they must not stay registered)."""
        k = self.kind
        if k == "retire":
            return [self.raw.get("name")]
        if self.spec["mech"] in ("alias", "stub"):
            return as_list(self.raw.get("from"))
        return []

    def declared_to(self):
        key = self.spec["to"]
        return self.raw.get(key) if key else None

    def to(self):
        """Target after chain flattening (the declared one until resolve_chains ran)."""
        return self.resolved_to or self.declared_to()

    def dropped(self):
        """Names declared by a dropped entry."""
        return as_list(self.raw.get("names")) if self.kind == "dropped" else []

    def adopted(self):
        """Names declared by an adopt entry, with the outcome."""
        return (self.raw.get("outcome"), as_list(self.raw.get("names"))) if self.kind == "adopt" else (None, [])

    def where(self):
        return "%s:%s" % (self.source, self.line) if self.line else self.source


class Manifest:
    def __init__(self, mod, source):
        self.mod, self.source = mod, source
        self.gate = None
        self.entries = []
        self.errors = []  # (line or None, code, message)
        self.warnings = []

    def err(self, line, code, msg):
        self.errors.append((line, code, msg))

    def warn(self, line, code, msg):
        self.warnings.append((line, code, msg))


def load_manifest(text, mod, source, registry=None, internal=False):
    """Parse one manifest text. Problems land in Manifest.errors, never raise.

    registry: see _infer_kind; without it a `swap` entry may need `as`.
    internal: also accept normalized kind entries (unit tests of KINDS only,
    like Lua's `manifest.add`); public input takes `swap` and `adopt` only.
    """
    mf = Manifest(mod, source)
    try:
        data = parse(text)
    except ManifestError as e:
        mf.err(e.line, "parse", e.msg)
        return mf
    if not isinstance(data, dict):
        mf.err(None, "manifest", "manifest must return a table with keys")
        return mf
    for key in data:
        if key not in ("schema", "migrations", "when_setting", "replaces_baked"):
            mf.err(None, "manifest", "unknown top-level key '%s'" % key)
            return mf
    replaces = data.get("replaces_baked")
    if replaces is not None and not isinstance(replaces, bool):
        mf.err(None, "manifest", "replaces_baked must be true or false")
        return mf
    schema = data.get("schema")
    if schema != SCHEMA:
        mf.err(None, "manifest", "schema must be %d, got %r" % (SCHEMA, schema))
        return mf
    migs = data.get("migrations")
    if not isinstance(migs, list):
        mf.err(None, "manifest", "migrations must be a list")
        return mf
    gate = data.get("when_setting")
    if gate is not None:
        if not isinstance(gate, str) or not re.match(r"^[A-Za-z0-9_]+$", gate):
            mf.err(None, "manifest", "when_setting must be a setting name")
            return mf
        mf.gate = gate
    for raw in migs:
        line = getattr(raw, "line", None)
        if isinstance(raw, dict) and raw.get("id") is not None:
            mf.err(line, "schema", "%s: %s" % (raw_label(raw, mf.mod), ID_REMOVED_MSG))
            continue
        if isinstance(raw, dict) and "swap" in raw:
            expanded, error = expand_swap(raw, registry)
            if error:
                mf.err(line, error[0], "%s: %s" % (raw_label(raw, mf.mod), error[1]))
                continue
            raw = expanded
        elif not internal and isinstance(raw, dict) and raw.get("kind") not in (None, "adopt"):
            tag = raw_label(raw, mf.mod)
            mf.err(line, "schema", "%s: `kind = %s` entries are gone; write a `swap` entry (only `adopt` stays a kind)" % (tag, raw["kind"]))
            continue
        entry = _normalize(mf, raw, line)
        if entry:
            entry.gated = mf.gate
            if replaces:
                entry.replaces_baked = True
            mf.entries.append(entry)
    return mf


def _normalize(mf, raw, line):
    """Schema check of one raw entry. Returns an Entry or None (errors recorded)."""
    if not isinstance(raw, dict):
        mf.err(line, "schema", "entry must be a table with keys")
        return None
    tag = raw_label(raw, mf.mod)
    bad = []

    def err(msg, code="schema"):
        bad.append(msg)
        mf.err(line, code, "%s: %s" % (tag, msg))

    kind = KINDS.get(raw.get("kind")) if isinstance(raw.get("kind"), str) else None
    if raw.get("kind") == "convert_node":
        err(NODE_CONVERT_MSG, "convert_node_unsupported")
        return None
    if kind is None:
        err("unknown kind %r" % (raw.get("kind"),))
        return None
    for key, val in raw.items():
        check = COMMON.get(key) or kind["fields"].get(key)
        if check is None:
            err("unknown field '%s' for kind %s" % (key, raw["kind"]))
        else:
            why = check(val)
            if why:
                err("%s %s" % (key, why))
    since, last = raw.get("since"), raw.get("last_seen")
    if since is None and last is None:
        err("since or last_seen is required")
    elif since is not None and last is not None and not bad and since != last + 1:
        mf.warn(line, "since_mismatch", "%s: since %s is not last_seen %s + 1" % (tag, since, last))
    for key in kind["required"]:
        if raw.get(key) is None:
            err("%s is required" % key)
    k = raw["kind"]
    if k == "replace_entity":
        if (raw.get("to") is None) == (raw.get("discard") is None):
            err("give exactly one of `to` or `discard`")
        if raw.get("convert") is not None and raw.get("to") is None:
            err("`convert` needs `to`")
        if raw.get("drop_empty") is not None and raw.get("to") is None:
            err("`drop_empty` needs `to`")
    elif k == "retire":
        if isinstance(raw.get("visual"), (dict, list)) and not raw["visual"]:
            err("visual must not be empty (copy the original look)")
        elif raw.get("visual") is None:
            mf.warn(line, "visual_default", "no visual: the stand-in shows the unknown texture (`devkit migration manifest --add swap` copies the old look)")
        rec, outs = raw.get("on_recycle"), raw.get("recycle_outputs")
        is_fn = isinstance(rec, str)
        if rec is None:
            if raw.get("recycle_type") is not None:
                err("`recycle_type` needs `on_recycle`")
            if outs is not None:
                err("`recycle_outputs` needs a function `on_recycle`")
        elif is_fn and outs is None:
            err("a function `on_recycle` needs `recycle_outputs` (shown in the craft guide)")
        elif not is_fn and outs is not None:
            err("`recycle_outputs` is only for a function `on_recycle`; a list is the outputs")
        if rec is not None and not bad:
            for msg in _recycle_problems(raw):
                err(msg)
    return None if bad else Entry(mf.mod, mf.source, raw, line)


# ---------------------------------------------------------------- repo scan


def skip_dirs(dirpath, dirs, extra=()):
    """Sorted dirs to descend into; skips VCS junk and the migrate tools dir (fixtures live there)."""
    drop = {".git", "node_modules", *extra}
    if os.path.basename(dirpath) == "migrate":
        drop.add("tools")
    return sorted(d for d in dirs if d not in drop)


def find_manifests(game_repo):
    """Load every mods/**/migrations.lua under game_repo, sorted by mod name."""
    out = []
    base = os.path.join(game_repo, "mods")
    for dirpath, dirs, files in os.walk(base):
        dirs[:] = skip_dirs(dirpath, dirs)
        if "migrations.lua" not in files:
            continue
        rel = os.path.relpath(os.path.join(dirpath, "migrations.lua"), game_repo).replace(os.sep, "/")
        try:
            with open(os.path.join(dirpath, "migrations.lua"), encoding="utf-8") as f:
                text = f.read()
        except OSError as e:
            mf = Manifest(os.path.basename(dirpath), rel)
            mf.err(None, "read", str(e))
            out.append(mf)
            continue
        out.append(load_manifest(text, os.path.basename(dirpath), rel))
    out.sort(key=lambda m: m.mod)
    return out


def resolve_chains(entries):
    """Flatten alias chains the way manifest.lua does and report them.

    `a -> b` plus `b -> c` makes `a -> c` (Entry.resolved_to) with an info line.
    A loop is an error and keeps its declared target. Entity stubs are not
    flattened: skipping a stub would skip its converter. Returns
    [(level, where, code, msg)]; safe to call again on any entry list.
    """
    out = []
    by_from = {}
    for e in entries:
        e.resolved_to = None
        if e.spec["mech"] == "alias":
            for n in e.froms():
                by_from.setdefault(n, e)
    for e in entries:
        if e.spec["mech"] != "alias" or not e.declared_to():
            continue
        froms = e.froms()
        cur, seen = e.declared_to(), set()
        while True:
            if cur in froms or cur in seen:
                if not (len(froms) == 1 and cur == froms[0] == e.declared_to()):  # plain self alias: lint reports it
                    out.append(("error", e.where(), "cycle", "%s: renames lead back to '%s'" % (e.label, cur)))
                cur = e.declared_to()
                break
            seen.add(cur)
            nxt = by_from.get(cur)
            if nxt is None:
                break
            cur = nxt.declared_to()
        if cur != e.declared_to():
            e.resolved_to = cur
            out.append(("info", e.where(), "chain_flattened", "%s: target '%s' is renamed again; now points at '%s'" % (e.label, e.declared_to(), cur)))
    return out


def active(manifests, gates_on=False):
    """Entries the game would register. Gated manifests count only with gates_on."""
    entries = [e for m in manifests if gates_on or not m.gate for e in m.entries]
    resolve_chains(entries)
    return entries


def declared_items(entries):
    """Old item/node name -> Entry, for alias kinds and retire (and names a bake manages)."""
    out = {}
    for e in entries:
        if e.spec["ns"] in ("item", "baked"):
            for n in e.froms():
                out.setdefault(n, e)
    return out


def declared_entities(entries):
    """Old entity name -> Entry, for stub kinds, adopt (outcome stub) and names a bake manages."""
    out = {}
    for e in entries:
        if e.spec["ns"] in ("entity", "baked"):
            for n in e.froms():
                out.setdefault(n, e)
        elif e.kind == "adopt" and e.get("outcome") == "stub":
            for n in as_list(e.get("names")):
                out.setdefault(n, e)
    return out


def dropped_names(entries):
    """Name -> Entry for `dropped` entries (any namespace)."""
    out = {}
    for e in entries:
        for n in e.dropped():
            out.setdefault(n, e)
    return out


def mentioned_names(entry):
    """Real names an entry refers to in any field. Empty for `dropped`."""
    out = []
    if entry.kind == "dropped":
        return out
    for key in ("from", "to", "replacement", "name", "names", "nodes", "containers"):
        out += [n for n in as_list(entry.get(key)) if isinstance(n, str) and not n.startswith("group:")]
    return out


def adopted_names(entries, outcome):
    """Name -> Entry for adopt entries with the given outcome."""
    out = {}
    for e in entries:
        if e.kind == "adopt" and e.get("outcome") == outcome:
            for n in as_list(e.get("names")):
                out.setdefault(n, e)
    return out


def add_manifest_args(ap):
    """Shared options for scripts that read manifests."""
    ap.add_argument("--no-manifests", action="store_true", help="do not read mods/*/migrations.lua")
    ap.add_argument(
        "--gates-on", action="store_true",
        help="count manifests gated by `when_setting` as active (default: only ungated ones)",
    )


# ---------------------------------------------------------------- lint


def converter_ids(game_repo, mod_source):
    """Ids defined in the mod's migrations_code.lua (text scan, not a Lua parser)."""
    path = os.path.join(game_repo, os.path.dirname(mod_source), "migrations_code.lua")
    try:
        with open(path, encoding="utf-8") as f:
            text = re.sub(r"--[^\n]*", "", f.read())
    except OSError:
        return None
    ids = set(re.findall(r"^\s*([A-Za-z_]\w*)\s*=\s*function\b", text, re.M))
    ids |= set(re.findall(r"""^\s*\[\s*["'](\w+)["']\s*\]\s*=\s*function\b""", text, re.M))
    return ids


def load_dump(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict) or "nodes" not in data:
            raise ValueError("not a /dump_registry file (no 'nodes' key)")
    except (OSError, ValueError) as err:
        sys.exit("manifest: %s: %s" % (path, err))
    return data


def dump_names(dump):
    items, ents = set(), set()
    for k in ITEM_KEYS:
        items.update(dump.get(k, {}))
    for k in ENTITY_KEYS:
        ents.update(dump.get(k, {}))
    return items, ents


def lint(manifests, game_repo, version=None, old_dumps=(), new_dump=None):
    """Return [(level, where, code, message)]. Mirrors the load-time checks that need no engine."""
    out = []

    def add(level, where, code, msg):
        out.append((level, where, code, msg))

    entries = []
    for m in manifests:
        for line, code, msg in m.errors:
            add("error", "%s:%s" % (m.source, line) if line else m.source, code, msg)
        for line, code, msg in m.warnings:
            add("warning", "%s:%s" % (m.source, line) if line else m.source, code, msg)
        entries.extend(m.entries)

    out += resolve_chains(entries)
    owner, convert_by, lbm_by = {}, {}, {}
    for e in entries:
        if e.kind == "convert_item":
            twin = convert_by.get((e.mod, e.get("convert")))
            clash = lbm_by.get(lbm_name(e.mod, e.key, e.get("rev", 1)))
            if twin:
                add("error", e.where(), "convert_duplicate", "converter '%s' is already used by %s" % (e.get("convert"), twin.label))
            elif clash:
                add("error", e.where(), "lbm_name_collision", "LBM name %s is already used by %s" % (lbm_name(e.mod, e.key, e.get("rev", 1)), clash.label))
            convert_by.setdefault((e.mod, e.get("convert")), e)
            lbm_by.setdefault(lbm_name(e.mod, e.key, e.get("rev", 1)), e)
        if version is not None and e.since > version:
            add("error", e.where(), "since_future", "%s: since %s is newer than version %s" % (e.label, e.since, version))
        for n in e.froms():
            key = (e.spec["ns"], n)
            if key in owner:
                add("error", e.where(), "duplicate_from", "%s: '%s' is already declared by %s" % (e.label, n, owner[key].label))
            else:
                owner[key] = e
            if e.to() == n:
                add("error", e.where(), "self_alias", "%s: '%s' points at itself" % (e.label, n))
    dropped = dropped_names(entries)
    for e in entries:
        if e.kind == "dropped":
            if not e.get("reason", "").strip():
                add("warning", e.where(), "reason_blank", "%s: a dropped name needs a written reason" % e.label)
            for n in e.dropped():
                if dropped[n] is not e:
                    add("error", e.where(), "dropped_conflict", "%s: '%s' is already declared dropped by %s" % (e.label, n, dropped[n].label))
        else:
            for n in mentioned_names(e):
                if n in dropped:
                    add("error", e.where(), "dropped_conflict", "%s: '%s' is declared dropped by %s" % (e.label, n, dropped[n].label))
    for e in entries:
        if e.spec["mech"] in ("alias", "stub") and e.to():
            if e.spec["mech"] == "stub":
                other = owner.get(("entity", e.to()))
                if other is not None and other is not e:
                    add("error", e.where(), "chain", "%s: target entity '%s' is replaced by %s" % (e.label, e.to(), other.label))
        if e.get("convert"):
            ids = converter_ids(game_repo, e.source)
            if ids is None:
                add("error", e.where(), "converter_missing", "%s: converter '%s' but %s has no migrations_code.lua" % (e.label, e.get("convert"), os.path.dirname(e.source)))
            elif e.get("convert") not in ids:
                add("error", e.where(), "converter_missing", "%s: converter '%s' not found in migrations_code.lua" % (e.label, e.get("convert")))
    if new_dump is not None:
        items, ents = dump_names(new_dump)
        for e in entries:
            t = e.to()
            if t and e.spec["mech"] == "alias" and t not in items:
                add("error", e.where(), "target_missing", "%s: target '%s' is not in the new dump" % (e.label, t))
            if t and e.spec["mech"] == "stub" and t not in ents:
                add("error", e.where(), "target_missing", "%s: target entity '%s' is not in the new dump" % (e.label, t))
            for n in e.dropped():
                if n in items or n in ents:
                    add("error", e.where(), "dropped_registered", "%s: '%s' is dropped but registered in the new dump" % (e.label, n))
                if n in new_dump.get("aliases", {}):
                    add("error", e.where(), "dropped_aliased", "%s: '%s' is dropped but has an alias in the new dump" % (e.label, n))
            if e.kind == "retire" and e.get("name") not in items:
                add("error", e.where(), "retire_missing", "%s: '%s' is not in the new dump" % (e.label, e.get("name")))
            if e.spec["ns"] == "item" and e.kind != "retire":
                for n in e.froms():
                    if n in items:
                        add("warning", e.where(), "old_name_registered", "%s: '%s' is registered in the new dump" % (e.label, n))
    if old_dumps:
        old_items, old_ents = set(), set()
        for d in old_dumps:
            i, en = dump_names(d)
            old_items |= i | set(a for a in d.get("aliases", {}) if isinstance(a, str))
            old_ents |= en
        for e in entries:
            for n in e.dropped():
                if n not in old_items and n not in old_ents:
                    add("warning", e.where(), "from_unseen", "%s: '%s' is in none of the old dumps (registered or aliased)" % (e.label, n))
            if e.kind in ("retire", "adopt", "convert_item"):
                continue
            pool = old_ents if e.spec["ns"] == "entity" else old_items
            for n in e.froms():
                if n not in pool:
                    add("warning", e.where(), "from_unseen", "%s: '%s' is in none of the old dumps (registered or aliased)" % (e.label, n))
    out += inert_by_gate(manifests, game_repo, new_dump)
    out += wrong_home(manifests)
    return out


ENTITY_CALL = re.compile(r"""(?:core|minetest)\s*\.\s*register_entity\s*\(\s*(?:(["'])(.*?)\1|([A-Za-z_][\w.]*))\s*,""", re.S)
STR_CONST = re.compile(r"""\b([A-Za-z_]\w*)\s*=\s*(["'])(.*?)\2""")


def literal_alias_names(game_repo):
    """Names covered by hand-written code under mods/.

    Old names of literal register_alias calls, plus entity names passed to
    register_entity as a literal or as a same-file string constant.
    """
    out = set()
    for dirpath, dirs, files in os.walk(os.path.join(game_repo, "mods")):
        dirs[:] = skip_dirs(dirpath, dirs, ("spec",))
        for f in files:
            if f.endswith(".lua") and f != "migrations.lua":
                with open(os.path.join(dirpath, f), encoding="utf-8", errors="replace") as fh:
                    code = strip_lua_comments(fh.read())
                out.update(m.group(2).lstrip(":") for m in ALIAS_CALL.finditer(code))
                consts = {m.group(1): m.group(3) for m in STR_CONST.finditer(code)}
                for m in ENTITY_CALL.finditer(code):
                    name = m.group(2) if m.group(2) is not None else consts.get(m.group(3))
                    if name:
                        out.add(name.lstrip(":"))
    return out


def wrong_home(manifests):
    """Flag cross-mod renames filed under the mod that owns the old name.

    Convention: the entry lives in the mod that owns the NEW name. The old
    mod may be gated, merged or removed, and its manifest goes with it.
    Same-mod renames and entries without a target are fine. Error when the
    old mod's manifest is gated (the entry is inert), else a warning.
    """
    out = []
    for m in manifests:
        for e in m.entries:
            to = e.to()
            if e.spec["ns"] is None or not isinstance(to, str) or ":" not in to:
                continue
            tmod = to.split(":", 1)[0]
            for n in e.froms():
                fmod = n.split(":", 1)[0] if isinstance(n, str) else None
                if fmod == e.mod and tmod != e.mod:
                    sev = "error" if e.gated else "warning"
                    out.append((
                        sev, e.where(), "wrong_home",
                        "%s: '%s' -> '%s' is filed under the old name's mod `%s`; move it to the manifest of `%s`%s" % (
                            e.label, n, to, e.mod, tmod, " (this one is gated, so it is inert)" if e.gated else ""),
                    ))
                    break
    return out


def inert_by_gate(manifests, game_repo, new_dump=None):
    """Warn for `from` names declared only in gated manifests.

    With the gate off (the default) such an entry registers nothing. A name
    is covered by an ungated entry, a literal register_alias, or (with a
    dump) a live alias or registration. Retire names get no dump cover: the
    entry itself registers them.
    """
    gated = [e for m in manifests if m.gate for e in m.entries]
    if not gated:
        return []
    covered = set()
    for e in active(manifests):
        covered.update(e.froms())
        covered.update(e.dropped())
        covered.update(adopted_names([e], "stub"))
        covered.update(adopted_names([e], "lbm"))
    covered |= literal_alias_names(game_repo)
    live = set()
    if new_dump is not None:
        items, ents = dump_names(new_dump)
        live = items | ents | set(a for a in new_dump.get("aliases", {}) if isinstance(a, str))
    out = []
    for e in gated:
        for n in e.froms():
            if n in covered or (n in live and e.kind != "retire"):
                continue
            out.append((
                "warning", e.where(), "inert_by_gate",
                "%s: '%s' is declared only in a manifest gated by `%s`, so it does nothing with the setting off; "
                "move it to an ungated manifest (the mod that owns the new name)" % (e.label, n, e.gated),
            ))
    return out


def render(manifests, findings, game_repo, gates_on):
    entries = [e for m in manifests for e in m.entries]
    by_kind = {}
    for e in entries:
        by_kind[e.kind] = by_kind.get(e.kind, 0) + 1
    out = ["# Manifest lint", ""]
    out.append("Manifests: %d (%s)." % (len(manifests), ", ".join(m.source for m in manifests) or "none"))
    out.append("Entries: %d (%s)." % (len(entries), ", ".join("%s %d" % kv for kv in sorted(by_kind.items())) or "none"))
    gated = [m for m in manifests if m.gate]
    if gated:
        out.append("Gated by a setting: %s. Gated manifests are %s in the other scripts%s." % (
            ", ".join("%s (`%s`)" % (m.mod, m.gate) for m in gated),
            "read" if gates_on else "skipped",
            "" if gates_on else " unless --gates-on is given"))
    out.append("")
    errs = [f for f in findings if f[0] == "error"]
    warns = [f for f in findings if f[0] == "warning"]
    infos = [f for f in findings if f[0] == "info"]
    extra = ", %d info" % len(infos) if infos else ""
    out.append("Findings: %d errors, %d warnings%s." % (len(errs), len(warns), extra))
    out.append("")
    for title, rows in (("Errors", errs), ("Warnings", warns), ("Info", infos)):
        if rows:
            out.append("## " + title)
            out.append("")
            out += ["- `%s` [%s] %s" % (w, c, m) for _, w, c, m in rows]
            out.append("")
    out.append("## Not checked")
    out.append("")
    out.append(
        "Registry checks that need the running game are not repeated here: targets of "
        "a live alias table, shadowed names, LBM names against the world ledger, retire "
        "groups and recycle outputs. The game runs them at startup. Pass `--new DUMP` for "
        "a dump-based target check and `--old DUMP` to see whether each `from` ever existed."
    )
    out.append("")
    return "\n".join(out)


# ---------------------------------------------------------------- scaffold

SCAFFOLD = """\
-- Migration manifest. Data only: no variables, calls or nil (see
-- mods/migrate/docs/REFERENCE.md). Check it with `devkit migration manifest`.
-- Every removed or renamed name needs one declared outcome. `since` is the
-- release that shipped the change. Aliases must point at the FINAL name.
--
-- Examples (copy, remove the leading dashes, edit):
--
-- { swap = "example_mod:old_node", to = "example_mod:new_node", as = "node", since = 48 },
-- { swap = { "example_mod:a", "example_mod:b" }, to = "example_mod:c", as = "item", since = 48 },
-- { swap = "example_mod:old_mob", to = "example_mod:mob", as = "entity", convert = "fix_mob", since = 48 },
-- { swap = "example_mod:old_gem", as = "item", inert = { inventory_image = "old_gem.png" }, since = 48 },
-- { swap = "example_mod:tool", as = "item", convert = "fix_tool", since = 48,
--   guard = { meta_missing = "wear_v2" } },
-- { swap = "example_mod:debug_wand", gone = "dev tool, never shipped", decided = "2026-12-12", since = 48 },
-- { kind = "adopt", since = 48, outcome = "lbm",
--   names = "example_mod:fix_nodes", impl = "example_mod/compat.lua" },
return {
    schema = 2,
    migrations = {
    },
}
"""


def scaffold():
    """Text of an empty, valid manifest with comments."""
    return SCAFFOLD


# ---------------------------------------------------------------- import

ALIAS_CALL = re.compile(
    r"""(?:core|minetest)\s*\.\s*register_alias(?:_force)?\s*\(\s*(["'])(.*?)\1\s*,\s*(["'])(.*?)\3\s*\)""", re.S
)


def strip_lua_comments(text):
    """Blank out comments (strings kept) but keep every newline, so line numbers hold."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c in "\"'":
            j = i + 1
            while j < n and text[j] != c and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            out.append(text[i : j + 1])
            i = j + 1
        elif text.startswith("--", i):
            m = re.compile(r"\[(=*)\[").match(text, i + 2)
            if m:
                close = "]" + m.group(1) + "]"
                end = text.find(close, m.end())
                end = n if end < 0 else end + len(close)
            else:
                end = text.find("\n", i)
                end = n if end < 0 else end
            out.append("\n" * text.count("\n", i, end))
            i = end
        else:
            out.append(c)
            i += 1
    return "".join(out)


def find_mod_dir(game_repo, mod):
    """mods/**/MOD that looks like a mod (has mod.conf or init.lua), or None."""
    for dirpath, dirs, files in os.walk(os.path.join(game_repo, "mods")):
        dirs[:] = skip_dirs(dirpath, dirs)
        if os.path.basename(dirpath) == mod and ("mod.conf" in files or "init.lua" in files):
            return dirpath
    return None


def mod_sources(moddir):
    """[(path relative to mods/..., text)] for every .lua file of the mod, sorted."""
    out = []
    for dirpath, dirs, files in os.walk(moddir):
        dirs[:] = skip_dirs(dirpath, dirs, ("spec",))
        for f in sorted(files):
            if f.endswith(".lua") and f != "migrations.lua":
                path = os.path.join(dirpath, f)
                with open(path, encoding="utf-8", errors="replace") as fh:
                    out.append((path, fh.read()))
    return out


def literal_aliases(moddir, game_repo):
    """Literal register_alias calls: [(old, new, 'file:line')] in source order."""
    out = []
    for path, text in mod_sources(moddir):
        code = strip_lua_comments(text)
        rel = os.path.relpath(path, game_repo).replace(os.sep, "/")
        for m in ALIAS_CALL.finditer(code):
            line = code.count("\n", 0, m.start()) + 1
            out.append((m.group(2).lstrip(":"), m.group(4).lstrip(":"), "%s:%d" % (rel, line)))
    return out


def since_of(snap, head_version):
    """Integer release for a snapshot: 2.1 -> 2; None (HEAD) -> the dev game_version."""
    if snap is None or snap.label == "HEAD":
        return head_version if isinstance(head_version, int) else 1
    return snap.version[0] if snap.version else 1


def first_since(snaps, has, head_version):
    """since_of() the oldest release that HAS holds for; a snapshot without a version only as a last resort."""
    found = [s for s in snaps if has(s)]
    numbered = [s for s in found if s.version or s.label == "HEAD"]
    return since_of((numbered or found or [None])[0], head_version)


def final_target(name, aliases, registered, limit=8):
    """Follow aliases to a registered name. Returns (final or None, hops)."""
    seen, hops, cur = {name}, 0, name
    while cur in aliases and hops < limit:
        cur = aliases[cur]
        hops += 1
        if cur in seen or not cur:
            return None, hops
        seen.add(cur)
        if cur in registered:
            return cur, hops
    return (cur if cur in registered else None), hops


def _lua_str(s):
    return '"%s"' % s.replace("\\", "\\\\").replace('"', '\\"')


def _lua_names(names, indent):
    if len(names) == 1:
        return _lua_str(names[0])
    pad = " " * (indent + 4)
    return "{\n" + "".join("%s%s,\n" % (pad, _lua_str(n)) for n in names) + " " * indent + "}"


def import_mod(game_repo, mod, dump, snaps):
    """Draft manifest text for MOD. Returns (text, counts).

    dump: the newest full registry dump (dict). snaps: history_names.Snapshot list,
    oldest first, HEAD last. Sources of names:
      literal   register_alias calls found in the mod's Lua files
      dump      aliases in the dump whose final target belongs to MOD (loop or helper
                registrations a text scan cannot see)
    Aliases become `swap` entries (schema 2; `as` node/item, grouped by kind, since and
    target) and point at the FINAL name. `since` is the label of the oldest snapshot that has the
    old name as an alias key (floor of 2.1 is 2; the dev build uses its game_version).
    Entities of MOD registered under another mod's namespace and the mod's own LBMs
    become `adopt` entries.
    """
    moddir = find_mod_dir(game_repo, mod)
    if moddir is None:
        raise ValueError("no mod directory named '%s' under %s/mods" % (mod, game_repo))
    nodes = set(dump.get("nodes", {}))
    items, ents = dump_names(dump)
    aliases = {k: v for k, v in dump.get("aliases", {}).items() if isinstance(k, str) and isinstance(v, str)}
    modof = {}
    for key in ITEM_KEYS:
        for n, d in dump.get(key, {}).items():
            modof[n] = d.get("modname", "")
    head_version = dump.get("meta", {}).get("game_version")

    source = {}  # old -> where it was found
    for old, new, where in literal_aliases(moddir, game_repo):
        if NAME_PAT.match(old):
            source.setdefault(old, ("literal", where, new))
    for old, new in aliases.items():
        if not NAME_PAT.match(old) or old in source:
            continue
        fin, _ = final_target(old, aliases, items)
        if fin and modof.get(fin) == mod:
            source[old] = ("dump", "loop or helper registration (from the dump)", new)

    def first_alias(old):
        return first_since(snaps, lambda s: old in s.aliases, head_version)

    groups, unresolved, flattened = {}, [], 0
    for old in sorted(source):
        how, where, new = source[old]
        fin, hops = final_target(old, aliases, items)
        if fin is None and new in items:
            fin, hops = new, 1
        if fin is None:
            unresolved.append((old, new, where))
            continue
        if hops > 1:
            flattened += 1
        kind = "node" if fin in nodes else "item"
        key = (kind, first_alias(old), fin)
        groups.setdefault(key, []).append((old, where, hops))

    parts = []
    for (kind, since, fin), rows in sorted(groups.items(), key=lambda kv: (kv[0][1], kv[0][2], kv[0][0])):
        names = [r[0] for r in rows]
        lines = ["        {"]
        for old, where, hops in rows:
            extra = " (chain of %d hops flattened)" % hops if hops > 1 else ""
            lines.append("            -- %s: %s%s" % (old, where, extra))
        lines += [
            "            swap = %s," % _lua_names(names, 12),
            "            to = %s," % _lua_str(fin),
            "            as = %s," % _lua_str(kind),
            "            since = %d," % since,
            "        },",
        ]
        parts.append("\n".join(lines))

    adopts, undeclarable = [], []
    for name in sorted(n for n, d in dump.get("entities", {}).items() if d.get("modname") == mod and n.split(":")[0] != mod and not n.startswith("__")):
        since = first_since(snaps, lambda s: s.entities.get(name) == mod, head_version)
        adopts.append(("stub", name, since, _impl_for(moddir, game_repo, name)))
    for lbm in dump.get("lbms", []):
        name = lbm.get("name", "").lstrip(":")
        if lbm.get("modname") != mod or name.startswith("migrate:"):
            continue
        since = first_since(snaps, lambda s: s.full and any(l.get("name", "").lstrip(":") == name for l in s.lbms), head_version)
        if NAME_PAT.match(name):
            adopts.append(("lbm", name, since, _impl_for(moddir, game_repo, name)))
        else:
            undeclarable.append(name)
    for outcome, name, since, impl in adopts:
        lines = [
            "        {",
            '            kind = "adopt",',
            "            since = %d," % since,
            "            outcome = %s," % _lua_str(outcome),
            "            names = %s," % _lua_str(name),
            "            impl = %s," % _lua_str(impl),
            "        },",
        ]
        parts.append("\n".join(lines))

    head = [
        "-- DRAFT from `devkit migration manifest --import %s`. Review every entry before committing." % mod,
        "-- `since` is the floor of the oldest dump label that has the alias (2.1 -> 2);",
        "-- the real release may be older. Aliases point at the final name.",
        "-- Entries below that are not renames were found in the dump and need a human:",
        "-- stubs and LBMs are adopted as they are, nothing is converted.",
    ]
    if unresolved:
        head.append("--")
        head.append("-- NEEDS A DECISION: alias targets that are not registered (add a rename,")
        head.append("-- retire, or dropped entry by hand):")
        for old, new, where in unresolved:
            head.append("--   %s -> %s (%s)" % (old, new or "(empty)", where))
    if undeclarable:
        head.append("--")
        head.append("-- LBMs the manifest grammar cannot name (not mod:name); adopt them once it can:")
        for name in undeclarable:
            head.append("--   %s" % name)
    body = "\n".join(parts)
    text = "\n".join(head) + "\nreturn {\n    schema = 2,\n    migrations = {\n" + (body + "\n" if body else "") + "    },\n}\n"
    counts = {
        "renames": sum(len(r) for r in groups.values()),
        "entries": len(groups) + len(adopts),
        "literal": sum(1 for v in source.values() if v[0] == "literal"),
        "dump": sum(1 for v in source.values() if v[0] == "dump"),
        "unresolved": len(unresolved),
        "flattened": flattened,
        "adopt": len(adopts),
        "undeclarable": len(undeclarable),
    }
    return text, counts


def _impl_for(moddir, game_repo, name):
    """First file of the mod that mentions the name as a literal, relative to mods/."""
    mods_dir = os.path.join(game_repo, "mods")
    for path, text in mod_sources(moddir):
        if name in text:
            return os.path.relpath(path, mods_dir).replace(os.sep, "/")
    return os.path.relpath(os.path.join(moddir, "init.lua"), mods_dir).replace(os.sep, "/")


# ---------------------------------------------------------------- ledger

LEDGER_HEAD = """\
# Names of the LBMs that migrate registers (one per line), committed so a
# name cannot vanish unnoticed. Name = migrate:<mod>_<key>_v<rev> (see
# sweep.lua lbm_name). `devkit migration manifest --ledger write` only ADDS names; remove one
# by hand, in a reviewed commit, after dropping the converter on purpose.
# A higher rev of the same converter keeps its older names valid.
# A line may end with the converter's source hash (`name sha256:...`); a
# changed converter under the same name warns `converter_changed_same_rev`.
"""


def ledger_names(manifests):
    """LBM names the manifests register: every convert_item entry, gated or not."""
    out = set()
    for m in manifests:
        for e in m.entries:
            if e.kind == "convert_item":
                out.add(lbm_name(e.mod, e.key, e.get("rev", 1)))
    return out


def read_ledger_hashes(path):
    """{name: converter hash or None} from the ledger file, or None when it does not exist."""
    try:
        with open(path, encoding="utf-8") as f:
            out = {}
            for ln in f:
                parts = ln.split()
                if parts and not parts[0].startswith("#"):
                    out[parts[0]] = parts[1] if len(parts) > 1 else None
            return out
    except FileNotFoundError:
        return None


def read_ledger(path):
    """Set of names in the ledger file, or None when it does not exist."""
    hashes = read_ledger_hashes(path)
    return None if hashes is None else set(hashes)


def ledger_disappeared(ledger, current):
    """Ledger names with no registration now, not even a higher rev of the same converter."""
    best = {}
    for n in current:
        m = re.match(r"^(.*_v)(\d+)$", n)
        if m:
            best[m.group(1)] = max(best.get(m.group(1), 0), int(m.group(2)))
    out = []
    for n in sorted(ledger):
        m = re.match(r"^(.*_v)(\d+)$", n)
        if not (m and best.get(m.group(1), 0) >= int(m.group(2))):
            out.append(n)
    return out


def ledger_text(names, hashes=None):
    hashes = hashes or {}
    return LEDGER_HEAD + "".join(n + (" " + hashes[n] if hashes.get(n) else "") + "\n" for n in sorted(names))


def ledger_check(manifests, path, label=None, hashes=None):
    """Returns (exit code, report text). HASHES maps LBM name -> current converter hash."""
    current = ledger_names(manifests)
    ledger = read_ledger(path)
    if ledger is None:
        return 2, "manifest: %s does not exist; run `devkit migration manifest --ledger write`\n" % path
    gone = ledger_disappeared(ledger, current)
    new = sorted(current - ledger)
    out = ["# LBM ledger", "", "Ledger: %s (%d names); manifests register %d." % (label or path, len(ledger), len(current)), ""]
    if gone:
        out.append("## Disappeared (%d)" % len(gone))
        out.append("")
        out += ["- `%s` is in the ledger but no convert_item entry registers it" % n for n in gone]
        out.append("")
    if new:
        out.append("## Not yet in the ledger (%d)" % len(new))
        out.append("")
        out += ["- `%s` (run `devkit migration manifest --ledger write` and commit)" % n for n in new]
        out.append("")
    old_hashes = read_ledger_hashes(path) or {}
    same_rev = sorted(n for n, h in (hashes or {}).items() if h and old_hashes.get(n) and old_hashes[n].lower() != h.lower())
    if same_rev:
        out.append("## Warnings (%d)" % len(same_rev))
        out.append("")
        out += ["- converter_changed_same_rev: `%s` converter changed since the ledger recorded it; bump `rev`" % n for n in same_rev]
        out.append("")
    if not gone and not new and not same_rev:
        out.append("No changes.")
        out.append("")
    return (1 if gone else 0), "\n".join(out)


def ledger_write(manifests, path, hashes=None):
    """Add current names to the ledger (never removes, never rewrites a recorded hash).

    HASHES maps LBM name -> converter hash, recorded for names that have none yet.
    Returns the sorted list of added names.
    """
    current = ledger_names(manifests)
    kept = read_ledger_hashes(path) or {}
    merged = {n: kept.get(n) or (hashes or {}).get(n) for n in set(kept) | current}
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(ledger_text(merged, merged))
    return sorted(current - set(kept))


def _write_out(text, path, force):
    if os.path.exists(path) and not force:
        sys.exit("manifest: %s exists; use --force to overwrite" % path)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Parse every mods/**/migrations.lua and run the static checks. "
        "Markdown on stdout; exit 1 on findings.",
        epilog="example: devkit migration manifest --old <dumps>/registry_OLD.json --new <dumps>/registry_HEAD.json",
    )
    ap.add_argument("--game-repo", "--root", default=None, help="game repo holding mods/ (default: .)")
    ap.add_argument("--version", type=int, help="current game version (adapter version()); entries with a newer `since` are errors")
    ap.add_argument("--old", action="append", default=[], metavar="DUMP", help="older dump; each `from` should appear in one (repeatable)")
    ap.add_argument("--new", metavar="DUMP", help="newest dump; targets must be registered in it (--import: the dump to read)")
    ap.add_argument("--gates-on", action="store_true", help="only changes the wording of the report")
    ap.add_argument("--scaffold", action="store_true", help="print an empty valid manifest with comments")
    ap.add_argument("--import", dest="import_mod", metavar="MOD", help="draft a manifest for MOD from its register_alias calls and the dumps")
    ap.add_argument("--dumps", metavar="DIR", help="history dumps for --import (default: the project's `dumps`)")
    ap.add_argument("--ledger", nargs="?", const="check", choices=("check", "write"), help="check (default) or write the project's `lbm_ledger`")
    ap.add_argument("--out", metavar="FILE", help="write the --scaffold or --import text here instead of stdout")
    ap.add_argument("--force", action="store_true", help="let --out overwrite a file")
    args = ap.parse_args(argv)
    args.game_repo = paths.resolve_game_repo(args.game_repo)
    if args.scaffold:
        text = scaffold()
        if args.out:
            _write_out(text, args.out, args.force)
        else:
            sys.stdout.write(text)
        return 0
    if not os.path.isdir(os.path.join(args.game_repo, "mods")):
        sys.exit("manifest: no mods/ directory under %s (run from the game repo or use --game-repo)" % args.game_repo)
    if args.import_mod:
        import history_names  # late: it imports this module

        dumps = args.dumps or paths.load(game_repo=args.game_repo).dumps
        snaps = history_names.load_snapshots(dumps, args.game_repo)
        dump = load_dump(args.new or os.path.join(dumps, "registry_HEAD.json"))
        try:
            text, c = import_mod(args.game_repo, args.import_mod, dump, snaps)
        except ValueError as err:
            sys.exit("manifest: %s" % err)
        if args.out:
            _write_out(text, args.out, args.force)
        else:
            sys.stdout.write(text)
        sys.stderr.write(
            "manifest: %s: %d aliases (%d literal, %d from the dump) in %d entries; %d unresolved, %d chains flattened; %d adopt, %d LBM names not declarable\n"
            % (args.import_mod, c["renames"], c["literal"], c["dump"], c["entries"] - c["adopt"], c["unresolved"], c["flattened"], c["adopt"], c["undeclarable"])
        )
        return 0
    manifests = find_manifests(args.game_repo)
    if args.ledger:
        proj = paths.load(game_repo=args.game_repo)
        path = proj.lbm_ledger
        label = proj.rel(path)
        bad = [m for m in manifests if m.errors]
        if bad:
            sys.stderr.write("manifest: %s does not parse; fix it first (run `devkit migration manifest --check`)\n" % bad[0].source)
            return 2
        if args.ledger == "write":
            import bake  # late: it imports this module

            added = ledger_write(manifests, path, bake.lbm_hashes(args.game_repo, manifests))
            sys.stdout.write("Ledger: %s written, %d names added.\n" % (label, len(added)))
            return 0
        import bake  # late: it imports this module

        code, text = ledger_check(manifests, path, label, bake.lbm_hashes(args.game_repo, manifests))
        (sys.stderr if code == 2 else sys.stdout).write(text)
        return code
    findings = lint(manifests, args.game_repo, args.version, [load_dump(p) for p in args.old], load_dump(args.new) if args.new else None)
    sys.stdout.write(render(manifests, findings, args.game_repo, args.gates_on))
    return 1 if any(f[0] == "error" for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
