#!/usr/bin/env bash
# Acceptance test: boot, status, dump and probe a tiny game that holds only
# migrate and one demo mod. The mod is $MIGRATE_SRC, else mods/migrate of the
# project found from here. Needs LUANTI_BIN (see runner.py).
#
#   minimal.sh [OUT_DIR]
#
# Exit: 0 all passed, 1 a check failed, 2 setup failed.
set -u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
TOOLS=$(cd "$HERE/.." && pwd -P)
PY=${PYTHON:-python3}
. "$HERE/lib.sh"
MIGRATE=$("$PY" "$TOOLS/devroot.py") || exit 2
[ -f "$MIGRATE/mod.conf" ] || { echo "minimal.sh: no mod at $MIGRATE (set MIGRATE_SRC)" >&2; exit 2; }
OUT=${1:-$(mktemp -d "${TMPDIR:-/tmp}/migrate_minimal.XXXXXX")} || exit 2
GAME=$OUT/minimal_game

mkdir -p "$GAME/mods/migrate" || exit 2
cp -a "$HERE/minimal_game/." "$GAME/" || exit 2
# Runtime files only: no tools/ or spec/.
cp -a "$MIGRATE"/*.lua "$MIGRATE/mod.conf" "$MIGRATE/locale" "$GAME/mods/migrate/" || exit 2

RC=0
for suite in boot_migrate migrate_status dump; do
    run_suite $'migrate_strict = true\nmigrate_dump_label = minimal' \
        --bare --game-id migrate_minimal "$GAME" - "$suite" 120 >"$OUT/run_$suite.txt"
    [ $? -ne 2 ] || exit 2
    WORLD=$(sed -n 's/^run dir: //p' "$OUT/run_$suite.txt")/world
    "$PY" "$TOOLS/runner.py" --parse "$WORLD" --suite "$suite" || RC=1
    [ "$suite" != dump ] || cp "$WORLD/registry_minimal.json" "$OUT/" || RC=1
done

"$PY" - "$OUT/registry_minimal.json" <<'EOP' || RC=1
import json, sys

d = json.load(open(sys.argv[1]))
want = {"demo:pebble": "demo:stone", "demo:lantern": "demo:lamp", "demo:ruby": "demo:gem"}
got = {k: v for k, v in d["aliases"].items() if v}  # the engine adds empty ones
assert got == want, got
assert "demo:relic" in d["craftitems"], "retired item missing"
assert {"demo:orb", "demo:ball"} <= set(d["entities"]), "entity or stub missing"
assert d["migrate"]["present"] and len(d["migrate"]["entries"]) == 5, d["migrate"]
assert set(d["meta"]["mods"]) <= {"demo", "migrate", "devkit_selftest"}, d["meta"]["mods"]
print("dump content: ok")
EOP

REPORT=$OUT/engine_probes.md "$HERE/probe.sh" --bare "$GAME" "$OUT/probe" || RC=1
echo "results: $OUT"
exit "$RC"
