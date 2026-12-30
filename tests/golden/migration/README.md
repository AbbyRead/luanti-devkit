# Migration Tool Goldens

Recorded output of the migration tools on their own test repos, used to check
that changes to them keep the output.

    MIGRATE_SRC=../migrate python3 tests/golden/migration/golden.py
    MIGRATE_SRC=../migrate python3 tests/golden/migration/golden.py --record

`expected/` holds one transcript per scenario: command, exit code, output and
every file the command created, changed or removed. Recorded from migrate
`7fde9da`, Python 3.12; hint lines re-recorded for the new command names.

- Manifest modes, read and write, run through `devkit migration manifest`
  (`manifest_words()`); the transcript lines keep the script names.
- Bake commands run as `--bake` and `--baked-check`; their headers and error
  prefix were re-recorded.
- The tools and test repos are in `migration/`; `$MIGRATE_SRC` supplies
  `sweep.lua` and `api.lua`. After a change, leave `expected/` alone and read the diff.
- Printed hints are compared as is, so renaming commands shows up. Re-record
  only after reviewing the diff.
- Not covered here: tools that need a server run (load, probe, legacy tips
  reports), craft_diff, history coverage, Skyblock Zero data. See below.

## Skyblock Zero

Two runners record the same kinds of output from the same game commit. Use the
quick one while working and the full one before changing anything that could
differ between releases. Each has its own pin and expected folder, so move and
re-record both together.

Both runners treat "is not a commit of this repo" and "is not an ancestor of
HEAD" as the same text, since which one the report check prints depends on the
old commits a clone holds.

### Quick: Releases 1, 45 and 51

    python3 tests/golden/migration/golden_sbz.py --game <game clone>
    python3 tests/golden/migration/golden_sbz.py --game <game clone> --record

`expected_skyblock_zero/` covers the static commands, craft_diff and history
coverage, and the legacy tips, load and probe reports. `COMMIT` pins the game
commit, and the game's own `mods/migrate` is used. Delete `COMMIT` and record
every scenario to move to a new one.

- The clone needs its release tags. It is not written to.
- `legacy_tips`, `load` and `probe` need `$LUANTI_BIN`; `static` needs `busted`.
- `--only load` takes about 4 minutes; the others together about 2.
- Load and probe replay releases 1, 45 and 51, not every release.

### Full: Every Release

    . <lua-toolchain>/env.sh
    SBZ_GAME=<game repo> LUANTI_BIN=<luantiserver 5.18.0> \
        python3 tests/golden/migration/skyblock.py [--record]

`expected_skyblock/` holds the static tools, `craft_diff`, history coverage and
the load, probe and legacy tips reports for every release. The game is cloned
at `GAME_COMMIT` with its own `mods/migrate`; move that pin and re-record when
the game's data should change.

- About 40 minutes on one CPU. If one call is capped, repeat with
  `--work DIR --budget SEC` until the exit status is not 3.
- Use a new `DIR` for each run: finished steps are not rebuilt.
- Clock times, ports, temp names and test durations are normalized.
