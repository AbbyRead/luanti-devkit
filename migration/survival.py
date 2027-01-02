#!/usr/bin/env python3
"""Say what is left today of every name a game ever registered, and its reach.

    devkit migration survival             # write <reports>/survival.{md,json}
    devkit migration survival --stdout    # Markdown to stdout, no files
    devkit migration survival --no-hidden # leave out names nobody could meet

Status, one per name, first match wins.
Registered in HEAD: inert, disabled, no-source, live.
Not registered: dropped (declared), renamed or changed (alias), gone, or
undetermined when the dumps cannot show it.

Reach, per release and overall, for `held` (inventory) and `seen` (world):
survival, unknown, creative, hidden. It comes from the dumps and from the Lua
source at each dump's commit. Markers of a game come from the `survival` object
of its project file (docs/migration/SURVIVAL.md).

Exit codes: 0 written, 2 bad input.
"""

import argparse
import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dumplib  # noqa: E402
import history_names  # noqa: E402
import manifest  # noqa: E402
import devroot  # noqa: F401,E402
import lua_supply  # noqa: E402
import paths  # noqa: E402
import registry_diff  # noqa: E402
import repostamp  # noqa: E402
import setting_gates  # noqa: E402

STATUSES = ["live", "renamed", "changed", "inert", "disabled", "no-source", "dropped", "gone", "undetermined"]
HIDDEN, CREATIVE, UNKNOWN, SURVIVAL = range(4)
REACH = ["hidden", "creative", "unknown", "survival"]
ITEM_KEYS = ("nodes", "craftitems", "tools", "other_items")
ENTITY_KEYS = ("entities", "pipeworks_entities")
NO_PICKUP = {"airlike", "liquid", "flowingliquid"}
CONFIG_KEYS = {"inert", "disabled", "derived", "ignore_groups", "ignore_mods", "state_suffixes"}
DERIVED_KEYS = {"match", "base", "via", "held", "how"}
DEFAULT_IGNORE_GROUPS = ["not_in_creative_inventory", "not_in_craft_guide"]


def fail(msg):
    sys.stderr.write("survival: %s\n" % msg)
    sys.exit(2)


# ---------------------------------------------------------------- config


class Config:
    def __init__(self, data):
        if not isinstance(data, dict):
            raise ValueError("survival must be an object")
        bad = sorted(set(data) - CONFIG_KEYS)
        if bad:
            raise ValueError("unknown survival keys: " + ", ".join(bad))
        self.markers = {}
        for name in ("inert", "disabled"):
            rule = data.get(name, {})
            bad = sorted(set(rule) - {"description", "groups", "mods"})
            if bad:
                raise ValueError("unknown survival.%s keys: %s" % (name, ", ".join(bad)))
            try:
                regexes = [re.compile(x) for x in rule.get("description", [])]
            except re.error as err:
                raise ValueError("survival.%s.description: %s" % (name, err))
            self.markers[name] = (regexes, set(rule.get("groups", [])), set(rule.get("mods", [])))
        self.ignore_groups = set(DEFAULT_IGNORE_GROUPS) | set(data.get("ignore_groups", []))
        self.ignore_mods = set(data.get("ignore_mods", []))
        self.suffixes = tuple(data.get("state_suffixes", ["_on"]))
        self.derived = []
        for rule in data.get("derived", []):
            if set(rule) - DERIVED_KEYS or not {"match", "how"} <= set(rule):
                raise ValueError("survival.derived needs match and how; also takes base, via, held")
            try:
                rx = re.compile(rule["match"])
                rx.sub(rule.get("base", r"\g<base>"), "")
            except (re.error, IndexError) as err:
                raise ValueError("survival.derived %r: %s" % (rule["match"], err))
            self.derived.append((rx, rule.get("base", r"\g<base>"), rule.get("via"), rule.get("held", True), rule["how"]))

    def marked(self, kind, entry, mod):
        """Why ENTRY (a dumped item, or {} for an entity) carries marker KIND, or None."""
        regexes, groups, mods = self.markers[kind]
        for rx in regexes:
            if rx.search(entry.get("description", "")):
                return "description matches %r" % rx.pattern
        for g in sorted(groups):
            if entry.get("groups", {}).get(g):
                return "group `%s`" % g
        if mod in mods:
            return "registered by `%s`" % mod
        return None


