"""`devkit migration manifest --add`: scaffold manifest entries and append them to the right manifest.

    devkit migration manifest --add rename FROM TO [--since N] [--dry-run]
    devkit migration manifest --add swap NAME --inert [--as node|item] [--since N] [--mod MOD] [--dry-run]
    devkit migration manifest --add swap NAME --gone REASON [--decided YYYY-MM-DD] [--since N] [--mod MOD] [--dry-run]
    devkit migration manifest --add swap NAME --convert ID --as item --since N [--rev N] [--guard-meta-missing KEY] [--mod MOD] [--dry-run]
    devkit migration manifest --add draft [--tag TAG ...] [--guesses] [--write]

`rename` declares FROM as an alias of TO in the UNGATED manifest of TO's mod
(created when missing); the entry's label is `<mod>/<first old name>`. `draft` does that for every UNCOVERED item name seen
in the chosen tag dumps and prints the rest as undecided; it previews unless
--write is given. Entries that need a decision (retire, dropped) are never
written. Everything is linted in memory first: new errors abort with no write.

`swap NAME --inert` declares NAME as an inert stand-in in the ungated manifest of
its own mod (or --mod). `as` and the visual fields come from the newest release dump
(`<dumps>/registry_<label>.json`, HEAD aside) that holds NAME; with none, give --as and the
entry is written as `inert = true` (the unknown texture). Authoring time only:
the runtime never reads dumps.

`swap NAME --gone REASON` declares NAME dropped (registers nothing; documents the
decision) in the same manifest. `--decided` defaults to today. It needs no dump,
but `--since` is required when NAME never appears in the dumps.

`swap NAME --convert ID` converts item NAME in place with the converter ID from the
mod's `migrations_code.lua` (write the converter first: lint reports `converter_missing`).
The entry key is ID (label `<mod>/ID`) and is permanent (it names the LBM and the stamp). The CLI
has no registry: it needs `--as item` unless a release dump holds NAME. Nodes are refused (P6).

Logic only; manifest_cmd.py wires the command line. Python 3 stdlib only.
"""

import datetime
import difflib
import json
import os
import re
import subprocess
import sys

import dumplib
import manifest

NO_ENTRY = "cannot find the end of the migrations list (expected '    },' then '}' at the end of the file)"
END_RE = re.compile(r"(\n[ \t]*\},[ \t]*\n\}[ \t]*\n?)\Z")
EMPTY = "return {\n    schema = 2,\n    migrations = {\n    },\n}\n"
HEADER = "-- Migration declarations for %s. Data only: see mods/migrate/docs/REFERENCE.md.\n"
MIG_DIR = os.path.dirname(os.path.abspath(__file__))


# Mirror of VISUAL_KEYS in retire.lua (a test compares them).
VISUAL_KEYS = [
    "tiles", "overlay_tiles", "special_tiles", "drawtype", "mesh", "node_box", "selection_box",
    "collision_box", "paramtype", "paramtype2", "use_texture_alpha", "light_source",
    "sunlight_propagates", "walkable", "color", "palette", "visual_scale", "inventory_image",
    "wield_image", "wield_scale",
]
ITEM_VISUAL_KEYS = ("inventory_image", "wield_image")
ENGINE_DEFAULTS = {"drawtype": "normal", "paramtype": "none", "paramtype2": "none"}
SECTIONS = (("nodes", "node"), ("craftitems", "item"), ("tools", "item"))


class AddError(Exception):
    """A guardrail refused the request; nothing was written."""


def synth(snap):
    """Dump-shaped dict for manifest.lint from a history snapshot."""
    return {
        "nodes": {n: {} for n in snap.items},
        "entities": {n: {} for n in snap.entities},
        "aliases": snap.aliases,
    }


def lint(ctx, manifests):
    """Set of (level, code, message) findings with the dumps applied."""
    old = [synth(s) for s in ctx.snaps[:-1]]
    found = manifest.lint(manifests, ctx.game_repo, None, old, synth(ctx.head))
    return {(lv, code, msg) for lv, _, code, msg in found}


