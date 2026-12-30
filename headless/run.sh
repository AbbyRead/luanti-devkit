#!/usr/bin/env bash
# Run one headless suite on a game dir (HEAD or a git worktree of a tag).
#
#   run.sh [OPTIONS] GAME_DIR [PRISTINE_WORLD|-] [SUITE] [TIMEOUT]
#
# SUITE defaults to "boot", TIMEOUT (seconds) to 120. Exit status is the
# server's (124 or 137 = killed by timeout), or 2 when it stopped before
# launching. Bad arguments print "run.sh: MSG" (devkit kind setup); a tool-side
# failure (binary missing or unstartable, missing libs, no temp dir) prints
# "run.sh: tool error: MSG", which run_outcome.py reads as outcome error.
# The first stdout line is "engine: VERSION" (from --version; "unknown" when
# there is no binary or it does not start).
# Generic suites live in selftest/suites; a project adds its own:
#   --suites-dir DIR   extra suites (and <suite>_defs.lua files); default: the
#                      project's "headless_suites" when that dir exists
#   --adapter FILE     game adapter for dumps; default: "headless_adapter"
# By default devkit's games/<name>/ files load under the game's (see paths.py):
# suites and data by file name, adapter tables by key, and both server.conf
# files, game lines last. --suites-dir or --adapter replaces both of its kind.
#   --game-id ID       id the game dir gets in the run (default devkit_headless)
#   --bare             use no project defaults: generic suites, no adapter
# Env: LUANTI_BIN (server binary), LUANTI_ROOT (its bin/ is searched next),
# DEVKIT_HEADLESS_PORT (default: a free UDP port),
# DEVKIT_HEADLESS_CONF (extra settings, one "key = value" per line), TMPDIR,
# PYTHON, DEVKIT_GAME_REPO, DEVKIT_PROJECT. Old DEVKIT_ROOT and MIGRATE_* names still work.
# DEVKIT_DUMP_EXTRA (":"-separated absolute paths): more Lua files returning
# `{ dump_extra = function(dump, lib) ... end }`, run after the adapter's.
# DEVKIT_SUITES_PATH (":"-separated absolute dirs): more suites (and _defs files),
# for tools that wrap devkit. Generic and project suites of the same name win.
# headless/devkit_suites is always searched, after those.
# A "-- conf: key = value" line in <suite>_defs.lua sets a setting before mods load.
set -u

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
TOOLS=$(cd "$HERE/.." && pwd -P)
PY=${PYTHON:-python3}
# Optional macOS shims (GNU tool names).
[ ! -f "$HERE/mac_compat.sh" ] || . "$HERE/mac_compat.sh"
P() { "$PY" "$TOOLS/paths.py" --get "$@"; }
die() {
    echo "run.sh: $*" >&2
    exit 2
}
# Stop before launching for a reason that says nothing about the game.
tool_error() {
    echo "run.sh: tool error: $*" >&2
    exit 2
}

find_bin() {
    if [ -n "${LUANTI_BIN:-}" ]; then
        echo "$LUANTI_BIN"
        return
    fi
    if [ -n "${LUANTI_ROOT:-}" ] && "$PY" "$TOOLS/paths.py" --luanti-server; then
        return
    fi
    local d=$HERE
    while [ "$d" != / ]; do
        if [ -x "$d/bin/luantiserver" ]; then
            echo "$d/bin/luantiserver"
            return
        fi
        d=$(dirname "$d")
    done
    command -v luantiserver
}
BIN=$(find_bin)
# Report the engine before any check can stop the run, for every outcome.
ENGINE=
if [ -n "$BIN" ] && [ -x "$BIN" ]; then
    ENGINE=$("$BIN" --version 2>/dev/null | sed -nE '1s/^(Luanti|Minetest) ([^ ]+).*/\2/p')
fi
echo "engine: ${ENGINE:-unknown}"