# ---------------------------------------------------------------- source


class Source:
    """Lua files of the game's mods at any commit; each blob is scanned once."""

    def __init__(self, game_repo, mods_dir, skip_mods):
        self.repo, self.mods_dir, self.skip = game_repo, mods_dir, skip_mods
        self.cache = {}

    def git(self, *args, data=None):
        try:
            res = subprocess.run(["git", "-C", self.repo] + list(args), input=data, capture_output=True)
        except OSError as err:
            fail("git: %s" % err)
        return res.stdout if res.returncode == 0 else None

    def listing(self, commit):
        """[(path, sha, mod)] of the Lua files at COMMIT, or None when git cannot show it."""
        if not commit:
            return None
        listing = self.git("ls-tree", "-r", "--full-tree", "-z", commit, "--", self.mods_dir)
        if not listing:
            return None
        blobs = {}
        for row in listing.decode("utf-8", "replace").split("\0"):
            if row:
                meta, path = row.split("\t", 1)
                blobs[path] = meta.split()[2]
        roots = {os.path.dirname(p) for p in blobs if os.path.basename(p) in ("init.lua", "mod.conf")}
        wanted = []
        for path, sha in sorted(blobs.items()):
            parts = path.split("/")
            if not path.endswith(".lua") or parts[-1].startswith("migrations") or {"spec", "tests"} & set(parts):
                continue
            mod = os.path.dirname(path)
            while mod and mod not in roots:
                mod = os.path.dirname(mod)
            mod = os.path.basename(mod or os.path.dirname(path))
            if not self.skip & set(parts[:-1]):
                wanted.append((path, sha, mod))
        return wanted

    def texts(self, commit):
        """[(path, text, mod)] at COMMIT, or None."""
        wanted = self.listing(commit)
        if wanted is None:
            return None
        texts = self.blobs(sorted({sha for _, sha, _ in wanted}))
        return [(path, texts.get(sha, ""), mod) for path, sha, mod in wanted]

    def files(self, commit):
        """[scanned lua_supply.File] at COMMIT, or None when git cannot show it."""
        wanted = self.listing(commit)
        if wanted is None:
            return None
        missing = sorted({sha for path, sha, _ in wanted if (path, sha) not in self.cache})
        texts = self.blobs(missing)
        for path, sha, mod in wanted:
            if (path, sha) not in self.cache:
                self.cache[(path, sha)] = lua_supply.scan_file(path, texts.get(sha, ""), mod)
        return [self.cache[(path, sha)] for path, sha, _ in wanted]

    def blobs(self, shas):
        if not shas:
            return {}
        out = self.git("cat-file", "--batch", data=("\n".join(shas) + "\n").encode()) or b""
        texts, pos = {}, 0
        while pos < len(out):
            end = out.index(b"\n", pos)
            head = out[pos:end].split()
            size = int(head[2]) if len(head) == 3 else 0
            texts[head[0].decode()] = out[end + 1 : end + 1 + size].decode("utf-8", "replace")
            pos = end + 1 + size + (1 if len(head) == 3 else 0)
        return texts


# ---------------------------------------------------------------- one release


