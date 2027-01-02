#!/usr/bin/env python3
"""List the nodes of a game that hold a meta inventory.

    devkit run HEAD census                    # writes <DIR>/HEAD.census.result.json
    devkit migration census RESULT.json       # write <reports>/inventory_nodes.{md,json}

The suite places each node and records which get an inventory. This report adds
every `set_size` call in the game's mods, to find inventories made later. What
only the game knows comes from the file named by the project's `census` key; see
docs/migration/CENSUS.md.
"""

import argparse
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import devroot  # noqa: F401,E402
import paths  # noqa: E402
import repostamp  # noqa: E402

HIT_RE = r"[:.]set_size\s*\("
KINDS = ("node", "player", "detached", "entity", "fake", "test", "doc", "helper")
OPENER = re.compile(r"(function|on_construct|after_place_node|on_timer|=\s*function|register_)")
CONFIG_KEYS = ("group", "group_file", "fake_mods", "overrides", "notes")
OVERRIDE_KEYS = ("at", "kind", "context", "note", "contains")


class Config:
    """The game's census file.

    `overrides` classify the `set_size` calls no rule can: {(path, line): (kind,
    context, note, text that must be on that line)}.
    """

    def __init__(self, data=None, mods="mods"):
        data = {} if data is None else data
        if not isinstance(data, dict):
            raise ValueError("census file: expected a JSON object")
        bad = sorted(set(data) - set(CONFIG_KEYS))
        if bad:
            raise ValueError("unknown census keys: " + ", ".join(bad))
        self.mods = mods
        self.group = data.get("group") or None
        self.group_file = data.get("group_file") or None
        self.fake_mods = tuple(data.get("fake_mods", ()))
        self.notes = list(data.get("notes", ()))
        self.overrides = {}
        for row in data.get("overrides", ()):
            if not isinstance(row, dict) or set(row) - set(OVERRIDE_KEYS) or not all(row.get(k) for k in ("at", "kind", "contains")):
                raise ValueError("census override needs at, kind and contains; also takes context, note: %r" % (row,))
            path, sep, line = row["at"].rpartition(":")
            if not sep or not line.isdigit():
                raise ValueError("census override `at` must be PATH:LINE: %r" % row["at"])
            if row["kind"] not in KINDS:
                raise ValueError("census override %s: kind must be one of %s" % (row["at"], ", ".join(KINDS)))
            self.overrides[(path, int(line))] = (row["kind"], row.get("context", ""), row.get("note", ""), row["contains"])

    def mod_of(self, path):
        """Top folder of PATH below the mods dir."""
        return path[len(self.mods) + 1 :].split("/")[0]


def load_config(proj):
    data = None
    if os.path.isfile(proj.census):
        with open(proj.census, encoding="utf-8") as f:
            data = json.load(f)
    return Config(data, proj.rel(proj.mods_dir))


def run_grep(repo, mods):
    out = subprocess.run(
        ["git", "grep", "-nE", HIT_RE, "--", mods], cwd=repo, capture_output=True, text=True
    ).stdout
    hits = []
    for line in out.splitlines():
        path, num, text = line.split(":", 2)
        hits.append((path, int(num), text))
    return hits


class Files:
    def __init__(self, repo):
        self.repo = repo
        self.cache = {}

    def lines(self, path):
        if path not in self.cache:
            with open(os.path.join(self.repo, path), errors="replace") as f:
                self.cache[path] = f.read().split("\n")
        return self.cache[path]


def indent(s):
    return len(s) - len(s.lstrip())


def chain_of(files, path, num):
    """Enclosing opener lines, innermost first (at most 4)."""
    lines = files.lines(path)
    cur = indent(lines[num - 1])
    chain = []
    for i in range(num - 2, -1, -1):
        s = lines[i]
        if s.strip() and indent(s) < cur and OPENER.search(s):
            chain.append(s.strip()[:80])
            cur = indent(s)
        if len(chain) >= 4 or cur == 0:
            break
    return chain


def lbm_name(files, path, num):
    """Name of the register_lbm call enclosing the hit, or None."""
    lines = files.lines(path)
    for i in range(num - 1, max(num - 40, 0), -1):
        if "register_lbm" in lines[i]:
            for j in range(i, min(i + 8, len(lines))):
                m = re.search(r'name\s*=\s*"([^"]+)"', lines[j])
                if m:
                    return m.group(1)
            return None
    return None


