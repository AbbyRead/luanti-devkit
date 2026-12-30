#!/usr/bin/env python3
"""Bake marker, tool side (PLAN 6.1/6.2): read it, hash the sources, check it.

The marker `migrate_baked.lua` sits at the root of the baked mod (found by file
name). baked.lua is the runtime reader; this module mirrors its validation.

source_hash = "sha256:" + sha256 of canonical JSON of
  { "v": 1,
    "manifests": { mod: { "gate": setting|null, "entries": [ {kind, raw} ] } },
    "code":      { mod: sha256 of the token stream of migrations_code.lua } }
- mods sorted by name; entries in file order; swap entries hashed as expanded.
- entries with `replaces_baked` (own flag or manifest flag) are left out, and
  the key `replaces_baked` and `note` are dropped from the rest: replacing a
  name or editing a note must not make the marker stale.
- code is hashed as tokens (comments and layout ignored), whole file, because
  a converter may use file-level locals.
marker.converters[mod/key] = sha256 of that converter function's tokens; it is
only used to say WHICH converter changed when the source_hash differs.

Limits: the hash is conservative (any other field change is stale); it does not
check that marker.names matches the entries (the baker derives both).
CLI: bake.py [--game-repo DIR] [--hash]   print the marker state; --hash prints the
current source_hash only. Exit 0 fine or no bake, 1 stale or broken, 2 bad input.

Generator (T11 aliases, T12 inert stand-ins and entity stubs, T15 entity converters, T15b item converters; `devkit migration manifest --bake` is the front door):
  bake(game_repo, dest, game_version, guard=True, allow_partial=False, dry_run=False)
writes DEST/{init.lua, migrate_baked.lua, mod.conf}. Bakeable: swaps that expand
to the alias kinds, inert stand-ins and entity stubs (with or without a converter
id; migrations_code.lua is copied whole to converters/<mod>.lua) and item
converters (`convert_item`: sweep.lua is copied whole to the baked mod, init.lua
feeds it the same deps and registers the join handler and the container LBMs
under the live names). `adopt` and `dropped` do nothing at runtime and are
ignored. Anything else is NOT baked, and a baked world parses no manifest
without `replaces_baked`, so those entries would stop registering: the bake
refuses unless allow_partial. A gated item converter is not baked (the marker
would list an LBM the gate can leave unregistered). Gated manifests otherwise
bake inside the same setting check the live loader uses. A chain that changes
with a gate state is refused. A ledger name that the bake would drop is an
error; a converter that changed under the same LBM name (`rev`) is the warning
`converter_changed_same_rev` (ledger hash and marker hash).
"""

import argparse
import copy
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dumplib  # noqa: E402
import converter_lint  # noqa: E402
import manifest  # noqa: E402
import devroot  # noqa: F401,E402
import paths  # noqa: E402

FILE = "migrate_baked.lua"
HEADER = "-- BAKED by migrate bake"
SCHEMA = 1
HASH_VERSION = 1
KEYS = {"schema", "baked_by", "game_version", "source_hash", "names", "lbms", "converters"}
NAME_RE = re.compile(r"^\w+:\w+$")
LBM_RE = re.compile(r"^migrate:\w+$")
HASH_RE = re.compile(r"^sha256:[0-9a-fA-F]+$")
CONV_RE = re.compile(r"^\w+/\w+$")
DROPPED_KEYS = ("replaces_baked", "note")
BAKED_BY = "migrate bake 1"
COMMAND = "devkit migration manifest --bake"
HEADER_LINE = HEADER + ". Do not edit; regenerate with `%s`." % COMMAND
NO_EFFECT = ("adopt", "dropped")  # mechs with no runtime registration


# ---------------------------------------------------------------- marker


def check_marker(data):
    """Return (marker dict, None) or (None, why); same rules as baked.lua `parse`."""
    if not isinstance(data, dict):
        return None, "marker must return a table"
    for key in data:
        if key not in KEYS:
            return None, "unknown key '%s'" % key
    if data.get("schema") != SCHEMA:
        return None, "schema must be %d, got %r" % (SCHEMA, data.get("schema"))
    if not isinstance(data.get("baked_by"), str) or not data["baked_by"].strip():
        return None, "baked_by must be a non-empty string"
    v = data.get("game_version")
    if isinstance(v, bool) or not isinstance(v, int) or v < 1:
        return None, "game_version must be a positive integer"
    if not isinstance(data.get("source_hash"), str) or not HASH_RE.match(data["source_hash"]):
        return None, "source_hash must look like sha256:<hex>"
    for key, pat in (("names", NAME_RE), ("lbms", LBM_RE)):
        val = data.get(key)
        if not isinstance(val, list):
            return None, "%s must be a list" % key
        for i, s in enumerate(val, 1):
            if not isinstance(s, str) or not pat.match(s):
                return None, "%s[%d] is not a valid name: %s" % (key, i, s)
    conv = data.get("converters")
    if conv == []:
        conv = {}  # `{}` reads as an empty list
    if not isinstance(conv, dict):
        return None, "converters must be a table of id -> hash"
    for cid, h in conv.items():
        if not isinstance(cid, str) or not CONV_RE.match(cid):
            return None, "converters key is not mod/key: %s" % cid
        if not isinstance(h, str) or not HASH_RE.match(h):
            return None, "converters['%s'] must look like sha256:<hex>" % cid
    return dict(data, converters=conv), None


class Baked:
    """What a project holds: `mods` with a marker, the first one's `marker`, `problems`."""

    def __init__(self):
        self.mods = []
        self.mod = None
        self.dir = None  # path of the first baked mod
        self.marker = None
        self.problems = []

    @property
    def names(self):
        return set(self.marker["names"]) if self.marker else set()


def find_marker_dirs(game_repo):
    """Sorted (mod name, dir) of every mod dir under mods/ that holds a marker file."""
    out = []
    for dirpath, dirs, files in os.walk(os.path.join(game_repo, "mods")):
        dirs[:] = manifest.skip_dirs(dirpath, dirs)
        if FILE in files:
            out.append((os.path.basename(dirpath), dirpath))
    return sorted(out)


def read(game_repo):
    """Baked for GAME_REPO, or None when no mod has a marker."""
    found = find_marker_dirs(game_repo)
    if not found:
        return None
    b = Baked()
    b.mods = [m for m, _ in found]
    b.mod, b.dir = found[0]
    path = os.path.join(b.dir, FILE)
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        b.problems.append("marker is unreadable: %s" % e)
        return b
    try:
        data = manifest.parse(text)
    except manifest.ManifestError as e:
        b.problems.append("marker is unreadable: %s" % e)
        data = None
    if data is not None:
        b.marker, why = check_marker(data)
        if why:
            b.problems.append("marker is unreadable: %s" % why)
    if not text.startswith(HEADER):
        b.problems.append("%s does not start with the BAKED header" % FILE)
    try:
        with open(os.path.join(b.dir, "init.lua"), encoding="utf-8") as f:
            init = f.read()
        if not init.startswith(HEADER):
            b.problems.append("init.lua does not start with the BAKED header (hand-edited?)")
    except OSError:
        b.problems.append("init.lua is missing")
    return b