def last_seen(ctx, name):
    """(index, label) of the newest dump that holds NAME as item or alias key; (None, None) if never."""
    rec = ctx.recs.get(("item", name))
    idx = rec.present() if rec else []
    return (idx[-1], ctx.snaps[idx[-1]].label) if idx else (None, None)


def since_from(ctx, idx):
    """Release after the snapshot at IDX (2.1 -> 3); None when it has no version number."""
    version = ctx.snaps[idx].version
    return version[0] + 1 if version else None


def near(ctx, name):
    return difflib.get_close_matches(name, list(ctx.head.items), n=3, cutoff=0.7)


class Plan:
    """Pending edits to manifest files, held in memory until write()."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.manifests = list(ctx.manifests)
        self.texts = {}  # rel path -> new text
        self.orig = {}  # rel path -> old text, None for a new file
        self.froms = set()
        self.notes = []
        self.expected = set()  # finding codes the plan causes by design

    def entries(self):
        return manifest.active(self.manifests, gates_on=True)

    def dest(self, tmod):
        """(Manifest or None, rel path) for TMOD; raise when it cannot take entries."""
        game_repo = self.ctx.game_repo
        moddir = manifest.find_mod_dir(game_repo, tmod)
        if moddir is None:
            raise AddError("no mod directory mods/**/%s (needs mod.conf or init.lua), so there is no manifest to write" % tmod)
        rel = os.path.relpath(os.path.join(moddir, "migrations.lua"), game_repo).replace(os.sep, "/")
        have = [m for m in self.manifests if m.source == rel]
        if not have:
            return None, rel
        mf = have[0]
        if mf.errors:
            raise AddError("%s does not parse (%s); fix it first (devkit migration manifest --check)" % (rel, mf.errors[0][2]))
        if mf.gate:
            raise AddError(
                "%s is gated by `%s`, so entries there do nothing with the setting off; "
                "move or ungate that manifest first, then retry" % (rel, mf.gate)
            )
        return mf, rel

    def text_of(self, rel):
        if rel in self.texts:
            return self.texts[rel]
        path = os.path.join(self.ctx.game_repo, rel)
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8", newline="") as f:
            return f.read()

    def append(self, tmod, rel, block):
        """Insert BLOCK (text of one entry, no trailing newline) at the end of the list."""
        text = self.text_of(rel)
        new_file = text is None
        if new_file:
            text = HEADER % tmod + EMPTY
        eol = "\r\n" if "\r\n" in text else "\n"
        text_in = text
        m = END_RE.search(text)
        if not m:
            raise AddError("%s: %s; add the entry by hand" % (rel, NO_ENTRY))
        out = text[: m.start(1)] + eol + block.replace("\n", eol) + text[m.start(1) :]
        mf = manifest.load_manifest(out, tmod, rel)
        if mf.errors:
            raise AddError("%s would not parse after the edit (%s); add the entry by hand" % (rel, mf.errors[0][2]))
        if rel not in self.orig:
            self.orig[rel] = None if new_file else text_in
        self.texts[rel] = out
        self.manifests = [x for x in self.manifests if x.source != rel] + [mf]

    def diff(self):
        out = []
        for rel in sorted(self.texts):
            old = self.orig[rel]
            a = [] if old is None else old.splitlines(True)
            b = self.texts[rel].splitlines(True)
            out += difflib.unified_diff(a, b, "/dev/null" if old is None else "a/" + rel, "b/" + rel)
        return "".join(l if l.endswith("\n") else l + "\n" for l in out)

    def write(self):
        for rel in sorted(self.texts):
            path = os.path.join(self.ctx.game_repo, rel)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8", newline="") as f:
                f.write(self.texts[rel])
            os.replace(tmp, path)


def check_rename(ctx, plan, frm, to):
    """Guardrails for FROM -> TO. Raise AddError on the first problem.

    Return (to, notes): TO may move to the final name when a declared rename
    already leaves it; NOTES describe chains the loader flattens.
    """
    notes = []
    for n in (frm, to):
        if not manifest.NAME_PAT.match(n):
            raise AddError("not a mod:name string: %s" % n)
    if frm == to:
        raise AddError("FROM and TO are the same name")
    head = ctx.head
    if to not in head.items:
        if to in head.aliases:
            final = manifest.final_target(to, head.aliases, head.items)[0]
            raise AddError(
                "%s is an alias in the HEAD dump (-> %s); aliases resolve one hop, so point FROM at the final name%s"
                % (to, head.aliases[to], " %s" % final if final else "")
            )
        hint = near(ctx, to)
        raise AddError("%s is not registered in the HEAD dump%s" % (to, "; similar: " + ", ".join(hint) if hint else ""))
    if frm in head.items:
        raise AddError("%s is still registered in the HEAD dump; an alias would shadow a live name (retire it instead?)" % frm)
    if frm in head.aliases:
        raise AddError("%s is already an alias in the HEAD dump (-> %s)" % (frm, head.aliases[frm]))
    entries = plan.entries()
    for n, e in manifest.declared_items(entries).items():
        if n == frm:
            raise AddError("%s is already declared by %s (%s %s)" % (frm, e.where(), e.kind, e.label))
        if n == to and e.spec["mech"] == "alias":
            if e.to() not in head.items:
                raise AddError("%s is itself renamed by %s (-> %s), which is not registered in the HEAD dump" % (to, e.label, e.to()))
            notes.append("%s is itself renamed by %s; pointed FROM at %s" % (to, e.label, e.to()))
            to = e.to()
    if frm in manifest.dropped_names(entries):
        raise AddError("%s is declared dropped by %s" % (frm, manifest.dropped_names(entries)[frm].label))
    if to in manifest.dropped_names(entries):
        raise AddError("%s is declared dropped by %s" % (to, manifest.dropped_names(entries)[to].label))
    for outcome in ("lbm", "stub"):
        if frm in manifest.adopted_names(entries, outcome):
            raise AddError("%s is already adopted (%s) by %s" % (frm, outcome, manifest.adopted_names(entries, outcome)[frm].label))
    if frm in manifest.literal_alias_names(ctx.game_repo):
        raise AddError("%s already has a literal register_alias in mods/" % frm)
    for e in entries:
        if e.spec["mech"] == "alias" and e.to() == frm:
            notes.append("%s points at %s; the loader flattens it to %s -> %s" % (e.label, frm, ", ".join(e.froms()), to))
    if frm in plan.froms:
        raise AddError("%s is already part of this run" % frm)
    return to, notes


def find_old_def(ctx, name):
    """(label, as_kind, def) for NAME from the release dumps, or None when none holds it.

    Newest dump with a usable look wins; when no dump has one, the newest dump that holds NAME.
    """
    try:
        paths = [p for p in dumplib.dump_files(ctx.dumps) if not dumplib.is_head(dumplib.stem_label(p))]
    except dumplib.DumpError as err:
        raise AddError(str(err))
    order = {os.path.realpath(s.path): i for i, s in enumerate(ctx.snaps)}
    paths.sort(key=lambda p: order.get(os.path.realpath(p), -1), reverse=True)
    first = None
    for path in paths:
        try:
            data = dumplib.read_json(path)
        except dumplib.DumpError as err:
            raise AddError(str(err))
        for sec, kind in SECTIONS:
            d = (data.get(sec) or {}).get(name)
            if not isinstance(d, dict):
                continue
            hit = (dumplib.dump_label(data, path), kind, d)
            if visual_from_def(kind, d):
                return hit
            first = first or hit
    return first


def visual_from_def(as_kind, d):
    """Ordered [(key, value)] visual fields of a dumped definition; empty and engine-default values dropped."""
    keys = VISUAL_KEYS if as_kind == "node" else ITEM_VISUAL_KEYS
    out = []
    for key in keys:
        val = d.get(key)
        if val in (None, "", [], {}) or ENGINE_DEFAULTS.get(key) == val:
            continue
        out.append((key, val))
    return out


def lua_value(v, indent=0):
    """Lua literal for a JSON value (ASCII only; lists and maps stay on one line)."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        if not v.isascii():
            raise AddError("non-ASCII text in a dumped visual (%r); write that entry by hand" % v)
        return '"%s"' % v.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    if isinstance(v, list):
        return "{ %s }" % ", ".join(lua_value(x) for x in v) if v else "{}"
    if isinstance(v, dict):
        items = []
        for k in sorted(v):
            key = k if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", k) else "[%s]" % lua_value(k)
            items.append("%s = %s" % (key, lua_value(v[k])))
        return "{ %s }" % ", ".join(items) if items else "{}"
    raise AddError("cannot write %r as Lua" % (v,))


