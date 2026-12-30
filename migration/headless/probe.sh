#!/usr/bin/env bash
# Run suite `probe` (engine assumptions, design doc section 11) on a game dir.
#
#   probe.sh [--refs A,B | --worlds DIR] GAME_DIR [OUT_DIR]
#
# Steps: (1) one world, three server runs: build (old names saved), verify
# (old names gone, aliases registered), heal (unknown node registered again);
# (2) replay of each release's legacy world against GAME_DIR (worlds.py: every
# version tag by default, built by `devkit fixture`; --refs takes a subset,
# --worlds a folder of saved worlds). A release without a world is named. Result
# files land in OUT_DIR (default: a new temp dir) and are merged by
# probe_report.py into <reports>/engine_probes.md (REPORT env overrides
# the path). Exit: 0 all runs produced a result, 1 a run failed, 2 setup failed
# (also: a release world that could not be made).
# The baked games copy the mod from $MIGRATE_SRC, else <mods_dir>/migrate of GAME_DIR.
# Without either, the runs that load migrate are skipped and named.
# Env as in run.sh (LUANTI_BIN, MIGRATE_HEADLESS_PORT, TMPDIR).
set -u

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
TOOLS=$(cd "$HERE/.." && pwd -P)
PY=${PYTHON:-python3}
. "$HERE/lib.sh"
P() { "$PY" "$TOOLS/../paths.py" --get "$@"; }
die() {
    echo "probe.sh: $*" >&2
    exit 2
}
# --bare: no project needed, no replay worlds, report in OUT_DIR.
BARE=()
PICK=()
while [ $# -gt 0 ]; do
    case $1 in
        --bare) BARE=(--bare); shift ;;
        --refs | --worlds) [ $# -ge 2 ] || die "$1 needs a value"; PICK+=("$1" "$2"); shift 2 ;;
        *) break ;;
    esac