class Release:
    """The registry of one dump, with the supply sites of its source."""

    def __init__(self, snap, source):
        self.label, self.commit = snap.label, snap.commit
        try:
            with open(snap.path, encoding="utf-8") as f:
                raw = json.load(f)
        except (OSError, ValueError) as err:
            fail("%s: %s" % (snap.path, err))
        self.full = snap.full
        self.schema = (raw.get("meta") or {}).get("schema")
        self.aliases = raw.get("aliases", {})
        self.crafts = bool(raw.get("crafts"))  # machine crafts are in the dump
        self.items, self.entities = {}, {}
        for name, (kind, mod) in snap.items.items():
            if history_names.KEY_RE.match(name) and mod != "*builtin*":
                self.items[name] = {"mod": mod, "kind": kind}
        for key in ITEM_KEYS:
            for name, entry in raw.get(key, {}).items():
                if name in self.items:
                    self.items[name].update(entry)
        for name, mod in snap.entities.items():
            if history_names.KEY_RE.match(name) and mod != "*builtin*":
                self.entities[name] = {"mod": mod, "kind": "entity"}
        for key in ENTITY_KEYS:
            for name, entry in raw.get(key, {}).items():
                if name in self.entities:
                    self.entities[name].update(entry)
        self.lbms = raw.get("lbms", [])
        self.files = source.files(snap.commit)
        self.stand_in = None  # the dump's commit is gone: HEAD is read instead
        if self.files is None and snap.label == "HEAD":
            self.files = source.files("HEAD")
            if self.files is not None:
                self.stand_in = (snap.commit, source.git("rev-parse", "HEAD").decode().strip())

    def listed(self, entry):
        groups = entry.get("groups", {})
        return bool(entry.get("description", "").strip()) and not groups.get("not_in_creative_inventory")

    def converter(self, name):
        """Name of an LBM that lists NAME itself, or None."""
        for lbm in self.lbms:
            if name in lbm.get("nodenames", ()):
                return lbm.get("name", "")
        return None

    def applies(self, api):
        """Is a source recipe of API missing from the dump?"""
        if api == "unified_inventory":
            return True
        return api != "core" and not self.crafts


def matcher(cache, names):
    def matching(regex):
        if regex not in cache:
            rx = re.compile(regex)
            cache[regex] = [n for n in names if rx.fullmatch(n)]
        return cache[regex]

    return matching


# Guide entries made from drops and mapgen. The source reader finds those itself, with their owners.
GUIDE_WORLD_RECIPES = ("ui:digging", "ui:mapgen_")


def dumped_route(recipe, guide):
    """Whether a made_by line supplies its output; GUIDE says HEAD's dump lists `ui:` recipes."""
    if not recipe.startswith("ui:"):
        return True
    return guide and not recipe.startswith(GUIDE_WORLD_RECIPES)