GAMEID=devkit_headless
SUITES_DIR=
ADAPTER=
BARE=0
while [ $# -gt 0 ]; do
    case $1 in
        --suites-dir) SUITES_DIR=${2:?--suites-dir needs a directory}; shift 2 ;;
        --adapter) ADAPTER=${2:?--adapter needs a file}; shift 2 ;;
        --game-id) GAMEID=${2:?--game-id needs an id}; shift 2 ;;
        --bare) BARE=1; shift ;;
        --) shift; break ;;
        -*) die "unknown option: $1" ;;
        *) break ;;
    esac
done
[[ $GAMEID =~ ^[a-z0-9_]+$ ]] || die "bad game id: $GAMEID"
[ -z "$SUITES_DIR" ] || [ -d "$SUITES_DIR" ] || die "suites dir not found: $SUITES_DIR"
[ -z "$ADAPTER" ] || [ -f "$ADAPTER" ] || die "adapter not found: $ADAPTER"
# Existing files of a headless key, devkit's games/ first, then the game's.
L() { "$PY" "$TOOLS/paths.py" --layers "$1" 2>/dev/null; }
# Suite dirs, lowest priority first; the adapter and the one below it.
SUITE_LAYERS=$SUITES_DIR
ADAPTER_BASE=
if [ "$BARE" = 0 ]; then
    # Project defaults; absent in a project without them.
    [ -n "$SUITES_DIR" ] || SUITE_LAYERS=$(L headless_suites)
    if [ -z "$ADAPTER" ]; then
        while IFS= read -r file; do
            [ -f "$file" ] || continue
            ADAPTER_BASE=$ADAPTER
            ADAPTER=$file
        done <<<"$(L headless_adapter)"
    fi
fi
DUMP_EXTRAS=$(printf '%s' "${DEVKIT_DUMP_EXTRA:-}" | tr ':' '\n')
while IFS= read -r extra; do
    [ -z "$extra" ] || [ -f "$extra" ] || die "dump extra not found: $extra"
done <<<"$DUMP_EXTRAS"

SUITES_PATH=$(printf '%s' "${DEVKIT_SUITES_PATH:-}" | tr ':' '\n')
while IFS= read -r dir; do
    [ -z "$dir" ] || [ -d "$dir" ] || die "suites path dir not found: $dir"
done <<<"$SUITES_PATH"
# Built-in suites come last, so the caller's and the project's win.
SUITES_PATH+=$'\n'$HERE/devkit_suites

