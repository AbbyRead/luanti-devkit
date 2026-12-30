#!/usr/bin/env python3
"""Lint converter files (migrations_code.lua) and code calls for bakeability.

A converter must survive being copied, whole file, into a baked mod that has
no `migrate` (PLAN.md section 7). Findings:
  converter_no_return          file does not end in `return { ... }`
  converter_not_function       a returned field is not `id = function`
  converter_external           require / dofile / loadfile (file is not self-contained)
  converter_migrate_call       uses `migrate` (absent in a baked mod)
  converter_global             uses a global outside the allow-list (devkit migration/luacheckrc)
  converter_unguarded          entry with `convert` on an item or node has no `guard`
                               and the converter has no `-- idempotent` comment
  unbakeable_inline_function   code call passes `convert = function ...` or a bare name
Markdown on stdout. Exit codes: 0 clean (warnings allowed), 1 errors, or
warnings with --strict; 2 bad input.

Limits: text scan, not a Lua parser. Locals count file-wide (a global that
shares a name with a local elsewhere is missed). Idempotence cannot be proven;
the `-- idempotent` comment (on or above the converter) is a reviewed claim.
"""

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import manifest  # noqa: E402
import devroot  # noqa: F401,E402
import paths  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
CODE_FILE = "migrations_code.lua"
KEYWORDS = frozenset(
    "and break do else elseif end false for function goto if in local nil not or repeat return then true until while".split()
)
# LuaJIT standard globals a baked file may use. No io, debug, package or loaders.
STD_GLOBALS = frozenset(
    "assert bit error getmetatable ipairs math next os pairs pcall rawequal rawget rawset select "
    "setmetatable string table tonumber tostring type unpack xpcall".split()
)
EXTERNAL = frozenset({"require", "dofile", "loadfile"})
CALL_RE = re.compile(r"\bmigrate\s*\.\s*(?:register_\w+|rename_\w+|remove_\w+|replace_entity|retire|adopt|convert_\w+)\s*\(")
SEVERITY = {
    "converter_no_return": "error",
    "converter_not_function": "warning",
    "converter_external": "error",
    "converter_migrate_call": "error",
    "converter_global": "error",
    "converter_unguarded": "warning",
    "unbakeable_inline_function": "warning",
}


# ---------------------------------------------------------------- tokens


def tokens(text):
    """Yield (kind, value, line); kind is name, str, num or op. Comments are dropped."""
    i, n, line = 0, len(text), 1
    while i < n:
        c = text[i]
        if c == "\n":
            line += 1
            i += 1
        elif c.isspace():
            i += 1
        elif text.startswith("--", i):
            m = re.match(r"--\[(=*)\[", text[i:])
            if m:
                end = text.find("]" + m.group(1) + "]", i)
                end = n if end < 0 else end + len(m.group(1)) + 2
                line += text.count("\n", i, end)
                i = end
            else:
                j = text.find("\n", i)
                i = n if j < 0 else j
        elif c in "\"'":
            j = i + 1
            while j < n and text[j] != c and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            yield "str", text[i + 1 : j], line
            i = j + 1
        elif c == "[" and re.match(r"\[=*\[", text[i:]):
            eq = re.match(r"\[(=*)\[", text[i:]).group(1)
            end = text.find("]" + eq + "]", i)
            end = n if end < 0 else end
            yield "str", text[i : end + len(eq) + 2], line
            line += text.count("\n", i, end)
            i = end + len(eq) + 2
        elif c.isalpha() or c == "_":
            m = re.compile(r"\w+").match(text, i)
            yield "name", m.group(), line
            i = m.end()
        elif c.isdigit():
            m = re.compile(r"[\w.]+").match(text, i)
            yield "num", m.group(), line
            i = m.end()
        else:
            for op in ("...", "==", "~=", "<=", ">=", ".."):
                if text.startswith(op, i):
                    yield "op", op, line
                    i += len(op)
                    break
            else:
                yield "op", c, line
                i += 1


