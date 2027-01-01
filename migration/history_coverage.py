#!/usr/bin/env python3
"""Write reports/history_coverage.md: one row per release dump.

    python3 <devkit>/migration/history_coverage.py

Scope: every git tag that reads as a version, in version order (plus any other
dump found); other tags are listed as not read. A tag without a
full dump of the current schema (meta.schema >= 2) is listed with the reason.
Older boot failures may be recorded in reports/history_dumps.md.
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dumplib  # noqa: E402
import releases  # noqa: E402
import devroot  # noqa: F401,E402
import paths  # noqa: E402
import repostamp  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = paths.load()
REPO = PROJ.game_repo
OUT = os.path.join(PROJ.reports, "history_coverage.md")
SCHEMA = 2


def find_dumps():
    return {dumplib.stem_label(path): path for path in dumplib.dump_files(PROJ.dumps)}


def row(label, path):
    if not path:
        return [label, "missing", "", "no dump file (run `devkit migration dump` on the tag for the error)"]
    with open(path, encoding="utf-8") as f:
        dump = json.load(f)
    meta = dump["meta"]
    names = sum(len(dump.get(k, {})) for k in ("nodes", "craftitems", "tools", "entities"))
    if meta.get("schema", 1) < SCHEMA:
        return [label, "old schema", str(names), "dump lacks visual fields and recipe index; re-run `devkit migration dump`"]
    return [label, "ok", str(names), ""]


def main():
    try:
        dumps = find_dumps()
        labels, odd = dumplib.release_tags(REPO)
    except dumplib.DumpError as err:
        sys.stderr.write("history_coverage.py: %s\n" % err)
        return 2
    files = [releases.file_label(t) for t in labels]
    # Versions, then other names, then HEAD.
    extra = sorted((l for l in dumps if l not in files),
                   key=lambda t: (dumplib.is_head(t), dumplib.version_key(t) is None, dumplib.version_key(t) or (), t))
    rows = [row(tag, dumps.get(f)) for tag, f in zip(labels, files)] + [row(t, dumps[t]) for t in extra]
    ok = sum(r[1] == "ok" for r in rows)
    out = ["# History coverage", ""]
    out.append(
        "One runtime registry dump per release, labelled by tag name. Written by "
        "`history_coverage.py` from the files in `dumps/`."
    )
    out += ["", "Per name (nodes, craftitems, tools): description, groups, modname, stack_max, drawtype, tiles,"]
    out.append("inventory_image, wield_image, mesh, paramtype, paramtype2, `made_by` and `used_in` (core,")
    out.append("machine and inventory-guide recipes). Schema 3 dumps add overlay_tiles, special_tiles, node_box,")
    out.append("selection_box, drop, light_source and callbacks. Entities: visual props. Plus aliases, LBMs, ABMs, crafts.")
    out += ["", "Names = nodes + craftitems + tools + entities. %d of %d dumps ok." % (ok, len(rows)), ""]
    out.append("| Tag | Status | Names | Reason |")
    out.append("| --- | --- | --- | --- |")
    out += ["| %s |" % " | ".join(r) for r in rows]
    out.append("")
    if odd:
        out += ["Tags that are not versions (not read): %s." % ", ".join(odd), ""]
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(repostamp.stamp_md("\n".join(out)))
    print("wrote %s: %d ok of %d" % (os.path.relpath(OUT, REPO), ok, len(rows)))


if __name__ == "__main__":
    sys.exit(main())