done
[ $# -ge 1 ] || die "usage: probe.sh [--bare] [--refs A,B | --worlds DIR] GAME_DIR [OUT_DIR]"
GAME=$1
MOD=$("$PY" "$TOOLS/devroot.py" "$GAME") || die "cannot resolve the mod dir"
OUT=${2:-$(mktemp -d "${TMPDIR:-/tmp}/migrate_probe.XXXXXX")} || die "no temp dir"
if [ ${#BARE[@]} -eq 0 ]; then
    REPORT=${REPORT:-$(P reports)/engine_probes.md}
else
    REPORT=${REPORT:-$OUT/engine_probes.md}
fi
mkdir -p "$OUT" || die "cannot make $OUT"

LAST=$(mktemp "${TMPDIR:-/tmp}/migrate_probe_last.XXXXXX") || die "no temp file"
trap 'rm -f "$LAST"' EXIT
FAILED=0

# step NAME PRISTINE PHASE: run one phase, keep its result as OUT/NAME.json.
step() {
    local name=$1 pristine=$2 phase=$3 rc=0
    run_suite "migrate_probe_phase = $phase" \
        ${BARE[@]+"${BARE[@]}"} "$GAME" "$pristine" probe 120 >"$LAST" || rc=$?
    local run
    run=$(sed -n 's/^run dir: //p' "$LAST")
    [ "$rc" -ne 2 ] || { cat "$LAST" >&2; die "run.sh setup failed ($name)"; }
    if [ -f "$run/world/selftest_probe.json" ]; then
        cp "$run/world/selftest_probe.json" "$OUT/$name.json"
    else
        echo "probe.sh: no result for $name (server status $rc, see $run/world/debug.txt)" >&2
        FAILED=1
    fi
    STEP_WORLD=$run/world
    echo "$name: exit $rc, world $STEP_WORLD"
}

# Seed world: only world.mt; run.sh adds the worldmod.
SEED=$(mktemp -d "${TMPDIR:-/tmp}/migrate_probe_seed.XXXXXX") || die "no temp dir"
cat >"$SEED/world.mt" <<EOW
gameid = migrate_headless
world_name = migrate_probe
backend = sqlite3
player_backend = sqlite3
auth_backend = sqlite3
mod_storage_backend = sqlite3
EOW

step synthetic_build "$SEED" build
step synthetic_verify "$STEP_WORLD" verify
step synthetic_heal "$STEP_WORLD" heal
HEAL_WORLD=$STEP_WORLD
# Probe 10: the engine may refuse duplicate LBM names at boot (no result then).
step synthetic_dup_lbm "$HEAL_WORLD" dup_lbm
rm -rf "$SEED"

# Probe 12: plain ("baked") compat registrations with and without migrate in
# the game. Own game dirs, so GAME is not used.
BAKED_TMP=$(mktemp -d "${TMPDIR:-/tmp}/migrate_probe_baked.XXXXXX") || die "no temp dir"
trap 'rm -f "$LAST"; rm -rf "$BAKED_TMP"' EXIT
baked_game() { # NAME WITH_MIGRATE WITH_MANIFEST
    local g=$BAKED_TMP/$1
    mkdir -p "$g" || die "no temp dir"
    cp -a "$HERE/baked_game/." "$g/"
    if [ "$2" = 1 ]; then
        mkdir -p "$g/mods/migrate"
        cp -a "$MOD"/*.lua "$MOD/mod.conf" "$MOD/locale" "$g/mods/migrate/" || die "cannot copy migrate"
    fi
    if [ "$3" = 1 ]; then
        mv "$g/mods/migrate_probe_baked/migrations_both.lua" "$g/mods/migrate_probe_baked/migrations.lua"
    else
        rm -f "$g/mods/migrate_probe_baked/migrations_both.lua"
    fi
}
# bake NAME WITH_MIGRATE WITH_MANIFEST [STRICT=1]: STRICT=1 lets a finding abort the boot.
bake() {
    baked_game "$1" "$2" "$3"
    local conf="migrate_probe_phase = baked"
    conf+=$'\n'"migrate_probe_expect_migrate = $([ "$2" = 1 ] && echo true || echo false)"
    conf+=$'\n'"migrate_probe_expect_manifest = $([ "$3" = 1 ] && echo true || echo false)"
    conf+=$'\n'"migrate_strict = $([ "${4:-1}" = 1 ] && echo true || echo false)"
    local rc=0 run
    run_suite "$conf" --bare --game-id migrate_baked "$BAKED_TMP/$1" - probe 120 >"$LAST" || rc=$?
    run=$(sed -n 's/^run dir: //p' "$LAST")
    [ "$rc" -ne 2 ] || { cat "$LAST" >&2; die "run.sh setup failed ($1)"; }
    if [ -f "$run/world/selftest_probe.json" ]; then
        cp "$run/world/selftest_probe.json" "$OUT/$1.json"
    elif [ "$1" = baked_both_strict ] && grep -q "(strict mode)" "$run/world/debug.txt" 2>/dev/null; then
        # Expected: strict mode aborts the boot, so the log is the evidence.
        "$PY" "$TOOLS/probe_report.py" --abort-result "$run/world/debug.txt" "$OUT/$1.json" || FAILED=1
    else
        echo "probe.sh: no result for $1 (server status $rc, see $run/world/debug.txt)" >&2
        FAILED=1
    fi
    echo "$1: exit $rc, world $run/world"
}
# OUT may be reused: drop what this run might not write again.
rm -f "$OUT"/baked_with.json "$OUT"/baked_both.json "$OUT"/baked_both_strict.json "$OUT/skipped_migrate.json"
bake baked_without 0 0
# A MIGRATE_SRC that does not exist stays an error.
if [ -n "${MIGRATE_SRC:-}" ] || [ -d "$MOD" ]; then
    bake baked_with 1 0
    bake baked_both 1 1 0
    bake baked_both_strict 1 1 1
else
    "$PY" "$TOOLS/probe_report.py" --skip-result "$OUT/skipped_migrate.json" 12 \
        "no migrate mod at $MOD, so no run loaded it (set MIGRATE_SRC)" \
        p12_with_migrate_ok p12_duplicate_manifest p12_duplicate_manifest_strict_aborts || FAILED=1
fi

WORLDS_RC=0
REPLAYS=0
if [ ${#BARE[@]} -eq 0 ]; then
    GAME_REPO=$(P game_repo) || die "cannot resolve the game repo"
    "$PY" "$HERE/worlds.py" --game-repo "$GAME_REPO" ${PICK[@]+"${PICK[@]}"} >"$OUT/worlds.tsv" || WORLDS_RC=$?
    while IFS=$'\t' read -r tag dir; do
        [ -z "$tag" ] || { step "replay_$tag" "$dir" replay; REPLAYS=$((REPLAYS + 1)); }
    done <"$OUT/worlds.tsv"
fi

"$PY" "$TOOLS/probe_report.py" "$OUT" --game "$GAME" --out "$REPORT" || FAILED=1
if [ ${#BARE[@]} -ne 0 ]; then
    echo "not checked: legacy world replay: --bare"
elif [ "$REPLAYS" -eq 0 ]; then
    echo "not checked: legacy world replay: no release world (needs version tags, or --worlds)"
fi
echo "results: $OUT"
[ "$WORLDS_RC" -eq 0 ] || exit "$WORLDS_RC"
exit "$FAILED"