def analyse(rel, matching, cfg, guide):
    """(held, seen, recipes, maybe_recipe).

    held and seen map (namespace, name) to (level, evidence); entities are never
    held. recipes maps names to where their recipe or machine output is.
    """
    literal = defaultdict(list)  # (what, ns, name) -> [(gate, evidence)]
    possible = {}  # (what, ns, name) -> evidence
    recipes, maybe_recipe = {}, set()
    dropping, placed_by_mapgen = set(), defaultdict(list)
    for name, e in rel.items.items():
        made = [r for r in e.get("made_by") or () if dumped_route(r, guide)]
        if made:
            recipes[name] = "recipe in dump: " + made[0]
            literal[("held", "item", name)].append((None, recipes[name]))
    for old, new in rel.aliases.items():
        if old.startswith("mapgen_"):
            placed_by_mapgen[new].append((None, "mapgen alias `%s`" % old))

    files = rel.files or []
    mod_flags = defaultdict(set)
    for f in files:
        mod_flags[f.mod] |= f.flags
        dropping |= f.dropping

    def hit(what, ns, name, regex, gate, where):
        if name:
            literal[(what, ns, name)].append((gate, where))
        else:
            for n in matching(regex):
                possible.setdefault((what, ns, n), "computed name at " + where)

    for f in files:
        flags = mod_flags[f.mod]
        for kind, name, regex, gate, line, api in f.sites:
            where = "%s:%d (%s)" % (f.path, line, kind)
            if kind == "recipe":
                if not rel.applies(api):
                    continue
                if name:
                    recipes.setdefault(name, "recipe at " + where)
                else:
                    maybe_recipe |= set(matching(regex))
                hit("held", "item", name, regex, gate, where)
            elif kind in ("give", "drop"):
                hit("held", "item", name, regex, gate, where)
            elif kind == "spawn":
                hit("seen", "entity", name, regex, gate, where)
            elif kind == "place" or (kind == "content_id" and "mapgen" not in flags and "set_data" in flags):
                hit("seen", "item", name, regex, gate, where)
            elif kind == "mapgen" or (kind == "content_id" and "mapgen" in flags):
                if name:
                    placed_by_mapgen[name].append((gate, "mapgen at " + where))
                else:
                    hit("seen", "item", None, regex, gate, where)
        for name, line in f.loot.items():
            possible.setdefault(("held", "item", name), "named on a loot-like line at %s:%d" % (f.path, line))
        recipe_unknown = any(o.startswith("recipe:") and rel.applies(o.split(":")[1]) for o in f.opaque)
        for name, line in f.mentions.items():
            at = "%s:%d" % (f.path, line)
            if recipe_unknown:
                possible.setdefault(("held", "item", name), "named in a file with computed recipe outputs, " + at)
                maybe_recipe.add(name)
            if "give" in f.opaque:
                possible.setdefault(("held", "item", name), "named in a file that hands out computed stacks, " + at)
            if "drop" in f.opaque:
                possible.setdefault(("held", "item", name), "named in a file with computed drops, " + at)
            if "place" in f.opaque:
                possible.setdefault(("seen", "item", name), "named in a file that places computed nodes, " + at)
            if "spawn" in f.opaque:
                possible.setdefault(("seen", "entity", name), "named in a file that spawns computed entities, " + at)

    def variant_of(name):
        for suffix in cfg.suffixes:
            if name.endswith(suffix):
                for base in (name[: -len(suffix)], name[: -len(suffix)] + "_off"):
                    if base in rel.items:
                        return base
        return None

    derived = []  # (name, base, via, held, how)
    for name, e in rel.items.items():
        if e.get("drawtype") == "flowingliquid" and name.endswith("_flowing"):
            source_name = name[: -len("_flowing")] + "_source"
            if source_name in rel.items:
                derived.append((name, source_name, None, False, "flows from `%s`" % source_name))
        for rx, template, via, holds, how in cfg.derived:
            m = rx.search(name)
            base = m and m.expand(template)
            via_key = via and ("item", via)
            if base and base != name and base in rel.items and (not via or via in rel.items):
                derived.append((name, base, via_key, holds, "%s `%s` (survival config)" % (how, base)))

    for name, places in placed_by_mapgen.items():
        e = rel.items.get(name)
        if e is None:
            continue
        literal[("seen", "item", name)] += places
        digs = set(e.get("groups", {})) - {"not_in_creative_inventory"}
        if (e["kind"] == "node" and digs and e.get("drawtype") not in NO_PICKUP and name not in dropping
                and not variant_of(name)):
            literal[("held", "item", name)] += places

    held, seen = {}, {}
    entries = [("item", n, e) for n, e in rel.items.items()] + [("entity", n, e) for n, e in rel.entities.items()]
    for ns, name, e in entries:
        if ns == "item":
            held[(ns, name)] = seen[(ns, name)] = (HIDDEN, "not listed in creative, no route found")
            if rel.listed(e):
                held[(ns, name)] = seen[(ns, name)] = (CREATIVE, "listed in creative")
        else:
            seen[(ns, name)] = (HIDDEN, "no spawn found")
        if rel.files is None or not rel.full:
            why = "no definition data in this dump" if not rel.full else "source of this release is not in the repo"
            seen[(ns, name)] = (UNKNOWN, why)
            if ns == "item":
                held[(ns, name)] = (UNKNOWN, why)

    def gate_level(gate):
        if gate is None:
            return SURVIVAL
        ns, name = gate
        if (ns, name) not in seen:  # a computed or unknown owner
            return SURVIVAL
        return max(seen[gate][0], held.get(gate, (HIDDEN,))[0])

    def raise_to(table, key, level, why):
        if key in table and level > table[key][0]:
            table[key] = (level, why)
            return True
        return False

    changed = True
    while changed:  # levels only rise
        changed = False
        for what, table in (("held", held), ("seen", seen)):
            for key in list(table):
                for gate, why in literal.get((what,) + key, ()):
                    level = gate_level(gate)
                    if gate and level < SURVIVAL and level > HIDDEN:
                        why = "%s, only through `%s`" % (why, gate[1])
                    changed |= raise_to(table, key, level, why)
                if (what,) + key in possible:
                    changed |= raise_to(table, key, UNKNOWN, possible[(what,) + key])
        for name, base, via, holds, how in derived:
            limit = gate_level(via)
            for table in (held, seen) if holds else (seen,):
                level, why = table[("item", base)]
                changed |= raise_to(table, ("item", name), min(level, limit), "%s: %s" % (how, why))
        for key in list(held):
            # Whatever can be held can be seen; a state shows where its base does.
            changed |= raise_to(seen, key, *held[key])
            base = variant_of(key[1])
            if base:
                level, why = seen[("item", base)]
                changed |= raise_to(seen, key, level, "state of `%s`: %s" % (base, why))
    return held, seen, recipes, maybe_recipe


