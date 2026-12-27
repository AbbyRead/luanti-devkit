#!/usr/bin/env bash
# Replay legacy worlds at HEAD (suite load_migrate), with the ported-manifests
# setting off or on, and reload each to check idempotence.
#
#   load.sh replay [TAGS] off|on [RELOADS] [OUT_DIR]   chain: load, then RELOADS reloads (default 3)
#   load.sh extras off|on [OUT_DIR]                 failure path and recipe check, fresh world
#   load.sh dump off|on [OUT_DIR]                   registry dump with the setting
#
# TAGS is a comma list, or `all` (the default): every release tag. worlds.py
# builds the worlds with `devkit fixture` and caches them; see it for
# MIGRATE_WORLDS, MIGRATE_WORLD_JOBS and the report of releases without a world.
# GAME_DIR is the repo (HEAD); override with MIGRATE_LOAD_GAME. OUT_DIR defaults to
# $TMPDIR/migrate_load. Writes OUT_DIR/<tag>_<setting>/run<N>.json (N = 0 first
# load), OUT_DIR/extras_<setting>.json and OUT_DIR/dump_<setting>.json.
# Each reload starts from the previous run's world (run.sh copies it). Env as
# in run.sh. Exit: 0 ok, 1 a suite failed (results are still written), 2 setup
# (also: a release world that could not be made).
set -u

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
TOOLS=$(cd "$HERE/.." && pwd -P)
PY=${PYTHON:-python3}
P() { "$PY" "$TOOLS/paths.py" --get "$@"; }
ROOT=$(P root) || { echo "load.sh: cannot resolve the project root" >&2; exit 2; }
GAME=${MIGRATE_LOAD_GAME:-$ROOT}
die() {
    echo "load.sh: $*" >&2
    exit 2
}

mode=${1:-}
case $mode in
    replay)
        [ $# -ge 2 ] || die "usage: load.sh replay [TAGS] off|on [RELOADS] [OUT_DIR]"
        TAGS=all
        case $2 in off | on) shift ;; *) TAGS=$2; shift 2 ;; esac
        [ $# -ge 1 ] || die "usage: load.sh replay [TAGS] off|on [RELOADS] [OUT_DIR]"
        ;;
    extras | dump) [ $# -ge 2 ] || die "usage: load.sh $mode off|on [OUT_DIR]"; shift ;;
    *) die "usage: load.sh replay|extras|dump ..." ;;
esac
SETTING=$1
shift
NEEDS=(headless/run.sh)
[ "$mode" = dump ] || NEEDS+=(headless/parse_result.py)
# Built worlds need devkit's fixture command; saved ones do not.
[ "$mode" != replay ] || [ -n "${MIGRATE_WORLDS:-}" ] || NEEDS+=(devkit_fixture.py releases.py)
"$PY" "$TOOLS/external_devkit.py" --require "${0##*/}" "${NEEDS[@]}" || exit 2
case $SETTING in
    off) PORTED=false ;;
    on) PORTED=true ;;
    *) die "setting must be off or on: $SETTING" ;;
esac
if [ "$mode" = replay ]; then
    RELOADS=${1:-3}
    OUT=${2:-${TMPDIR:-/tmp}/migrate_load}
else
    OUT=${1:-${TMPDIR:-/tmp}/migrate_load}
fi
mkdir -p "$OUT" || die "cannot make $OUT"

# One suite run; prints the run dir. $1 world|-, $2 suite, $3 extra conf.
one() {
    MIGRATE_HEADLESS_CONF="migrate_ported_manifests = $PORTED
max_forceloaded_blocks = 1000
$3" "$HERE/run.sh" "$GAME" "$1" "$2" 120 >"$OUT/.last.txt"
    sed -n 's/^run dir: //p' "$OUT/.last.txt"
}

rc=0
# replay TAG WORLD: load, then $RELOADS reloads, results in $OUT/<TAG>_<setting>/.
replay() {
    local d=$OUT/$1_$SETTING world=$2 prev=$2 rd i seed
    rm -rf "$d"
    mkdir -p "$d"
    for ((i = 0; i <= RELOADS; i++)); do
        seed=false
        [ "$i" -eq 0 ] && seed=true
        rd=$(one "$prev" load_migrate "migrate_load_phase = replay
migrate_load_seed = $seed")
        cp "$rd/world/selftest_load_migrate.json" "$d/run$i.json" || die "no result in $rd (see $rd/world/debug.txt)"
        printf '%s %s run%d ' "$1" "$SETTING" "$i"
        "$PY" "$HERE/parse_result.py" "$d/run$i.json" | sed -n '2p'
        [ "${PIPESTATUS[0]}" -eq 0 ] || rc=1
        [ "$prev" = "$world" ] || rm -rf "$(dirname "$prev")"
        # Next run starts from this world; selftest files are stripped by run.sh.
        prev=$rd/world
    done
    rm -rf "$(dirname "$prev")"
}

case $mode in
    extras)
        rd=$(one - load_migrate "migrate_load_phase = extras")
        cp "$rd/world/selftest_load_migrate.json" "$OUT/extras_$SETTING.json" || die "no result in $rd"
        "$PY" "$HERE/parse_result.py" "$OUT/extras_$SETTING.json" | sed -n '1,3p'
        [ "${PIPESTATUS[0]}" -eq 0 ] || rc=1
        rm -rf "$rd"
        ;;
    dump)
        rd=$(one - dump "")
        cp "$rd"/world/registry_*.json "$OUT/dump_$SETTING.json" || die "no dump in $rd"
        rm -rf "$rd"
        ;;
    replay)
        [ "$TAGS" != all ] || TAGS=
        "$PY" "$HERE/worlds.py" --root "$ROOT" --refs "$TAGS" >"$OUT/.worlds.txt"
        worlds_rc=$?
        while IFS=$'\t' read -r tag world; do
            [ -n "$tag" ] || continue
            replay "$tag" "$world"
        done <"$OUT/.worlds.txt"
        [ "$worlds_rc" -eq 0 ] || rc=$worlds_rc
        rm -f "$OUT/.worlds.txt"
        ;;
esac
rm -f "$OUT/.last.txt"
exit $rc