[ $# -ge 1 ] || die "usage: run.sh [OPTIONS] GAME_DIR [PRISTINE_WORLD|-] [SUITE] [TIMEOUT]"
GAME=$(cd "$1" 2>/dev/null && pwd) || die "game dir not found: $1"
PRISTINE=${2:--}
SUITE=${3:-boot}
TIMEOUT=${4:-120}
PORT=${DEVKIT_HEADLESS_PORT:-${MIGRATE_HEADLESS_PORT:-}}
EXTRA_CONF=${DEVKIT_HEADLESS_CONF:-${MIGRATE_HEADLESS_CONF:-}}

[ -f "$GAME/game.conf" ] && [ -d "$GAME/mods" ] || die "not a game dir (game.conf, mods/): $GAME"
[[ $SUITE =~ ^[A-Za-z0-9_]+$ ]] || die "bad suite name: $SUITE"
[[ $TIMEOUT =~ ^[0-9]+$ ]] || die "bad timeout: $TIMEOUT"
SELFTEST=$HERE/selftest
# Dirs searched for a suite's files, in the runner mod's order.
SEARCH=("$SELFTEST/suites")
PROJECT_SEARCH=()
while IFS= read -r dir; do
    [ ! -d "$dir" ] || PROJECT_SEARCH=("$dir" ${PROJECT_SEARCH[@]+"${PROJECT_SEARCH[@]}"})
done <<<"$SUITE_LAYERS"
SEARCH+=(${PROJECT_SEARCH[@]+"${PROJECT_SEARCH[@]}"})
while IFS= read -r dir; do
    [ -z "$dir" ] || SEARCH+=("$dir")
done <<<"$SUITES_PATH"
# find_suite_file NAME: print the first search dir's NAME.
find_suite_file() {
    local dir
    for dir in "${SEARCH[@]}"; do
        [ ! -f "$dir/$1" ] || { echo "$dir/$1"; return 0; }
    done
    return 1
}
find_suite_file "$SUITE.lua" >/dev/null || die "no such suite: $SUITE"

[ -n "$BIN" ] && [ -x "$BIN" ] || tool_error "Luanti server binary missing (set LUANTI_BIN)"
case $(uname -s) in
    Linux)
        if command -v ldd >/dev/null 2>&1; then
            MISSING=$(ldd "$BIN" 2>&1 | grep 'not found' || true)
            [ -z "$MISSING" ] || tool_error "server cannot start, missing libs (see install-deps.sh): $(printf '%s' "$MISSING" | tr '\n' ';')"
        fi
        ;;
    Darwin)
        LIBS=$(otool -L "$BIN" 2>&1) || tool_error "otool -L failed (are the Xcode Command Line Tools installed?): $(printf '%s' "$LIBS" | tr '\n' ';')"
        # Check absolute paths only: system libs may exist just in the dyld cache,
        # weak libs are optional, and --version covers @rpath and friends.
        MISSING=$(printf '%s\n' "$LIBS" |
            sed -n '/weak)$/d; s/^[[:space:]]*\(\/.*\) (compatibility .*/\1/p' |
            grep -Ev '^(/usr/lib|/System)/' |
            while IFS= read -r lib; do [ -e "$lib" ] || echo "$lib"; done)
        [ -z "$MISSING" ] || tool_error "server cannot start, missing libs: $(printf '%s' "$MISSING" | tr '\n' ';')"
        ;;
    *)
        echo "run.sh: no library check for platform '$(uname -s)'" >&2
        ;;
esac
"$BIN" --version >/dev/null 2>&1 || tool_error "server does not start: $BIN"
# Only client builds list --server; without it they open the main menu.
MODE_ARGS=()
if grep -Eq -- '^[[:space:]]*--server([[:space:]]|$)' <<<"$("$BIN" --help 2>&1)"; then
    MODE_ARGS=(--server)
    echo "run.sh: binary: $BIN (client build, passing --server)" >&2
else
    echo "run.sh: binary: $BIN (server build)" >&2
fi

RUN=$(mktemp -d "${TMPDIR:-/tmp}/devkit_headless.XXXXXX") || tool_error "cannot make temp dir"
WORLD=$RUN/world
mkdir -p "$RUN/games" "$WORLD/worldmods"
# Own game path, so a bundled game with the same id cannot shadow GAME.
ln -s "$GAME" "$RUN/games/$GAMEID"

if [ "$PRISTINE" != "-" ]; then
    [ -f "$PRISTINE/world.mt" ] || die "no world.mt in pristine world: $PRISTINE"
    cp -a "$PRISTINE/." "$WORLD/"
    rm -rf "$WORLD/worldmods/devkit_selftest" "$WORLD/worldmods/migrate_selftest" "$WORLD"/selftest_*.json "$WORLD/debug.txt"
    # Drop stale injected copies from old fixtures; they are re-copied below.
    rm -rf "$WORLD/dump.lua" "$WORLD/node_grid.lua" "$WORLD/adapter.lua" "$WORLD/adapter_base.lua" "$WORLD/suites_extra" "$WORLD"/suites_path_* "$WORLD"/dump_extra_*.lua
    mkdir -p "$WORLD/worldmods"
    sed -i -E '/^(gameid|load_mod_(devkit|migrate)_selftest) *=/d' "$WORLD/world.mt"
    [ -n "$(tail -c1 "$WORLD/world.mt")" ] && echo >>"$WORLD/world.mt"
    echo "gameid = $GAMEID" >>"$WORLD/world.mt"
    echo "load_mod_devkit_selftest = true" >>"$WORLD/world.mt"
    # A release world saves its freeze in mod storage, so it stays frozen here.
    if [ -f "$WORLD/worldmods/showcase/freeze.lua" ] && [ -f "$WORLD/mod_storage.sqlite" ]; then
        "$PY" - "$WORLD/mod_storage.sqlite" <<'EOP'
