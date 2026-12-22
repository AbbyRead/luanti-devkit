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
# Generic suites live in migrate_selftest/suites; a project adds its own:
#   --suites-dir DIR   extra suites (and <suite>_defs.lua files); default: the
#                      project's "headless_suites" when that dir exists
#   --adapter FILE     game adapter for dumps; default: "headless_adapter"
#   --game-id ID       id the game dir gets in the run (default migrate_headless)
#   --bare             use no project defaults: generic suites, no adapter
# Env: LUANTI_BIN (server binary), MIGRATE_HEADLESS_PORT (default: a free UDP port),
# MIGRATE_HEADLESS_CONF (extra settings, one "key = value" per line), TMPDIR,
# PYTHON, DEVKIT_ROOT, MIGRATE_PROJECT.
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

GAMEID=migrate_headless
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
if [ "$BARE" = 0 ]; then
    # Project defaults; absent in a project without them.
    [ -n "$SUITES_DIR" ] || { SUITES_DIR=$(P headless_suites 2>/dev/null) && [ -d "$SUITES_DIR" ] || SUITES_DIR=; }
    [ -n "$ADAPTER" ] || { ADAPTER=$(P headless_adapter 2>/dev/null) && [ -f "$ADAPTER" ] || ADAPTER=; }
fi
[ -z "$SUITES_DIR" ] || [ -d "$SUITES_DIR" ] || die "suites dir not found: $SUITES_DIR"
[ -z "$ADAPTER" ] || [ -f "$ADAPTER" ] || die "adapter not found: $ADAPTER"

