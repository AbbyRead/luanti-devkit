#!/usr/bin/env python3
"""Place legacy data with old releases' own code, then load it with this game.

    placement.py GAME_DIR [--tags 44,45] [--variants live,baked] [--out DIR] [--timeout S]

For each tag: suite place_seed runs in a worktree of the tag. The world is then
loaded by every variant (live, baked) with migrate_ported_manifests off and on:
once to convert, twice more to reload. A second copy of the world is aged past
max_unloaded_time before loading. Needs LUANTI_BIN.
Exit 0 all as expected, 1 a difference, 2 setup failed.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
DEVKIT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(DEVKIT, "migration", "headless"))
sys.path.insert(0, os.path.join(DEVKIT, "migration"))
import live_vs_baked as lvb  # noqa: E402
import paths  # noqa: E402

TAGS = "44,45,45.1,46,46.1,47"
AGE = 1000  # seconds; more than any max_unloaded_time of the game
TOOL = "sbz_sub_blocks:leveled_node_tool"
ASTEROID = "sbz_asteroids:asteroid"
FIELD = "sbz_asteroids:gravitational_attractor_entity"
OLD = re.compile(r"^(sbz_meteorites:|drawers:visual$|sbz_logic_devices:matrix_screen_entity$|s?b?z?_?stairs:)")


GAME_REPO = [None]  # the game repo, whose config and suites run.sh layers


class SetupError(Exception):
    pass


def run_suite(game, world, suite, timeout, tmp, ported=None):
    """Run one suite. Returns (results, world dir of the run)."""
    env = lvb.runner.runner_env(dict(os.environ, TMPDIR=tmp), GAME_REPO[0])
    if ported is not None:
        env["DEVKIT_HEADLESS_CONF"] = f"migrate_ported_manifests = {'true' if ported else 'false'}"
    cmd = ["bash", lvb.runner.RUN_SH, game, world, suite, str(timeout)]
    out = subprocess.run(cmd, env=env, capture_output=True, text=True)
    m = re.search(r"^run dir: (.*)$", out.stdout, re.M)
    path = m and os.path.join(m.group(1), "world")
    result = path and os.path.join(path, f"selftest_{suite}.json")
    if not result or not os.path.isfile(result):
        raise SetupError(f"{suite} gave no result: {out.stdout[-600:]} {out.stderr[-600:]}")
    with open(result) as f:
        res = json.load(f)
    if not res["ok"]:
        raise SetupError(f"{suite} failed: {res.get('errors')}")
    return res["results"], path


def age_world(src, dst, seconds=AGE):
    """Copy a world and advance its game time, so its blocks look long unloaded."""
    shutil.copytree(src, dst)
    meta = os.path.join(dst, "env_meta.txt")
    with open(meta) as f:
        text = f.read()
    new, n = re.subn(r"^(game_time = )(\d+)", lambda m: m[1] + str(int(m[2]) + seconds), text, flags=re.M)
    if not n:
        raise SetupError("env_meta.txt has no game_time")
    with open(meta, "w") as f:
        f.write(new)
    return dst


def snapshot(res):
    """Comparable form of a place_check result."""
    ents = []
    for e in res.get("entities") or []:
        data = e.get("data") or ""
        if e["name"] == "__builtin:item":
            data = data.split(" ")[0]  # drop the count and metadata suffix
        elif e["name"] not in (ASTEROID, "sbz_meteorites:meteorite"):
            data = ""  # display entities hold run-dependent ids
        ents.append((e["name"], e["pos"], data))
    stacks = [(s["list"], s["slot"], s["name"], s["count"], s.get("meta") or "") for s in res.get("stacks") or []]
    return {"entities": sorted(ents), "stacks": sorted(stacks), "nodes": res.get("nodes") or {}}


def xyz(p):
    return f"{p['x']},{p['y']},{p['z']}"


def positions():
    """Meteorite and field positions, as in suites/place_data.lua."""
    with open(os.path.join(HERE, "suites", "place_data.lua")) as f:
        text = f.read()
    out = {}
    for key, *p in re.findall(r'key = "(\w+)", pos = at\(([-\d]+), ([-\d]+), ([-\d]+)\)', text):
        out[key] = ",".join(p)
    for key, *p in re.findall(r"^    (\w+) = at\(([-\d]+), ([-\d]+), ([-\d]+)\)", text, re.M):
        out[key] = ",".join(p)
    return out


def expect(snap, placed, pos, aged=False):
    """Problems of a first load against what the seeded tag placed."""
    bad = []
    ents = snap["entities"]

    def at(p, *names):
        return [(n, d) for n, q, d in ents if q == p and (not names or n in names)]

    want = {"valid": (ASTEROID, "matter_blob"), "table": (ASTEROID, "emitter"), "empty": None,
            "garbage": ("sbz_meteorites:meteorite", "garbage")}
    for key, one in want.items():
        if "meteorite_" + key not in placed:
            continue
        got = at(pos[key], ASTEROID, "sbz_meteorites:meteorite")
        exp = [one] if one and not aged else []
        if got != exp:
            bad.append(f"meteorite {key}: want {exp}, got {got}")
    for key in ("attractor", "repulsor", "orphan"):
        if key not in placed:
            continue
        got = [n for n, _ in at(pos[key]) if n.endswith("gravitational_attractor_entity")]
        exp = [] if key == "orphan" else [FIELD]
        if got != exp:
            bad.append(f"{key} entity: want {exp}, got {got}")
    for name, _, data in ents:
        if OLD.match(name) and not (name == "sbz_meteorites:meteorite" and data == "garbage"):
            bad.append(f"legacy entity left: {name} {data!r}")
    nodes = snap["nodes"]
    for key in ("attractor", "repulsor"):
        if key in placed and nodes.get(key) != placed[key].replace("sbz_meteorites:", "sbz_asteroids:"):
            bad.append(f"{key} node: {nodes.get(key)}")
    for key in ("screen", "drawer"):
        if key in placed and nodes.get(key) in (None, "air", "ignore", "unknown"):
            bad.append(f"{key} node: {nodes.get(key)}")
    if "chest" in placed:
        got = [s[1:] for s in snap["stacks"]]
        exp = [(i, TOOL, 1, f"kept by placement {i}") for i in (1, 2, 3)]
        exp.append((4, "sbz_resources:matter_blob", 5, ""))
        if got != exp:
            bad.append(f"chest: want {exp}, got {got}")
    if "drop" in placed:
        got = [d for n, _, d in ents if n == "__builtin:item"]
        exp = [] if aged else [TOOL]  # the engine expires items (item_entity_ttl)
        if got != exp:
            bad.append(f"dropped item: want {exp}, got {got}")
    return bad


def changes(a, b):
    """What a reload changed."""
    out = []
    if a["entities"] != b["entities"]:
        from collections import Counter
        x, y = Counter(a["entities"]), Counter(b["entities"])
        out.append(f"entities lost {sorted((x - y).elements())} gained {sorted((y - x).elements())}")
    for k in ("stacks", "nodes"):
        if a[k] != b[k]:
            out.append(f"{k} {a[k]} -> {b[k]}")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("game")
    ap.add_argument("--tags", default=TAGS)
    ap.add_argument("--variants", default="live,baked")
    ap.add_argument("--out", help="keep worlds and results here")
    ap.add_argument("--timeout", type=int, default=100)
    a = ap.parse_args(argv)
    game = os.path.abspath(a.game)
    tmp = os.path.abspath(a.out) if a.out else tempfile.mkdtemp(prefix="devkit_place.")
    os.makedirs(tmp, exist_ok=True)
    pos = positions()
    GAME_REPO[0] = game
    bad = 0
    try:
        proj = paths.load(game_repo=game)
        dirs = {}
        for v in a.variants.split(","):
            dirs[v] = os.path.join(tmp, "game_" + v)
            shutil.rmtree(dirs[v], ignore_errors=True)
            lvb.make_variant(game, dirs[v], v, os.path.basename(proj.baked_mod), glue=["game_migrate"])
        for tag in a.tags.split(","):
            old = os.path.join(tmp, "tag_" + tag)
            subprocess.run(["git", "-C", game, "worktree", "add", "--detach", "--force", old, tag],
                           check=True, capture_output=True)
            try:
                seed, world = run_suite(old, "-", "place_seed", a.timeout, tmp)
            finally:
                subprocess.run(["git", "-C", game, "worktree", "remove", "--force", old], capture_output=True)
            placed = seed.get("placed") or {}
            print(f"tag {tag}: placed {', '.join(sorted(placed))}; not registered: "
                  f"{', '.join(seed.get('absent') or []) or '-'}")
            for v, gdir in dirs.items():
                for ported in (False, True):
                    label = f"tag {tag} {v} ported={'on' if ported else 'off'}"
                    res, w = run_suite(gdir, world, "place_check", a.timeout, tmp, ported)
                    first = snapshot(res)
                    problems = expect(first, placed, pos)
                    for n in (1, 2):
                        res, w = run_suite(gdir, w, "place_check", a.timeout, tmp, ported)
                        problems += [f"reload {n}: {c}" for c in changes(first, snapshot(res))]
                    reloaded = w
                    aged = age_world(world, os.path.join(tmp, f"aged_{tag}_{v}_{int(ported)}"))
                    res, w = run_suite(gdir, aged, "place_check", a.timeout, tmp, ported)
                    old_first = snapshot(res)
                    problems += [f"aged: {p}" for p in expect(old_first, placed, pos, aged=True)]
                    res, w = run_suite(gdir, w, "place_check", a.timeout, tmp, ported)
                    problems += [f"aged reload: {c}" for c in changes(old_first, snapshot(res))]
                    with open(os.path.join(tmp, f"snap_{tag}_{v}_{int(ported)}.json"), "w") as f:
                        json.dump({"first": first, "aged": old_first, "reloaded_world": reloaded}, f)
                    print(f"{label}: {'ok' if not problems else 'FAIL'}", flush=True)
                    for p in problems:
                        print("  " + p)
                    bad += bool(problems)
    except (SetupError, subprocess.CalledProcessError, OSError) as err:
        print(f"setup failed: {err}")
        return 2
    finally:
        if not a.out:
            shutil.rmtree(tmp, ignore_errors=True)
    print("placement:", "FAIL" if bad else "ok")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