def classify(cfg, files, path, num, text):
    """Return (kind, context, note, lbm) for one hit."""
    key = (path, num)
    if key in cfg.overrides:
        kind, ctx, note, must = cfg.overrides[key]
        if must not in text:
            raise ValueError(f"stale override {path}:{num}: {must!r} not in {text.strip()!r}")
        return kind, ctx, note, lbm_name(files, path, num) if ctx == "lbm" else None
    if path.endswith(".md"):
        return "doc", "doc", "documentation example", None
    if "/spec/" in path or path.endswith("/tests.lua"):
        return "test", "test", "busted spec or self-test", None
    if cfg.mod_of(path) in cfg.fake_mods:
        return "fake", "impl", "fake inventory implementation", None
    chain = chain_of(files, path, num)
    if chain and "on_construct" in chain[0]:
        return "node", "on_construct", "", None
    name = lbm_name(files, path, num)
    if name:
        return "node", "lbm", "", name
    raise ValueError(f"unclassified set_size hit {path}:{num}: {text.strip()!r}; chain {chain}; add an override")


def static_census(repo, cfg):
    files = Files(repo)
    rows = []
    hits = run_grep(repo, cfg.mods)
    seen = {(path, num) for path, num, _ in hits}
    stale = sorted(k for k in cfg.overrides if k not in seen)
    if stale:
        raise ValueError("stale overrides (no set_size hit at): " + ", ".join("%s:%d" % k for k in stale))
    problems = []
    for path, num, text in hits:
        try:
            kind, ctx, note, lbm = classify(cfg, files, path, num, text)
        except ValueError as err:
            problems.append(str(err))
            continue
        rows.append(
            {
                "file": path,
                "line": num,
                "kind": kind,
                "context": ctx,
                "lazy": kind == "node" and ctx != "on_construct",
                "lbm": lbm,
                "note": note,
                "code": text.strip()[:100],
            }
        )
    if problems:
        raise ValueError("\n".join(problems))
    return rows


def lazy_report(cfg, rows, census):
    """One entry per lazy creator group: where, and which nodes it can touch."""
    with_inv = {e["name"]: e for e in (census["with_inventory"] or [])}
    cb_only = {e["name"] for e in (census["callbacks_without_inventory"] or [])}
    lbms = census.get("lbm_matches", {})
    groups = {}
    for r in rows:
        if not r["lazy"]:
            continue
        key = (cfg.mod_of(r["file"]), r["context"], r["lbm"])
        groups.setdefault(key, []).append(r)
    out = []
    for (mod, ctx, lbm), hs in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[1][0]["line"])):
        if ctx == "lbm":
            nodes = lbms.get(lbm or "", [])
            how = f"LBM {lbm}"
        elif ctx == "tube":
            nodes = sorted(n for n, e in with_inv.items() if n.startswith(mod + ":") and "tube.return_input_invref" in (e.get("callbacks") or []))
            how = "tube return_input_invref"
        else:
            nodes = sorted(n for n in cb_only if n.startswith(mod + ":"))
            how = ctx
        where = {}
        for h in hs:
            where.setdefault(h["file"], []).append(h["line"])
        out.append({"mod": mod, "where": where, "how": how, "nodes": nodes})
    return out


def tag_proposal(census, lazy):
    """Names a tag pass would cover: census nodes plus lazy-creator nodes."""
    names = {}
    for e in census["with_inventory"]:
        names[e["name"]] = "on_construct"
    for g in lazy:
        for n in g["nodes"]:
            names.setdefault(n, "lazy: " + g["how"])
    return dict(sorted(names.items()))


def build(cfg, result, rows):
    census = result["results"]
    for key in ("with_inventory", "late_lists", "on_construct_errors", "callbacks_without_inventory", "swapped"):
        census[key] = census.get(key) or []
    lazy = lazy_report(cfg, rows, census)
    summary = {k: sum(1 for r in rows if r["kind"] == k) for k in KINDS}
    return {
        "label": result.get("label"),
        "engine": result.get("engine"),
        "census": census,
        "set_size": {"summary": summary, "lazy_node_hits": sum(1 for r in rows if r["lazy"]), "hits": rows},
        "lazy_creators": lazy,
        "tag_proposal": tag_proposal(census, lazy),
    }


