#!/usr/bin/env python3
"""Compare /dump_registry JSON files and report migration coverage.

Two dumps give one report (OLD -> NEW). Three or more (files, or a directory of
registry_*.json) are ordered by `meta.label` (see dumplib.py: numeric versions,
HEAD last; never `game_version`) and compared pair by pair: every consecutive
pair plus oldest -> newest (`--pairs all|consecutive|ends`, default all). A
section lists UNCOVERED names that only show up in consecutive pairs: names that
lived only in a middle dump, and aliases dropped between two dumps.

Every item or entity name present in OLD and absent in NEW is classified, and so
is every alias key of OLD that is gone from NEW (neither registered nor aliased):
  aliased        alias exists and its final target is registered in NEW
  stubbed entity entity still registered but reduced to a stub (see below)
  LBM            an LBM nodenames entry matches the old name or its groups
  declared       no alias or LBM in the dump, but a manifest entry (mods/*/migrations.lua)
                 names it; the entry is active (ungated, or --gates-on)
  dropped        a `dropped` manifest entry declares the name needs no outcome
                 (checked first; it never counts as UNCOVERED)
  UNCOVERED      none of the above (also: alias whose target is missing)
Names in both dumps are listed as "changed" when groups, description, stack_max
(both dumps must carry it), entity flags or `initial_properties` differ. Crafts
and the `migrate` section are compared when the dumps carry them (newer dumps).
Crafts covers machine crafts (the dump's `crafts`) and lost recipe lines (the
items' `made_by`, schema 2 and later).
Source manifests (mods/*/migrations.lua) describe the newest dump, so they are
applied only to pairs that end at the newest dump. Markdown goes to stdout.

Exit codes: 0 nothing UNCOVERED, 1 something UNCOVERED, 2 bad input. `dropped` never
changes the exit code. A name that is UNCOVERED only in a consecutive pair that
ends earlier counts only when it is still UNCOVERED against the newest dump
(registered again, aliased, LBM, declared or dropped there means covered).
"""

import argparse
import json
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bake  # noqa: E402
import dumplib  # noqa: E402
import manifest  # noqa: E402
import devroot  # noqa: F401,E402
import paths  # noqa: E402
import setting_gates  # noqa: E402

ITEM_KINDS = {"nodes": "node", "craftitems": "craftitem", "tools": "tool", "other_items": "item"}
ENTITY_KEYS = ("entities", "pipeworks_entities")
# An entity whose NEW callbacks are a strict subset of these is a stub.
STUB_CALLBACKS = {"on_activate", "on_deactivate", "on_step", "get_staticdata"}
CLASS_ORDER = ["UNCOVERED", "declared", "dropped", "aliased", "stubbed entity", "LBM"]
# Entity fields compared when both dumps carry them (newer dumps).
ENTITY_FLAGS = ("physical", "pointable", "is_visible")
# Guide entries made from drops and mapgen, not crafting recipes.
WORLD_RECIPES = ("ui:digging", "ui:mapgen_")


def fail(msg):
    """Report bad input on stderr and exit 2 (1 is reserved for findings)."""
    sys.stderr.write("registry_diff: %s\n" % msg)
    sys.exit(2)


def check_dump(data):
    if not isinstance(data.get("nodes"), dict):
        raise ValueError("not a /dump_registry file (no 'nodes' table)")


def load_all(paths, keep_order, game_repo=None):
    """Load, validate and order the dumps. Return (dumps, why the given order was kept)."""
    try:
        return dumplib.load_ordered(paths, keep_order, check_dump, game_repo)
    except dumplib.DumpError as err:
        fail(str(err))


def flat_items(dump):
    out = {}
    for key, kind in ITEM_KINDS.items():
        for name, d in dump.get(key, {}).items():
            out[name] = (kind, d)
    return out


def flat_entities(dump):
    out = {}
    for key in ENTITY_KEYS:
        out.update(dump.get(key, {}))
    return out


def resolve(name, aliases):
    """Follow alias hops. Return (final target, intermediate names, looped)."""
    path = [name]
    cur = aliases[name]
    while cur and cur in aliases and cur not in path:
        path.append(cur)
        cur = aliases[cur]
    return cur, path[1:], cur in path