# ---------------------------------------------------------------- hashing


def _sha(obj):
    blob = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)
    return "sha256:" + hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _toks(text):
    return [(k, v) for k, v, _ in converter_lint.tokens(text)]


def converter_hashes(text):
    """id -> hash of the converter function's tokens, for `return { id = function ... end }`."""
    toks = _toks(text)
    out, stack, returned, cur, start = {}, [], False, None, 0
    for k, (kind, val) in enumerate(toks):
        nxt = toks[k + 1][1] if k + 1 < len(toks) else ""
        if kind == "name" and val == "return" and not stack and nxt == "{":
            returned = True
        if kind == "op" and val == "{":
            stack.append("T")
        elif kind == "op" and val == "}":
            if stack:
                stack.pop()
        elif kind == "name" and val in ("function", "if", "do", "repeat"):
            if val == "function" and returned and len(stack) == 1 and k >= 3 and toks[k - 1][1] == "=":
                key = toks[k - 3] if toks[k - 2][1] == "]" else toks[k - 2]
                if key[0] in ("name", "str"):
                    cur, start = key[1], k
            stack.append("B")
        elif kind == "name" and val in ("end", "until"):
            if stack:
                stack.pop()
            if cur and len(stack) == 1:
                out[cur] = _sha(toks[start : k + 1])
                cur = None
    return out


SWEEP_FILE = "sweep.lua"


def sweep_path(game_repo):
    """sweep.lua of the game's mod, the file a bake with item converters copies."""
    return os.path.join(devroot.mod_dir(game_repo), SWEEP_FILE)


def compute(game_repo, manifests=None):
    """Return (source_hash, {mod/convert: hash}) for the manifests and converters under GAME_REPO.

    With item converters the sweep engine (sweep.lua tokens) is part of the hash, because
    the bake carries a copy of it.
    """
    manifests = manifest.find_manifests(game_repo) if manifests is None else manifests
    mods, code, conv = {}, {}, {}
    for mf in sorted(manifests, key=lambda m: (m.mod, m.source)):
        entries = []
        for e in mf.entries:
            if e.replaces_baked:
                continue
            raw = {k: v for k, v in e.raw.items() if k not in DROPPED_KEYS}
            entries.append({"label": e.label, "kind": e.kind, "raw": raw})
        if entries:
            mods[mf.mod] = {"gate": mf.gate, "entries": entries}
        text = dumplib.read_text(os.path.join(game_repo, os.path.dirname(mf.source), converter_lint.CODE_FILE))
        if text is not None:
            code[mf.mod] = _sha(_toks(text))
            for cid, h in converter_hashes(text).items():
                conv["%s/%s" % (mf.mod, cid)] = h
    data = {"v": HASH_VERSION, "manifests": mods, "code": code}
    if any(e["kind"] == "convert_item" for m in mods.values() for e in m["entries"]):
        text = dumplib.read_text(sweep_path(game_repo))
        data["sweep"] = _sha(_toks(text)) if text is not None else None
    return _sha(data), conv


def staleness(game_repo, baked=None, manifests=None):
    """Reasons the bake no longer matches its sources; [] when it fits or there is none."""
    baked = read(game_repo) if baked is None else baked
    if baked is None:
        return []
    why = ["baked mod '%s': %s" % (baked.mod, p) for p in baked.problems]
    if len(baked.mods) > 1:
        why.append("two baked mods (%s); keep one" % ", ".join(baked.mods))
    if baked.marker is None:
        return why
    now, conv = compute(game_repo, manifests)
    marker = baked.marker
    if marker["source_hash"].lower() != now:
        why.append("source_hash differs from the current manifests and converters")
        copy, src = dumplib.read_text(os.path.join(baked.dir, SWEEP_FILE)), dumplib.read_text(sweep_path(game_repo))
        if copy is not None and src is not None and _toks(copy) != _toks(src):
            why.append("sweep.lua of the bake differs from migrate's sweep.lua")
        old = marker["converters"]
        changed = sorted(c for c in conv if c in old and old[c].lower() != conv[c])
        added = sorted(set(conv) - set(old))
        gone = sorted(set(old) - set(conv))
        for label, ids in (("changed", changed), ("new", added), ("removed", gone)):
            if ids:
                why.append("%s converters: %s" % (label, ", ".join(ids)))
    return why


# ---------------------------------------------------------------- generator


class BakeError(Exception):
    """The bake cannot be written; the message says why."""


# Mirrors of retire.lua: a test compares them with the Lua source.
RETIRE_VISUAL_KEYS = (
    "tiles", "overlay_tiles", "special_tiles", "drawtype", "mesh", "node_box", "selection_box",
    "collision_box", "paramtype", "paramtype2", "use_texture_alpha", "light_source",
    "sunlight_propagates", "walkable", "color", "palette", "visual_scale", "inventory_image",
    "wield_image", "wield_scale",
)  # fmt: skip
RETIRE_PLACEHOLDER = {"node": {"tiles": ["unknown_node.png"]}, "item": {"inventory_image": "unknown_item.png"}}
RETIRE_DIG_GROUPS = (
    "cracky", "crumbly", "choppy", "snappy", "oddly_breakable_by_hand", "dig_immediate", "unbreakable", "level",
)  # fmt: skip
STATUS_COLOR = "#0080ffff"
GLUE_KEYS = ("recycle", "status_mod", "status_field", "dig_groups", "container_group")
GLUE_VARS = ("name", "outputs", "type")
LUA_ID = re.compile(r"^[A-Za-z_]\w*$")
TEXTDOMAIN = "migrate"  # retire.lua's translator domain; kept so translations still apply