def group_names(repo, path):
    """Quoted mod:name strings in the game's group list, or None when the file is absent."""
    try:
        with open(os.path.join(repo, path), encoding="utf-8") as f:
            return sorted(set(re.findall(r'"([a-z0-9_]+:[a-z0-9_]+)"', f.read())))
    except OSError:
        return None


def group_file_text(path, listed):
    """One sentence: how the file at PATH compares with the proposal."""
    if listed is None:
        return f"`{path}` was not found."
    if not listed["missing"] and not listed["extra"]:
        return f"`{path}` lists exactly these ({listed['count']})."
    return (f"`{path}` lists {listed['count']}; missing from it: {len(listed['missing'])}, "
            f"not in the proposal: {len(listed['extra'])} (see `inventory_nodes.json`).")


def lists_text(lists):
    return ", ".join(f"{k}={v}" for k, v in sorted(lists.items()))


def render_md(cfg, data):
    c = data["census"]
    cnt = c["counts"]
    ss = data["set_size"]
    inv = c["with_inventory"]
    acc = [e for e in inv if e["accessible"]]
    inacc = [e for e in inv if not e["accessible"]]
    out = []
    w = out.append
    w("# Node inventory census")
    w("")
    w(f"Generated by `devkit migration census` from the headless `census` suite (label `{data['label']}`, Luanti {data['engine']}).")
    w("Verified headless only. No game changes." + (f" The listed names are kept in `{cfg.group_file}`." if cfg.group_file else ""))
    w("")
    w("## Summary")
    w("")
    w(f"- Player-accessible nodes: {c['accessible']} ({c['placeable']} placeable, {c['unplaceable']} not placeable).")
    w(f"- Extra registered nodes with an on_construct, not accessible (for example `_on` variants): {c['extra_placeable']}.")
    w(f"- Placed and constructed: {c['placed']} (occupied spots skipped: {c['occupied']}).")
    w(f"- Nodes with a non-empty meta inventory after on_construct: {len(inv)} ({len(acc)} accessible, {len(inacc)} not).")
    w(f"- Lists that appeared only after {c['settle_seconds']} s of settle time: {cnt['late_lists']}.")
    w(f"- on_construct errors: {cnt['on_construct_errors']}. Nodes that swapped themselves in on_construct: {cnt['swapped']}.")
    if cfg.group:
        in_group = sum(1 for e in inv if cfg.group in (e.get("groups") or ()))
        w(f"- Nodes with an inventory in group `{cfg.group}`: {in_group} of {len(inv)}.")
    w(f"- `set_size` hits in mods/: {sum(ss['summary'].values())}; "
      + ", ".join(f"{k} {n}" for k, n in ss["summary"].items() if n)
      + f". Node hits outside on_construct (lazy): {ss['lazy_node_hits']}.")
    w("")
    w("## Nodes with an inventory after on_construct")
    w("")
    w("Sizes are list sizes (slots). Nodes that are not player-accessible can still be in the map.")
    w("")
    w("| Node | Accessible | Lists |")
    w("|---|---|---|")
    for e in inv:
        w(f"| `{e['name']}` | {'yes' if e['accessible'] else 'no'} | {lists_text(e['lists'])} |")
    w("")
    w("## Possible lazy creators (node inventories made outside on_construct)")
    w("")
    w("From the grep: every node `set_size` hit that is not inside on_construct. The node lists come from the census and the registered LBMs, so check them by hand where marked.")
    w("")
    w("| Where | How | Nodes |")
    w("|---|---|---|")
    for g in data["lazy_creators"]:
        where = "; ".join(f + ":" + ",".join(str(n) for n in ls) for f, ls in sorted(g["where"].items()))
        nodes = ", ".join(f"`{n}`" for n in g["nodes"]) or "(none found by the census; check by hand)"
        w(f"| `{where}` | {g['how']} | {nodes} |")
    w("")
    w("Census hints: these nodes have `on_metadata_inventory_*` callbacks but no inventory after on_construct.")
    w("")
    for e in c["callbacks_without_inventory"]:
        w(f"- `{e['name']}` ({', '.join(e['callbacks'])})")
    w("")
    for note in cfg.notes:
        w(note)
    w("")
    w("## set_size classification")
    w("")
    w("Kinds: node (meta inventory of a node), player (player inventory lists), detached (create_detached_inventory), entity (none: entities have no InvRef), fake (fake inventory code), test (specs), doc (docs), helper (generic, caller decides).")
    w("")
    w("| Kind | Hits |")
    w("|---|---|")
    for k in KINDS:
        w(f"| {k} | {ss['summary'][k]} |")
    w("")
    by_file = {}
    for r in ss["hits"]:
        by_file.setdefault((r["kind"], r["file"], r["context"]), []).append(r)
    for kind in KINDS:
        entries = sorted((k, v) for k, v in by_file.items() if k[0] == kind)
        if not entries:
            continue
        w(f"### {kind}")
        w("")
        w("| File | Lines | Context | Note |")
        w("|---|---|---|---|")
        for (_, path, ctx), hs in entries:
            lines = ",".join(str(h["line"]) for h in hs)
            note = hs[0]["note"] or (f"LBM {hs[0]['lbm']}" if hs[0]["lbm"] else "")
            w(f"| `{path}` | {lines} | {ctx} | {note} |")
        w("")
    w("Not covered by the grep: `inv:set_list` calls (they may create a list that does not exist yet) and `meta:from_table` / `to_table` copies, which carry inventories along rather than create them.")
    w("")
    w("## on_construct errors, late lists, swaps")
    w("")
    for title, key in (("on_construct errors", "on_construct_errors"), ("Late lists", "late_lists"), ("Swapped", "swapped")):
        items = c[key]
        w(f"- {title}: {len(items)}" + ("" if items else " (none)"))
        for e in items:
            w(f"  - `{e['name']}`: " + str(e.get("error") or e.get("lists") or e.get("to")))
    w("")
    listed = data.get("group_file")
    if cfg.group or cfg.group_file:
        w("## Tag list")
        w("")
        what = f"carry `{cfg.group}`" if cfg.group else "be listed"
        line = f"{len(data['tag_proposal'])} nodes should {what}: the census list plus the lazy-creator nodes."
        if cfg.group_file:
            line += " " + group_file_text(cfg.group_file, listed)
        w(line + " Full list with reasons in `inventory_nodes.json` (`tag_proposal`).")
        w("")
    w("## Not verified")
    w("")
    w("- Census places each node once on a fresh map. Nodes whose inventory depends on `after_place_node`, a placer, or later gameplay are only covered by the static list above.")
    w("- Nodes registered after on_mods_loaded or by other mods than this game are not seen.")
    w("- No player-join or real-world-map check.")
    w("")
    return "\n".join(out)