def alias_cover(name, aliases, registered):
    """(covered, detail) for the alias key NAME.

    The engine resolves one hop on saved data, so only a registered direct
    target (or an empty one) covers the name.
    """
    target = aliases[name]
    if target == "" or target in registered:
        return True, target
    final, hops, looped = resolve(name, aliases)
    via = " (chain via %s)" % ", ".join(hops) if hops else ""
    if looped:
        return False, "alias loop" + via
    if hops and final in registered:
        return False, "alias chain to %s%s: the engine resolves one hop" % (final, via)
    return False, "alias target missing: %s%s" % (final, via)


def lbm_match(name, groups, lbms):
    """Return the name of the first LBM whose nodenames match, else None."""
    for lbm in lbms:
        for pat in lbm.get("nodenames", []):
            if pat == name:
                return lbm.get("name") or "(unnamed)"
            if pat.startswith("group:"):
                want = pat[6:].split(",")
                if all(groups.get(g, 0) for g in want):
                    return lbm.get("name") or "(unnamed)"
    return None


def dropped_class(dropped, name, new=None):
    """(class, detail) when the name is declared dropped, else None.

    Sources: an active `dropped` manifest entry (only passed for pairs that end
    at the newest dump), then the dump's own `migrate.dropped` list (newer dumps).
    """
    entry = (dropped or {}).get(name)
    if entry is not None:
        return "dropped", "%s at %s: %s" % (entry.label, entry.where(), entry.get("reason", "").strip() or "(no reason)")
    for row in ((new or {}).get("migrate") or {}).get("dropped") or []:
        if isinstance(row, dict) and row.get("name") == name:
            return "dropped", "%s (in dump, decided %s): %s" % (row.get("label", "?"), row.get("decided", "?"), (row.get("reason") or "").strip() or "(no reason)")
    return None


def owner_note(new, name):
    """' [owner X]' when NEW's `migrate.alias_owner` says a manifest or code entry owns the alias."""
    migrate = new.get("migrate")
    owners = migrate.get("alias_owner") if isinstance(migrate, dict) and migrate.get("present") else None
    own = owners.get(name) if isinstance(owners, dict) else None
    return " [owner %s]" % own if own and own != "unmanaged" else ""


def stub_props(new_def):
    """'; props: physical=false ...' from the NEW dump's entity flags; '' for older dumps."""
    got = ["%s=%s" % (k, "true" if new_def[k] else "false") for k in ENTITY_FLAGS if isinstance(new_def.get(k), bool)]
    return "; props: " + " ".join(got) if got else ""


def classify_item(name, kind, old_def, new_items, new, declared=None, dropped=None):
    hit = dropped_class(dropped, name, new)
    if hit:
        return hit
    aliases = new.get("aliases", {})
    if name in aliases:
        covered, detail = alias_cover(name, aliases, new_items)
        if not covered:
            return "UNCOVERED", detail
        if detail == "":
            return "aliased", "-> (empty target)" + owner_note(new, name)
        return "aliased", "-> %s, target exists%s" % (detail, owner_note(new, name))
    lbm = lbm_match(name, old_def.get("groups", {}), new.get("lbms", []))
    if lbm:
        return "LBM", lbm
    return declared_or(declared, name, "no alias, no LBM")


def declared_or(declared, name, detail):
    """UNCOVERED unless an active manifest entry names `name`."""
    entry = (declared or {}).get(name)
    if entry is None:
        return "UNCOVERED", detail
    target = entry.to()
    how = "%s %s" % (entry.kind, entry.label)
    return "declared", "%s%s at %s (dump has no trace: %s)" % (how, " -> " + target if target else "", entry.where(), detail)


def is_stub(old_def, new_def):
    old_cb, new_cb = set(old_def.get("callbacks", [])), set(new_def.get("callbacks", []))
    return new_cb < old_cb and new_cb <= STUB_CALLBACKS


def desc_changed(old, new, strict):
    if old == new:
        return False
    # The dump appends a mod label line in newer versions; ignore it.
    tag = new[len(old) + 1 :]
    return strict or not (new.startswith(old + "\n") and "\n" not in tag)


