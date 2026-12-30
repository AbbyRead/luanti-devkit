#!/usr/bin/env python3
"""Find references to old (aliased or removed) names that aliases do not rewrite.

Input: one or more files of old names (one per line, '#' comments) and/or
/dump_registry JSON files (their alias table gives the names). With
--manifests the old names also come from mods/*/migrations.lua: every `from`
of an active entry, plus adopted alias and stub names and every `dropped` name
(a reference to a dropped name elsewhere is still a finding). Mentions inside a
manifest are compat code (kind "manifest entry"), hidden like alias calls
unless --show-compat. Scans the repo
for each name and prints a Markdown table: old name, file:line, kind.

Kinds: recipe, group, mapgen, schematic (.mts / .lua), mod storage key,
formspec, locale, docs, registry lookup, name compare, table key, comment, ...
Intentional mentions go in util/migration/ignore.txt (see docs/migration/LINT.md).

Exit codes: 0 no references, 1 references found, 2 bad input.
"""

import argparse
import collections
import fnmatch
import json
import os
import re
import struct
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import manifest  # noqa: E402
import devroot  # noqa: E402
import paths  # noqa: E402

# Engine legacy aliases that map to the empty name on purpose.
BUILTIN_EMPTY = {"CraftItem", "MBOItem", "MaterialItem", "MaterialItem2", "MaterialItem3", "NodeItem", "ToolItem", "craft", "node", "tool"}
SKIP_DIRS = {".git", "node_modules", "__pycache__"}
SKIP_EXT = {".png", ".jpg", ".jpeg", ".gif", ".ogg", ".wav", ".mp3", ".obj", ".b3d", ".x", ".ase", ".ttf", ".otf", ".zip", ".gz", ".ico", ".svg", ".blend", ".psd", ".xcf", ".prefab"}
MAX_BYTES = 8 * 1024 * 1024
# Kinds that are compat code itself; hidden unless --show-compat.
COMPAT_KINDS = {"alias call", "lbm", "entity registration", "register helper call", "manifest entry"}

FILE_KIND = {
    ".md": "docs", ".rst": "docs",
    ".tr": "locale", ".tl": "locale", ".po": "locale", ".pot": "locale",
    ".json": "data",
    ".conf": "config", ".yml": "config", ".yaml": "config", ".toml": "config", ".txt": "text file",
    ".py": "script", ".sh": "script",
}

# Lua line classification. Anchors are searched upwards, nearest wins.
ANCHORS = [
    ("lbm", re.compile(r"register_lbm")),
    ("abm", re.compile(r"register_abm")),
    ("recipe", re.compile(r"register_craft\b|\brecipes?\b|register_recycle")),
    ("mapgen", re.compile(r"register_ore|register_decoration|register_biome|place_schematic|on_generated|mapgen")),
    ("schematic (.lua)", re.compile(r"schematic|\bschem\b", re.I)),
    ("formspec", re.compile(r"formspec|item_image|ItemImage|image_button|ImageButton|\bimage\[|tooltip", re.I)),
]
ALIAS_CALL = re.compile(r"register_alias(?:_force)?\s*\(")
REGISTRATION = re.compile(r"register_(node|craftitem|tool|item|entity)\s*\(\s*[\"']:?$")
HELPER_REG = re.compile(r"\bregister_\w+\s*\(\s*[\"']:?$")
LOCAL_ASSIGN = re.compile(r"^\s*local\s+\w+\s*=\s*[\"']:?$")
REG_LOOKUP = re.compile(r"registered_(?:nodes|items|craftitems|tools|entities)\s*\[\s*[\"']:?$")
STORAGE_KEY = re.compile(r"storage\w*(?:\(\))?\s*:\s*\w+\s*\(\s*[\"']:?$")
META_VALUE = re.compile(r"set_(?:string|item)\s*\(\s*[\"'][^\"']*[\"']\s*,\s*[\"']:?$")
CMP_BEFORE = re.compile(r"[=~]=\s*[\"']:?$")
CMP_AFTER = re.compile(r"^[\"']\s*[=~]=")
KEY_BEFORE = re.compile(r"\[\s*[\"']:?$")
KEY_AFTER = re.compile(r"^[\"']\s*\]\s*=")
GROUP_KEY = re.compile(r"^\s*\[?[\"']?:?\S+?[\"']?\]?\s*=\s*-?\d")
GROUPS_OPEN = re.compile(r"\bgroups\s*=")
ANCHOR_REACH = 60
GROUP_REACH = 15


