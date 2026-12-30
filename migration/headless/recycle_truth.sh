#!/usr/bin/env bash
# Run suite recycle_truth with migrate_ported_manifests false, then true.
# Needs LUANTI_BIN like run.sh. Exit 1 when a check fails, 2 on setup errors.
#
#   recycle_truth.sh [GAME_DIR]     (default: this repo)
set -u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
TOOLS=$(cd "$HERE/.." && pwd -P)
PY=${PYTHON:-python3}
. "$HERE/lib.sh"
P() { "$PY" "$TOOLS/../paths.py" --get "$@"; }
GAME_REPO=$(P game_repo) || { echo "recycle_truth.sh: cannot resolve the game repo" >&2; exit 2; }
GAME=${1:-$GAME_REPO}
rc=0
for v in false true; do
    echo "== migrate_ported_manifests = $v"
    OUT=$(run_suite "migrate_ported_manifests = $v" "$GAME" - recycle_truth 120) || {
        echo "$OUT" >&2
        exit 2
    }
    RUN=$(sed -n 's/^run dir: //p' <<<"$OUT")
    "$PY" "$TOOLS/runner.py" --parse "$RUN/world" --suite recycle_truth || rc=1
    rm -rf "$RUN"
done
exit $rc