def inert_block(name, as_kind, last_seen_n, visual, seen_label, note=None):
    """Text of one inert `swap` entry; VISUAL empty writes `inert = true`."""
    lines = ["        {"]
    if seen_label:
        lines.append("            -- last seen in tag %s" % seen_label)
    if note:
        lines.append("            -- %s" % note)
    lines += ['            swap = "%s",' % name, '            as = "%s",' % as_kind]
    if visual:
        lines.append("            inert = {")
        lines += ["                %s = %s," % (k, lua_value(v)) for k, v in visual]
        lines.append("            },")
    else:
        lines.append("            inert = true,")
    lines += ["            last_seen = %d," % last_seen_n, "        },"]
    return "\n".join(lines)


def check_inert(ctx, plan, name):
    """Guardrails for an inert stand-in. Raise AddError on the first problem."""
    if not manifest.NAME_PAT.match(name):
        raise AddError("not a mod:name string: %s" % name)
    entries = plan.entries()
    declared = manifest.declared_items(entries)
    if name in declared:
        e = declared[name]
        raise AddError("%s is already declared by %s (%s %s)" % (name, e.where(), e.kind, e.label))
    if name in ctx.head.items:
        raise AddError("%s is still registered in the HEAD dump; an inert stand-in would collide with it" % name)
    if name in ctx.head.aliases:
        raise AddError("%s is an alias in the HEAD dump (-> %s); an alias erases the identity an inert node keeps" % (name, ctx.head.aliases[name]))
    if name in manifest.dropped_names(entries):
        raise AddError("%s is declared dropped by %s" % (name, manifest.dropped_names(entries)[name].label))
    for outcome in ("lbm", "stub"):
        if name in manifest.adopted_names(entries, outcome):
            raise AddError("%s is already adopted (%s) by %s" % (name, outcome, manifest.adopted_names(entries, outcome)[name].label))
    if name in manifest.literal_alias_names(ctx.game_repo):
        raise AddError("%s already has a literal register_alias in mods/" % name)
    if name in plan.froms:
        raise AddError("%s is already part of this run" % name)


