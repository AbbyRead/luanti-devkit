#!/usr/bin/env python3
"""Render reports/legacy_tooltips.md from two headless `legacy_tips` results.

    <devkit>/migration/headless/legacy_tips.sh      # runs both and calls this
    python3 <devkit>/migration/legacy_tips_report.py OFF.json ON.json [--out FILE]

OFF and ON are `legacy_tips_<label>.json` files written by the suite, from runs
with migrate_ported_manifests false and true. Python 3 stdlib only.
Report only: tooltip look (colors, wrapping) is not covered.
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import devroot  # noqa: F401,E402
import paths  # noqa: E402
import repostamp  # noqa: E402

CLAIM_WORDS = ("inert", "retired", "does nothing", "recycl")


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def cell(text):
    return str(text).replace("|", "\\|")


def recycle_registered(item):
    """True when a craft of the declared type takes this item as input."""
    want = item.get("recycle_type")
    return any(c.get("type") == want for c in item.get("recycle_crafts") or [])


def table(doc):
    rows = [
        "| name | kind | recycle form | recycle craft | tooltip lines | short_description | craft guide name | Most Everything | creative |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for it in doc["items"]:
        guide = it.get("craftguide_name") or ""
        guide_kind = "multi-line" if "\\n" in guide else "one line"
        rows.append(
            "| `{n}` | {k} | {f} | {c} | {l} | {s} | {g} | {m} | {h} |".format(
                n=it["name"],
                k=it["kind"],
                f=cell(it["on_recycle_form"]),
                c=("yes (%s)" % it["recycle_type"]) if recycle_registered(it) else "no",
                l=it["description_lines"],
                s="yes" if it.get("short_description") else "no",
                g=guide_kind,
                m="yes" if it["in_most_everything"] else "no",
                h="hidden" if it["not_in_creative_inventory"] else "shown",
            )
        )
    return rows


def raw_block(doc):
    lines = ["```text"]
    for it in doc["items"]:
        lines.append("%s: %s" % (it["name"], it["description_raw"]))
    lines.append("```")
    return lines


def key_view(doc):
    return {it["name"]: it for it in doc["items"]}


def differences(off, on):
    a, b = key_view(off), key_view(on)
    out = []
    for name in sorted(set(a) | set(b)):
        if name not in a or name not in b:
            out.append("`%s` only in the %s run" % (name, "off" if name in a else "on"))
        elif a[name] != b[name]:
            out.append("`%s` differs between runs" % name)
    return out


def findings(doc):
    items = doc["items"]
    n = len(items)
    dup = [
        i
        for i in items
        if i["description_rendered"].split("\n")[0].startswith("(Legacy)")
        and i["description_rendered"].split("\n")[-1] == "Legacy"
    ]
    silent = [i for i in items if not any(w in i["description_rendered"].lower().replace("(legacy)", "") for w in CLAIM_WORDS)]
    with_state = [i for i in items if i["on_recycle_form"] != "none"]
    mismatch = [
        i["name"]
        for i in items
        if (i["on_recycle_form"] != "none" and not i.get("recycle_outputs")) or (recycle_registered(i) != bool(i.get("recycle_outputs")))
    ]
    mentions = [i for i in items if "recycl" in i["description_rendered"].lower()]
    claim_wrong = [i["name"] for i in items if ("recycl" in i["description_rendered"].lower()) != recycle_registered(i)]

    def state(count):
        return "confirmed" if count == n else "resolved" if count == 0 else "partly"

    craft_multi = [i for i in items if i["kind"] == "craft" and "\\n" in (i.get("craftguide_name") or "")]
    broken = [i["name"] for i in items if not i["balanced"]]
    order = doc["meta"]["load_order"]
    out = [
        "- S1 %s: %d of %d tooltips are `(Legacy) Name` first and a blue `Legacy` last line (dump)."
        % (state(len(dup)), len(dup), n),
        "- S2 %s: %d of %d tooltips say nothing about being inert or retired (dump, text scan)."
        % (state(len(silent)), len(silent), n),
        "- S3 %s: %d of %d items have a recycle craft; %d tooltips mention recycling; claim disagrees with the craft for %d%s (dump). The craft guide listing is code reading."
        % (
            "confirmed" if not mentions else "changed",
            sum(1 for i in items if recycle_registered(i)),
            n,
            len(mentions),
            len(claim_wrong),
            (" (" + ", ".join("`%s`" % m for m in claim_wrong) + ")") if claim_wrong else "",
        ),
        "- S4 dump: %d items declare recycling, %d disagree with the registered crafts%s. Failure paths (unresolved `on_recycle`, `normal` type) are code reading."
        % (len(with_state), len(mismatch), (" (" + ", ".join("`%s`" % m for m in mismatch) + ")") if mismatch else ""),
        "- Forms seen: %s. A function `on_recycle` is %s by the real data."
        % (
            ", ".join(sorted({i["on_recycle_form"] for i in items})),
            "exercised" if any(i["on_recycle_form"].startswith("function") for i in items) else "not exercised",
        ),
        "- Craft guide name (dump): %d of %d craftitems show the whole multi-line description, blue line included; nodes use `short_description`."
        % (len(craft_multi), sum(1 for i in items if i["kind"] == "craft")),
        "- All items are hidden in creative and absent from Most Everything: %s (dump)."
        % ("yes" if all(i["not_in_creative_inventory"] and not i["in_most_everything"] for i in items) else "no"),
        "- Load order (dump): migrate %s, sbz_ui %s, where_from %s; where_from's description edit is already in every dump."
        % (order.get("migrate"), order.get("sbz_ui"), order.get("where_from")),
        "- Escapes balanced for translation and color in %d of %d descriptions%s (dump, heuristic)."
        % (n - len(broken), n, (": " + ", ".join(broken)) if broken else ""),
    ]
    return out


def render(off, on):
    lines = ["# Legacy item tooltips (probe)", ""]
    lines.append(f"Run label `{off['meta']['label']}`, engine {off['meta']['engine']}.")
    lines.append("Source: headless suite `legacy_tips`, one run per `migrate_ported_manifests` value.")
    lines.append("Tooltip look (colors, wrapping) is NOT verified; check it in a real client.")
    lines.append("")
    for title, doc in (("ported manifests off", off), ("ported manifests on", on)):
        syn = " (synthetic harness items only, none came from manifests)" if doc["meta"].get("synthetic_only") else ""
        lines.append("## %s: %d retired items%s" % (title, len(doc["items"]), syn))
        lines.append("")
        lines += table(doc)
        lines.append("")
    diff = differences(off, on)
    lines.append("## Off vs on")
    lines.append("")
    lines.append("Identical item lists and fields." if not diff else "Differences:")
    lines += ["- " + d for d in diff]
    lines.append("")
    lines.append("## Raw descriptions (off run, escape bytes shown as `\\NN`)")
    lines.append("")
    lines += raw_block(off)
    if diff:
        lines += ["", "On run:", ""] + raw_block(on)
    lines.append("")
    lines.append("## Findings")
    lines.append("")
    lines += findings(off)
    lines.append("")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("off")
    ap.add_argument("on")
    ap.add_argument("--out", default=None, help="report file (default: <reports>/legacy_tooltips.md)")
    args = ap.parse_args(argv)
    args.out = args.out or os.path.join(paths.load().reports, "legacy_tooltips.md")
    text = repostamp.stamp_md(render(load(args.off), load(args.on)))
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(text)
    print("wrote", args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
