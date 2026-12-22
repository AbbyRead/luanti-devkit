#!/usr/bin/env python3
"""Write the legacy-name lists the headless `fixture` suite builds a world from.

    python3 fixture_names.py [TAG...] [--head DUMP] [--root DIR]
                                            [--out-dir DIR]

TAG defaults to 45 46 46.1 47. For each TAG this reads `dumps/registry_<TAG>.json`
and the HEAD dump, and writes `<out-dir>/<TAG>.json` (default
`util_headless/fixture_names/`):

    {"tag": "47",
     "nodes":    [{"name", "status", "target"}],  nodes registered in TAG
     "items":    [{"name", "kind", "status", "target"}],  every registered item
     "entities": [{"name", "status"}]}

Legacy means registered in TAG and, in HEAD, either not registered (status
`alias` with its final `target`, or `gone`) or, for entities only, a stub that
HEAD still registers (status `stub`). `items` includes the nodes (a node is an
item too); `kind` is node, craftitem, tool or other. Builtin names and names
without a `mod:name` shape are skipped, like history_names.py does.

HEAD stub entities are read from `compat_inventory.py --root DIR` (the
"Stub and legacy-namespace entities" table), so they follow the source.

Exit codes: 0 ok, 2 bad input.
"""

import argparse
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import paths  # noqa: E402
DEFAULT_TAGS = ["45", "46", "46.1", "47"]
ITEM_KEYS = [("nodes", "node"), ("craftitems", "craftitem"), ("tools", "tool"), ("other_items", "other")]
NAME_RE = re.compile(r"^[^:\s]+:[^:\s]+$")


def fail(msg):
    sys.stderr.write("fixture_names: %s\n" % msg)
    sys.exit(2)


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as err:
        fail("cannot read %s: %s" % (path, err))
    if not isinstance(data, dict) or not isinstance(data.get("nodes"), dict):
        fail("%s is not a registry dump (no `nodes` table)" % path)
    return data


def legit(name):
    return bool(NAME_RE.match(name)) and not name.startswith("__builtin")


def registered_items(dump):
    """name -> kind, for every real mod:name item of a dump."""
    out = {}
    for key, kind in ITEM_KEYS:
        for name in dump.get(key) or {}:
            if legit(name):
                out[name] = kind
    return out


def final_target(aliases, name):
    """Follow aliases to the last name; None on a loop."""
    seen = set()
    while name in aliases and name not in seen:
        seen.add(name)
        name = aliases[name]
    return None if name in seen else name


def stub_entities(root):
    """Names in compat_inventory's stub table for the repo at ROOT."""
    script = os.path.join(HERE, "compat_inventory.py")
    if not os.path.isfile(script):  # ships with migrate; without it there are no stubs
        return []
    res = subprocess.run([sys.executable, script, "--root", root], capture_output=True, text=True)
    if res.returncode not in (0, 1):
        fail("compat_inventory.py failed: %s" % res.stderr.strip()[:200])
    names = []
    inside = False
    for line in res.stdout.splitlines():
        if line.startswith("## "):
            inside = line.startswith("## Stub and legacy-namespace")
            continue
        m = re.match(r"^\| `?([^`|\s]+:[^`|\s]+)`? \|", line)
        if inside and m:
            names.append(m.group(1))
    return names


def legacy(tag_dump, head_dump, stubs):
    """Return (items, nodes, entities) lists for one tag."""
    head_items = registered_items(head_dump)
    aliases = head_dump.get("aliases") or {}
    items = []
    for name, kind in sorted(registered_items(tag_dump).items()):
        if name in head_items:
            continue
        target = final_target(aliases, name) if name in aliases else None
        status = "alias" if name in aliases and target is not None else "gone"
        items.append({"name": name, "kind": kind, "status": status, "target": target})
    nodes = [{"name": i["name"], "status": i["status"], "target": i["target"]} for i in items if i["kind"] == "node"]
    head_ents = set(head_dump.get("entities") or {})
    ents = []
    for name in sorted(tag_dump.get("entities") or {}):
        if not legit(name):
            continue
        if name not in head_ents:
            ents.append({"name": name, "status": "gone"})
        elif name in stubs:
            ents.append({"name": name, "status": "stub"})
    return items, nodes, ents


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("tags", nargs="*", default=DEFAULT_TAGS)
    ap.add_argument("--head", default=None)
    ap.add_argument("--root", default=None, help="repo root for the stub scan")
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--dumps", default=None)
    args = ap.parse_args(argv)
    args.root = paths.resolve_root(args.root)
    proj = paths.load(root=args.root)
    args.dumps = args.dumps or proj.dumps
    args.head = args.head or os.path.join(args.dumps, "registry_HEAD.json")
    args.out_dir = args.out_dir or os.path.join(proj.headless_worlds, "..", "fixture_names")

    head = load(args.head)
    stubs = set(stub_entities(args.root))
    os.makedirs(args.out_dir, exist_ok=True)
    for tag in args.tags:
        dump = load(os.path.join(args.dumps, "registry_%s.json" % tag))
        items, nodes, ents = legacy(dump, head, stubs)
        out = {"tag": tag, "nodes": nodes, "items": items, "entities": ents}
        path = os.path.join(args.out_dir, "%s.json" % tag)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(out, f, indent=1, sort_keys=True)
            f.write("\n")
        print("%s: %d items (%d nodes), %d entities -> %s" % (tag, len(items), len(nodes), len(ents), path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