def plan_inert(ctx, plan, name, as_kind=None, since=None, mod=None):
    """Validate NAME and append an inert swap to the plan. Return a one-line summary."""
    check_inert(ctx, plan, name)
    found = find_old_def(ctx, name)
    visual, src = [], None
    if found:
        src, kind, d = found
        if as_kind and as_kind != kind:
            raise AddError("%s is a %s in the dump of %s; --as %s disagrees" % (name, kind, src, as_kind))
        as_kind = kind
        visual = visual_from_def(kind, d)
    elif as_kind is None:
        raise AddError(
            "no release dump in %s holds %s, so `as` and the look are unknown; "
            "pass --as node|item (the entry then uses the unknown texture)" % (ctx.dumps, name)
        )
    tmod = mod or name.split(":", 1)[0]
    mf, rel = plan.dest(tmod)
    idx, label = last_seen(ctx, name)
    if since is None:
        if label is None:
            raise AddError("%s never appears in the dumps; pass --since N" % name)
        since = since_from(ctx, idx)
        if since is None:
            raise AddError("last-seen label '%s' is not a release number; pass --since N" % label)
    note = None if visual else "no look in the dumps: the stand-in shows the unknown texture"
    plan.append(tmod, rel, inert_block(name, as_kind, since - 1, visual, label, note))
    plan.froms.add(name)
    plan.expected.add("retire_missing")
    return "%s inert (%s, since %d; look from %s) in %s" % (
        name, as_kind, since, "the dump of " + src if src else "nowhere", rel)


