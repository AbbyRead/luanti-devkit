#!/usr/bin/env python3
"""Live vs baked verification (PLAN T16), stdlib only.

    live_vs_baked.py GAME_DIR [--refs A,B | --worlds DIR] [--jobs N] [--budget SEC]
                              [--out DIR] [--timeout S]

Copies GAME_DIR into three variants and runs `dump` (and `fixture_verify` on
each release's legacy world) on every one. The worlds come from worlds.py: every
version tag by default, built by `devkit fixture` and cached; --refs takes a
subset, --worlds a folder of saved worlds, and a release without a world is named.

  live   baked mod removed: manifests register everything
  baked  migrate and the --glue mods stripped: only the bake registers
  both   the game as is: manifests are skipped (early return)

Passes when the registries and the world reloads agree. Verified headless only.
Needs devkit and LUANTI_BIN (see run.sh). Exit 0 all equal, 1 a difference, 2 setup failed
(also: a release world that could not be made).
"""
import argparse
from collections import Counter
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import dumplib  # noqa: E402
import devroot  # noqa: F401,E402
import paths  # noqa: E402
import runner  # noqa: E402
sys.path.insert(0, HERE)
import worlds as world_lib  # noqa: E402

VARIANTS = ("live", "baked", "both")
SKIP_KEYS = ("meta", "migrate")  # bookkeeping differs by design
DEP_RE = re.compile(r"^(optional_depends|depends)[ \t]*=[ \t]*([^\n]*)$", re.M)


def strip_deps(conf, names):
    """Return mod.conf text without `names` in its depends lines."""
    def fix(m):
        deps = [x.strip() for x in m.group(2).split(",") if x.strip()]
        kept = [d for d in deps if d.rstrip("?") not in names]
        return m.group(0) if kept == deps else f"{m.group(1)} = {', '.join(kept)}"
    return DEP_RE.sub(fix, conf)


def make_variant(src, dst, variant, baked_mod="legacy_content", api_mod="migrate", glue=()):
    """Copy src to dst and cut the variant. Returns the mods that were cut."""
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    mods = os.path.join(dst, "mods")
    cut = []
    if variant == "live":
        shutil.rmtree(os.path.join(mods, baked_mod))
        cut.append(baked_mod)
    elif variant == "baked":
        # Keep the files (tools dofile them), drop only what makes a mod load.
        for name in sorted(os.listdir(mods)):
            conf = os.path.join(mods, name, "mod.conf")
            if name != baked_mod and os.path.isfile(conf) and name in (api_mod, *glue):
                os.remove(conf)
                init = os.path.join(mods, name, "init.lua")
                if os.path.isfile(init):
                    os.remove(init)
                cut.append(name)
        for name in os.listdir(mods):
            conf = os.path.join(mods, name, "mod.conf")
            if os.path.isfile(conf):
                with open(conf) as f:
                    text = f.read()
                new = strip_deps(text, set(cut))
                if new != text:
                    with open(conf, "w") as f:
                        f.write(new)
    return cut


def norm_registry(reg):
    """Registry without bookkeeping keys and without `modname` (it differs by design)."""
    def walk(x):
        if isinstance(x, dict):
            return {k: walk(v) for k, v in x.items() if k != "modname"}
        if isinstance(x, list):
            return [walk(v) for v in x]
        return x
    return walk({k: v for k, v in reg.items() if k not in SKIP_KEYS})


def diff(a, b, path=""):
    """Paths where a and b differ, as (path, why)."""
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            if k not in a:
                out.append((f"{path}/{k}", "only right"))
            elif k not in b:
                out.append((f"{path}/{k}", "only left"))
            else:
                out += diff(a[k], b[k], f"{path}/{k}")
        return out
    return [] if a == b else [(path, "differs")]


def split_tags(diffs, group, baked_init):
    """(diffs that count, container tags only `live` has), from a live vs baked diff.

    `migrate` adds `group` at load, so the `baked` variant lacks it. That only
    matters when the baked mod reads the group (item LBMs): then every diff counts.
    """
    if not group or "group:" + group in baked_init:
        return diffs, []
    tag = re.compile(r"^/nodes/[^/]+/groups/%s$" % re.escape(group))
    tags = [(p, why) for p, why in diffs if why == "only left" and tag.match(p)]
    return [d for d in diffs if d not in tags], tags


def norm_verify(res):
    """fixture_verify results with run paths and ordering removed."""
    def clean(s):
        return re.sub(r"/\S*?/mods/", "MODS/", s) if isinstance(s, str) else s
    out = {}
    for k in ("checks", "drifts", "gaps", "mismatches", "actual_lists", "actual_entities"):
        v = res.get(k) or []  # Lua writes an empty table as null
        out[k] = v if isinstance(v, dict) else sorted(clean(x) for x in v)
    return out


