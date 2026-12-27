#!/usr/bin/env bash
# Run migration checks 2a-2f and print a one-screen summary.
#
#   mods/migrate/tools/check_all.sh [-d DUMPDIR] [-o OUTDIR] [-k] [DUMP.json ...]
#
# Dumps: positional files, else DUMPDIR/registry_*.json (default DUMPDIR:
# "dumps" in migrate_project.json). They are identified by meta.label and ordered by
# version (1 < 2 < 2.1 < 10, HEAD last) with dumplib.py, not
# `sort -V` (which puts 2.1 before 2). -k, or any label that is not a version
# (dev, old), keeps the given order. Distinct files that share a label fall back
# to their file-name labels; a collision left over is an error (exit 2). Oldest = first, newest = last; the newest
# must match the checked-out repo. All dumps go to registry_diff.py and
# compat_inventory.py, so every consecutive pair and oldest -> newest are checked.
# Full Markdown reports land in OUTDIR (default: $TMPDIR/migrate_check_all).
# Exit: 0 all clean, 1 findings somewhere, 2 a step failed.
# Env: PYTHON, MIGRATE_PROJECT. Works from any directory inside the project;
# relative paths (-d, -o, dumps, MIGRATE_PROJECT) start from that directory.

set -u
TOOLS=$(cd "$(dirname "$0")" && pwd -P) || exit 2
PY=${PYTHON:-python3}
# The cd below must not move the caller's relative paths.
CALLER=$(pwd -P) || exit 2
abs() { case $1 in /*) printf '%s' "$1" ;; *) printf '%s/%s' "$CALLER" "$1" ;; esac; }
[ -z "${MIGRATE_PROJECT:-}" ] || export MIGRATE_PROJECT="$(abs "$MIGRATE_PROJECT")"
ROOT=$("$PY" "$TOOLS/paths.py" --get root) || exit 2
cd "$ROOT" || exit 2
DUMPDIR=$("$PY" "$TOOLS/paths.py" --get dumps) || exit 2
DATA=$(dirname "$("$PY" "$TOOLS/paths.py" --get ignore)")
OUT=${TMPDIR:-/tmp}/migrate_check_all

KEEP=()
while getopts "d:o:kh" opt; do
    case $opt in
        d) DUMPDIR=$(abs "$OPTARG") ;;
        o) OUT=$(abs "$OPTARG") ;;
        k) KEEP=(--keep-order) ;;
        *) sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
    esac
done
shift $((OPTIND - 1))
mkdir -p "$OUT" || exit 2

# Order by meta.label (numeric versions, HEAD last) through dumplib.py, never sort -V.
SRC=()
if [ $# -gt 0 ]; then
    for f in "$@"; do SRC+=("$(abs "$f")"); done
# A leftover full/ folder is passed on too, so dumplib.py can refuse it.
elif compgen -G "$DUMPDIR/registry_*.json" > /dev/null || compgen -G "$DUMPDIR/full/registry_*.json" > /dev/null; then
    SRC=("$DUMPDIR")
fi
DUMPS=()
LABELS=()
if [ ${#SRC[@]} -gt 0 ]; then
    if ! ORDERED=$("$PY" "$TOOLS/dumplib.py" --labels ${KEEP[@]+"${KEEP[@]}"} "${SRC[@]}" 2> "$OUT/order.err"); then
        echo "check_all.sh: $(head -n 1 "$OUT/order.err")" >&2
        exit 2
    fi
    while IFS=$'\t' read -r label f; do
        [ -n "$f" ] && LABELS+=("$label") && DUMPS+=("$f")
    done <<< "$ORDERED"
fi
N=${#DUMPS[@]}
OLD=
NEW=
if [ "$N" -gt 0 ]; then
    OLD=${DUMPS[0]}
    NEW=${DUMPS[$((N - 1))]}
fi

FINDINGS=0
ERRORS=0
SKIPPED=0

# show ID NAME STATUS TEXT: one summary entry, text wrapped to the screen.
show() {
    printf '%-4s %-20s %s\n' "[$1]" "$2" "$3"
    [ -n "$4" ] && printf '%s\n' "$4" | fold -s -w 92 | sed 's/^/       /'
}

# step ID NAME HEADLINE_CMD -- command...: run, classify the exit code, summarize.
step() {
    local id=$1 name=$2 head=$3
    shift 4
    local out=$OUT/$id.md err=$OUT/$id.err rc
    "$@" > "$out" 2> "$err"
    rc=$?
    if [ "$rc" -ge 2 ] || [ -s "$err" ]; then
        ERRORS=$((ERRORS + 1))
        show "$id" "$name" "ERROR" "$(head -n 2 "$err")"
    else
        local status=OK
        if [ "$rc" -eq 1 ]; then status=FINDINGS; FINDINGS=$((FINDINGS + 1)); fi
        show "$id" "$name" "$status" "$(eval "$head" < "$out")"
    fi
}

skip() {
    SKIPPED=$((SKIPPED + 1))
    show "$1" "$2" "SKIPPED" "$3"
}

if [ "$N" -gt 0 ]; then
    LIST=$(IFS=,; echo "${LABELS[*]}" | sed 's/,/, /g')
    echo "Dumps: $N found, in order: $LIST (oldest ${LABELS[0]}, newest ${LABELS[$((N - 1))]})"
else
    echo "Dumps: none in $DUMPDIR"
fi

# 2a: every consecutive pair plus oldest -> newest (one pair for two dumps)
if [ "$N" -ge 2 ]; then
    step 2a registry_diff "grep -m3 -E '^(Summary:|Removed or stubbed|Changed names)'" -- "$PY" "$TOOLS/registry_diff.py" --keep-order "${DUMPS[@]}"
else
    skip 2a registry_diff "needs two dumps (oldest and newest)"
fi

# Section headings that carry a non-zero count, joined; "no findings" when none.
HEADS="grep -E '^## .*\\([0-9]+\\)' | grep -v '(0)\$' | sed 's/^## //' | paste -sd ';' - | sed 's/;/; /g' | grep . || echo 'no findings'"

# 2b: runtime alias table of the newest dump, else the literal static scan
if [ "$N" -ge 1 ]; then
    step 2b alias_lint "$HEADS" -- "$PY" "$TOOLS/alias_lint.py" "$NEW"
else
    step 2b "alias_lint(static)" "$HEADS" -- "$PY" "$TOOLS/alias_lint.py"
fi

# 2c: alias keys of the newest dump, plus names 2a found UNCOVERED, plus names.txt if present
NAMES=$OUT/names.txt
: > "$NAMES"
[ -f "$DATA/names.txt" ] && cat "$DATA/names.txt" >> "$NAMES"
[ -f "$OUT/2a.md" ] && sed -n 's/^| UNCOVERED | `\([^`]*\)`.*/\1/p' "$OUT/2a.md" | grep -E '^[a-z0-9_]+:[a-z0-9_]+$' | sort -u >> "$NAMES"
ARGS=()
[ "$N" -ge 1 ] && ARGS+=("$NEW")
[ -s "$NAMES" ] && ARGS+=("$NAMES")
if [ ${#ARGS[@]} -gt 0 ]; then
    step 2c leftover_names "grep -m2 -E '^(Names checked|References):'" -- "$PY" "$TOOLS/leftover_names.py" --manifests "${ARGS[@]}"
else
    step 2c leftover_names "grep -m2 -E '^(Names checked|References):'" -- "$PY" "$TOOLS/leftover_names.py" --manifests
fi

# 2d: every dump, oldest first (source-only without dumps): LBM renames and removals per pair
step 2d compat_inventory "grep -m1 '^Summary:'" -- "$PY" "$TOOLS/compat_inventory.py" --keep-order ${DUMPS[@]+"${DUMPS[@]}"}

# 2e: manifests (mods/*/migrations.lua): parse, schema, ids, chains, converters; dump checks when given.
# Every older dump is an --old, so a name that lived only in a middle dump is not "unseen".
MARGS=()
if [ "$N" -ge 1 ]; then
    for ((i = 0; i < N - 1; i++)); do MARGS+=(--old "${DUMPS[$i]}"); done
    MARGS+=(--new "$NEW")
fi
step 2e manifest "grep -E '^(Entries|Findings):'" -- "$PY" "$TOOLS/manifest.py" ${MARGS[@]+"${MARGS[@]}"}

# 2f: committed LBM ledger ("lbm_ledger" in migrate_project.json): no migrate LBM name may disappear
step 2f lbm_ledger "grep -E '^(Ledger|## Disappeared)'" -- "$PY" "$TOOLS/manifest.py" --ledger check

echo
echo "Result: $FINDINGS with findings, $ERRORS failed, $SKIPPED skipped. Reports: $OUT/2a.md 2b.md 2c.md 2d.md 2e.md 2f.md"
[ "$ERRORS" -gt 0 ] && exit 2
[ "$FINDINGS" -gt 0 ] && exit 1
exit 0