import sqlite3
import sys

query = "select value from entries where modname = 'showcase' and key = ?"
row = sqlite3.connect(sys.argv[1]).execute(query, (b"frozen",)).fetchone()
if row and row[0] in (b"1", "1"):
    print("run.sh: warning: this world is frozen, so late errors in ABMs, node timers, "
          "liquids and falling nodes may be missed", file=sys.stderr)
EOP
    fi
else
    cat >"$WORLD/world.mt" <<EOW
gameid = $GAMEID
world_name = devkit_headless
backend = sqlite3
player_backend = sqlite3
auth_backend = sqlite3
mod_storage_backend = sqlite3
load_mod_devkit_selftest = true
EOW
fi
MOD=$WORLD/worldmods/devkit_selftest
cp -a "$SELFTEST" "$MOD" || tool_error "cannot copy the runner mod"
# A line "-- depends: a, b" in <suite>_defs.lua orders the runner after those mods.
if DEFS=$(find_suite_file "${SUITE}_defs.lua"); then
    DEPS=$(sed -n 's/^-- depends: *//p' "$DEFS" | head -n1)
    [[ $DEPS =~ ^[a-z0-9_,\ ]*$ ]] || die "bad depends line in $DEFS"
    [ -z "$DEPS" ] || echo "optional_depends = $DEPS" >>"$MOD/mod.conf"
fi
# Mod security only lets the server read game, mod and world paths, so the dump
# module, the devkit, the adapter and the extra suites are copied into the world.
cp "$TOOLS/dump.lua" "$WORLD/dump.lua" || tool_error "cannot copy dump.lua"
cp "$TOOLS/node_grid.lua" "$WORLD/node_grid.lua" || tool_error "cannot copy node_grid.lua"
[ -z "$ADAPTER" ] || cp "$ADAPTER" "$WORLD/adapter.lua"
[ -z "$ADAPTER_BASE" ] || cp "$ADAPTER_BASE" "$WORLD/adapter_base.lua"
# Later layers replace files of the same name.
while IFS= read -r dir; do
    [ -d "$dir" ] || continue
    mkdir -p "$WORLD/suites_extra" && cp -a "$dir/." "$WORLD/suites_extra/" || tool_error "cannot copy $dir"
done <<<"$SUITE_LAYERS"
EXTRA_COUNT=0
while IFS= read -r extra; do
    [ -n "$extra" ] || continue
    EXTRA_COUNT=$((EXTRA_COUNT + 1))
    cp "$extra" "$WORLD/dump_extra_$EXTRA_COUNT.lua" || tool_error "cannot copy $extra"
done <<<"$DUMP_EXTRAS"
PATH_COUNT=0
while IFS= read -r dir; do
    [ -n "$dir" ] || continue
    PATH_COUNT=$((PATH_COUNT + 1))
    cp -a "$dir" "$WORLD/suites_path_$PATH_COUNT" || tool_error "cannot copy $dir"
done <<<"$SUITES_PATH"

# Opt-in shims for old releases (devkit_compat.py).
if [ -n "${DEVKIT_COMPAT:-}" ]; then
    "$PY" "$TOOLS/devkit_compat.py" "$WORLD" || die "bad DEVKIT_COMPAT"
    sed -i -E '/^load_mod_devkit_compat *=/d' "$WORLD/world.mt"
    echo "load_mod_devkit_compat = true" >>"$WORLD/world.mt"
    echo "run.sh: compat: $DEVKIT_COMPAT" >&2
else
    rm -rf "$WORLD/worldmods/devkit_compat"
fi