def check_glue(glue):
    """Return the validated `baked_glue` object (a dict) or raise BakeError.

    recycle      Lua statement run once mods loaded for each recycle recipe; `$name`, `$outputs`
                 and `$type` become Lua literals (a string, a list of itemstrings, a string).
    status_mod   mod whose presence means the game shows the status line itself ...
    status_field ... in this field of the definition (retire.lua: adapter.show_status).
    dig_groups   groups a retired stand-in keeps (default: retire.lua's DEFAULT_DIG_GROUPS).
    container_group  node group of containers the item LBMs watch (the adapter's `container_group`).
    """
    glue = {} if glue is None else glue
    if not isinstance(glue, dict):
        raise BakeError("baked_glue must be an object")
    bad = sorted(set(glue) - set(GLUE_KEYS))
    if bad:
        raise BakeError("baked_glue: unknown keys: %s (known: %s)" % (", ".join(bad), ", ".join(GLUE_KEYS)))
    rec = glue.get("recycle")
    if rec is not None:
        if not isinstance(rec, str) or not rec.strip():
            raise BakeError("baked_glue.recycle must be a non-empty Lua statement")
        unknown = sorted(set(re.findall(r"\$(\w+)", rec)) - set(GLUE_VARS))
        if unknown:
            raise BakeError("baked_glue.recycle: unknown $variables: %s (use %s)" % (", ".join("$" + u for u in unknown), ", ".join("$" + v for v in GLUE_VARS)))
    mod, field = glue.get("status_mod"), glue.get("status_field")
    if (mod is None) != (field is None):
        raise BakeError("baked_glue: status_mod and status_field go together")
    if mod is not None:
        if not isinstance(mod, str) or not re.match(r"^\w+$", mod):
            raise BakeError("baked_glue.status_mod must be a mod name")
        if not isinstance(field, str) or not LUA_ID.match(field):
            raise BakeError("baked_glue.status_field must be a Lua identifier")
    cg = glue.get("container_group")
    if cg is not None and (not isinstance(cg, str) or not re.match(r"^\w+$", cg)):
        raise BakeError("baked_glue.container_group must be a group name")
    groups = glue.get("dig_groups")
    if groups is not None and (not isinstance(groups, list) or not all(isinstance(g, str) and g for g in groups)):
        raise BakeError("baked_glue.dig_groups must be a list of group names")
    return glue


def return_components(items, output_count):
    """Mirror of retire.lua return_components: (itemstrings, None) or (None, why)."""
    order, totals = [], {}
    for it in items:
        if not isinstance(it, str):
            return None, "ingredient must be an itemstring"
        if it == "":
            continue
        m = re.match(r"^(\S+)\s*(\d*)$", it)
        if not m:
            return None, "bad ingredient '%s'" % it
        name = m.group(1)
        if name.startswith("group:"):
            return None, "ingredient '%s' is a group, not an item" % name
        count = int(m.group(2)) if m.group(2) else 1
        if count < 1:
            return None, "ingredient '%s' has no count" % it
        if name not in totals:
            totals[name] = 0
            order.append(name)
        totals[name] += count
    out = []
    for name in order:
        n = totals[name] // output_count
        if n == 1:
            out.append(name)
        elif n > 1:
            out.append("%s %d" % (name, n))
    return out, None


def recycle_outputs(raw):
    """Return (outputs, None) for a bakeable on_recycle, (None, None) without one, (None, why) otherwise."""
    rec = raw.get("on_recycle")
    if rec is None:
        return None, None
    if isinstance(rec, str):
        return None, "function on_recycle cannot be baked"
    outs = []
    for i, e in enumerate(rec, 1):
        if isinstance(e, str):
            parts = [e]
        elif isinstance(e, dict) and "components_of" in e:
            return None, "on_recycle components_of needs the live registry (use from_recipe or itemstrings)"
        elif isinstance(e, dict) and isinstance(e.get("from_recipe"), dict):
            r = e["from_recipe"]
            parts, why = return_components(r["items"], r["output_count"])
            if parts is None:
                return None, "on_recycle entry %d: %s" % (i, why)
        else:
            return None, "on_recycle entry %d is not understood" % i
        outs.extend(parts)
    if not outs:
        return None, "on_recycle: nothing is left to hand out"
    return outs, None


def retire_def(e, glue):
    """The definition retire.lua would register for retire entry E (description unlocalized).

    Returns (def, description text). Mirrors build_common/item_def.
    """
    raw = e.raw
    as_ = raw["as"]
    visual = raw.get("visual") or RETIRE_PLACEHOLDER[as_]
    if not isinstance(visual, dict):
        raise BakeError("%s: visual must be a table" % e.label)
    out = {k: copy.deepcopy(visual[k]) for k in RETIRE_VISUAL_KEYS if k in visual}
    keep = glue.get("dig_groups") if glue.get("dig_groups") is not None else RETIRE_DIG_GROUPS
    have = raw.get("groups") if isinstance(raw.get("groups"), dict) else {}
    groups = {"legacy": 1}
    for g in keep:
        if g in have and have[g] is not False and have[g] is not None:
            groups[g] = have[g]
    groups["not_in_creative_inventory"] = 1
    out["groups"] = groups
    if as_ == "item" and not out.get("inventory_image"):
        tiles = raw.get("visual", {}).get("tiles") if isinstance(raw.get("visual"), dict) else None
        if isinstance(tiles, list) and tiles:
            out["inventory_image"] = copy.deepcopy(tiles[0])
    out["_migrate"] = e.label
    desc = raw.get("description")
    return out, desc if desc is not None else raw["name"]


def code_info(game_repo, mf, cache):
    """(relative path, text, converter ids, lint error lines) of MF's migrations_code.lua, or None."""
    d = os.path.dirname(mf.source)
    if d not in cache:
        rel = (d + "/" + converter_lint.CODE_FILE).lstrip("/")
        text = dumplib.read_text(os.path.join(game_repo, rel))
        if text is None:
            cache[d] = None
        else:
            res, _ = converter_lint.analyze(text, converter_lint.allow_list())
            errs = ["%s: %s" % (code, detail) for _, code, _, detail in res if converter_lint.SEVERITY.get(code) == "error"]
            cache[d] = (rel, text, set(converter_hashes(text)), errs)
    return cache[d]


def _converter_problem(e, info):
    """Why entry E's converter cannot be copied into the bake, else None."""
    cid = e.get("convert")
    if info is None:
        return "converter '%s': no %s next to the manifest" % (cid, converter_lint.CODE_FILE)
    if cid not in info[2]:
        return "converter '%s' is not a field of the returned table in %s" % (cid, info[0])
    if info[3]:
        return "%s is not self-contained (%s)" % (info[0], info[3][0])
    return None


def _why_blocked(e, glue, info=None):
    """Reason entry E cannot be baked yet, else None."""
    mech = e.spec["mech"]
    if mech == "alias" or mech in NO_EFFECT:
        return None
    if mech == "retire":
        outs, why = recycle_outputs(e.raw)
        if why:
            return why
        if outs is not None and not glue.get("recycle"):
            return "recycle needs baked_glue.recycle in migrate_project.json"
        return None
    if mech == "stub":
        if e.get("convert"):
            return _converter_problem(e, info)
        return None
    if mech == "convert_item":
        if e.gated:
            return "gated item converter (its LBM would be in the marker while the gate can leave it unregistered)"
        return _converter_problem(e, info)
    return "mechanism '%s' is not baked" % mech