# ---------------------------------------------------------------- status


def blank(entry):
    """Is ENTRY a definition with no description and nothing of its own to do?

    A growth stage has no description either, but it has callbacks or a drop table.
    """
    return (not entry.get("description", "").strip() and not entry.get("callbacks")
            and not isinstance(entry.get("drop"), dict))


def lost_in(old, new, cfg, schemas=(None, None)):
    """What NEW's definition lacks compared with OLD's; (list, unchecked list).

    SCHEMAS are the dump schemas of OLD and NEW. A field a dump lacks is unknown.
    """
    lost, unchecked = [], []
    groups = sorted(g for g, v in old.get("groups", {}).items()
                    if v and g not in cfg.ignore_groups and not new.get("groups", {}).get(g))
    if groups:
        lost.append("groups " + ", ".join(groups))
    if old.get("kind") == "node":
        before, after = old.get("drawtype"), new.get("drawtype")
        if new.get("kind") != "node":
            lost.append("drawtype %s -> not a node" % (before or "unknown"))
        elif before and after and before != after:
            lost.append("drawtype %s -> %s" % (before, after))
        (had, before), (has, after) = (dumplib.field(e, "light_source", s) for e, s in zip((old, new), schemas))
        if had and has:
            if before > after:
                lost.append("light %s -> %s" % (before, after))
        else:
            unchecked.append("light")
    # Items list callbacks from schema 3 on; only an entity's are judged.
    if old.get("kind") == "entity" and "callbacks" in old and "callbacks" in new:
        callbacks = sorted(set(old["callbacks"]) - set(new["callbacks"]))
        if callbacks:
            lost.append("entity callbacks " + ", ".join(callbacks))
    return lost, unchecked