def group_delta(old, new):
    out = []
    for g in sorted(set(old) | set(new)):
        a, b = old.get(g), new.get(g)
        if a != b:
            out.append("-%s" % g if b is None else "+%s=%s" % (g, b) if a is None else "%s:%s->%s" % (g, a, b))
    return out


def changed_items(old_items, new_items, strict):
    rows = []
    for name in sorted(set(old_items) & set(new_items)):
        (_, o), (_, n) = old_items[name], new_items[name]
        notes = group_delta(o.get("groups", {}), n.get("groups", {}))
        if desc_changed(o.get("description", ""), n.get("description", ""), strict):
            notes.append("description")
        # stack_max only exists in newer dumps: compare when both have it.
        if "stack_max" in o and "stack_max" in n and o["stack_max"] != n["stack_max"]:
            notes.append("stack_max:%s->%s" % (o["stack_max"], n["stack_max"]))
        if notes:
            rows.append((name, notes))
    return rows


def short(v, limit=40):
    """Compact value text for a change note: scalars as is, tables/lists as `changed`."""
    if isinstance(v, (dict, list)):
        text = json.dumps(v, sort_keys=True, separators=(",", ":"))
        return text if len(text) <= limit else "changed"
    return json.dumps(v) if isinstance(v, str) else str(v).lower() if isinstance(v, bool) else str(v)


def prop_delta(old, new):
    """Notes for initial_properties keys that differ, e.g. `ip.visual:sprite->mesh`."""
    out = []
    for k in sorted(set(old) | set(new)):
        a, b = old.get(k), new.get(k)
        if a == b:
            continue
        if k not in new:
            out.append("-ip.%s" % k)
        elif k not in old:
            out.append("+ip.%s=%s" % (k, short(b)))
        else:
            out.append("ip.%s:%s->%s" % (k, short(a), short(b)))
    return out


def changed_entities(old_ents, new_ents):
    rows = []
    for name in sorted(set(old_ents) & set(new_ents)):
        o, n = old_ents[name], new_ents[name]
        notes = []
        if o.get("modname") != n.get("modname"):
            notes.append("modname:%s->%s" % (o.get("modname"), n.get("modname")))
        for key in ("visual",) + ENTITY_FLAGS:  # only when both dumps carry the field
            if key in o and key in n and o[key] != n[key]:
                notes.append("%s:%s->%s" % (key, short(o[key]), short(n[key])))
        if isinstance(o.get("initial_properties"), dict) and isinstance(n.get("initial_properties"), dict):
            notes += prop_delta(o["initial_properties"], n["initial_properties"])
        if notes:
            rows.append((name, notes))
    return rows


# ------------------------------------------------------------- crafts, migrate

def craft_groups(dump):
    """{(type, output): set of (items tuple, outputs)} from a dump's `crafts`, or None."""
    crafts = dump.get("crafts")
    if not isinstance(crafts, list):
        return None
    out = {}
    for c in crafts:
        if isinstance(c, dict):
            out.setdefault((c.get("type", "?"), c.get("output", "?")), set()).add(
                (tuple(c.get("items") or ()), c.get("outputs", 1))
            )
    return out


def recipe(sig):
    items, outputs = sig
    return "[%s]%s" % (", ".join(items), "" if outputs == 1 else " x%s outputs" % outputs)


def craft_diff(old, new):
    """Return (counts, lines) for added, removed and changed machine crafts, or None."""
    a, b = craft_groups(old), craft_groups(new)
    if a is None or b is None:
        return None
    added = removed = changed = 0
    lines = []
    for key in sorted(set(a) | set(b)):
        gone, came = sorted(a.get(key, set()) - b.get(key, set())), sorted(b.get(key, set()) - a.get(key, set()))
        if not gone and not came:
            continue
        kind = "changed" if gone and came else "removed" if gone else "added"
        changed, removed, added = changed + (kind == "changed"), removed + (kind == "removed"), added + (kind == "added")
        parts = ["-" + recipe(s) for s in gone] + ["+" + recipe(s) for s in came]
        lines.append("- `%s` (%s) %s: %s" % (key[1], key[0], kind, "; ".join(parts)))
    return {"added": added, "removed": removed, "changed": changed}, lines


