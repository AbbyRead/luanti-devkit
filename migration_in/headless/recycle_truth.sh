#!/usr/bin/env bash
# Run suite recycle_truth with migrate_ported_manifests false, then true.
# Needs LUANTI_BIN like run.sh. Exit 1 when a check fails, 2 on setup errors.
#
#   recycle_truth.sh [GAME_DIR]     (default: this repo)
set -u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
TOOLS=$(cd "$HERE/.." && pwd -P)
PY=${PYTHON:-python3}
"$PY" "$TOOLS/external_devkit.py" --require "${0##*/}" headless/run.sh headless/parse_result.py || exit 2
P() { "$PY" "$TOOLS/paths.py" --get "$@"; }
ROOT=$(P root) || { echo "recycle_truth.sh: cannot resolve the project root" >&2; exit 2; }
GAME=${1:-$ROOT}
rc=0
for v in false true; do
    echo "== migrate_ported_manifests = $v"
    OUT=$(MIGRATE_HEADLESS_CONF="migrate_ported_manifests = $v" "$HERE/run.sh" "$GAME" - recycle_truth 120) || {
        echo "$OUT" >&2
        exit 2
    }
    RUN=$(sed -n 's/^run dir: //p' <<<"$OUT")
    "$PY" "$HERE/parse_result.py" "$RUN/world" --suite recycle_truth || rc=1
    rm -rf "$RUN"
done
exit $rc
