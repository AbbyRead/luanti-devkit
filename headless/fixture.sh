#!/usr/bin/env bash
# Build a pristine legacy-world fixture inside one tag, then reload it there.
#
#   fixture.sh TAG GAME_DIR [OUT_DIR]
#
# GAME_DIR is a worktree of TAG (git worktree add --detach /tmp/wt/TAG TAG).
# Steps: (1) suite fixture_build in a fresh world, names from
# fixture_names/TAG.json; (2) keep the world under OUT_DIR/TAG (default
# <headless_worlds>/TAG) when it is <= $DEVKIT_FIXTURE_MAX_KB (default 2048),
# else delete it; (3) suite fixture_verify on a COPY, so the pristine world
# is never written by the reload. $DEVKIT_FIXTURE_NAMES overrides the names file.
# Exit: 0 both suites ok, 1 a suite failed, 2 setup failed or the game did not
# start, 3 missing data (no usable names file), 70 tool error (run.sh could not
# launch the server, or the port was taken). Env as in run.sh.
set -u

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
TOOLS=$(cd "$HERE/.." && pwd -P)
PY=${PYTHON:-python3}
P() { "$PY" "$TOOLS/paths.py" --get "$@"; }
ROOT=$(P root) || { echo "fixture.sh: cannot resolve the project root" >&2; exit 2; }
die() {
    echo "fixture.sh: $*" >&2
    exit 2
}
[ $# -ge 2 ] || die "usage: fixture.sh TAG GAME_DIR [OUT_DIR]"
TAG=$1
GAME=$2
WORLDS=$(P headless_worlds) || die "cannot resolve headless_worlds"
OUT=${3:-$WORLDS}
# Old MIGRATE_* names still work.
MAXKB=${DEVKIT_FIXTURE_MAX_KB:-${MIGRATE_FIXTURE_MAX_KB:-2048}}
NAMES=${DEVKIT_FIXTURE_NAMES:-${MIGRATE_FIXTURE_NAMES:-$(dirname "$WORLDS")/fixture_names/$TAG.json}}
[ -f "$NAMES" ] || { echo "fixture.sh: missing data: missing $NAMES (run fixture_names.py)" >&2; exit 3; }

SEED=$(mktemp -d "${TMPDIR:-/tmp}/devkit_fixture_seed.XXXXXX") || die "no temp dir"
# Keep run logs out of this dir: run.sh copies all of it into the world.
mkdir "$SEED/world" || die "no seed world dir"
cp "$NAMES" "$SEED/world/fixture_names.json"
cat >"$SEED/world/world.mt" <<EOW
gameid = devkit_headless
world_name = devkit_fixture_$TAG
backend = sqlite3
player_backend = sqlite3
auth_backend = sqlite3
mod_storage_backend = sqlite3
EOW

# last.txt holds stdout and stderr of run.sh (stderr also stays on stderr).
run() {
    "$HERE/run.sh" "$@" 2>"$SEED/last.err" | tee "$SEED/last.txt"
    cat "$SEED/last.err" >&2
    cat "$SEED/last.err" >>"$SEED/last.txt"
}
rundir() { sed -n 's/^run dir: //p' "$SEED/last.txt"; }
# Stop with 70 when the last run says nothing about the tag (tool error, bind
# failure) and with 3 when a suite reports unusable injected data.
check_last() {
    local line rc
    line=$("$PY" "$HERE/run_outcome.py" --ref "$TAG" --run-output "$SEED/last.txt")
    rc=$?
    if [ "$rc" -eq 70 ]; then
        echo "fixture.sh: tool error: ${line#*- }" >&2
        rm -rf "$SEED"
        exit 70
    fi
    if [ "$rc" -eq 1 ] && [[ $line == *"[missing_data]"* ]]; then
        echo "fixture.sh: ${line#*- }" >&2
        rm -rf "$SEED"
        exit 3
    fi
}

echo "== build $TAG"
run "$GAME" "$SEED/world" fixture_build 120 >/dev/null
check_last
BUILD=$(rundir)/world
"$PY" "$HERE/parse_result.py" "$BUILD" --suite fixture_build
BRC=$?
[ -f "$BUILD/fixture_manifest.json" ] || die "build wrote no manifest (see $BUILD/debug.txt)"

# Strip run artifacts; what is left is the pristine world.
rm -rf "$BUILD/worldmods" "$BUILD"/selftest_*.json "$BUILD/debug.txt" "$BUILD/dump_registry.lua"
# Injected files are copied in per run; a kept copy would drift.
rm -rf "$BUILD/dump.lua" "$BUILD/node_grid.lua" "$BUILD/adapter.lua" "$BUILD/suites_extra" "$BUILD"/suites_path_* "$BUILD"/dump_extra_*.lua
KB=$(du -sk "$BUILD" | cut -f1)
echo "pristine world: ${KB} KB (limit ${MAXKB} KB)"

echo "== verify $TAG (on a copy)"
run "$GAME" "$BUILD" fixture_verify 120 >/dev/null
check_last
"$PY" "$HERE/parse_result.py" "$(rundir)/world" --suite fixture_verify
VRC=$?

if [ "$KB" -le "$MAXKB" ]; then
    rm -rf "${OUT:?}/$TAG"
    mkdir -p "$OUT/$TAG"
    cp -a "$BUILD/." "$OUT/$TAG/"
    echo "kept: $OUT/$TAG"
else
    echo "too big, not kept. Regenerate with:"
    echo "  $0 $TAG /tmp/wt/$TAG"
fi
rm -rf "$SEED"
[ "$BRC" -eq 0 ] && [ "$VRC" -eq 0 ] || exit 1