def _bakeable(manifests, glue, game_repo=None):
    """Return (entries to bake, blocking {label: (entry, why)}, errors)."""
    todo, blocking, errors, cache = [], {}, [], {}
    for mf in manifests:
        for _, code, msg in mf.errors:
            errors.append("%s: %s: %s" % (mf.source, code, msg))
        for e in mf.entries:
            if e.replaces_baked:
                continue
            why = _why_blocked(e, glue, code_info(game_repo, mf, cache) if game_repo and e.get("convert") else None)
            if why:
                blocking[e.label] = (e, why)
            elif e.spec["mech"] not in NO_EFFECT:
                todo.append(e)
    return todo, blocking, errors


def item_nodenames(e, glue):
    """Node names the item LBM of entry E watches (sweep.lua lbm_nodenames); [] means no LBM."""
    out = []
    if glue.get("container_group"):
        out.append("group:" + glue["container_group"])
    for n in manifest.as_list(e.get("containers")):
        if n not in out:
            out.append(n)
    return out


def item_lbm_name(e):
    """Mirror of sweep.lua lbm_name."""
    return manifest.lbm_name(e.mod, e.key, e.get("rev", 1))


def lbm_hashes(game_repo, manifests=None):
    """{LBM name: hash of its converter function} for every convert_item entry (ledger and marker)."""
    manifests = manifest.find_manifests(game_repo) if manifests is None else manifests
    conv = compute(game_repo, manifests)[1]
    out = {}
    for mf in manifests:
        for e in mf.entries:
            if e.kind == "convert_item":
                out[item_lbm_name(e)] = conv.get("%s/%s" % (e.mod, e.get("convert")))
    return out


def same_rev_warnings(game_repo, manifests=None, ledger_path=None, baked=None):
    """`converter_changed_same_rev` lines: a converter differs from the one the LBM name was made with.

    Sources: the ledger hash of the name, and the bake marker (its `lbms` names the rev, its
    `converters` the hash). Bumping `rev` makes a new name, which ends the warning.
    """
    manifests = manifest.find_manifests(game_repo) if manifests is None else manifests
    now = lbm_hashes(game_repo, manifests)
    ledger = manifest.read_ledger_hashes(ledger_path) if ledger_path else None
    marker = baked.marker if baked is not None and baked.marker else None
    out, seen = [], set()
    for mf in manifests:
        for e in mf.entries:
            if e.kind != "convert_item":
                continue
            name, cid = item_lbm_name(e), "%s/%s" % (e.mod, e.get("convert"))
            cur = now.get(name)
            if not cur or name in seen:
                continue
            old = (ledger or {}).get(name)
            where = "ledger"
            if not old and marker and name in marker["lbms"]:
                old, where = marker["converters"].get(cid), "bake marker"
            if old and old.lower() != cur.lower():
                seen.add(name)
                out.append("converter_changed_same_rev: %s (%s): converter '%s' changed since the %s recorded it but rev is still %s; bump `rev` so the LBM runs again" % (e.label, name, e.get("convert"), where, int(e.get("rev", 1))))
    return out


def plan(game_repo, manifests=None, glue=None):
    """Return dict: sections [(manifest, [(entry, [(old, new)])])], names, blocking, why, errors.

    `new` is the alias target, the entity target, or None (retire, discard).
    """
    manifests = manifest.find_manifests(game_repo) if manifests is None else manifests
    glue = check_glue(glue)
    todo, blocked, errors = _bakeable(manifests, glue, game_repo)
    aliases = [e for e in todo if e.spec["mech"] == "alias"]
    # Flatten chains per gate state; a chain must not change with a gate.
    base = [e for e in aliases if not e.gated]
    manifest.resolve_chains(base)
    targets = {id(e): e.to() for e in base}
    for gate in sorted({e.gated for e in aliases if e.gated}):
        group = [e for e in aliases if e.gated == gate]
        manifest.resolve_chains(base + group)
        for e in base:
            if e.to() != targets[id(e)]:
                errors.append("%s: its target depends on gated entries of '%s' (a chain crosses the gate)" % (e.label, gate))
        for e in group:
            targets[id(e)] = e.to()
    for e in todo:
        if e.spec["mech"] == "stub":
            targets[id(e)] = e.declared_to()
        elif e.spec["mech"] in ("retire", "convert_item"):
            targets[id(e)] = None
    seen, sections = {}, []
    for mf in manifests:
        rows = []
        for e in mf.entries:
            if id(e) not in targets:
                continue
            pairs = []
            item = e.spec["mech"] == "convert_item"
            ns = "item" if item else e.spec["ns"]
            for old in manifest.as_list(e.get("names")) if item else e.froms():
                new = targets[id(e)]
                key = (ns, old)
                if item and key in seen and seen[key][2] == "convert_item":
                    pairs.append((old, new))  # converters of one name stack (run order: since, mod, id)
                elif old == new:
                    errors.append("%s: '%s' points at itself" % (e.label, old))
                elif key in seen and seen[key][1] != new:
                    errors.append("%s: '%s' is also declared by %s with another target" % (e.label, old, seen[key][0]))
                elif key in seen and seen[key][2] != e.spec["mech"]:
                    errors.append("%s: '%s' is also declared by %s (%s)" % (e.label, old, seen[key][0], seen[key][2]))
                elif key not in seen:
                    seen[key] = (e.label, new, e.spec["mech"])
                    pairs.append((old, new))
            if pairs:
                rows.append((e, pairs))
        if rows:
            sections.append((mf, rows))
    cache, code, uses = {}, {}, {}
    for mf, rows in sections:
        for e, _ in rows:
            if e.spec["mech"] in ("stub", "convert_item") and e.get("convert"):
                info = code_info(game_repo, mf, cache)
                code[mf.mod] = info
                uses.setdefault(mf.mod, set()).add(e.get("convert"))
    items = [e for _, rows in sections for e, _ in rows if e.spec["mech"] == "convert_item"]
    return {
        "sections": sections,
        "items": items,
        "lbms": sorted(item_lbm_name(e) for e in items if item_nodenames(e, glue)),
        "lbm_declared": sorted(item_lbm_name(e) for e in items),
        "code": code,
        "uses": uses,
        "names": sorted({name for _, name in seen}),
        "blocking": [e for e, _ in blocked.values()],
        "why": {label: why for label, (_, why) in blocked.items()},
        "errors": errors,
    }


# ---- Lua text


def lua_str(s):
    """A Lua string literal; bytes above 127 become decimal escapes (Lua 5.1 has no \\u)."""
    out = []
    for b in s.encode("utf-8"):
        c = chr(b)
        if c == "\\":
            out.append("\\\\")
        elif c == '"':
            out.append('\\"')
        elif c == "\n":
            out.append("\\n")
        elif c == "\r":
            out.append("\\r")
        elif c == "\t":
            out.append("\\t")
        elif b < 32 or b > 126:
            out.append("\\%03d" % b)
        else:
            out.append(c)
    return '"%s"' % "".join(out)


class Raw(str):
    """Lua source written as is by lua_value."""


def _num(v):
    return repr(v)


