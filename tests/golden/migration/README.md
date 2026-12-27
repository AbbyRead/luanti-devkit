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
- Text that names old paths (`mods/migrate/tools/...`) is compared as is, so
  renaming commands will show up. Re-record only after reviewing the diff.
- Not covered: tools that need a server run (load, probe, legacy tips reports),
  craft_diff, history coverage, Skyblock Zero data.
