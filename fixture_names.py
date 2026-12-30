#!/usr/bin/env python3
"""Write the legacy-name lists the headless `fixture` suite builds a world from.

    python3 fixture_names.py [TAG...] [--head DUMP] [--game-repo DIR]
                                            [--out-dir DIR]

TAG defaults to every git tag that reads as a version; tags without a dump
(`dumps/registry_<TAG>.json`) are listed on stderr. For
each TAG this reads its dump and the HEAD dump, and writes `<out-dir>/<TAG>.json`
(required: `devkit fixture` makes these in a temp dir):

    {"tag": "TAG",
     "nodes":    [{"name", "status", "target"}],  nodes registered in TAG
     "items":    [{"name", "kind", "status", "target"}],  every registered item
     "entities": [{"name", "status"}]}

Legacy means registered in TAG and not registered in HEAD. `status` is the
class `devkit migration manifest --history` gives the name: `dropped`, `alias`
(`target` is the registered or empty direct target), `LBM`, `declared` or
`UNCOVERED` (an alias chain included: the engine resolves one hop). `items`
includes the nodes (a node is an item too); `kind` is node, craftitem, tool or
other. Builtin names and names without a `mod:name` shape are skipped.

Exit codes: 0 ok, 2 bad input.
"""

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.append(os.path.join(HERE, "migration"))
import dumplib  # noqa: E402
import history_names  # noqa: E402
import manifest  # noqa: E402
import paths  # noqa: E402
import releases  # noqa: E402


def fail(msg):
    sys.stderr.write("fixture_names: %s\n" % msg)
    sys.exit(2)


def default_tags(game_repo, dumps):
    """Version tags of GAME_REPO that have a dump in DUMPS; say which are left out."""
    try:
        tags, unparsed = releases.release_tags(game_repo)
    except OSError as err:
        fail(str(err))
    if unparsed:
        sys.stderr.write("fixture_names: %s\n" % releases.warn_text(unparsed))
    missing = [t for t in tags if not os.path.isfile(dumplib.dump_path(dumps, releases.file_label(t)))]
    if missing:
        sys.stderr.write("fixture_names: no dump, skipped: %s\n" % ", ".join(missing))
    return [t for t in tags if t not in missing]


def legacy(tag_snap, head, declared_items, declared_ents, dropped):
    """Return (items, nodes, entities) lists for one tag."""
    recs, _ = history_names.collect([tag_snap, head])
    items, ents = [], []
    for (ns, name), rec in sorted(recs.items()):
        if 0 not in rec.reg or 1 in rec.reg:
            continue
        status = history_names.status_of(rec, head, declared_items, declared_ents, dropped)[0]
        if ns == "entity":
            # history also reads pipeworks_entities, which the world cannot hold
            if name in tag_snap.lua_entities:
                ents.append({"name": name, "status": status})
            continue
        target = head.aliases[name] if status == "alias" else None
        items.append({"name": name, "kind": rec.kinds[-1][1], "status": status, "target": target})
    nodes = [{k: i[k] for k in ("name", "status", "target")} for i in items if i["kind"] == "node"]
    return items, nodes, ents


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("tags", nargs="*")
    ap.add_argument("--head", default=None)
    ap.add_argument("--game-repo", "--root", default=None, help="game repo")
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--dumps", default=None)
    manifest.add_manifest_args(ap)
    args = ap.parse_args(argv)
    args.game_repo = paths.resolve_game_repo(args.game_repo)
    proj = paths.load(game_repo=args.game_repo)
    args.dumps = args.dumps or proj.dumps
    args.head = args.head or dumplib.dump_path(args.dumps, "HEAD")
    if not args.out_dir:
        ap.error("--out-dir is required")
    try:
        dumplib.check_layout(args.dumps)
    except dumplib.DumpError as err:
        fail(str(err))

    tags = args.tags or default_tags(args.game_repo, args.dumps)
    if not tags:
        fail("no version tag with a dump in %s" % args.dumps)
    # File names; HEAD is a ref, not a tag, and keeps its name.
    tags = [t if dumplib.is_head(t) else releases.file_label(t) for t in tags]
    head = history_names.load_snapshot(args.head)
    declared = history_names.declarations(args.game_repo, args.gates_on, args.no_manifests)
    os.makedirs(args.out_dir, exist_ok=True)
    for tag in tags:
        snap = history_names.load_snapshot(dumplib.dump_path(args.dumps, tag))
        items, nodes, ents = legacy(snap, head, *declared)
        out = {"tag": tag, "nodes": nodes, "items": items, "entities": ents}
        path = os.path.join(args.out_dir, "%s.json" % tag)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(out, f, indent=1, sort_keys=True)
            f.write("\n")
        print("%s: %d items (%d nodes), %d entities -> %s" % (tag, len(items), len(nodes), len(ents), path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