def gone_block(name, reason, decided, since, seen_label):
    """Text of one `gone` swap entry."""
    lines = ["        {"]
    if seen_label:
        lines.append("            -- last seen in tag %s" % seen_label)
    lines += [
        '            swap = "%s",' % name,
        "            since = %d," % since,
        "            gone = %s," % lua_value(reason),
        '            decided = "%s",' % decided,
        "        },",
    ]
    return "\n".join(lines)


def plan_gone(ctx, plan, name, reason, decided=None, since=None, mod=None):
    """Validate NAME and append a `gone` swap to the plan. Return a one-line summary."""
    if not reason.strip():
        raise AddError("--gone needs a non-empty reason")
    decided = decided or datetime.date.today().isoformat()
    if manifest._date(decided):
        raise AddError("--decided must be a date like YYYY-MM-DD")
    check_inert(ctx, plan, name)
    tmod = mod or name.split(":", 1)[0]
    mf, rel = plan.dest(tmod)
    idx, label = last_seen(ctx, name)
    if since is None:
        if label is None:
            raise AddError("%s never appears in the dumps; pass --since N" % name)
        since = since_from(ctx, idx)
        if since is None:
            raise AddError("last-seen label '%s' is not a release number; pass --since N" % label)
    plan.append(tmod, rel, gone_block(name, reason, decided, since, label))
    plan.froms.add(name)
    return "%s gone (since %d, decided %s) in %s" % (name, since, decided, rel)


def convert_block(name, convert, rev, guard, since):
    """Text of one in-place item `swap` entry with a converter."""
    lines = ["        {", '            swap = "%s",' % name, '            to = "%s",' % name,
             '            as = "item",', '            convert = "%s",' % convert, "            rev = %d," % rev]
    if guard:
        lines.append("            guard = { %s = %s }," % (guard[0], lua_value(guard[1])))
    lines += ["            since = %d," % since, "        },"]
    return "\n".join(lines)


def plan_convert(ctx, plan, name, convert, since=None, rev=1, guard=None, as_kind=None, mod=None):
    """Validate NAME and append an in-place item convert swap to the plan. Return a one-line summary."""
    if not manifest.ID_PAT.match(convert):
        raise AddError("--convert must be a converter id matching [a-z0-9_]+")
    if rev < 1:
        raise AddError("--rev must be 1 or more")
    if since is None:
        raise AddError("--since N is required for --convert (the release that ships the converter)")
    if not manifest.NAME_PAT.match(name):
        raise AddError("not a mod:name string: %s" % name)
    if as_kind == "node":
        raise AddError("convert_node_unsupported: %s: %s" % (name, manifest.NODE_CONVERT_MSG))
    found = find_old_def(ctx, name)
    if found and found[1] == "node":
        raise AddError("convert_node_unsupported: %s is a node in the dump of %s: %s" % (name, found[0], manifest.NODE_CONVERT_MSG))
    if not found and as_kind is None:
        raise AddError("the CLI has no registry to tell node from item, and no release dump holds %s; pass --as item" % name)
    if name not in ctx.head.items:
        hint = near(ctx, name)
        raise AddError("%s is not registered in the HEAD dump%s; convert changes an item in place "
                       "(renamed or removed? use `add rename` or --inert)" % (name, "; similar: " + ", ".join(hint) if hint else ""))
    entries = plan.entries()
    if name in manifest.dropped_names(entries):
        raise AddError("%s is declared dropped by %s" % (name, manifest.dropped_names(entries)[name].label))
    if name in plan.froms:
        raise AddError("%s is already part of this run" % name)
    tmod = mod or name.split(":", 1)[0]
    mf, rel = plan.dest(tmod)
    twin = next((e for e in (mf.entries if mf else []) if e.get("convert") == convert), None)
    if twin:
        raise AddError("converter '%s' is already used by %s in %s (it names the LBM and stamp: permanent)" % (convert, twin.label, rel))
    plan.append(tmod, rel, convert_block(name, convert, rev, guard, since))
    plan.froms.add(name)
    return "%s convert %s (item, rev %d, since %d) in %s" % (name, convert, rev, since, rel)