def made_by(entry, ui):
    """The crafting recipe lines of a dumped item; UI includes the `ui:` ones."""
    return {r for r in entry.get("made_by") or () if not r.startswith(WORLD_RECIPES) and (ui or not r.startswith("ui:"))}


def machine_key(line):
    """A made_by line as (type, output, (items, count)), the shape of a craft_groups() row."""
    kind, _, rest = line.partition(": ")
    items, _, outputs = rest.rpartition(" -> ")
    outputs = outputs.split(" + ")
    return kind, outputs[0], (tuple(items.split(" + ")), len(outputs))


def recipe_diff(old, new):
    """Recipe lines lost by names that OLD and NEW both register.

    Machine crafts that craft_diff() lists as gone are counted, not repeated.
    """
    schemas = [(d.get("meta") or {}).get("schema") or 1 for d in (old, new)]
    missing = [d["_label"] for d, s in zip((old, new), schemas) if s < 2]
    if missing:
        return {"missing": missing}
    ui_missing = [d["_label"] for d, s in zip((old, new), schemas) if s < 3]
    a, b = craft_groups(old), craft_groups(new)
    if a is None or b is None:
        a = b = {}  # machine crafts are not compared: nothing to skip or count
    listed = {(k[0], k[1], sig) for k in a for sig in a[k] - b.get(k, set())}  # shown as gone
    had_machine, has_machine = ({k[1].split(" ")[0] for k in c} for c in (a, b))
    old_items, new_items = flat_items(old), flat_items(new)
    rows = []  # (recipes left, name, lines to list, machine lines not repeated)
    for name in sorted(set(old_items) & set(new_items)):
        before = made_by(old_items[name][1], not ui_missing)
        after = made_by(new_items[name][1], not ui_missing)
        # A `ui:` line or a machine craft that only NEW records still makes the name.
        left = len(made_by(new_items[name][1], True)) or int(name in has_machine)
        lost = before - after
        lines = sorted(r for r in lost if machine_key(r) not in listed)
        none_left = not left and (bool(before) or name in had_machine)
        if lines or none_left:
            rows.append((left, name, lines, len(lost) - len(lines)))
    rows.sort(key=lambda r: (bool(r[0]), r[1]))
    return {"missing": [], "ui_missing": ui_missing, "rows": rows}


def render_recipes(res, max_changed):
    """Markdown lines for the recipe_diff() result."""
    if res["missing"]:
        return ["Recipes not compared: no `made_by` data in %s (dump schema 2 or later carries it; dump again)."
                % ", ".join(res["missing"])]
    rows = res["rows"]
    scope = "of names registered in both dumps"
    if res["ui_missing"]:
        none, left = "no core or machine recipe left", "no recipe lines lost in core and machine recipes"
    else:
        none, left = "no recipe left", "no recipe lines lost"
    if rows:
        out = ["Lost recipes %s: %d names, %d with %s." % (scope, len(rows), sum(not r[0] for r in rows), none)]
    else:
        out = ["Recipes: %s %s." % (left, scope)]
    if res["ui_missing"]:
        out.append("Inventory-guide (`ui:`) recipes not compared: %s older than dump schema 3." % ", ".join(res["ui_missing"]))
    if not rows:
        return out
    out.append("")
    shown = rows if not max_changed else rows[:max_changed]
    for count, name, lines, machine in shown:
        parts = ["`%s`" % r for r in lines]
        if machine:
            parts.append("%d machine craft%s listed above" % (machine, "" if machine == 1 else "s"))
        head = "%d left" % count if count else "**%s**" % none
        out.append("- `%s` (%s)%s" % (name, head, ": " + "; ".join(parts) if parts else ""))
    if len(shown) < len(rows):
        out.append("- ... %d more (use --max-changed 0 for all)" % (len(rows) - len(shown)))
    return out