[ $# -ge 1 ] || die "usage: run.sh [OPTIONS] GAME_DIR [PRISTINE_WORLD|-] [SUITE] [TIMEOUT]"
GAME=$(cd "$1" 2>/dev/null && pwd) || die "game dir not found: $1"
PRISTINE=${2:--}
SUITE=${3:-boot}
TIMEOUT=${4:-120}
PORT=${MIGRATE_HEADLESS_PORT:-}

[ -f "$GAME/game.conf" ] && [ -d "$GAME/mods" ] || die "not a game dir (game.conf, mods/): $GAME"
[[ $SUITE =~ ^[A-Za-z0-9_]+$ ]] || die "bad suite name: $SUITE"
[[ $TIMEOUT =~ ^[0-9]+$ ]] || die "bad timeout: $TIMEOUT"
SELFTEST=$HERE/migrate_selftest
if [ ! -f "$SELFTEST/suites/$SUITE.lua" ] && { [ -z "$SUITES_DIR" ] || [ ! -f "$SUITES_DIR/$SUITE.lua" ]; }; then
    die "no such suite: $SUITE"
fi

find_bin() {
    if [ -n "${LUANTI_BIN:-}" ]; then
        echo "$LUANTI_BIN"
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

RUN=$(mktemp -d "${TMPDIR:-/tmp}/migrate_headless.XXXXXX") || tool_error "cannot make temp dir"
WORLD=$RUN/world
mkdir -p "$RUN/games" "$WORLD/worldmods"
# Own game path, so a bundled game with the same id cannot shadow GAME.
ln -s "$GAME" "$RUN/games/$GAMEID"

if [ "$PRISTINE" != "-" ]; then
    [ -f "$PRISTINE/world.mt" ] || die "no world.mt in pristine world: $PRISTINE"
    cp -a "$PRISTINE/." "$WORLD/"
    rm -rf "$WORLD/worldmods/migrate_selftest" "$WORLD"/selftest_*.json "$WORLD/debug.txt"
    # Drop stale injected copies from old fixtures; they are re-copied below.
    rm -rf "$WORLD/dump.lua" "$WORLD/node_grid.lua" "$WORLD/adapter.lua" "$WORLD/suites_extra"
    mkdir -p "$WORLD/worldmods"
    sed -i '/^gameid *=/d' "$WORLD/world.mt"
    [ -n "$(tail -c1 "$WORLD/world.mt")" ] && echo >>"$WORLD/world.mt"
    echo "gameid = $GAMEID" >>"$WORLD/world.mt"
    echo "load_mod_migrate_selftest = true" >>"$WORLD/world.mt"
else
    cat >"$WORLD/world.mt" <<EOW
gameid = $GAMEID
world_name = migrate_headless
backend = sqlite3
player_backend = sqlite3
auth_backend = sqlite3
mod_storage_backend = sqlite3
load_mod_migrate_selftest = true
EOW
fi
MOD=$WORLD/worldmods/migrate_selftest
cp -a "$SELFTEST" "$MOD" || tool_error "cannot copy the runner mod"
# A line "-- depends: a, b" in <suite>_defs.lua orders the runner after those mods.
DEFS=${SUITES_DIR:-$SELFTEST/suites}/${SUITE}_defs.lua
if [ -f "$DEFS" ]; then
    DEPS=$(sed -n 's/^-- depends: *//p' "$DEFS" | head -n1)
    [[ $DEPS =~ ^[a-z0-9_,\ ]*$ ]] || die "bad depends line in $DEFS"
    [ -z "$DEPS" ] || sed -i "s/^optional_depends = .*/&, $DEPS/" "$MOD/mod.conf"
fi
# Mod security only lets the server read game, mod and world paths, so the dump
# module, the devkit, the adapter and the extra suites are copied into the world.
cp "$TOOLS/dump.lua" "$WORLD/dump.lua" || tool_error "cannot copy dump.lua"
cp "$TOOLS/node_grid.lua" "$WORLD/node_grid.lua" || tool_error "cannot copy node_grid.lua"
[ -z "$ADAPTER" ] || cp "$ADAPTER" "$WORLD/adapter.lua"
[ -z "$SUITES_DIR" ] || cp -a "$SUITES_DIR" "$WORLD/suites_extra"

# The watchdog must fire before the outer timeout so a hang still leaves a result.
if [ "$TIMEOUT" -gt 20 ]; then WATCHDOG=$((TIMEOUT - 15)); else WATCHDOG=$((TIMEOUT / 2)); fi
# Label results by tag or commit, never by game_version (46 reads 45).
LABEL=$(git -C "$GAME" describe --tags --always 2>/dev/null || basename "$GAME")
CONF=$RUN/server.conf
cat >"$CONF" <<EOC
server_announce = false
mg_name = singlenode
migrate_selftest_suite = $SUITE
migrate_selftest_label = $LABEL
migrate_selftest_timeout = $WATCHDOG
migrate_dump_lib = $WORLD/dump.lua
migrate_devkit_lib = $WORLD/node_grid.lua
EOC
[ -z "$ADAPTER" ] || echo "migrate_dump_adapter = $WORLD/adapter.lua" >>"$CONF"
[ -z "$SUITES_DIR" ] || echo "migrate_selftest_suites_dir = $WORLD/suites_extra" >>"$CONF"
# Game settings the project needs (Skyblock Zero: secure.http_mods) come from its file.
[ "$BARE" = 1 ] || { CF=$(P headless_conf 2>/dev/null) && [ -f "$CF" ] && cat "$CF" >>"$CONF"; }
# Nobody joins a headless run: bind IPv4 localhost, which also works without IPv6.
printf '%s\n' "enable_ipv6 = false" "ipv6_server = false" "bind_address = 127.0.0.1" >>"$CONF"
# Suite boot_ported is boot with the ported manifests on.
[ "$SUITE" != boot_ported ] || echo "migrate_ported_manifests = true" >>"$CONF"
# Extra "key = value" lines, newline separated.
[ -z "${MIGRATE_HEADLESS_CONF:-}" ] || printf '%s\n' "$MIGRATE_HEADLESS_CONF" >>"$CONF"

# Pick late to narrow the window in which another process can take the port.
[ -n "$PORT" ] || PORT=$("$PY" "$HERE/free_port.py") || tool_error "cannot pick a free UDP port"

RESULT=$WORLD/selftest_$SUITE.json
LOG=$WORLD/debug.txt
LUANTI_GAME_PATH="$RUN/games" timeout -k 5 "$TIMEOUT" "$BIN" ${MODE_ARGS[@]+"${MODE_ARGS[@]}"} \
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