def cmd_swap(ctx, args, migrate):
    guard_args = [(k, v) for k, v in (("meta_missing", args.guard_meta_missing), ("meta_present", args.guard_meta_present)) if v]
    shapes = sum(1 for x in (args.inert, args.gone, args.convert) if x)
    if shapes != 1:
        raise AddError("give exactly one of --inert, --gone REASON or --convert ID; write other swap shapes by hand (see mods/migrate/docs/REFERENCE.md, \"Swap Shapes\")")
    if len(guard_args) > 1:
        raise AddError("give one of --guard-meta-missing or --guard-meta-present")
    if args.decided and not args.gone:
        raise AddError("--decided applies only to --gone")
    if (guard_args or args.rev is not None) and not args.convert:
        raise AddError("--rev and --guard-meta-* apply only to --convert")
    plan = Plan(ctx)
    if args.gone:
        if args.as_kind:
            raise AddError("--as does not apply to --gone")
        line = plan_gone(ctx, plan, args.name, args.gone, args.decided, args.since, args.mod)
    elif args.convert:
        line = plan_convert(ctx, plan, args.name, args.convert, args.since, 1 if args.rev is None else args.rev,
                            guard_args[0] if guard_args else None, args.as_kind, args.mod)
    else:
        line = plan_inert(ctx, plan, args.name, args.as_kind, args.since, args.mod)
    return finish(ctx, plan, not args.dry_run, ["add swap: " + line])


def entry_block(as_kind, since, frm, to, seen_label, note=None, last_seen=False):
    """Text of one `swap` entry. AS_KIND (node/item) is written out: the CLI has no registry to infer it from."""
    lines = ["        {"]
    if seen_label and not last_seen:
        lines.append("            -- last seen in tag %s" % seen_label)
    if note:
        lines.append("            -- %s" % note)
    lines += [
        '            swap = "%s",' % frm,
        '            to = "%s",' % to,
        '            as = "%s",' % as_kind,
        "            %s = %d," % ("last_seen" if last_seen else "since", since - 1 if last_seen else since),
        "        },",
    ]
    return "\n".join(lines)


def plan_rename(ctx, plan, frm, to, since=None, note=None):
    """Validate FROM -> TO and append the entry to the plan. Return a one-line summary."""
    to, notes = check_rename(ctx, plan, frm, to)
    tmod = to.split(":", 1)[0]
    mf, rel = plan.dest(tmod)
    idx, label = last_seen(ctx, frm)
    if since is None:
        if label is None:
            raise AddError("%s never appears in the dumps; pass --since N" % frm)
        since = since_from(ctx, idx)
        if since is None:
            raise AddError("last-seen label '%s' is not a release number; pass --since N" % label)
    # `as` has no craftitem or tool; both are items.
    as_kind = "node" if ctx.head.items[to][0] == "node" else "item"
    kind = "rename_" + as_kind
    plan.append(tmod, rel, entry_block(as_kind, since, frm, to, label, note, last_seen=True))
    plan.froms.add(frm)
    out = "%s -> %s (%s, since %d) in %s" % (frm, to, kind, since, rel)
    return out + "".join("\n  note: " + n for n in notes)


def run_manifest(game_repo):
    """Last 'Findings:' line of manifest.py run on GAME_REPO."""
    res = subprocess.run([sys.executable, os.path.join(MIG_DIR, "manifest.py"), "--game-repo", game_repo], capture_output=True, text=True)
    for line in res.stdout.splitlines():
        if line.startswith("Findings:"):
            return line
    return "no result (exit %d) %s" % (res.returncode, res.stderr.strip())