def allow_list(rc_path=None):
    """Names a baked converter may use: Lua std plus stds.luanti of devkit migration/luacheckrc."""
    allowed = set(STD_GLOBALS)
    try:
        with open(rc_path or os.path.join(HERE, "luacheckrc"), encoding="utf-8") as f:
            toks = list(tokens(f.read()))
    except OSError:
        return allowed | {"core", "minetest", "vector", "ItemStack"}
    start = next((k for k, t in enumerate(toks) if t[1] == "luanti" and k > 0 and toks[k - 1][1] == "."), None)
    if start is None:
        return allowed | {"core", "minetest", "vector", "ItemStack"}
    depth, k = 0, start
    while k < len(toks):
        kind, val, _ = toks[k]
        if val == "{":
            depth += 1
        elif val == "}":
            depth -= 1
            if depth == 0:
                break
        elif kind == "str" and depth == 2:
            allowed.add(val)
        k += 1
    return allowed


# ---------------------------------------------------------------- converter file


def idempotent_lines(text):
    """Lines carrying an `idempotent` comment."""
    return {n for n, ln in enumerate(text.splitlines(), 1) if re.search(r"--.*\bidempotent\b", ln)}


def analyze(text, allowed):
    """Return (findings, converters); a finding is (line, code, converter id or None, detail).

    converters maps id -> (first line, idempotent flag).
    """
    toks = list(tokens(text))
    out = []
    declared = set()
    for k, (kind, val, _) in enumerate(toks):
        if val == "local" and kind == "name":
            j = k + 1
            if toks[j][1] == "function":
                j += 1
            while j < len(toks) and toks[j][0] == "name" and toks[j][1] not in KEYWORDS:
                declared.add(toks[j][1])
                j += 1
                if j < len(toks) and toks[j][1] == ",":
                    j += 1
                else:
                    break
        elif val == "function" and kind == "name":
            j = k + 1
            while j < len(toks) and toks[j][1] != "(":
                if toks[j][1] == ":":
                    declared.add("self")
                j += 1
            j += 1
            while j < len(toks) and toks[j][1] != ")":
                if toks[j][0] == "name":
                    declared.add(toks[j][1])
                j += 1
        elif val == "for" and kind == "name":
            j = k + 1
            while j < len(toks) and toks[j][1] not in ("in", "="):
                if toks[j][0] == "name":
                    declared.add(toks[j][1])
                j += 1

    stack = []  # "T" table constructor, "B" block
    cur = None  # current converter id at depth 1 of the returned table
    returned = False
    converters = {}
    seen = set()
    for k, (kind, val, line) in enumerate(toks):
        prev = toks[k - 1][1] if k else ""
        nxt = toks[k + 1][1] if k + 1 < len(toks) else ""
        if kind == "name" and val == "return" and not stack and nxt == "{":
            returned = True
        if kind == "op" and val == "{":
            stack.append("T")
        elif kind == "op" and val == "}":
            if stack:
                stack.pop()
        elif kind == "name" and val in ("function", "if", "do", "repeat"):
            # `function` after `=` at converter depth names the converter body
            key = toks[k - 2] if k >= 2 and toks[k - 2][1] != "]" else toks[k - 3] if k >= 3 else None
            if val == "function" and returned and len(stack) == 1 and toks[k - 1][1] == "=" and key and key[0] in ("name", "str"):
                converters[key[1]] = (key[2], False)
                cur = key[1]
            stack.append("B")
        elif kind == "name" and val in ("end", "until"):
            if stack:
                stack.pop()
            if cur and len(stack) == 1 and returned:
                cur = None
        if kind == "name" and returned and len(stack) == 1 and nxt == "=" and k + 2 < len(toks) and toks[k + 2][1] != "function" and toks[k + 2][1] != "=":
            out.append((line, "converter_not_function", val, "`%s` is not `%s = function`" % (val, val)))
        if kind != "name" or val in KEYWORDS or prev in (".", ":", "goto") or prev == "::":
            continue
        key_here = stack and stack[-1] == "T" and nxt == "="
        if key_here:
            continue
        if val in declared:
            continue
        if val in EXTERNAL:
            out.append((line, "converter_external", cur, "`%s` pulls in another file" % val))
        elif val == "migrate":
            out.append((line, "converter_migrate_call", cur, "`migrate` is absent in a baked mod; use a local helper"))
        elif val not in allowed:
            if (val, cur) not in seen:
                seen.add((val, cur))
                out.append((line, "converter_global", cur, "global `%s` is not in the allow-list (devkit migration/luacheckrc)" % val))
    if not returned:
        out.append((1, "converter_no_return", None, "end the file with `return { id = function ... end, ... }`"))
    flags = idempotent_lines(text)
    converters = {cid: (ln, bool(flags & {ln - 1, ln})) for cid, (ln, _) in converters.items()}
    return out, converters


