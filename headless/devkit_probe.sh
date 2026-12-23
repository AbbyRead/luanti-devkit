#!/usr/bin/env bash
# Probe the devkit building blocks (node_grid, dump_extra, emerge_area,
# swap_node) on ONE ref, headless. Throwaway: Phase 0 of the devkit.
#
#   devkit_probe.sh [--out DIR] REF [TIMEOUT]
#
# REF is a tag/commit (worktree under $DEVKIT_WT, default /tmp/devkit_wt) or
# HEAD (the project root). A worktree added under the default is removed on exit. TIMEOUT (seconds, default 240) bounds the server run.
# Writes DIR/<REF>.json (default DIR: /tmp/devkit_out) and prints one line:
# "<ref>: <ok|unsupported|unbootable|error> - <reason>". Exit 0 unless setup
# failed; 70 for outcome error (tool or port problem): nothing is recorded.
# node_grid.lua is copied from $NODE_GRID (default node_grid.lua at the repo root).
set -u

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
# Optional macOS shims (GNU tool names).
[ ! -f "$HERE/mac_compat.sh" ] || . "$HERE/mac_compat.sh"
# Stop early: a missing timeout would be recorded as the ref failing.
command -v timeout >/dev/null || {
    echo "devkit_probe.sh: tool error: timeout not found (on macOS, put GNU coreutils on PATH)" >&2
    exit 70
}
ROOT=$(python3 "$HERE/../paths.py" --get root) || exit 2
OUT=/tmp/devkit_out
if [ "${1:-}" = --out ]; then OUT=${2:?--out needs a directory}; shift 2; fi
REF=${1:?usage: devkit_probe.sh [--out DIR] REF [TIMEOUT]}
TIMEOUT=${2:-240}
[[ $REF =~ ^[A-Za-z0-9_.-]+$ ]] || { echo "bad ref: $REF" >&2; exit 2; }
NODE_GRID=${NODE_GRID:-$HERE/../node_grid.lua}
mkdir -p "$OUT"

if [ "$REF" = HEAD ]; then
    GAME=$ROOT
else
    GAME=${DEVKIT_WT:-/tmp/devkit_wt}/$REF
    if [ ! -d "$GAME" ]; then
        mkdir -p "$(dirname "$GAME")"
        git -C "$ROOT" worktree add -q --detach "$GAME" "$REF" 2>"$OUT/$REF.setup.txt" ||
            { echo "$REF: cannot check out" >&2; exit 2; }
        # Remove what this run added; an explicit DEVKIT_WT is a kept cache.
        if [ -z "${DEVKIT_WT:-}" ]; then
            trap 'git -C "$ROOT" worktree remove --force "$GAME" 2>/dev/null' EXIT
            trap 'exit 130' INT TERM HUP
        fi
    fi
fi

SUITES=$(mktemp -d "${TMPDIR:-/tmp}/devkit_suites.XXXXXX")
cp "$HERE"/devkit_suites/*.lua "$SUITES/"
cp "$NODE_GRID" "$SUITES/node_grid.lua"

# Project defaults (adapter, server.conf) apply; only the suites dir is ours.
timeout -k 5 $((TIMEOUT + 10)) "$HERE/run.sh" --suites-dir "$SUITES" "$GAME" - devkit_probe "$TIMEOUT" \
    >"$OUT/$REF.run.txt" 2>&1
rm -rf "$SUITES"

python3 "$HERE/devkit_probe.py" classify --ref "$REF" --run-output "$OUT/$REF.run.txt" --out "$OUT"