def finish(ctx, plan, write, lines):
    """Lint the plan in memory, print diff and lint summary, write when asked."""
    base = lint(ctx, ctx.manifests)
    now = lint(ctx, plan.manifests)
    new = sorted(now - base)
    waiting = [f for f in new if f[1] in plan.expected]
    new = [f for f in new if f[1] not in plan.expected]
    bad = [f for f in new if f[0] == "error"]
    print("\n".join(lines))
    print()
    sys.stdout.write(plan.diff())
    print()
    for lv, code, msg in new:
        print("  new %s [%s] %s" % (lv, code, msg))
    if waiting:
        print("  expected until the HEAD dump is regenerated with the new stand-in: %d x [%s]" % (len(waiting), waiting[0][1]))
    count = lambda s, lv: sum(1 for f in s if f[0] == lv)  # noqa: E731
    print("lint (in memory, with dumps): %d new errors, %d new warnings; before: %d errors, %d warnings" % (
        len(bad), count(new, "warning"), count(base, "error"), count(base, "warning")))
    if bad:
        raise AddError("lint found %d new error(s); nothing written: %s" % (len(bad), "; ".join("[%s] %s" % (f[1], f[2]) for f in bad)))
    if not write:
        print("preview only: nothing written")
        return 0
    plan.write()
    print("wrote: " + ", ".join(sorted(plan.texts)))
    print("devkit migration manifest --check: " + run_manifest(ctx.game_repo))
    return 0


def cmd_rename(ctx, args, migrate):
    plan = Plan(ctx)
    line = plan_rename(ctx, plan, args.frm, args.to, args.since)
    _, label = last_seen(ctx, args.frm)
    lines = ["add rename: " + line]
    if label:
        lines.append("last seen in tag %s" % label)
    return finish(ctx, plan, not args.dry_run, lines)


def candidate(ctx, migrate, row):
    """(target, note) for an UNCOVERED item row, or (None, why it needs a decision)."""
    rec = ctx.recs[("item", row["name"])]
    target, label = migrate.old_alias_target(ctx, rec)
    if target:
        return target, None
    target = migrate.same_base(ctx, row["name"])
    if target:
        return target, "GUESS: same base name; verify texture and recipe"
    return None, migrate.suggest(ctx, row)


def cmd_draft(ctx, args, migrate):
    labels = [s.label for s in ctx.snaps[:-1]]
    tags = args.tag or labels
    for t in tags:
        if t not in labels:
            raise AddError("unknown tag '%s'; dumps hold: %s" % (t, ", ".join(labels)))
    idx = {i for i, s in enumerate(ctx.snaps) if s.label in tags}
    rows = [r for r in ctx.rows if r["class"] == "UNCOVERED" and r["ns"] == "item" and idx & set(r["present"])]
    skipped_ents = sum(1 for r in ctx.rows if r["class"] == "UNCOVERED" and r["ns"] == "entity" and idx & set(r["present"]))
    plan = Plan(ctx)
    done, undecided, refused = [], [], []
    for r in sorted(rows, key=lambda r: r["name"]):
        target, how = candidate(ctx, migrate, r)
        if target is None:
            undecided.append((r["name"], how))
        elif how and not args.guesses:
            undecided.append((r["name"], "%s? (%s); rerun with --guesses to include" % (target, how)))
        else:
            try:
                done.append(plan_rename(ctx, plan, r["name"], target, note=how))
            except AddError as err:
                refused.append((r["name"], str(err)))
    lines = ["add draft: %s; %d UNCOVERED item names, %d entries drafted" % (
        "tags " + ", ".join(tags) if args.tag else "all %d tags" % len(tags), len(rows), len(done))]
    lines += ["  + " + d for d in done]
    for n, why in undecided:
        lines.append("  ? %s: needs a decision, %s (devkit migration manifest --why %s)" % (n, why, n))
    for n, why in refused:
        lines.append("  ! %s: skipped, %s" % (n, why))
    if skipped_ents:
        lines.append("  (%d UNCOVERED entity names skipped; see devkit migration manifest --todo)" % skipped_ents)
    if not done:
        print("\n".join(lines))
        print("nothing to write")
        return 0
    return finish(ctx, plan, args.write, lines)


def add_commands(addsub):
    """Define rename, swap and draft on the subparsers object ADDSUB."""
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


def main(ctx, args, migrate):
    """Entry point for --add (`migrate` is that module, for its suggestion helpers); return the exit code."""
    try:
        return {"rename": cmd_rename, "swap": cmd_swap, "draft": cmd_draft}[args.add_cmd](ctx, args, migrate)
    except AddError as err:
        sys.stderr.write("devkit migration manifest --add: %s\n" % err)
        return 2