def run_suite(game, world, suite, timeout, tmp):
    env = runner.runner_env(dict(os.environ, TMPDIR=tmp), paths.find_game_repo())
    cmd = ["bash", runner.RUN_SH, game, world, suite, str(timeout)]
    out = subprocess.run(cmd, env=env, capture_output=True, text=True).stdout
    m = re.search(r"^run dir: (.*)$", out, re.M)
    if not m:
        return None
    files = glob.glob(os.path.join(m.group(1), "world", f"selftest_{suite}.json"))
    if not files:
        return None
    with open(files[0]) as f:
        res = json.load(f)
    reg = glob.glob(os.path.join(m.group(1), "world", "registry_*.json"))
    registry = None
    if reg and suite == "dump":
        with open(reg[0]) as f:
            registry = json.load(f)
    return {"result": res, "registry": registry}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("game")
    world_lib.add_arguments(ap)
    ap.add_argument("--out", help="keep variant copies and results here")
    ap.add_argument("--glue", default="game_migrate", help="comma list of game glue mods cut with migrate in `baked`")
    ap.add_argument("--timeout", type=int, default=100)
    a = ap.parse_args(argv)
    proj = paths.load(game_repo=a.game)
    baked_mod = os.path.basename(proj.baked_mod)
    group = proj.baked_glue.get("container_group")
    init = os.path.join(a.game, "mods", baked_mod, "init.lua")
    with open(init, encoding="utf-8") as f:
        baked_init = f.read()
    # Releases are tags of a repo; a copy of the game without .git takes the found one.
    game_repo = a.game if os.path.exists(os.path.join(a.game, ".git")) else paths.find_game_repo() or a.game
    try:
        worlds, skipped, failed = world_lib.resolve(os.path.abspath(game_repo), a.refs, a.worlds, a.jobs, a.budget)
    except (world_lib.WorldsError, dumplib.DumpError, OSError, ValueError) as err:
        print(f"setup failed: {err}")
        return 2
    tmp = a.out or tempfile.mkdtemp(prefix="migrate_lvb.")
    os.makedirs(tmp, exist_ok=True)
    dirs = {}
    for v in VARIANTS:
        dirs[v] = os.path.join(tmp, "game_" + v)
        shutil.rmtree(dirs[v], ignore_errors=True)
        cut = make_variant(a.game, dirs[v], v, baked_mod, glue=[g for g in a.glue.split(",") if g])
        print(f"variant {v}: cut {', '.join(cut) or '-'}")
    bad = 0
    regs = {}
    for v in VARIANTS:
        r = run_suite(dirs[v], "-", "dump", a.timeout, tmp)
        if not r:
            print(f"setup failed: dump on {v}")
            return 2
        regs[v] = norm_registry(r["registry"])
    for x, y in (("live", "baked"), ("live", "both")):
        d = diff(regs[x], regs[y])
        if y == "baked":
            d, tags = split_tags(d, group, baked_init)
            if tags:
                print(f"ignored: group {group} on {len(tags)} nodes (migrate adds it; the baked mod does not read it)")
        print(f"registry {x} vs {y}: {'equal' if not d else str(len(d)) + ' differences'}")
        for p, why in d[:10]:
            print(f"  {p}: {why}")
        bad += bool(d)
    for label, wd in worlds:
        res = {}
        for v in VARIANTS:
            r = run_suite(dirs[v], wd, "fixture_verify", a.timeout, tmp)
            if not r:
                print(f"setup failed: fixture_verify {label} on {v}")
                return 2
            if not r["result"]["results"]:
                print(f"setup failed: fixture_verify {label} on {v}: {r['result'].get('errors')}")
                return 2
            res[v] = norm_verify(r["result"]["results"])
        for y in ("baked", "both"):
            same = res["live"] == res[y]
            shown = [(k, res["live"][k], res[y][k]) for k in ("actual_lists", "actual_entities")
                     if res["live"][k] != res[y][k]]
            print(f"world {label} live vs {y}: {'equal' if same else 'DIFFERENT'}"
                  f" ({len(res['live']['mismatches'])} mismatches, {len(res['live']['drifts'])} drifts)")
            for k, x, z in shown:
                cx, cz = Counter(x), Counter(z)
                print(f"  {k}: only live {sorted((cx - cz).elements())[:5]}, only {y} {sorted((cz - cx).elements())[:5]}")
            bad += not same
    if not a.out:
        shutil.rmtree(tmp, ignore_errors=True)
    status = world_lib.report(worlds, skipped, failed, out=sys.stdout)
    print("verified headless:", "FAIL" if bad else "equal")
    return 1 if bad else status


if __name__ == "__main__":
    sys.exit(main())
