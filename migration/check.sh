#!/usr/bin/env bash
# Run the whole migration verification in a fixed order; stop at the first failure.
#
#   mods/migrate/tools/check.sh [--strict] [--no-lua] [-d DUMPDIR]
#
# Steps: 1 manifest, 2 lbm ledger, 3 registry coverage, 4 history coverage,
# 5 index freshness, 6 python tests, 7 busted specs, 8 report stamps.
# --strict   a name UNCOVERED in the history (step 4) fails the run; default is
#            to report the count only (known gaps: open items in PROJECT.md, names not yet revived).
#            Also fails step 8 when a report is STALE (stamp != HEAD); by default
#            stale reports only warn. Unstamped reports never fail here (see
#            report_freshness.py for its own --strict)
# --no-lua   skip step 7 (busted missing); never skipped silently
# --engine   add step 9: boot_ported headless on a bake-free copy of the game
#            (needs devkit and a Luanti server, LUANTI_BIN; off by default).
#            Without devkit nothing runs: exit 2 before step 1
# -d DIR     dump directory (default: "dumps" in migrate_project.json)
# Env: PYTHON (default python3), BUSTED (default busted), MIGRATE_PROJECT.
# Exit: 0 all passed; otherwise the exit code of the failing command. 2 also
# means bad usage, failed setup or missing busted. Read the status unpiped: a
# pipeline reports its last command.
# Needs bash. Works from any directory inside the project; the project is found
# from the current directory or $MIGRATE_PROJECT (see paths.py). Relative -d,
# MIGRATE_PROJECT and MIGRATE_DEVKIT start from the current directory.
# For a run that does not stop, see check_all.sh and `migrate check`.