def migrate_diff(old, new):
    """Lines describing changes of the `migrate` section, or None when neither dump has one."""
    mo, mn = old.get("migrate") or {}, new.get("migrate") or {}
    po, pn = bool(mo.get("present")), bool(mn.get("present"))
    if not po and not pn:
        return None
    if not po:
        owners = mn.get("alias_owner") or {}
        kinds = Counter(e.get("kind", "?") for e in mn.get("entries") or [])
        managed = sum(1 for v in owners.values() if v != "unmanaged")
        return ["migrate appears: %d entries (%s), %d dropped names, %d of %d aliases owned by a manifest, "
                "%d errors; the older dump has none, so nothing else is compared" % (len(mn.get("entries") or []), ", ".join("%s %d" % kv for kv in sorted(kinds.items())) or "none",
                                len(mn.get("dropped") or []), managed, len(owners), (mn.get("counts") or {}).get("errors", 0))]
    if not pn:
        return ["migrate is gone from the newer dump"]
    lines = []
    oo, on = mo.get("alias_owner") or {}, mn.get("alias_owner") or {}
    for name in sorted(set(oo) & set(on)):
        if oo[name] != on[name]:
            lines.append("alias owner `%s`: %s -> %s" % (name, oo[name], on[name]))
    for name in sorted(set(on) - set(oo)):
        lines.append("alias added `%s` (owner %s)" % (name, on[name] or "unmanaged"))
    for name in sorted(set(oo) - set(on)):
        lines.append("alias removed `%s` (owner was %s)" % (name, oo[name] or "unmanaged"))
    eo = {e.get("label"): e for e in mo.get("entries") or []}
    en = {e.get("label"): e for e in mn.get("entries") or []}
    for label in sorted(set(eo) | set(en)):
        if label not in en:
            lines.append("entry `%s` removed" % label)
        elif label not in eo:
            lines.append("entry `%s` added (%s, since %s)" % (label, en[label].get("kind", "?"), en[label].get("since", "?")))
        else:
            notes = ["%s:%s->%s" % (k, eo[label].get(k), en[label].get(k)) for k in ("kind", "outcome", "since", "from") if eo[label].get(k) != en[label].get(k)]
            if notes:
                lines.append("entry `%s` changed: %s" % (label, "; ".join(notes)))
    do = {r.get("name"): r for r in mo.get("dropped") or [] if isinstance(r, dict)}
    dn = {r.get("name"): r for r in mn.get("dropped") or [] if isinstance(r, dict)}
    for name in sorted(set(do) | set(dn)):
        if name not in dn:
            lines.append("dropped name `%s` removed" % name)
        elif name not in do:
            lines.append("dropped name `%s` added (%s)" % (name, (dn[name].get("reason") or "").strip() or "no reason"))
        elif do[name].get("reason") != dn[name].get("reason"):
            lines.append("dropped name `%s`: reason changed" % name)
    return lines


# ------------------------------------------------------------------- one pair

def removed_rows(old, new, entries):
    """Classify what OLD had and NEW lacks: items, dropped aliases, entities."""
    old_items, new_items = flat_items(old), flat_items(new)
    old_ents, new_ents = flat_entities(old), flat_entities(new)
    decl_items, decl_ents = manifest.declared_items(entries), manifest.declared_entities(entries)
    dropped = manifest.dropped_names(entries)
    removed = []  # (class, detail, name, kind)
    for name in sorted(set(old_items) - set(new_items)):
        kind, d = old_items[name]
        removed.append(classify_item(name, kind, d, new_items, new, decl_items, dropped) + (name, kind))
    # Alias keys that were only aliases in OLD and are now neither registered nor aliased.
    old_al, new_al = old.get("aliases", {}), new.get("aliases", {})
    for name in sorted(old_al):
        if name in old_items or name in new_items or name in new_al or not dumplib.NAME_RE.match(name):
            continue
        hit = dropped_class(dropped, name, new)
        if not hit:
            hit = declared_or(decl_items, name, "alias dropped (was -> %s), no alias, no LBM" % (old_al[name] or "(empty)"))
            if hit[0] == "UNCOVERED" and lbm_match(name, {}, new.get("lbms", [])):
                hit = ("LBM", lbm_match(name, {}, new.get("lbms", [])))
        removed.append(hit + (name, "alias"))
    for name in sorted(old_ents):
        if name not in new_ents:
            hit = dropped_class(dropped, name, new) or declared_or(decl_ents, name, "entity gone, no stub")
            removed.append(hit + (name, "entity"))
        elif is_stub(old_ents[name], new_ents[name]):
            cbs = ", ".join(new_ents[name].get("callbacks", [])) or "none"
            removed.append(("stubbed entity", "callbacks now: " + cbs + stub_props(new_ents[name]), name, "entity"))
    removed.sort(key=lambda r: (CLASS_ORDER.index(r[0]), r[2]))
    return removed