def lua_value(v, indent=0, width=100):
    """Render a plain value (str, number, bool, list, dict) as Lua source. Dict keys are sorted."""

    def inline(x):
        if isinstance(x, Raw):
            return str(x)
        if isinstance(x, bool):
            return "true" if x else "false"
        if isinstance(x, (int, float)):
            return _num(x)
        if isinstance(x, str):
            return lua_str(x)
        if isinstance(x, list):
            return "{ %s }" % ", ".join(inline(i) for i in x) if x else "{}"
        if isinstance(x, dict):
            return "{ %s }" % ", ".join(_pair(k, inline(x[k])) for k in sorted(x)) if x else "{}"
        raise BakeError("cannot write %r as Lua" % (x,))

    def _pair(k, text):
        return ("%s = %s" % (k, text)) if LUA_ID.match(k) else ("[%s] = %s" % (lua_str(k), text))

    def block(x, level):
        flat = inline(x)
        if isinstance(x, Raw) or not isinstance(x, (list, dict)) or not x or len(flat) + level * 4 <= width - 8 and "\n" not in flat:
            return flat
        pad = "    " * (level + 1)
        if isinstance(x, list):
            rows = [pad + block(i, level + 1) + "," for i in x]
        else:
            rows = [pad + _pair(k, block(x[k], level + 1)) + "," for k in sorted(x)]
        return "{\n%s\n%s}" % ("\n".join(rows), "    " * level)

    return block(v, indent)


# ---- init.lua pieces

STUB_HELPER = """\
local LOG_INTERVAL = 30 -- seconds between failure lines per entry

local function new_counter()
    return { failed = 0, last_log = -math.huge }
end

-- Stand-in for a legacy entity: replaced by `opts.to`, or removed (discard, drop_empty, max_unloaded_time).
local function register_stub(c, label, name, opts%CONV_ARG%)
    if core.registered_entities[name] then
        core.log("warning", "[migrate] " .. label .. ": entity '" .. name .. "' is already registered")
        return
    end

    local function fail(msg)
        c.failed = c.failed + 1
        local now = os.time()
        if now - c.last_log >= LOG_INTERVAL then
            c.last_log = now
            core.log("warning", "[migrate] " .. label .. ": " .. msg .. " (" .. c.failed .. " failed so far)")
        end
    end

    core.register_entity(":" .. name, {
        initial_properties = { physical = false, pointable = false, is_visible = false },
        _migrate = label,
        _name = name,
        on_activate = function(self, staticdata, dtime_s)
            self._staticdata = staticdata or ""

            local function drop(why)
                core.log("action", "[migrate] " .. label .. ": removed legacy entity (" .. why .. ")")
                self.object:remove()
            end

            if opts.discard then return drop(opts.discard) end
            if opts.drop_empty and self._staticdata == "" then return drop("empty staticdata") end
            if opts.max_unloaded_time and dtime_s and dtime_s > opts.max_unloaded_time then
                return drop("unloaded too long")
            end

            local pos = self.object:get_pos()
            if not pos then return fail("legacy entity has no position, kept") end

%CONVERT%            local rotation = self.object:get_rotation()
            local velocity = self.object:get_velocity()
            local ok, obj = pcall(core.add_entity, pos, %TO%, %DATA%)
            if not ok or not obj or not obj:get_luaentity() then
                return fail("could not create '" .. tostring(%TO%) .. "', legacy entity kept")
            end

            if rotation then obj:set_rotation(rotation) end
            if velocity then obj:set_velocity(velocity) end
            self.object:remove()
        end,
        get_staticdata = function(self)
            return self._staticdata or ""
        end,
    })
end
"""


STUB_CONVERT = """\
            local to, data = opts.to, self._staticdata
            if convert then
                local ctx = { pos = pos, label = label, from = name, to = opts.to, dtime_s = dtime_s }
                local ok, new_data, new_name = pcall(convert, data, ctx)
                if not ok then return fail("converter failed: " .. tostring(new_data)) end
                if new_data == nil or new_data == false then
                    return fail("converter declined" .. (type(new_name) == "string" and (": " .. new_name) or ""))
                end
                if type(new_data) ~= "string" then return fail("converter must return a string") end
                data = new_data
                if type(new_name) == "string" then to = new_name end
            end

"""


def stub_helper(with_convert):
    """STUB_HELPER, with the converter step only when a stub needs it (keeps other bakes unchanged)."""
    text = STUB_HELPER
    if with_convert:
        pairs = {"%CONV_ARG%": ", convert", "%CONVERT%": STUB_CONVERT, "%TO%": "to", "%DATA%": "data"}
    else:
        pairs = {"%CONV_ARG%": "", "%CONVERT%": "", "%TO%": "opts.to", "%DATA%": "self._staticdata"}
    for k, v in pairs.items():
        text = text.replace(k, v)
    return text


ITEM_HELPER = """\
-- Item and inventory conversion: `sweep` is a copy of migrate's sweep.lua, fed the same deps.
local SWEEP_LOG_INTERVAL = 30 -- seconds between failure lines per entry

local d = {
    core = core,
    ItemStack = ItemStack,
    log = core.log,
    now = os.time,
    counters = {},
    verbose = core.settings:get_bool("migrate_verbose", false),
    register = {},
}

-- Mirror of migrate's register.lua counters_for (a test keeps them equal).
function d.register.counters_for(dd, entry)
    dd.counters = dd.counters or {}
    local c = dd.counters[entry.label]
    if not c then
        c = { converted = 0, skipped = 0, failed = 0, last_log = -math.huge }
        dd.counters[entry.label] = c
    end
    return c
end

-- Mirror of migrate's register.lua log_failure.
function d.register.log_failure(dd, entry, c, msg)
    c.failed = c.failed + 1
    local now = dd.now()
    if now - c.last_log >= SWEEP_LOG_INTERVAL then
        c.last_log = now
        dd.log("warning", "[migrate] " .. entry.label .. ": " .. msg .. " (" .. c.failed .. " failed so far)")
    end
end

local item_entries = {}
%KEEP%
-- Register one item converter: the join sweep reads `item_entries`; containers get an LBM.
local function add_item(entry, convert, nodenames)
    entry.kind, entry.convert_fn = "convert_item", convert
    item_entries[#item_entries + 1] = entry
    if #nodenames == 0 then return end
    -- ":" keeps the "migrate:" name (and its run history) under this mod. The engine
    -- keeps the colon on the spec, so strip it for Lua readers.
    local name = sweep.lbm_name(entry)
    local spec = {
        label = "migrate: " .. entry.label .. " item conversion",
        name = ":" .. name,
        nodenames = nodenames,
        run_at_every_load = false,
        action = sweep.lbm_action(d, entry),
    }
    local ok, err = pcall(core.register_lbm, spec)
    if not ok then
        core.log("warning", "[migrate] " .. entry.label .. ": could not register LBM: " .. tostring(err))
        return
    end
    spec.name = name
end
"""