def fail(msg):
    sys.stderr.write("census: %s\n" % msg)
    sys.exit(2)


def main(argv=None, game_repo=None):
    ap = argparse.ArgumentParser(prog="devkit migration census", description=__doc__.split("\n")[0])
    ap.add_argument("result", help="result file of the `census` suite")
    ap.add_argument("--out-dir", help="where inventory_nodes.md and .json go (default: the project's `reports`)")
    ap.add_argument_group("game selection", paths.GAME_REPO_NOTE)
    # devkit takes --game-repo off first; direct calls still accept it.
    ap.add_argument("--game-repo", "--root", default=game_repo, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    repo = paths.resolve_game_repo(args.game_repo)
    try:
        proj = paths.load(game_repo=repo)
        cfg = load_config(proj)
        with open(args.result, encoding="utf-8") as f:
            result = json.load(f)
        if not isinstance(result, dict) or result.get("suite") != "census":
            fail("not a census result: " + args.result)
        data = build(cfg, result, static_census(repo, cfg))
    except (OSError, ValueError) as err:
        fail(str(err))
    data["repo_head"] = repostamp.head(repo)
    if cfg.group_file:
        listed = group_names(repo, cfg.group_file)
        if listed is not None:
            want = set(data["tag_proposal"])
            data["group_file"] = {
                "count": len(listed),
                "missing": sorted(want - set(listed)),
                "extra": sorted(set(listed) - want),
            }
    out_dir = args.out_dir or proj.reports
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "inventory_nodes.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.write("\n")
    with open(os.path.join(out_dir, "inventory_nodes.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write(repostamp.stamp_md(render_md(cfg, data), repo=repo))
    print("Wrote %s." % os.path.join(out_dir, "inventory_nodes.md"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