class Report:
    def __init__(self, game_repo, dumps, cfg, proj):
        self.cfg = cfg
        snaps = history_names.load_snapshots(dumps, game_repo)
        self.head_commit = snaps[-1].commit
        records, _ = history_names.collect(snaps)
        manifests = manifest.find_manifests(game_repo)
        entries = manifest.active(manifests, False)
        self.declared = {"item": manifest.declared_items(entries), "entity": manifest.declared_entities(entries)}
        self.dropped = history_names.dropped_names(entries)
        # A gated manifest still says which registered entity is only a stand-in.
        self.stand_ins = manifest.declared_entities(manifest.active(manifests, True))
        baked = os.path.basename(proj.baked_mod)
        self.baked = baked
        source = Source(game_repo, proj.rel(os.path.join(proj.game_repo, proj.mods_dir)), cfg.ignore_mods | {baked})
        self.releases = [Release(s, source) for s in snaps]
        self.labels = [r.label for r in self.releases]
        names = sorted({n for r in self.releases for n in list(r.items) + list(r.entities)})
        self.alias_only = len({k[1] for k, r in records.items() if not r.reg} - set(names))
        matching = matcher({}, names)
        guide = (self.releases[-1].schema or 0) >= 3  # else their absence from HEAD means nothing
        self.results = [analyse(r, matching, cfg, guide) for r in self.releases]
        self.rows = [self.row(n) for n in names]
        head = self.releases[-1]
        commit = head.stand_in[1] if head.stand_in else head.commit
        self.warnings = setting_gates.warnings(game_repo, commit, set(head.items) | set(head.entities))

    # ------------------------------------------------------------ reach

    def reach(self, name):
        """(per release [(index, held, seen)], overall held, overall seen)."""
        per, best = [], {"held": None, "seen": None}
        for i, (held, seen, _, _) in enumerate(self.results):
            h = held.get(("item", name))
            s = [t[k] for t, k in ((seen, ("item", name)), (seen, ("entity", name))) if k in t]
            if not s:
                continue
            s = max(s, key=lambda x: x[0])
            per.append((i, None if h is None else h[0], s[0]))
            for key, value in (("held", h), ("seen", s)):
                if value and (best[key] is None or value[0] >= best[key][0]):
                    best[key] = (value[0], value[1], self.labels[i])
        return per, best["held"], best["seen"]

    # ------------------------------------------------------------ status

    def status(self, name, indexes):
        """(status, evidence) in HEAD; INDEXES are the releases that registered NAME."""
        head = self.releases[-1]
        recipes_now, maybe = self.results[-1][2], self.results[-1][3]
        here = [(ns, t[name]) for ns, t in (("item", head.items), ("entity", head.entities)) if name in t]
        if here:
            for ns, e in here:
                for kind in ("inert", "disabled"):
                    why = self.cfg.marked(kind, e, e["mod"])
                    if kind == "inert" and not why:
                        entry = self.declared[ns].get(name)
                        if entry is not None and entry.spec.get("mech") in ("retire", "stub"):
                            why = "manifest %s `%s`" % (entry.spec["mech"], entry.label)
                        elif (ns == "item" and e["mod"] != "*builtin*" and blank(e)
                              and head.converter(name) is not None):
                            why = "blank definition, converted by LBM `%s`" % head.converter(name)
                        elif e["mod"] == self.baked:
                            why = "stand-in from `%s`" % self.baked
                    if kind == "inert" and not why and ns == "entity":
                        entry = self.stand_ins.get(name)
                        if any(name in f.stubs for f in head.files or []):
                            why = "throwaway stub: on_activate only removes the object"
                        elif entry is not None:
                            why = "manifest declares a stand-in at %s" % entry.where()
                    if why:
                        return kind, why
            before = [i for i in indexes if i < len(self.releases) - 1 and name in self.results[i][2]]
            if before and name not in recipes_now:
                had = "had one in %s: %s" % (self.labels[before[-1]], self.results[before[-1]][2][name])
                if name in maybe:
                    return "undetermined", "a computed recipe may still make it; " + had
                other = self.results[-1][0].get(("item", name), (HIDDEN,))[0]
                if other == SURVIVAL:
                    had += "; code or drops still supply it"
                return "no-source", "no recipe or machine output in HEAD; " + had
            return "live", "registered in HEAD" + ("; " + recipes_now[name] if name in recipes_now else "")

        if name in self.dropped:
            ident, reason, where = self.dropped[name]
            return "dropped", "declared at %s: %s" % (where, reason)
        if name in head.aliases:
            covered, detail = registry_diff.alias_cover(name, head.aliases, head.items)
            if not covered:
                return "gone", "broken alias: " + detail
            if not detail:
                return "gone", "alias to nothing"
            return self.compare(name, detail, indexes, "alias to `%s`" % detail)
        entry = self.declared["item"].get(name) or self.declared["entity"].get(name)
        if entry is not None:
            if entry.to() and (entry.to() in head.items or entry.to() in head.entities):
                return self.compare(name, entry.to(), indexes, "declared %s to `%s`" % (entry.kind, entry.to()))
            return "undetermined", "declared %s at %s; no target to compare" % (entry.kind, entry.where())
        record = self.releases[indexes[-1]].items.get(name)
        lbm = record and registry_diff.lbm_match(name, record.get("groups", {}), head.lbms)
        if lbm:
            return "undetermined", "only an LBM names it (%s); a dump cannot show what it does" % lbm
        return "gone", "not registered, no alias, no declaration"

    def compare(self, name, target, indexes, how):
        head = self.releases[-1]
        release = self.releases[indexes[-1]]
        lost, unchecked = [], []
        for table in ("items", "entities"):
            old = getattr(release, table).get(name)
            if old is None:
                continue
            new = getattr(head, table).get(target)
            if not release.full or not head.full:
                return "undetermined", how + "; a dump has no definitions to compare"
            if new is None:
                lost.append("no %s in the target" % ("entity" if table == "entities" else "item"))
                continue
            a, b = lost_in(old, new, self.cfg, (release.schema, head.schema))
            lost += a
            unchecked += b
        tail = " (against %s)" % release.label
        if lost:
            return "changed", "%s; lost %s%s" % (how, "; ".join(lost), tail)
        note = "; %s not in the dumps" % ", ".join(unchecked) if unchecked else ""
        return "renamed", how + tail + note

    def row(self, name):
        indexes = [i for i, r in enumerate(self.releases) if name in r.items or name in r.entities]
        status, evidence = self.status(name, indexes)
        per, held, seen = self.reach(name)
        kinds = []
        for i in indexes:
            for table in (self.releases[i].items, self.releases[i].entities):
                if name in table and table[name]["kind"] not in kinds:
                    kinds.append(table[name]["kind"])
        return {
            "name": name, "kinds": kinds, "status": status, "evidence": evidence,
            "first": indexes[0], "last": indexes[-1], "per": per, "held": held, "seen": seen,
        }


