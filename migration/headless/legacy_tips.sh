#!/usr/bin/env bash
# Regenerate reports/legacy_tooltips.md: run suite legacy_tips with the ported
# manifests off and on, then render the report. Needs LUANTI_BIN like run.sh.
#
#   legacy_tips.sh [GAME_DIR]     (default: this repo)
set -u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
TOOLS=$(cd "$HERE/.." && pwd -P)
PY=${PYTHON:-python3}
. "$HERE/lib.sh"
P() { "$PY" "$TOOLS/../paths.py" --get "$@"; }
GAME_REPO=$(P game_repo) || { echo "legacy_tips.sh: cannot resolve the game repo" >&2; exit 2; }
GAME=${1:-$GAME_REPO}
OUT=$(mktemp -d "${TMPDIR:-/tmp}/migrate_legacy_tips.XXXXXX") || exit 2
RUN=
trap 'rm -rf "$OUT" ${RUN:+"$RUN"}' EXIT
die() {
    echo "legacy_tips.sh: $2" >&2
    exit "$1"
}

for v in false true; do
    run_suite "migrate_ported_manifests = $v" "$GAME" - legacy_tips 120 >"$OUT/run.txt"
    status=$?
    RUN=$(sed -n 's/^run dir: //p' "$OUT/run.txt")
    if [ "$status" != 0 ]; then
        cat "$OUT/run.txt" >&2
        die 2 "server run failed with status $status (ported $v)"
    fi
    "$PY" "$TOOLS/runner.py" --parse "$RUN/world" --suite legacy_tips >"$OUT/parse.txt" || {
        cat "$OUT/parse.txt" >&2
        die 1 "suite legacy_tips failed (ported $v)"
    }
    cp "$RUN"/world/legacy_tips_*.json "$OUT/$v.json" || die 1 "the suite wrote no legacy_tips_*.json (ported $v)"
    rm -rf "$RUN"
    RUN=
done
"$PY" "$TOOLS/legacy_tips_report.py" "$OUT/false.json" "$OUT/true.json" \
    --out "$(cd "$GAME" && pwd)/$(P reports --rel)/legacy_tooltips.md" || die 1 "cannot write the report"