def diff_pair(old, new, strict, entries):
    """All findings for one OLD -> NEW pair as a dict."""
    removed = removed_rows(old, new, entries)
    rows = changed_entities(flat_entities(old), flat_entities(new)) + changed_items(flat_items(old), flat_items(new), strict)
    return {
        "old": old["_label"], "new": new["_label"], "removed": removed, "changed": rows,
        "counts": Counter(r[0] for r in removed), "crafts": craft_diff(old, new), "recipes": recipe_diff(old, new), "migrate": migrate_diff(old, new),
        "crafts_missing": [d["_label"] for d in (old, new) if not isinstance(d.get("crafts"), list)],
        "old_dump": old,
    }


def render_pair(res, max_changed, level=1):
    """Markdown for one pair. level 1 = standalone report, level 2 = part of a multi report."""
    h = "#" * level
    sub = "#" * (level + 1)
    removed, rows, counts = res["removed"], res["changed"], res["counts"]
    out = ["%s Registry diff: %s -> %s" % (h, res["old"], res["new"]), ""]
    out.append("Removed or stubbed names: %d (%s)" % (len(removed), ", ".join("%s %d" % (c, counts[c]) for c in CLASS_ORDER)))
    out.append("Changed names: %d" % len(rows))
    out += ["", "%s Removed or stubbed names" % sub, ""]
    if removed:
        out += ["| Class | Name | Kind | Detail |", "| --- | --- | --- | --- |"]
        out += ["| %s | `%s` | %s | %s |" % (c, n, k, d.replace("|", "/")) for c, d, n, k in removed]
    else:
        out.append("None.")

    out += ["", "%s Changed" % sub, ""]
    if rows:
        sig = Counter(t.split(":")[0] if t.startswith("modname") else t for _, notes in rows for t in notes)
        out.append("Most common changes: " + ", ".join("`%s` x%d" % t for t in sig.most_common(8)))
        out.append("")
        shown = rows if not max_changed else rows[:max_changed]
        out += ["- `%s`: %s" % (n, "; ".join(notes)) for n, notes in shown]
        if len(shown) < len(rows):
            out.append("- ... %d more (use --max-changed 0 for all)" % (len(rows) - len(shown)))
    else:
        out.append("None.")

    out += ["", "%s Crafts" % sub, ""]
    if res["crafts"] is None:
        out.append("Not compared: no `crafts` list in %s (newer dumps carry it)." % ", ".join(res["crafts_missing"]))
    elif not res["crafts"][1]:
        out.append("No machine craft differences.")
    else:
        c, lines = res["crafts"]
        out += ["Machine crafts: %d added, %d removed, %d changed." % (c["added"], c["removed"], c["changed"]), ""]
        shown = lines if not max_changed else lines[:max_changed]
        out += shown
        if len(shown) < len(lines):
            out.append("- ... %d more (use --max-changed 0 for all)" % (len(lines) - len(shown)))
    out += [""] + render_recipes(res["recipes"], max_changed)
    out += ["", "%s Migrate section" % sub, ""]
    if res["migrate"] is None:
        out.append("Not compared: neither dump has a live `migrate` section (newer dumps, taken with migrate loaded).")
    elif not res["migrate"]:
        out.append("No change in alias owners, entries or dropped names.")
    else:
        shown = res["migrate"] if not max_changed else res["migrate"][:max_changed]
        out += ["- " + x for x in shown]
        if len(shown) < len(res["migrate"]):
            out.append("- ... %d more (use --max-changed 0 for all)" % (len(res["migrate"]) - len(shown)))
    return "\n".join(out) + "\n"