# ---------------------------------------------------------------- code calls


def lua_files(game_repo):
    base = os.path.join(game_repo, "mods")
    for dirpath, dirs, files in os.walk(base):
        dirs[:] = manifest.skip_dirs(dirpath, dirs, extra=("spec",))
        for f in sorted(files):
            if f.endswith(".lua") and f not in (CODE_FILE, "migrations.lua"):
                yield os.path.join(dirpath, f)


def inline_converters(text):
    """Lines of `convert = function` / `convert = name` inside migrate.* calls."""
    hits = []
    for m in CALL_RE.finditer(text):
        depth, i = 1, m.end()
        while i < len(text) and depth:
            depth += {"(": 1, ")": -1}.get(text[i], 0)
            i += 1
        span = text[m.end() : i]
        toks = list(tokens(span))
        base = text.count("\n", 0, m.end()) + 1
        for k, (kind, val, line) in enumerate(toks[:-2]):
            if val == "convert" and kind == "name" and toks[k + 1][1] == "=" and toks[k + 2][0] == "name":
                if toks[k - 1][1] in (".", ":"):
                    continue
                hits.append((base + line - 1, toks[k + 2][1]))
    return hits


# ---------------------------------------------------------------- driver


def lint(game_repo, rc_path=None):
    """Return a list of dicts: severity, where, code, msg."""
    allowed = allow_list(rc_path)
    found = []

    def add(where, code, msg):
        found.append({"severity": SEVERITY[code], "where": where, "code": code, "msg": msg})

    infos = {}
    manifests = manifest.find_manifests(game_repo)
    for mf in manifests:
        d = os.path.dirname(mf.source)
        path = os.path.join(game_repo, d, CODE_FILE)
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8") as f:
            text = f.read()
        res, convs = analyze(text, allowed)
        infos[d] = convs
        for line, code, cid, detail in res:
            add("%s/%s:%d" % (d, CODE_FILE, line), code, "%s%s" % ("%s: " % cid if cid else "", detail))
    for mf in manifests:
        d = os.path.dirname(mf.source)
        for e in mf.entries:
            cid = e.get("convert")
            if not cid or e.kind != "convert_item" or e.get("guard"):
                continue
            ln, idem = infos.get(d, {}).get(cid, (None, False))
            if ln is not None and not idem:
                add(e.where(), "converter_unguarded", "%s: `%s` has no `guard` and is not marked `-- idempotent`" % (e.label, cid))
    for path in lua_files(game_repo):
        with open(path, encoding="utf-8") as f:
            text = f.read()
        if "migrate" not in text:
            continue
        rel = os.path.relpath(path, game_repo).replace(os.sep, "/")
        for line, what in inline_converters(text):
            add("%s:%d" % (rel, line), "unbakeable_inline_function", "`convert = %s` cannot be baked; name an id from %s" % (what, CODE_FILE))
    found.sort(key=lambda r: (r["where"], r["code"]))
    return found


def render(found):
    errs = sum(1 for r in found if r["severity"] == "error")
    lines = ["# Converter lint", ""]
    for r in found:
        lines.append("- %s `%s` %s: %s" % (r["severity"], r["code"], r["where"], r["msg"]))
    lines += ["", "Findings: %d errors, %d warnings." % (errs, len(found) - errs)]
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--game-repo", "--root", default=None, help="game repo holding mods/ (default .)")
    ap.add_argument("--strict", action="store_true", help="warnings fail the run too")
    args = ap.parse_args(argv)
    game_repo = paths.resolve_game_repo(args.game_repo)
    if not os.path.isdir(os.path.join(game_repo, "mods")):
        sys.stderr.write("converter_lint: no mods/ directory under %s\n" % game_repo)
        return 2
    found = lint(game_repo)
    sys.stdout.write(render(found))
    bad = [r for r in found if r["severity"] == "error" or args.strict]
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
