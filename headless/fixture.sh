#!/usr/bin/env bash
# Build a pristine legacy-world fixture inside one tag, then reload it there.
#
#   fixture.sh TAG GAME_DIR OUT_DIR
#
# GAME_DIR is a worktree of TAG (git worktree add --detach /tmp/wt/TAG TAG).
# $DEVKIT_FIXTURE_NAMES is the name list (devkit_fixture.py makes it).
# Steps: (1) suite fixture_build in a fresh world; (2) suite fixture_verify on a
# COPY, so the pristine world is never written by the reload; (3) keep the world
# as OUT_DIR/TAG when the build passed. The suite results go to
# OUT_DIR/TAG.build.json and OUT_DIR/TAG.verify.json, and "build: ok|failed" and
# "verify: ok|failed" lines are printed.
# Exit: 0 both suites ok, 1 a suite failed, 2 setup failed or the game did not
# start, 3 missing data (no usable names file), 70 tool error (run.sh could not
# launch the server, or the port was taken). Env as in run.sh.
set -u

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
PY=${PYTHON:-python3}
die() {
    echo "fixture.sh: $*" >&2
    exit 2
}
[ $# -eq 3 ] || die "usage: fixture.sh TAG GAME_DIR OUT_DIR"
TAG=$1
GAME=$2
OUT=$3
# Old MIGRATE_* name still works.
NAMES=${DEVKIT_FIXTURE_NAMES:-${MIGRATE_FIXTURE_NAMES:-}}
[ -n "$NAMES" ] && [ -f "$NAMES" ] || { echo "fixture.sh: missing data: no names file (${NAMES:-DEVKIT_FIXTURE_NAMES unset})" >&2; exit 3; }
mkdir -p "$OUT" || die "cannot make $OUT"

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
# failure) and with 3 when a suite reports unusable injected data. SERVER_BAD
# gets the verdict when the run failed, which the result file alone can miss.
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
    SERVER_BAD=
    [ "$rc" -eq 0 ] || SERVER_BAD=${line#*: }
}
# fail_server STEP RC: print why and return 1 when a passing suite's server failed.
fail_server() {
    [ "$2" -eq 0 ] && [ -n "$SERVER_BAD" ] || return "$2"
    echo "fixture.sh: $1 $SERVER_BAD"
    return 1
}

echo "== build $TAG"
run "$GAME" "$SEED/world" fixture_build 120 >/dev/null
check_last
BUILD=$(rundir)/world
"$PY" "$HERE/parse_result.py" "$BUILD" --suite fixture_build
fail_server build $?
BRC=$?
[ ! -f "$BUILD/selftest_fixture_build.json" ] || cp "$BUILD/selftest_fixture_build.json" "$OUT/$TAG.build.json"
if [ ! -f "$BUILD/fixture_manifest.json" ]; then
    echo "build: failed"
    grep -m1 -E 'ERROR\[' "$BUILD/debug.txt" | cut -c1-200 | sed 's/^/fixture.sh: build wrote no manifest: /'
    rm -rf "$SEED"
    exit 1
fi

# Strip run artifacts; what is left is the pristine world.
rm -rf "$BUILD/worldmods" "$BUILD"/selftest_*.json "$BUILD/debug.txt" "$BUILD/dump_registry.lua"
# Injected files are copied in per run; a kept copy would drift.
rm -rf "$BUILD/dump.lua" "$BUILD/node_grid.lua" "$BUILD/adapter.lua" "$BUILD/adapter_base.lua" "$BUILD/suites_extra" "$BUILD"/suites_path_* "$BUILD"/dump_extra_*.lua

echo "== verify $TAG (on a copy)"
run "$GAME" "$BUILD" fixture_verify 120 >/dev/null
check_last
VERIFY=$(rundir)/world
"$PY" "$HERE/parse_result.py" "$VERIFY" --suite fixture_verify
fail_server verify $?
VRC=$?
[ -f "$VERIFY/selftest_fixture_verify.json" ] ||
    grep -m1 -E 'ERROR\[' "$VERIFY/debug.txt" | cut -c21-220 | sed 's/^/fixture.sh: verify wrote no result: /'
[ ! -f "$VERIFY/selftest_fixture_verify.json" ] || cp "$VERIFY/selftest_fixture_verify.json" "$OUT/$TAG.verify.json"

if [ "$BRC" -eq 0 ]; then
    echo "build: ok"
    rm -rf "${OUT:?}/$TAG"
    mkdir -p "$OUT/$TAG"
    cp -a "$BUILD/." "$OUT/$TAG/"
    echo "kept: $OUT/$TAG"
else
    echo "build: failed"
fi
[ "$VRC" -eq 0 ] && echo "verify: ok" || echo "verify: failed"
rm -rf "$SEED"
[ "$BRC" -eq 0 ] && [ "$VRC" -eq 0 ] || exit 1