# ------------------------------------------------------------- multi-dump run

def pair_plan(n, mode):
    """Index pairs (i, j) to compare, oldest->newest first, as (pair, kind)."""
    if n == 2:
        return [((0, 1), "ends")]
    cons = [((i, i + 1), "consecutive") for i in range(n - 1)]
    ends = [((0, n - 1), "ends")]
    return {"all": ends + cons, "consecutive": cons, "ends": ends}[mode]


def newest_status(row, newest, entries):
    """Where a name that vanished in some pair stands against the newest dump + manifests."""
    cls, detail, name, kind = row
    if kind == "entity":
        if name in flat_entities(newest):
            return "registered", "registered in %s" % newest["_label"]
        hit = dropped_class(manifest.dropped_names(entries), name, newest) or declared_or(manifest.declared_entities(entries), name, "")
        return hit[0], hit[1]
    items = flat_items(newest)
    if name in items:
        return "registered", "registered in %s" % newest["_label"]
    if name in newest.get("aliases", {}):
        return "aliased", "alias in %s" % newest["_label"]
    hit = dropped_class(manifest.dropped_names(entries), name, newest)
    if hit:
        return hit[0], hit[1]
    if lbm_match(name, {}, newest.get("lbms", [])):
        return "LBM", lbm_match(name, {}, newest.get("lbms", []))
    hit = declared_or(manifest.declared_items(entries), name, "")
    return hit[0], hit[1]