# ---------------------------------------------------------------- output


def level_name(level):
    return "-" if level is None else REACH[level]


def nobody_meets(row):
    return row["seen"][0] == HIDDEN and (row["held"] is None or row["held"][0] == HIDDEN)


def spans(labels, per):
    """[(first index, last index, held, seen)] of runs of equal reach in adjacent releases."""
    out = []
    for i, held, seen in per:
        if out and out[-1][1] == i - 1 and out[-1][2:] == [held, seen]:
            out[-1][1] = i
        else:
            out.append([i, i, held, seen])
    return [tuple(x) for x in out]


def span_text(labels, row, column):
    out = []
    for i, held, seen in row["per"]:
        value = (held, seen)[column]
        if out and out[-1][1] == i - 1 and out[-1][2] == value:
            out[-1][1] = i
        else:
            out.append([i, i, value])
    return ", ".join("%s %s" % (labels[a] if a == b else "%s-%s" % (labels[a], labels[b]), level_name(v))
                     for a, b, v in out)


def limits(report):
    notes = [
        "`survival` means a recipe, drop, mapgen or code site exists. Recipe inputs, call paths and conditions are not followed.",
        "Drops, mapgen and recipes the dumps miss are read from Lua source. Computed names give `unknown`.",
        "Names placed or registered by means this reader does not know can show as `hidden`.",
    ]
    if not any((r.schema or 0) >= 3 or any("light_source" in e for e in r.items.values()) for r in report.releases):
        notes.append("No dump records `light_source`, so a lost light is not detected.")
    blind = [r.label for r in report.releases if r.files is None]
    if blind:
        notes.append("Source not in the repo for: %s." % ", ".join(blind))
    for r in report.releases:
        if r.stand_in:
            notes.append("The HEAD dump's commit `%s` is not in the repo; its source was read from `%s`. "
                         "Dump HEAD again to be sure." % (r.stand_in[0][:8] or "?", r.stand_in[1][:8]))
    thin = [r.label for r in report.releases if not r.full]
    if thin:
        notes.append("Names only, no definitions, for: %s." % ", ".join(thin))
    return notes


def to_json(report, rows):
    labels = report.labels
    groups = {s: [] for s in STATUSES}
    for r in rows:
        reach = {}
        for key in ("held", "seen"):
            v = r[key]
            reach[key] = None if v is None else {"reach": REACH[v[0]], "release": v[2], "evidence": v[1]}
        reach["releases"] = [
            {"first": labels[a], "last": labels[b], "held": None if h is None else REACH[h], "seen": REACH[s]}
            for a, b, h, s in spans(labels, r["per"])
        ]
        groups[r["status"]].append({
            "name": r["name"], "kinds": r["kinds"], "evidence": r["evidence"],
            "first": labels[r["first"]], "last": labels[r["last"]], "reach": reach,
        })
    return {
        "meta": {"head": report.head_commit, "releases": labels, "alias_only_names": report.alias_only,
                 "counts": {s: len(groups[s]) for s in STATUSES}, "limitations": limits(report),
                 "warnings": report.warnings},
        "statuses": groups,
    }


def cell(text):
    return str(text).replace("|", "/").replace("\n", " ")


