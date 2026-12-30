#!/usr/bin/env python3
"""Merge the results of headless suite `probe` into reports/engine_probes.md.

    probe_report.py RESULT_DIR [--game GAME_DIR] [--out FILE]

RESULT_DIR holds synthetic_build.json, synthetic_verify.json,
synthetic_heal.json and replay_<TAG>.json (written by headless/probe.sh).
Verdict per probe: FAIL when any observation is false, UNKNOWN when a
required observation is missing or was not exercised, else PASS.
Exit status: 0 report written, 1 written but a run had errors, 2 no usable results.
"""

import argparse
import glob
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import devroot  # noqa: F401,E402
import paths  # noqa: E402
import repostamp  # noqa: E402
DEFAULT_OUT = os.path.join(paths.load().reports, "engine_probes.md")

PROBES = {
    1: "A stack saved under an aliased name loads under the target (node inventory, detached inventory).",
    2: "A node saved under an alias name loads as the target; unknown nodes heal once the name exists.",
    3: "An LBM whose nodenames contain an alias name fires.",
    4: "register_alias for an already registered name is ignored.",
    5: "A chain alias A -> B -> C resolves (set_node/get_node, inventory stack, item entity).",
    6: "A run_at_every_load=false LBM fires for mapblocks saved before the LBM existed.",
    7: "Groups added by core.override_item in on_mods_loaded are matched by group: LBM nodenames.",
    8: "A \":\"-prefixed registration from an early-loaded mod behaves as the retire back end relies on.",
    9: "A second register_alias for one name is ignored; the first target stays.",
    10: "Two LBMs with one name boot; the later registration replaces the earlier one.",
    11: "An LBM over an inert migration node (registered, not aliased) fires and its conversion persists.",
    12: "Plain (baked) compat registrations load the same with and without migrate in the game.",
}

# Observation keys that must be present (and not nil) for a verdict.
REQUIRED = {
    1: ["p1_node_inventory", "p1_detached_inventory"],
    2: ["p2_node_alias", "p2_unknown_heals"],
    3: ["p3_alias_lbm_fires"],
    4: ["p4_alias_for_registered_ignored", "p4_saved_node_keeps_name", "p4_later_registration_wins"],
    5: ["p5_set_get_node", "p5_map_load", "p5_inventory_stack", "p5_item_entity_loaded"],
    6: ["p6_fires_for_older_blocks", "p6_not_refired"],
    7: ["p7_group_lbm_fires"],
    8: ["p8_register_ok", "p8_node_persists", "p8_entity_persists", "p8_head_colon_names"],
    9: ["p9_first_alias_wins", "p9_set_node_follows_first"],
    10: ["p10_boot_survives", "p10_last_replaces_first"],
    11: ["p11_lbm_fires_on_migration_node", "p11_action_converts", "p11_conversion_persists"],
    12: [
        "p12_migrate_presence",
        "p12_alias_effective",
        "p12_alias_set_node",
        "p12_entity_registered",
        "p12_lbm_registered",
        "p12_with_migrate_ok",
        "p12_duplicate_manifest",
        "p12_duplicate_manifest_strict_aborts",
    ],
}
# Probes whose replay observations (one per kept world) are required.
REPLAY_PREFIX = {2: "p2_replay_", 3: "p3_replay_", 6: "p6_replay_"}

# What each probe means for the design, written once the results are known
# (kept short; the evidence lines carry the numbers).
LABEL = {True: "PASS", False: "FAIL", None: "UNKNOWN"}


def load_runs(result_dir):
    runs = {}
    for path in sorted(glob.glob(os.path.join(result_dir, "*.json"))):
        name = os.path.splitext(os.path.basename(path))[0]
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("suite") == "probe":
            runs[name] = data
    return runs


def observations(runs):
    """Flat list of (probe, key, ok, evidence, run)."""
    out = []
    for run, data in sorted(runs.items()):
        res = data.get("results") or {}
        for o in res.get("observations") or []:
            out.append((o.get("probe"), o.get("key"), o.get("ok"), o.get("evidence") or "", run))
    return out


def verdicts(runs, obs):
    """probe number -> (True | False | None, [reason])"""
    replay_tags = [n[len("replay_"):] for n in runs if n.startswith("replay_")]
    result = {}
    for probe in PROBES:
        mine = [o for o in obs if o[0] == probe]
        reasons = []
        bad = [o for o in mine if o[2] is False]
        if bad:
            result[probe] = (False, ["%s" % o[1] for o in bad])
            continue
        present = {o[1]: o[2] for o in mine}
        for key in REQUIRED[probe]:
            if key not in present:
                reasons.append("missing " + key)
            elif present[key] is None:
                reasons.append("not exercised: " + key)
        prefix = REPLAY_PREFIX.get(probe)
        if prefix:
            for tag in replay_tags:
                if prefix + tag not in present:
                    reasons.append("missing " + prefix + tag)
        # A release without the probed node is no gap if another replay passed.
        covered = prefix is not None and any(o[2] is True and o[1].startswith(prefix) for o in mine)
        reasons += [
            "not exercised: " + o[1]
            for o in mine
            if o[2] is None and o[1] not in REQUIRED[probe] and not (covered and o[1].startswith(prefix))
        ]
        result[probe] = (None, reasons) if reasons else (True, [])
    return result