def summarize(results, kinds, newest, entries, why_kept):
    """Return (markdown lines, number of findings that should fail the run)."""
    last = newest["_label"]
    out = ["## Pairs", "", "| Pair | Kind | Removed or stubbed | UNCOVERED | Changed |", "| --- | --- | --- | --- | --- |"]
    for res, kind in zip(results, kinds):
        out.append("| %s -> %s | %s | %d | %d | %d |" % (res["old"], res["new"], kind, len(res["removed"]), res["counts"]["UNCOVERED"], len(res["changed"])))
    ends_seen = "ends" in kinds
    ends_unc = set()
    for res, kind in zip(results, kinds):
        if kind == "ends":
            ends_unc |= {(r[2], r[3]) for r in res["removed"] if r[0] == "UNCOVERED"}
    only = []  # (pair label, row, newest status)
    for res, kind in zip(results, kinds):
        if kind != "consecutive":
            continue
        for r in res["removed"]:
            if r[0] != "UNCOVERED" or (r[2], r[3]) in ends_unc:
                continue
            only.append(("%s -> %s" % (res["old"], res["new"]), r, newest_status(r, newest, entries)))
    seen, uniq = set(), []
    for pair, r, st in only:
        if (r[2], r[3], pair) not in seen:
            seen.add((r[2], r[3], pair))
            uniq.append((pair, r, st))
    out += ["", "## UNCOVERED only in consecutive pairs", ""]
    fails = 0
    if not ends_seen:
        out.append("Not computed: `--pairs consecutive` skips oldest -> newest, so a name cannot be told apart from one the "
                   "ends pair already shows. The UNCOVERED rows of each pair above are all there is.")
    elif not uniq:
        out.append("None. Every UNCOVERED name of a consecutive pair is also UNCOVERED in oldest -> newest, or there is none.")
    else:
        out.append("Names that vanished in a pair that does not span the whole range: they lived only in a middle dump, or an "
                   "alias was dropped between two dumps. Manifests are applied only to pairs that end at %s, so the last "
                   "column says where the name stands against %s and the manifests." % (last, last))
        out += ["", "| Pair | Name | Kind | Detail | Against %s |" % last, "| --- | --- | --- | --- | --- |"]
        for pair, r, st in uniq:
            out.append("| %s | `%s` | %s | %s | %s: %s |" % (pair, r[2], r[3], r[1].replace("|", "/"), "**UNCOVERED**" if st[0] == "UNCOVERED" else st[0], (st[1] or "-").replace("|", "/")))
            fails += st[0] == "UNCOVERED"
    # Pairs that end at the newest dump already have the manifests applied.
    at_newest = sum(res["counts"]["UNCOVERED"] for res in results if res["new"] == last)
    fails += at_newest
    uncovered_total = sum(res["counts"]["UNCOVERED"] for res in results)
    summary = "Summary: %d dumps, %d pairs | UNCOVERED rows %d, in pairs ending at %s %d | only in consecutive pairs %d " \
        "(still UNCOVERED against %s: %d)" % (len(set(r["old"] for r in results) | set(r["new"] for r in results)), len(results),
                                              uncovered_total, last, at_newest, len(uniq) if ends_seen else 0, last,
                                              fails - at_newest)
    out = [summary, ""] + out
    if why_kept:
        out += ["", "Dump order kept as given (%s)." % why_kept]
    return out, fails


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Classify names removed between /dump_registry JSON files "
        "(aliased / stubbed entity / LBM / dropped / UNCOVERED) and list changed attributes. "
        "Two dumps give one report; three or more compare consecutive pairs and oldest -> newest. "
        "Markdown report on stdout; exit 1 if anything is UNCOVERED.",
        epilog="examples: registry_diff.py dumps/registry_OLD.json dumps/registry_HEAD.json > diff.md\n"
        "          registry_diff.py util/migration/dumps",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("dumps", nargs="+", help="two or more registry_<label>.json files, or a directory of them")
    ap.add_argument("--pairs", choices=("all", "consecutive", "ends"), default="all",
                    help="with 3+ dumps: every consecutive pair plus oldest->newest (all, default), consecutive only, or oldest->newest only")
    ap.add_argument("--keep-order", action="store_true",
                    help="keep the given order instead of sorting by label (also kept when a label is not a version)")
    ap.add_argument("--strict-desc", action="store_true", help="count the appended mod-label line as a description change")
    manifest.add_manifest_args(ap)
    ap.add_argument("--game-repo", "--root", default=None, help="game repo holding mods/ (default: .)")
    ap.add_argument("--max-changed", type=int, default=200, metavar="N", help="cap the changed list (0 = no cap, default 200)")
    args = ap.parse_args(argv)
    args.game_repo = paths.resolve_game_repo(args.game_repo)

    dumps, why = load_all(args.dumps, args.keep_order, args.game_repo)
    if len(dumps) < 2:
        fail("need at least two dumps (or a directory holding them), got %d" % len(dumps))
    entries = []
    if not args.no_manifests and os.path.isdir(os.path.join(args.game_repo, "mods")):
        entries = bake.with_managed(args.game_repo, manifest.active(manifest.find_manifests(args.game_repo), args.gates_on))

    # Only the newest dump is read: HEAD's gates explain what looks gone there.
    newest = dumps[-1]
    warnings = setting_gates.warnings(args.game_repo, (newest.get("meta") or {}).get("commit"),
                                      set(flat_items(newest)) | set(flat_entities(newest)))
    notes = ["## Warnings", ""] + ["- " + w for w in warnings] + [""] if warnings else []
    for warning in warnings:
        sys.stderr.write("registry_diff: warning: %s\n" % warning)

    n = len(dumps)
    plan = pair_plan(n, args.pairs)
    results, kinds = [], []
    for (i, j), kind in plan:
        # The manifests describe the checked-out (newest) game: only pairs ending there use them.
        res = diff_pair(dumps[i], dumps[j], args.strict_desc, entries if j == n - 1 else [])
        results.append(res)
        kinds.append(kind)

    if n == 2:
        title, rest = render_pair(results[0], args.max_changed).split("\n", 1)
        sys.stdout.write("\n".join([title, ""] + notes) + rest if notes else title + "\n" + rest)
        return 1 if results[0]["counts"]["UNCOVERED"] else 0

    labels = [d["_label"] for d in dumps]
    out = ["# Registry diff: %s" % " -> ".join(labels), ""]
    lines, fails = summarize(results, kinds, dumps[-1], entries, why)
    out += lines + ([""] + notes[:-1] if notes else [])
    for res, kind in zip(results, kinds):
        out += ["", render_pair(res, args.max_changed, 2).rstrip("\n")]
        out[-1] = out[-1].replace("## Registry diff: ", "## Pair (%s): " % kind, 1)
    sys.stdout.write("\n".join(out) + "\n")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