ITEM_KEEP = """\

-- Names of an entry that no live entry replaces (`replaces_baked`).
local function keep(names)
    local out = {}
    for _, name in ipairs(names) do
        if not skip(name) then out[#out + 1] = name end
    end
    return out
end
"""

ITEM_JOIN = """\
-- Players are swept on join; offline players migrate at their next join.
core.register_on_joinplayer(function(player)
    sweep.sweep_player(d, player, sweep.item_entries(item_entries))
end)
"""


def item_helper(guard):
    return ITEM_HELPER.replace("%KEEP%", ITEM_KEEP if guard else "")


def retire_helper(glue, has_recycle, guard):
    status = ["    local status = recyclable and S(\"Retired. Does nothing. Can be recycled.\") or S(\"Retired. Does nothing.\")"]
    if glue.get("status_mod"):
        status += [
            "    if core.get_modpath(%s) then" % lua_str(glue["status_mod"]),
            "        def.%s = status" % glue["status_field"],
            "    else",
            '        def.description = def.description .. "\\n" .. core.colorize("%s", status)' % STATUS_COLOR,
            "    end",
        ]
    else:
        status += ['    def.description = def.description .. "\\n" .. core.colorize("%s", status)' % STATUS_COLOR]
    out = ['local S = core.get_translator("%s")' % TEXTDOMAIN, "", "-- Show the status line under the description."]
    out += ["local function with_status(def, recyclable)"] + status + ["    return def", "end", ""]
    out += [
        "-- Register an inert stand-in; false when the name is taken.",
        "local function retire(kind, name, def, recyclable)",
        "    if core.registered_items[name] then",
        '        core.log("warning", "[migrate] cannot retire " .. name .. ": already registered")',
        "        return false",
        "    end",
        "    def = with_status(def, recyclable)",
        '    if kind == "node" then',
        '        core.register_node(":" .. name, def)',
        "    else",
        '        core.register_craftitem(":" .. name, def)',
        "    end",
        '    core.log("action", "[migrate] retired " .. kind .. " " .. name)',
        "    return true",
        "end",
    ]
    if has_recycle:
        out += [
            "",
            "local function check_outputs(name, outputs)",
            "    for _, entry in ipairs(outputs) do",
            "        if not core.registered_items[ItemStack(entry):get_name()] then",
            '            core.log("warning", "[migrate] recycle output of " .. name .. " is not registered: " .. entry)',
            "        end",
            "    end",
            "end",
        ]
    if has_recycle and guard:
        out += [
            "",
            "-- Tell migrate what a recipe hands out, as a live retirement does.",
            "local function record_recycle(name, craft_type, outputs)",
            "    if mg and mg.retirement then mg.retirement.recycle_state[name] = { type = craft_type, outputs = outputs } end",
            "end",
        ]
    return "\n".join(out) + "\n"


def _alias_lines(old, new, indent, guard):
    call = 'core.register_alias("%s", "%s")' % (old, new)
    if not guard:
        return [indent + call]
    return ['%sif not skip("%s") then' % (indent, old), "%s    %s" % (indent, call), "%send" % indent]


def _guarded(guard, name, body, indent):
    """BODY lines inside `if not skip(name)` when GUARD."""
    if not guard:
        return [indent + ln if ln else ln for ln in body]
    return ['%sif not skip(%s) then' % (indent, lua_str(name))] + ["    " + indent + ln if ln else ln for ln in body] + ["%send" % indent]


def _retire_lines(e, name, glue, indent, guard):
    d, desc = retire_def(e, glue)
    d["description"] = Raw('S("(Legacy) @1", %s)' % lua_str(desc))
    outs, _ = recycle_outputs(e.raw)
    rec = e.raw.get("on_recycle")
    recyclable = isinstance(rec, (list, str)) and len(rec) > 0
    call = "retire(%s, %s, %s, %s)" % (lua_str(e.raw["as"]), lua_str(name), lua_value(d), "true" if recyclable else "false")
    if outs is None:
        return _guarded(guard, name, call.split("\n"), indent)
    values = {"name": lua_str(name), "outputs": lua_value(outs), "type": lua_str(e.raw.get("recycle_type") or "crushing")}
    stmt = re.sub(r"\$(name|outputs|type)\b", lambda m: values[m.group(1)], glue["recycle"]).strip()
    body = ("if " + call + " then").split("\n")
    body += [
        "    core.register_on_mods_loaded(function()",
        "        check_outputs(%s, %s)" % (lua_str(name), values["outputs"]),
        "        " + stmt,
    ]
    if guard:
        args = [values["name"], values["type"], lua_value(outs, 0, 90)]
        call = "record_recycle(%s)" % ", ".join(args)
        if "\n" not in call and len(call) <= 108:  # 12 columns of indent
            body.append("        " + call)
        else:
            body.append("        record_recycle(")
            body += ["            " + ln for ln in ",\n".join(args).split("\n")]
            body.append("        )")
    body += [
        "    end)",
        "end",
    ]
    return _guarded(guard, name, body, indent)


def _stub_lines(e, pairs, indent, guard, mod=None):
    opts = {}
    for key in ("to", "discard", "drop_empty", "max_unloaded_time"):
        if e.get(key) is not None:
            opts[key] = e.get(key)
    out = [indent + "do", indent + "    local c = new_counter()"]
    for old, _ in pairs:
        extra = ""
        if e.get("convert"):
            cid = e.get("convert")
            extra = ", code_%s%s" % (mod, "." + cid if LUA_ID.match(cid) else "[%s]" % lua_str(cid))
        call = "register_stub(c, %s, %s, %s%s)" % (lua_str(e.label), lua_str(old), lua_value(opts, 0), extra)
        out += _guarded(guard, old, [call], indent + "    ")
    out.append(indent + "end")
    return out


def _item_lines(e, pairs, indent, guard, mod, glue):
    names = [old for old, _ in pairs]
    entry = {"label": e.label, "mod": e.mod, "key": e.key, "rev": int(e.get("rev", 1)), "since": e.since}
    if e.get("guard"):
        entry["guard"] = e.get("guard")
    if e.get("containers"):
        entry["containers"] = manifest.as_list(e.get("containers"))
    cid = e.get("convert")
    fn = "code_%s%s" % (mod, "." + cid if LUA_ID.match(cid) else "[%s]" % lua_str(cid))
    nodes = lua_value(item_nodenames(e, glue), 0)
    level = len(indent) // 4
    rest = ", %s, %s)" % (fn, nodes)
    width = 119 - len(rest)  # keeps the call line within 120 columns, else the entry table breaks over lines
    if not guard:
        entry["names"] = names
        return [indent + "add_item(%s%s" % (lua_value(entry, level, width), rest)]
    entry["names"] = Raw("names")
    return [
        indent + "do",
        indent + "    local names = keep(%s)" % lua_value(names, 0),
        indent + "    if #names > 0 then",
        indent + "        add_item(%s%s" % (lua_value(entry, level + 2, width), rest),
        indent + "    end",
        indent + "end",
    ]