def label_of(game):
    if not game:
        return "unknown"
    try:
        r = subprocess.run(
            ["git", "-C", game, "describe", "--tags", "--always"],
            capture_output=True,
            text=True,
            check=False,
        )
        return r.stdout.strip() or os.path.basename(os.path.abspath(game))
    except OSError:
        return os.path.basename(os.path.abspath(game))


def ascii_only(text):
    return text.encode("ascii", "replace").decode("ascii")


def render(runs, obs, verdict, label):
    engines = sorted({str(d["engine"]) for d in runs.values() if d.get("engine")}) or ["unknown"]
    lines = [
        "# Engine probes (suite `probe`)",
        "",
        "Answers the assumptions of `mods/migrate/docs/MIGRATE_API_DESIGN.md` section 11 with a real",
        "Luanti server. Generated by `devkit migration verify probe`; do not edit.",
        "Verified headless: no player, no client. Engine: %s. Game: %s." % (", ".join(engines), label),
        "",
        "Runs: " + ", ".join(sorted(runs)) + ".",
        "",
        "## Summary",
        "",
        "| # | Assumption | Verdict |",
        "| --- | --- | --- |",
    ]
    for probe, text in PROBES.items():
        lines.append("| %d | %s | %s |" % (probe, text, LABEL[verdict[probe][0]]))
    lines += ["", "## Evidence", ""]
    for probe, text in PROBES.items():
        v, why = verdict[probe]
        lines.append("### %d. %s: %s" % (probe, text, LABEL[v]))
        lines.append("")
        if why:
            lines.append("Reason: " + ", ".join(why) + ".")
            lines.append("")
        for p, key, ok, ev, run in obs:
            if p == probe:
                lines.append("- %s `%s` (%s): %s" % (LABEL[ok], key, run, ev))
        lines.append("")
    return ascii_only("\n".join(lines).rstrip() + "\n")


def abort_result(log_path, out_path):
    """Write the result of a boot that strict mode aborted (no suite result exists)."""
    line = ""
    try:
        with open(log_path, encoding="utf-8", errors="replace") as f:
            for text in f:
                if "(strict mode)" in text:
                    line = text.split("]: ", 1)[-1].strip()
                    break
    except OSError:
        pass
    ok = bool(line)
    obs = [
        {
            "probe": 12,
            "key": "p12_duplicate_manifest_strict_aborts",
            "ok": ok,
            "evidence": "with migrate_strict the boot ended before the suite ran: "
            + (line or "no strict-mode error in the log"),
        }
    ]
    data = {"suite": "probe", "engine": None, "results": {"observations": obs}}
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return 0 if ok else 1


def skip_result(out_path, probe, why, keys):
    """Write observations for runs that cannot happen, so the report says why."""
    obs = [{"probe": probe, "key": key, "ok": None, "evidence": why} for key in keys]
    data = {"suite": "probe", "engine": None, "results": {"observations": obs}}
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return 0


def not_checked(obs, verdict):
    """Console lines for what no run observed, grouped by probe and reason."""
    groups = {}
    for probe, key, ok, ev, _ in obs:
        if ok is None:
            keys = groups.setdefault((probe, ev), [])
            if key not in keys:
                keys.append(key)
    lines = []
    for (probe, ev), keys in sorted(groups.items()):
        more = " (+%d more)" % (len(keys) - 3) if len(keys) > 3 else ""
        lines.append("probe %d: %s%s: %s" % (probe, ", ".join(keys[:3]), more, ev))
    for probe, (_, why) in sorted(verdict.items()):
        absent = [r[len("missing "):] for r in why if r.startswith("missing ")]
        if absent:
            lines.append("probe %d: %s: no run recorded it" % (probe, ", ".join(absent)))
    return [ascii_only(line) for line in lines]


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    if argv and argv[0] == "--abort-result":
        if len(argv) != 3:
            print("usage: probe_report.py --abort-result LOG OUT_JSON", file=sys.stderr)
            return 2
        return abort_result(argv[1], argv[2])
    if argv and argv[0] == "--skip-result":
        if len(argv) < 5:
            print("usage: probe_report.py --skip-result OUT_JSON PROBE WHY KEY...", file=sys.stderr)
            return 2
        return skip_result(argv[1], int(argv[2]), argv[3], argv[4:])
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("result_dir")
    ap.add_argument("--game")
    ap.add_argument("--out", default=DEFAULT_OUT)
    args = ap.parse_args(argv)
    runs = load_runs(args.result_dir)
    obs = observations(runs)
    if not obs:
        print("probe_report: no observations in %s" % args.result_dir, file=sys.stderr)
        return 2
    verdict = verdicts(runs, obs)
    text = repostamp.stamp_md(render(runs, obs, verdict, label_of(args.game)), args.game)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(text)
    for probe in PROBES:
        print("probe %d: %s" % (probe, LABEL[verdict[probe][0]]))
    for line in not_checked(obs, verdict):
        print("not checked: " + line)
    failed = [(name, data["errors"][0]) for name, data in sorted(runs.items()) if data.get("errors")]
    for name, err in failed:
        print("run failed: %s: %s" % (name, ascii_only(str(err).split("\n")[0])))
    print("wrote " + args.out)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