set -u
TOOLS=$(cd "$(dirname "$0")" && pwd -P) || exit 2
PY=${PYTHON:-python3}
BUSTED=${BUSTED:-busted}
# The cd below must not move the caller's relative paths.
CALLER=$(pwd -P) || exit 2
abs() { case $1 in /*) printf '%s' "$1" ;; *) printf '%s/%s' "$CALLER" "$1" ;; esac; }
[ -z "${MIGRATE_PROJECT:-}" ] || export MIGRATE_PROJECT="$(abs "$MIGRATE_PROJECT")"
# external_devkit.py expands "~" itself.
case ${MIGRATE_DEVKIT:-} in
    "" | "~"*) ;;
    *) export MIGRATE_DEVKIT="$(abs "$MIGRATE_DEVKIT")" ;;
esac
ROOT=$("$PY" "$TOOLS/paths.py" --get root) || exit 2
cd "$ROOT" || exit 2
DUMPDIR=$("$PY" "$TOOLS/paths.py" --get dumps) || exit 2
MODS=$("$PY" "$TOOLS/paths.py" --get mods_dir --rel) || exit 2
STRICT=0
LUA=1
ENGINE=0
TOTAL=8

while [ $# -gt 0 ]; do
    case $1 in
        --strict) STRICT=1 ;;
        --no-lua) LUA=0 ;;
        --engine) ENGINE=1; TOTAL=9 ;;
        -d) shift; : "${1:?-d needs a directory}"; DUMPDIR=$(abs "$1") ;;
        *) sed -n '2,25p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
    esac
    shift
done

if [ "$ENGINE" -eq 1 ]; then
    # Fail now, not after eight steps.
    "$PY" "$TOOLS/external_devkit.py" --require "check.sh --engine" headless/run.sh || exit 2
fi

OUT=$(mktemp -d "${TMPDIR:-/tmp}/migrate_check.XXXXXX") || exit 2
trap 'rm -rf "$OUT"' EXIT

# Dumps ordered by label through dumplib.py (never sort -V). Oldest first.
DUMPS=()
# A leftover full/ folder is passed on too, so dumplib.py can refuse it.
if compgen -G "$DUMPDIR/registry_*.json" > /dev/null || compgen -G "$DUMPDIR/full/registry_*.json" > /dev/null; then
    ORDERED=$("$PY" "$TOOLS/dumplib.py" --labels "$DUMPDIR") || { echo "check.sh: cannot order dumps in $DUMPDIR" >&2; exit 2; }
    while IFS=$'\t' read -r _ f; do [ -n "$f" ] && DUMPS+=("$f"); done <<< "$ORDERED"
fi
N=${#DUMPS[@]}
# Say which releases the checks below cannot see. Never fatal.
if [ "$N" -gt 0 ]; then
    "$PY" "$TOOLS/dumplib.py" --tag-gaps "$("$PY" "$TOOLS/paths.py" --get root)" "$DUMPDIR" | sed 's/^/note: /'
fi

MARGS=()
if [ "$N" -ge 1 ]; then
    for ((i = 0; i < N - 1; i++)); do MARGS+=(--old "${DUMPS[$i]}"); done
    MARGS+=(--new "${DUMPS[$((N - 1))]}")
fi

IDX=0

# fail NAME RC CMD...: attribute the failure, show the output tail, exit with RC.
fail() {
    local name=$1 rc=$2
    shift 2
    echo "[$IDX/$TOTAL] $name FAILED (exit $rc)"
    # Show the UNCOVERED table when there is one, else the log tail.
    if grep -q '^## UNCOVERED' "$OUT/$IDX.log"; then
        sed -n '/^## UNCOVERED/,/^## [^U]/p' "$OUT/$IDX.log" | grep -v '^## [^U]' | head -n 25 | sed 's/^/    /'
    else
        tail -n 25 "$OUT/$IDX.log" | sed 's/^/    /'
    fi
    echo "  rerun: $*"
    echo "Stopped at step $IDX ($name); later steps not run."
    exit "$rc"
}

# step NAME HEADLINE_REGEX CMD...: run, stop on a nonzero exit, else print one line.
step() {
    local name=$1 pat=$2 rc
    shift 2
    IDX=$((IDX + 1))
    "$@" > "$OUT/$IDX.log" 2>&1
    rc=$?
    [ "$rc" -ne 0 ] && fail "$name" "$rc" "$@"
    printf '[%d/%d] %-18s ok   %s\n' "$IDX" "$TOTAL" "$name" "$(grep -m1 -E "$pat" "$OUT/$IDX.log")"
}

step manifest '^Findings:' "$PY" "$TOOLS/manifest.py" ${MARGS[@]+"${MARGS[@]}"}
step lbm_ledger '^Ledger' "$PY" "$TOOLS/manifest.py" --ledger check

if [ "$N" -ge 2 ]; then
    step registry_coverage '^Summary:' "$PY" "$TOOLS/registry_diff.py" "$DUMPDIR"
else
    IDX=$((IDX + 1))
    echo "[$IDX/$TOTAL] registry_coverage  skipped (needs two dumps in $DUMPDIR)"
fi

# History coverage: exit 1 = UNCOVERED names; informational unless --strict.
IDX=$((IDX + 1))
"$PY" "$TOOLS/history_names.py" --dumps "$DUMPDIR" > "$OUT/$IDX.log" 2>&1
rc=$?
UNC=$(grep -m1 -oE 'UNCOVERED [0-9]+' "$OUT/$IDX.log")
if [ "$rc" -ge 2 ] || { [ "$rc" -eq 1 ] && [ "$STRICT" -eq 1 ]; }; then
    fail history_coverage "$rc" "$PY" "$TOOLS/history_names.py" --dumps "$DUMPDIR"
fi
printf '[%d/%d] %-18s ok   %s\n' "$IDX" "$TOTAL" history_coverage "${UNC:-no UNCOVERED}$([ "$rc" -eq 1 ] && echo ' (info; --strict fails)')"

step index '^Migration index' "$PY" "$TOOLS/migrate.py" index --check
step python_tests '^Ran ' "$PY" -m unittest discover -s "$TOOLS/tests" -p 'test_*.py'

if [ "$LUA" -eq 0 ]; then
    IDX=$((IDX + 1))
    echo "[$IDX/$TOTAL] busted_specs       skipped (--no-lua)"
elif ! command -v "$BUSTED" > /dev/null 2>&1; then
    IDX=$((IDX + 1))
    echo "[$IDX/$TOTAL] busted_specs FAILED: '$BUSTED' not found (install it or pass --no-lua)"
    exit 2
else
    SPECS=()
    for d in "$MODS"/*/spec; do [ -d "$d" ] && SPECS+=("$d"); done
    step busted_specs '[0-9]+ successes' "$BUSTED" ${SPECS[@]+"${SPECS[@]}"}
fi

# Report stamps: read-only; stale reports warn unless --strict.
RF=()
[ "$STRICT" -eq 0 ] && RF=(--warn-only)
step report_stamps '^Report stamps:' "$PY" "$TOOLS/report_freshness.py" ${RF[@]+"${RF[@]}"}
if grep -q -E '^(STALE|WARNING)' "$OUT/$IDX.log"; then
    sed -n '/^\(STALE\|WARNING\)/,$p' "$OUT/$IDX.log" | sed 's/^/    /'
fi

if [ "$ENGINE" -eq 1 ]; then
    # A baked mod skips live manifests, so run on a copy without it.
    BAKED=$("$PY" "$TOOLS/paths.py" --get baked_mod --rel) || exit 2
    COPY="$OUT/game"
    mkdir -p "$COPY" && cp -a "$ROOT/." "$COPY/" && rm -rf "$COPY/$BAKED" "$COPY/.git"
    step boot_ported '^exit status' "$TOOLS/headless/run.sh" "$COPY" - boot_ported 120
fi

echo "All migration checks passed."
