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
ROOT=$(P root) || { echo "legacy_tips.sh: cannot resolve the project root" >&2; exit 2; }
GAME=${1:-$ROOT}
OUT=$(mktemp -d "${TMPDIR:-/tmp}/migrate_legacy_tips.XXXXXX") || exit 2

for v in false true; do
    run_suite "migrate_ported_manifests = $v" "$GAME" - legacy_tips 120 >"$OUT/run_$v.txt" || {
        cat "$OUT/run_$v.txt" >&2
        exit 2
    }
    RUN=$(sed -n 's/^run dir: //p' "$OUT/run_$v.txt")
    "$PY" "$TOOLS/runner.py" --parse "$RUN/world" --suite legacy_tips >/dev/null || exit 1
    cp "$RUN"/world/legacy_tips_*.json "$OUT/$v.json"
    rm -rf "$RUN"
done
"$PY" "$TOOLS/legacy_tips_report.py" "$OUT/false.json" "$OUT/true.json" \
    --out "$(cd "$GAME" && pwd)/$(P reports --rel)/legacy_tooltips.md"
rm -rf "$OUT"