# The watchdog must fire before the outer timeout so a hang still leaves a result.
if [ "$TIMEOUT" -gt 20 ]; then WATCHDOG=$((TIMEOUT - 15)); else WATCHDOG=$((TIMEOUT / 2)); fi
# Label results by tag or commit, never by game_version (it can lag).
LABEL=$(git -C "$GAME" describe --tags --always 2>/dev/null || basename "$GAME")
CONF=$RUN/server.conf
cat >"$CONF" <<EOC
server_announce = false
mg_name = singlenode
devkit_selftest_suite = $SUITE
devkit_selftest_label = $LABEL
devkit_selftest_timeout = $WATCHDOG
devkit_dump_lib = $WORLD/dump.lua
devkit_lib = $WORLD/node_grid.lua
EOC
[ -z "$ADAPTER" ] || echo "devkit_dump_adapter = $WORLD/adapter.lua" >>"$CONF"
[ -z "$ADAPTER_BASE" ] || echo "devkit_dump_adapter_base = $WORLD/adapter_base.lua" >>"$CONF"
[ "$EXTRA_COUNT" = 0 ] || echo "devkit_dump_extra_count = $EXTRA_COUNT" >>"$CONF"
[ ! -d "$WORLD/suites_extra" ] || echo "devkit_selftest_suites_dir = $WORLD/suites_extra" >>"$CONF"
[ "$PATH_COUNT" = 0 ] || echo "devkit_selftest_path_count = $PATH_COUNT" >>"$CONF"
# Game settings the project needs (Skyblock Zero: secure.http_mods) come from its file.
if [ "$BARE" = 0 ]; then
    while IFS= read -r file; do
        [ -f "$file" ] || continue
        cat "$file" >>"$CONF"
        # A missing final newline must not join two settings.
        [ -z "$(tail -c1 "$file")" ] || echo >>"$CONF"
    done <<<"$(L headless_conf)"
fi
# Nobody joins a headless run: bind IPv4 localhost, which also works without IPv6.
printf '%s\n' "enable_ipv6 = false" "ipv6_server = false" "bind_address = 127.0.0.1" >>"$CONF"
# The suite's own "-- conf:" lines; the caller's lines below still win.
[ -z "${DEFS:-}" ] || sed -n 's/^-- conf: *//p' "$DEFS" >>"$CONF"
# Extra "key = value" lines, newline separated.
[ -z "$EXTRA_CONF" ] || printf '%s\n' "$EXTRA_CONF" >>"$CONF"
# Compat: rename old harness keys in place, so the last line still wins.
sed -i -E 's/^([[:space:]]*)migrate_devkit_lib([[:space:]]*=)/\1devkit_lib\2/
    s/^([[:space:]]*)migrate_(selftest|dump|load|fixture)_/\1devkit_\2_/' "$CONF"

# Pick late to narrow the window in which another process can take the port.
[ -n "$PORT" ] || PORT=$("$PY" "$HERE/free_port.py") || tool_error "cannot pick a free UDP port"

RESULT=$WORLD/selftest_$SUITE.json
LOG=$WORLD/debug.txt
# Releases before 5.10 read only the MINETEST_ name.
LUANTI_GAME_PATH="$RUN/games" MINETEST_GAME_PATH="$RUN/games" timeout -k 5 "$TIMEOUT" "$BIN" ${MODE_ARGS[@]+"${MODE_ARGS[@]}"} \
    --config "$CONF" --world "$WORLD" --gameid "$GAMEID" --port "$PORT" \
    --logfile "$LOG" --quiet --color never </dev/null >"$RUN/console.txt" 2>&1
STATUS=$?

echo "label: $LABEL"
echo "run dir: $RUN"
echo "log: $LOG"
echo "console: $RUN/console.txt"
if [ -f "$RESULT" ]; then
    echo "result: $RESULT"
else
    echo "result: MISSING ($RESULT)"
fi
echo "exit status: $STATUS"
exit "$STATUS"