def render_init(pl, guard=True, glue=None):
    glue = check_glue(glue)
    rows_all = [(e, p) for _, rows in pl["sections"] for e, p in rows]
    n_alias = sum(len(p) for e, p in rows_all if e.spec["mech"] == "alias")
    n_ret = sum(len(p) for e, p in rows_all if e.spec["mech"] == "retire")
    n_stub = sum(len(p) for e, p in rows_all if e.spec["mech"] == "stub")
    n_item = len(pl.get("items", []))
    parts = ["%d aliases" % n_alias] if n_alias or not (n_ret or n_stub or n_item) else []
    if n_ret:
        parts.append("%d retired names" % n_ret)
    if n_stub:
        parts.append("%d entity stubs" % n_stub)
    if n_item:
        parts.append("%d item converters" % n_item)
    out = [HEADER_LINE, "-- %s from %d manifests." % (", ".join(parts), len(pl["sections"]))]
    if guard:
        out += ["", 'local mg = rawget(_G, "migrate")', "local skip = mg and mg.is_replaced or function() return false end"]
    if n_ret:
        has_recycle = any(recycle_outputs(e.raw)[0] is not None for e, _ in rows_all if e.spec["mech"] == "retire")
        out += ["", retire_helper(glue, has_recycle, guard).rstrip("\n")]
    if n_stub:
        out += ["", stub_helper(bool(pl.get("uses"))).rstrip("\n")]
    if pl.get("code"):
        out += ["", "local modpath = core.get_modpath(core.get_current_modname())"]
        for mod in sorted(pl["code"]):
            out.append('local code_%s = dofile(modpath .. "/converters/%s.lua")' % (mod, mod))
    if n_item:
        out += ['local sweep = dofile(modpath .. "/%s")' % SWEEP_FILE, "", item_helper(guard).rstrip("\n")]
    for mf, rows in pl["sections"]:
        out += ["", "-- %s" % mf.source]
        indent = ""
        if mf.gate:
            out.append('if core.settings:get_bool("%s", false) then' % mf.gate)
            indent = "    "
        for e, pairs in rows:
            out.append("%s-- %s%s" % (indent, e.key, " (since %s)" % e.since if e.since else ""))
            mech = e.spec["mech"]
            if mech == "alias":
                for old, new in pairs:
                    out += _alias_lines(old, new, indent, guard)
            elif mech == "retire":
                out += _retire_lines(e, pairs[0][0], glue, indent, guard)
            elif mech == "convert_item":
                out += _item_lines(e, pairs, indent, guard, mf.mod, glue)
            else:
                out += _stub_lines(e, pairs, indent, guard, mf.mod)
        if mf.gate:
            out.append("end")
    if n_item:
        out += ["", ITEM_JOIN.rstrip("\n")]
    return "\n".join(out) + "\n"


def render_marker(pl, source_hash, game_version, conv=None):
    names = ", ".join('"%s"' % n for n in pl["names"])
    lines = [HEADER_LINE, "return {", "    schema = %d," % SCHEMA, '    baked_by = "%s",' % BAKED_BY, "    game_version = %d," % game_version]
    lines += ['    source_hash = "%s",' % source_hash]
    if len(names) < 80:
        lines.append("    names = { %s }," % names)
    else:
        lines.append("    names = {")
        lines += ['        "%s",' % n for n in pl["names"]]
        lines.append("    },")
    lbms = pl.get("lbms", [])
    if not lbms:
        lines.append("    lbms = {},")
    else:
        lines.append("    lbms = {")
        lines += ['        "%s",' % n for n in lbms]
        lines.append("    },")
    used = sorted("%s/%s" % (m, c) for m, ids in pl.get("uses", {}).items() for c in ids)
    if used and conv:
        lines.append("    converters = {")
        lines += ['        ["%s"] = "%s",' % (k, conv[k]) for k in used]
        lines.append("    },")
    else:
        lines.append("    converters = {},")
    lines.append("}")
    return "\n".join(lines) + "\n"


def render_conf(name, guard=True, aliases_only=True, converters=False, items=False):
    what = "Compat aliases for renamed names" if aliases_only else "Compat aliases, retired stand-ins and entity stubs"
    if converters:
        what = "Compat aliases, retired stand-ins, entity stubs and converters"
    if items:
        what = "Compat aliases, retired stand-ins, entity stubs, converters and item sweeps"
    lines = ["# Generated by `%s`. Do not edit." % COMMAND, "name = %s" % name, "description = %s (generated by %s)." % (what, COMMAND)]
    if guard:
        lines.append("optional_depends = migrate")
    return "\n".join(lines) + "\n"


def _only_aliases(pl):
    return all(e.spec["mech"] == "alias" for _, rows in pl["sections"] for e, _ in rows)


def ledger_problems(ledger_path, lbms):
    """Ledger names (PLAN 5.3) the baked LBM list LBMS neither registers nor supersedes by a higher rev."""
    if not ledger_path:
        return []
    ledger = manifest.read_ledger(ledger_path)
    if ledger is None:
        return []
    return ["ledger name %s is missing from the baked lbms" % n for n in manifest.ledger_disappeared(ledger, set(lbms))]


def baked_lbm_names(pl, manifests):
    """LBM names a baked world still has: baked entries (also those without a container) and live replacements."""
    live = {item_lbm_name(e) for mf in manifests for e in mf.entries if e.kind == "convert_item" and e.replaces_baked}
    return set(pl["lbm_declared"]) | set(pl["lbms"]) | live


