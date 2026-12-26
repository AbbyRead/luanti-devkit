#!/usr/bin/env python3
"""Write the legacy-name lists the headless `fixture` suite builds a world from.

    python3 fixture_names.py [TAG...] [--head DUMP] [--root DIR]
                                            [--out-dir DIR]

TAG defaults to every git tag that reads as a version; tags without a dump
(`dumps/registry_<TAG>.json`) are listed on stderr. For
each TAG this reads its dump and the HEAD dump, and writes `<out-dir>/<TAG>.json`
(required: `devkit fixture` makes these in a temp dir):

    {"tag": "TAG",
     "nodes":    [{"name", "status", "target"}],  nodes registered in TAG
     "items":    [{"name", "kind", "status", "target"}],  every registered item
     "entities": [{"name", "status"}]}

Legacy means registered in TAG and not registered in HEAD (status `alias` with
its final `target`, or `gone`; entities are always `gone`). `items` includes the nodes (a node is an
item too); `kind` is node, craftitem, tool or other. Builtin names and names
without a `mod:name` shape are skipped.

Exit codes: 0 ok, 2 bad input.
"""

import argparse
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import paths  # noqa: E402
import releases  # noqa: E402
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


def check_layout(dumps):
    """Stop when DUMPS still holds the old full/ split."""
    old = glob.glob(os.path.join(dumps, "full", "registry_*.json"))
    if old:
        fail("old dump layout: %d dumps in %s; move them into %s" % (len(old), os.path.join(dumps, "full"), dumps))


def default_tags(root, dumps):
    """Version tags of ROOT that have a dump in DUMPS; say which are left out."""
    try:
        tags, unparsed = releases.release_tags(root)
    except OSError as err:
        fail(str(err))
    if unparsed:
        sys.stderr.write("fixture_names: %s\n" % releases.warn_text(unparsed))
    missing = [t for t in tags if not os.path.isfile(dump_path(dumps, t))]
    if missing:
        sys.stderr.write("fixture_names: no dump, skipped: %s\n" % ", ".join(missing))
    return [t for t in tags if t not in missing]


def dump_path(dumps, tag):
    return os.path.join(dumps, "registry_%s.json" % tag)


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


def legacy(tag_dump, head_dump):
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
    return items, nodes, ents


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("tags", nargs="*")
    ap.add_argument("--head", default=None)
    ap.add_argument("--root", default=None, help="game repo root")
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--dumps", default=None)
    args = ap.parse_args(argv)
    args.root = paths.resolve_root(args.root)
    proj = paths.load(root=args.root)
    args.dumps = args.dumps or proj.dumps
    args.head = args.head or os.path.join(args.dumps, "registry_HEAD.json")
    if not args.out_dir:
        ap.error("--out-dir is required")
    check_layout(args.dumps)

    tags = args.tags or default_tags(args.root, args.dumps)
    if not tags:
        fail("no version tag with a dump in %s" % args.dumps)
    head = load(args.head)
    os.makedirs(args.out_dir, exist_ok=True)
    for tag in tags:
        dump = load(dump_path(args.dumps, tag))
        items, nodes, ents = legacy(dump, head)
        out = {"tag": tag, "nodes": nodes, "items": items, "entities": ents}
        path = os.path.join(args.out_dir, "%s.json" % tag)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(out, f, indent=1, sort_keys=True)
            f.write("\n")
        print("%s: %d items (%d nodes), %d entities -> %s" % (tag, len(items), len(nodes), len(ents), path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