class Hit:
    __slots__ = ("name", "path", "line", "kind", "text")

    def __init__(self, name, path, line, kind, text):
        self.name, self.path, self.line, self.kind, self.text = name, path, line, kind, text


# ---------------------------------------------------------------- input

def fail(msg):
    """Report bad input on stderr and exit 2 (1 is reserved for findings)."""
    sys.stderr.write("leftover_names: %s\n" % msg)
    sys.exit(2)


def read_names(path):
    names = []
    try:
        with open(path, encoding="utf-8") as f:
            for raw in f:
                tok = raw.split("#", 1)[0].split()
                if tok:
                    names.append(tok[0].lstrip(":"))
    except (OSError, ValueError) as err:
        fail("%s: %s" % (path, err))
    return names


def read_dump(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        aliases = data["aliases"]
        if not isinstance(aliases, dict):
            raise ValueError("'aliases' is not a table")
    except (OSError, ValueError, KeyError, TypeError) as err:
        fail("%s: not a /dump_registry file (%s)" % (path, err))
    keep = [k.lstrip(":") for k in aliases if k not in BUILTIN_EMPTY and ":" in k]
    return keep, len(aliases) - len(keep)


def manifest_names(game_repo, gates_on):
    """Old names declared in active manifests (froms, adopted alias/stub names, dropped names)."""
    names = []
    for e in manifest.active(manifest.find_manifests(game_repo), gates_on):
        if e.kind == "retire":
            continue  # still registered, so not an old name
        names.extend(e.froms())
        names.extend(e.dropped())
        if e.kind == "adopt" and e.get("outcome") in ("alias", "stub"):
            names.extend(manifest.as_list(e.get("names")))
    return sorted(set(n.lstrip(":") for n in names))


def load_names(inputs):
    names, skipped = [], 0
    for path in inputs:
        if path.endswith(".json"):
            got, skip = read_dump(path)
            skipped += skip
        else:
            got = read_names(path)
        names.extend(got)
    return sorted(set(names)), skipped


def read_ignore(path):
    """Return [(name_glob or None, path_glob, lo, hi)]."""
    rules = []
    if not path or not os.path.isfile(path):
        return rules
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.readlines()
    except (OSError, ValueError) as err:
        fail("%s: %s" % (path, err))
    for raw in lines:
        spec = raw.split("#", 1)[0].strip()
        if not spec:
            continue
        name = None
        if " @ " in spec:
            name, spec = [s.strip() for s in spec.split(" @ ", 1)]
        lo = hi = None
        m = re.search(r":(\d+)(?:-(\d+))?$", spec)
        if m:
            lo = int(m.group(1))
            hi = int(m.group(2) or lo)
            spec = spec[: m.start()]
        rules.append((name, spec.strip(), lo, hi))
    return rules


def ignored(rules, hit):
    for name, glob, lo, hi in rules:
        if name and not fnmatch.fnmatchcase(hit.name, name):
            continue
        if glob.endswith("/"):
            ok = hit.path.startswith(glob)
        else:
            ok = fnmatch.fnmatchcase(hit.path, glob)
        if not ok:
            continue
        if lo is not None and not (hit.line is not None and lo <= hit.line <= hi):
            continue
        return True
    return False


# ---------------------------------------------------------------- matching

def build_regex(names):
    alts = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    return re.compile(r"(?:(?<![\w:])|(?<=group:)):?(" + alts + r")(?!\w)")


def lua_comment_spans(lines):
    """Per line, list of (a, b) character ranges that are Lua comments."""
    out = []
    state = None  # ("str" | "cmt", level)
    for line in lines:
        spans = []
        pos, n = 0, len(line)
        if state:
            close = "]" + "=" * state[1] + "]"
            end = line.find(close)
            if end < 0:
                out.append([(0, n)] if state[0] == "cmt" else [])
                continue
            if state[0] == "cmt":
                spans.append((0, end + len(close)))
            pos, state = end + len(close), None
        while pos < n:
            c = line[pos]
            if c in "\"'":
                q, pos = c, pos + 1
                while pos < n and line[pos] != q:
                    pos += 2 if line[pos] == "\\" else 1
                pos += 1
                continue
            lm = re.compile(r"\[(=*)\[").match(line, pos) if c == "[" else None
            is_cmt = line.startswith("--", pos)
            if is_cmt:
                lm = re.compile(r"\[(=*)\[").match(line, pos + 2)
            if is_cmt or lm:
                start = pos
                if lm:
                    close = "]" + lm.group(1) + "]"
                    end = line.find(close, lm.end())
                    if end >= 0:
                        pos = end + len(close)
                        if is_cmt:
                            spans.append((start, pos))
                        continue
                    state = ("cmt" if is_cmt else "str", len(lm.group(1)))
                    if is_cmt:
                        spans.append((start, n))
                    break
                spans.append((start, n))
                break
            pos += 1
        out.append(spans)
    return out


def nearest_anchor(lines, idx):
    lo = max(0, idx - ANCHOR_REACH)
    for j in range(idx, lo - 1, -1):
        text = lines[j]
        for kind, rx in ANCHORS:
            if rx.search(text):
                return kind
        if j < idx and text[:1].isalpha():
            break  # top-level statement start; stop
    return None


def open_alias_call(lines, idx, m):
    """True when the match sits inside a register_alias(...) call that is still open."""
    for j in range(idx, max(-1, idx - 4), -1):
        found = list(ALIAS_CALL.finditer(lines[j]))
        if j == idx:
            found = [a for a in found if a.start() < m.start()]
        if found:
            tail = lines[j][found[-1].end():] if j < idx else lines[j][found[-1].end(): m.start()]
            mid = "".join(lines[j + 1: idx]) if j < idx else ""
            head = lines[idx][: m.start()] if j < idx else ""
            return ")" not in tail + mid + head
    return False


def classify_lua(lines, idx, m, rel):
    line = lines[idx]
    before, after = line[: m.start()], line[m.end():]
    reg = REGISTRATION.search(before)
    if reg:
        return "entity registration" if reg.group(1) == "entity" else "registration (still registered)"
    if open_alias_call(lines, idx, m):
        return "alias call"
    if HELPER_REG.search(before) or (
        re.fullmatch(r"\s*[\"']:?", before) and idx > 0 and re.search(r"\bregister_\w+\s*\(\s*$", lines[idx - 1])
    ):
        return "register helper call"
    if REG_LOOKUP.search(before):
        return "registry lookup (alias not followed)"
    if STORAGE_KEY.search(before):
        return "mod storage key"
    if CMP_BEFORE.search(before) or CMP_AFTER.search(after):
        return "name compare"
    if LOCAL_ASSIGN.search(before):
        return "local assignment"
    if before.endswith("group:") or (
        GROUP_KEY.match(line)
        and any(GROUPS_OPEN.search(lines[j]) for j in range(max(0, idx - GROUP_REACH), idx + 1))
    ):
        return "group"
    kind = nearest_anchor(lines, idx)
    if kind:
        return kind
    if META_VALUE.search(before):
        return "meta value"
    if KEY_BEFORE.search(before) or KEY_AFTER.search(after):
        return "table key"
    if "schem" in rel.lower():
        return "schematic (.lua)"
    return "string literal"


# ---------------------------------------------------------------- scanning

def mts_scan(data):
    """Return (names, counts|None) from a .mts header, or None if not an MTS."""
    if data[:4] != b"MTSM":
        return None
    try:
        ver, sx, sy, sz = struct.unpack(">4H", data[4:12])
        pos = 12 + (sy if ver >= 3 else 0)
        (num,) = struct.unpack(">H", data[pos: pos + 2])
        pos += 2
        names = []
        for _ in range(num):
            (ln,) = struct.unpack(">H", data[pos: pos + 2])
            pos += 2
            names.append(data[pos: pos + ln].decode("utf-8", "replace"))
            pos += ln
    except struct.error:
        return None
    counts = None
    try:
        raw = zlib.decompress(data[pos:])
        vol = sx * sy * sz
        counts = collections.Counter(struct.unpack(">%dH" % vol, raw[: 2 * vol]))
    except (zlib.error, struct.error):
        pass
    return names, counts


def scan_mts(rel, data, regex):
    hits = []
    parsed = mts_scan(data)
    if parsed is None:  # unreadable header; fall back to raw bytes
        for m in regex.finditer(data.decode("latin-1")):
            hits.append(Hit(m.group(1), rel, None, "schematic (.mts)", "raw match, header unreadable"))
        return hits
    names, counts = parsed
    for i, nm in enumerate(names):
        m = regex.fullmatch(nm)
        if m:
            note = "%d nodes" % counts.get(i, 0) if counts is not None else "node count unknown"
            hits.append(Hit(m.group(1), rel, None, "schematic (.mts)", note))
    return hits


def is_manifest_file(rel):
    return os.path.basename(rel) in ("migrations.lua", "migrations_code.lua")


def scan_text(rel, text, regex):
    lines = text.splitlines()
    ext = os.path.splitext(rel)[1].lower()
    is_lua = ext == ".lua"
    spans = lua_comment_spans(lines) if is_lua else None
    base = FILE_KIND.get(ext, "other text")
    seen, hits = set(), []
    for idx, line in enumerate(lines):
        for m in regex.finditer(line):
            if is_lua:
                if is_manifest_file(rel) and not any(a <= m.start() < b for a, b in spans[idx]):
                    kind = "manifest entry"
                elif any(a <= m.start() < b for a, b in spans[idx]):
                    kind = "comment"
                else:
                    kind = classify_lua(lines, idx, m, rel)
            else:
                kind = base
            key = (m.group(1), idx, kind)
            if key not in seen:
                seen.add(key)
                hits.append(Hit(m.group(1), rel, idx + 1, kind, line.strip()))
    return hits


def walk(game_repo, excludes):
    for base, dirs, files in os.walk(game_repo):
        rel_base = os.path.relpath(base, game_repo).replace(os.sep, "/")
        rel_base = "" if rel_base == "." else rel_base
        dirs[:] = sorted(
            d for d in dirs
            if d not in SKIP_DIRS and not any(((rel_base + "/" + d).lstrip("/") + "/").startswith(e) for e in excludes)
        )
        for fn in sorted(files):
            yield os.path.join(base, fn), (rel_base + "/" + fn).lstrip("/")


def tool_dirs(proj):
    """Repo-relative dirs holding migration data or tools; never scanned."""
    out = []
    # The mod still holds a frozen copy of the tools.
    mod_tools = os.path.join(devroot.mod_dir(proj.game_repo), "tools")
    for d in (os.path.dirname(proj.dumps), os.path.dirname(proj.ignore), proj.tools, mod_tools):
        rel = proj.rel(d)
        if not rel.startswith("..") and rel != "." and rel not in out:
            out.append(rel)
    return out


def scan_repo(game_repo, regex, excludes):
    hits, nfiles = [], 0
    for full, rel in walk(game_repo, excludes):
        ext = os.path.splitext(rel)[1].lower()
        if ext in SKIP_EXT:
            continue
        try:
            if os.path.getsize(full) > MAX_BYTES:
                continue
            with open(full, "rb") as f:
                data = f.read()
        except OSError:
            continue
        nfiles += 1
        if ext == ".mts":
            hits.extend(scan_mts(rel, data, regex))
            continue
        if b"\0" in data[:4096]:
            continue
        text = data.decode("utf-8", "replace")
        if regex.search(text):
            hits.extend(scan_text(rel, text, regex))
    return hits, nfiles


# ---------------------------------------------------------------- report

def cell(s):
    s = s.encode("ascii", "replace").decode("ascii")
    return s.replace("|", "\\|").replace("`", "'")


def render(names, skipped, hits, hidden, hidden_names, ign, nfiles, context):
    out = ["# Leftover old names", ""]
    out.append("Names checked: %d (%d alias keys skipped: builtin or not `mod:name`). Files read: %d." % (len(names), skipped, nfiles))
    out.append("References: %d. Hidden compat (alias call, lbm, entity or helper registration): %d. Ignored via ignore.txt: %d." % (len(hits), hidden, ign))
    out.append("")
    if hits:
        kinds = collections.Counter(h.kind for h in hits)
        out += ["## By kind", "", "| Kind | Count |", "| --- | --- |"]
        out += ["| %s | %d |" % (k, c) for k, c in sorted(kinds.items(), key=lambda kv: (-kv[1], kv[0]))]
        out += ["", "## References", ""]
        head = "| Old name | Location | Kind |" + (" Source |" if context else "")
        out += [head, "| --- | --- | --- |" + (" --- |" if context else "")]
        for h in sorted(hits, key=lambda h: (h.name, h.path, h.line or 0, h.kind)):
            loc = "%s:%s" % (h.path, h.line if h.line else "names")
            row = "| `%s` | `%s` | %s |" % (h.name, loc, h.kind)
            if context:
                row += " %s |" % cell(h.text[:80])
            out.append(row)
        out.append("")
    only_compat = sorted(hidden_names - set(h.name for h in hits))
    clean = sorted(set(names) - set(h.name for h in hits) - hidden_names)
    for title, lst in (("Names with only hidden compat references", only_compat), ("Names with no references (after ignores)", clean)):
        out += ["## %s (%d)" % (title, len(lst)), "", ", ".join("`%s`" % n for n in lst) if lst else "none", ""]
    return "\n".join(out), len(hits)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Scan a repo for old names that aliases do not rewrite. Markdown on stdout; exit 1 if any reference is found.",
        epilog="example: leftover_names.py util/migration/dumps/registry_48.json --context",
    )
    ap.add_argument("inputs", nargs="*", metavar="INPUT", help="names file (one per line) or /dump_registry .json (alias table); optional with --manifests")
    ap.add_argument("--manifests", action="store_true", help="also take old names from mods/*/migrations.lua")
    ap.add_argument("--gates-on", action="store_true", help="with --manifests, read manifests gated by `when_setting` too")
    ap.add_argument("--game-repo", "--root", default=None, help="game repo to scan (default: .)")
    ap.add_argument("--ignore", help="ignore file (default: GAME_REPO/util/migration/ignore.txt if present)")
    ap.add_argument("--exclude", action="append", default=[], metavar="DIR", help="repo-relative dir to skip; repeatable (util/migration always skipped)")
    ap.add_argument("--show-compat", action="store_true", help="also list alias calls, LBMs and entity stubs")
    ap.add_argument("--context", action="store_true", help="add the source line to each row")
    args = ap.parse_args(argv)
    args.game_repo = paths.resolve_game_repo(args.game_repo)

    if not os.path.isdir(args.game_repo):
        fail("no such directory: %s" % args.game_repo)
    names, skipped = load_names(args.inputs)
    if args.manifests:
        names = sorted(set(names) | set(manifest_names(args.game_repo, args.gates_on)))
    if not names:
        fail("no names to look for")

    proj = paths.load(game_repo=args.game_repo)
    ign_path = args.ignore or proj.ignore
    rules = read_ignore(ign_path)
    excludes = [e.strip("/").replace(os.sep, "/") + "/" for e in tool_dirs(proj) + args.exclude]

    hits, nfiles = scan_repo(args.game_repo, build_regex(names), excludes)
    kept = [h for h in hits if not ignored(rules, h)]
    ign = len(hits) - len(kept)
    hidden, hidden_names = 0, set()
    if not args.show_compat:
        shown = [h for h in kept if h.kind not in COMPAT_KINDS]
        hidden_names = set(h.name for h in kept if h.kind in COMPAT_KINDS)
        hidden, kept = len(kept) - len(shown), shown
    text, total = render(names, skipped, kept, hidden, hidden_names, ign, nfiles, args.context)
    sys.stdout.write(text)
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