def bake(game_repo, dest, game_version, guard=True, allow_partial=False, dry_run=False, manifests=None, glue=None, ledger_path=None, warnings=None):
    """Generate the baked mod in DEST; return {file name: text}. Raises BakeError.

    GLUE is the `baked_glue` object of migrate_project.json (see check_glue). It is not
    part of source_hash: re-bake after changing it. WARNINGS, a list, collects
    `converter_changed_same_rev` lines (they never stop the bake).
    """
    manifests = manifest.find_manifests(game_repo) if manifests is None else manifests
    glue = check_glue(glue)
    pl = plan(game_repo, manifests, glue)
    if pl["errors"]:
        raise BakeError("cannot bake:\n  " + "\n  ".join(pl["errors"]))
    if pl["blocking"] and not allow_partial:
        groups = {}
        for e in pl["blocking"]:
            groups.setdefault(e.mod, {}).setdefault((e.kind, pl["why"][e.label]), []).append(e.key)
        lines = []
        for mod, ks in sorted(groups.items()):
            lines.append("%s: %s" % (mod, "; ".join("%d %s (%s)" % (len(ids), kind, why) for (kind, why), ids in sorted(ks.items()))))
        raise BakeError(
            "not bakeable yet, and a baked world parses no manifest without replaces_baked,\n"
            "so these would stop registering. Use --allow-partial to bake the rest anyway:\n  " + "\n  ".join(lines)
        )
    if not pl["names"]:
        raise BakeError("nothing to bake: no alias, inert or entity stub entries")
    if not isinstance(game_version, int) or game_version < 1:
        raise BakeError("game_version must be a positive integer")
    gone = ledger_problems(ledger_path, baked_lbm_names(pl, manifests))
    if gone:
        raise BakeError("LBM ledger check failed (a name would vanish and re-run everywhere):\n  " + "\n  ".join(gone))
    source_hash, conv = compute(game_repo, manifests)
    if warnings is not None:
        warnings += same_rev_warnings(game_repo, manifests, ledger_path, read(game_repo))
    name = os.path.basename(os.path.normpath(dest))
    files = {
        "init.lua": render_init(pl, guard, glue),
        FILE: render_marker(pl, source_hash, game_version, conv),
        "mod.conf": render_conf(name, guard, _only_aliases(pl), bool(pl["code"]), bool(pl["items"])),
    }
    if pl["items"]:
        src = dumplib.read_text(sweep_path(game_repo))
        if src is None:
            raise BakeError("cannot read %s to copy it into the bake" % sweep_path(game_repo))
        files[SWEEP_FILE] = "%s\n-- Copied from mods/migrate/%s; edit that file.\n\n%s" % (HEADER_LINE, SWEEP_FILE, src)
    for mod, info in sorted(pl["code"].items()):
        files["converters/%s.lua" % mod] = "%s\n-- Copied from %s; edit that file.\n\n%s" % (HEADER_LINE, info[0], info[1])
    if not dry_run:
        old = dumplib.read_text(os.path.join(dest, "init.lua"))
        if old is not None and not old.startswith(HEADER):
            raise BakeError("%s/init.lua is not generated (no BAKED header); not overwriting" % dest)
        os.makedirs(dest, exist_ok=True)
        stale_sweep = os.path.join(dest, SWEEP_FILE)
        if SWEEP_FILE not in files and (dumplib.read_text(stale_sweep) or "").startswith(HEADER):
            os.remove(stale_sweep)
        cdir = os.path.join(dest, "converters")
        if os.path.isdir(cdir):  # drop generated converter files that are no longer baked
            for f in os.listdir(cdir):
                old_text = dumplib.read_text(os.path.join(cdir, f)) or ""
                if old_text.startswith(HEADER) and "converters/" + f not in files:
                    os.remove(os.path.join(cdir, f))
        for fname, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(dest, fname)), exist_ok=True)
            with open(os.path.join(dest, fname), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
    return files


def read_game_version(path):
    """The `version = N` of a Lua version file, or None."""
    text = dumplib.read_text(path)
    m = re.search(r"\bversion\s*=\s*(\d+)", text or "")
    return int(m.group(1)) if m else None


def run(game_repo, args, out=None):
    """`devkit migration manifest --bake`: returns an exit code. ARGS: mod, game_version, no_guard, allow_partial, dry_run."""
    out = out or sys.stdout
    why = devroot.api_problem(game_repo)
    if why:
        sys.stderr.write("%s: %s\n" % (COMMAND, why))
        return 1
    proj = paths.load(game_repo=game_repo)
    dest = os.path.join(game_repo, args.mod) if args.mod else proj.baked_mod
    version = args.game_version or read_game_version(proj.game_version_file)
    if not version:
        sys.stderr.write(COMMAND + ": no game version; pass --game-version N or set game_version_file in migrate_project.json\n")
        return 2
    warns = []
    try:
        files = bake(game_repo, dest, version, guard=not args.no_guard, allow_partial=args.allow_partial, dry_run=args.dry_run, glue=proj.baked_glue, ledger_path=proj.lbm_ledger, warnings=warns)
    except BakeError as e:
        sys.stderr.write("%s: %s\n" % (COMMAND, e))
        return 1
    for w in warns:
        sys.stderr.write("%s: warning: %s\n" % (COMMAND, w))
    n = len(parse_names(files[FILE]))
    out.write("%s %s: %d names, game_version %d%s\n" % ("would bake" if args.dry_run else "baked", proj.rel(dest), n, version, "" if not args.no_guard else ", no guard"))
    return 0


def parse_names(marker_text):
    data = manifest.parse(marker_text)
    return data["names"]


# ---------------------------------------------------------------- managed names


class Managed:
    """Stand-in for a manifest Entry: a name the bake covers (see declared_items)."""

    spec = {"ns": "baked", "mech": "baked", "to": None}
    kind = "baked"
    key = "baked"
    line = None
    raw = {}
    replaces_baked = False
    gated = None

    def __init__(self, mod, name, where):
        self.mod, self.name, self.source = mod, name, where
        self.label = "baked:%s" % mod

    def get(self, key, default=None):
        return default

    def froms(self):
        return [self.name]

    def declared_to(self):
        return None

    to = declared_to

    def dropped(self):
        return []

    def adopted(self):
        return (None, [])

    def where(self):
        return self.source


def managed(game_repo, baked=None):
    """Managed entries for every old name in a readable marker; [] without a bake."""
    baked = read(game_repo) if baked is None else baked
    if baked is None or baked.marker is None:
        return []
    where = "%s/%s" % (os.path.relpath(baked.dir, game_repo).replace(os.sep, "/"), FILE)
    return [Managed(baked.mod, n, where) for n in baked.marker["names"]]


def with_managed(game_repo, entries):
    """ENTRIES plus the managed ones; real entries come first so they win."""
    return list(entries) + managed(game_repo)


# ---------------------------------------------------------------- CLI


def main(argv=None):
    ap = argparse.ArgumentParser(description="Show the bake marker state and compare its source_hash.")
    ap.add_argument("--game-repo", "--root", default=None, help="game repo (default: found)")
    ap.add_argument("--hash", action="store_true", help="print the current source_hash only")
    args = ap.parse_args(argv)
    game_repo = paths.resolve_game_repo(args.game_repo)
    if not os.path.isdir(os.path.join(game_repo, "mods")):
        sys.stderr.write("devkit migration manifest --baked-check: no mods/ under %s\n" % game_repo)
        return 2
    if args.hash:
        print(compute(game_repo)[0])
        return 0
    baked = read(game_repo)
    if baked is None:
        print("no baked mod (no %s under mods/)" % FILE)
        return 0
    why = staleness(game_repo, baked)
    n = len(baked.marker["names"]) if baked.marker else 0
    print("baked mod %s: %d names; %s" % (baked.mod, n, "STALE" if why else "source_hash matches"))
    for w in why:
        print("  " + w)
    return 1 if why else 0


if __name__ == "__main__":
    raise SystemExit(main())