def to_markdown(report, rows, left_out):
    labels = report.labels
    counts = Counter(r["status"] for r in rows)
    out = ["# Survival Report", ""]
    out.append("Written by `devkit migration survival` from %d snapshots (%s to %s)." % (len(labels), labels[0], labels[-1]))
    out += ["", "- Names ever registered: %d. Alias keys never registered, not listed: %d." % (len(rows) + left_out, report.alias_only)]
    if left_out:
        out.append("- Left out by `--no-hidden`: %d names nobody could hold or see." % left_out)
    out.append("- `held` is an inventory, `seen` the world. Overall reach is the best of any release.")
    if report.warnings:
        out += ["", "## Warnings", ""] + ["- " + w for w in report.warnings]
    out += ["", "## Summary", "", "| Status | Names | Held: survival | creative | unknown | hidden |", "| --- | --- | --- | --- | --- | --- |"]
    for s in STATUSES:
        mine = [r for r in rows if r["status"] == s]
        held = Counter(level_name(r["held"][0] if r["held"] else None) for r in mine)
        out.append("| %s | %d | %d | %d | %d | %d |" % (s, len(mine), held["survival"], held["creative"], held["unknown"], held["hidden"]))
    out += ["", "## Limits", ""] + ["- " + n for n in limits(report)]
    for s in STATUSES:
        mine = [r for r in rows if r["status"] == s]
        out += ["", "## %s (%d)" % (s.title(), len(mine)), ""]
        if not mine:
            out.append("None.")
            continue
        out.append("| Name | Kind | First | Last | Held | Seen | Held by Release | Seen by Release | Evidence |")
        out.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
        for r in sorted(mine, key=lambda r: (nobody_meets(r), r["name"])):
            held_spans = span_text(labels, r, 0) if r["held"] else "-"
            out.append("| `%s` | %s | %s | %s | %s | %s | %s | %s | %s |" % (
                r["name"], "/".join(r["kinds"]), labels[r["first"]], labels[r["last"]],
                level_name(r["held"][0] if r["held"] else None), level_name(r["seen"][0]),
                held_spans, span_text(labels, r, 1), cell(r["evidence"])))
    return "\n".join(out) + "\n"


def main(argv=None, game_repo=None):
    ap = argparse.ArgumentParser(prog="devkit migration survival", description=__doc__.split("\n")[0])
    ap.add_argument("--dumps", help="dump directory (default: the project's `dumps`)")
    ap.add_argument("--out-dir", help="where survival.md and survival.json go (default: the project's `reports`)")
    ap.add_argument("--stdout", action="store_true", help="print the Markdown, write nothing")
    ap.add_argument("--no-hidden", action="store_true", help="leave out names hidden both held and seen")
    ap.add_argument_group("game selection", paths.GAME_REPO_NOTE)
    # devkit takes --game-repo off first; direct calls still accept it.
    ap.add_argument("--game-repo", "--root", default=game_repo, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    repo = paths.resolve_game_repo(args.game_repo)
    try:
        proj = paths.load(game_repo=repo)
        cfg = Config(proj.survival)
    except (OSError, ValueError) as err:
        fail(str(err))
    dumps = args.dumps or proj.dumps
    if not os.path.isdir(dumps):
        fail("dump directory not found: %s; %s" % (dumps, history_names.DUMP_HINT))
    if not os.path.isdir(os.path.join(repo, "mods")):
        fail("no mods/ under --game-repo " + repo)
    report = Report(repo, dumps, cfg, proj)
    rows = [r for r in report.rows if not (args.no_hidden and nobody_meets(r))]
    md = repostamp.stamp_md(to_markdown(report, rows, len(report.rows) - len(rows)), repo=repo)
    for warning in report.warnings:
        sys.stderr.write("survival: warning: %s\n" % warning)
    if args.stdout:
        sys.stdout.write(md)
        return 0
    out_dir = args.out_dir or proj.reports
    os.makedirs(out_dir, exist_ok=True)
    md_path, json_path = (os.path.join(out_dir, "survival." + ext) for ext in ("md", "json"))
    with open(md_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(md)
    with open(json_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(to_json(report, rows), f, indent=1, sort_keys=True)
        f.write("\n")
    print("Wrote %s and %s (%d names)." % (md_path, json_path, len(rows)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
