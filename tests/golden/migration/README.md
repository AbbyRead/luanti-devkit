# Migration Tool Goldens

Recorded output of the migration tools on their own test repos, used to check
that moving them changes nothing.

    MIGRATE_SRC=../migrate python3 tests/golden/migration/golden.py
    MIGRATE_SRC=../migrate python3 tests/golden/migration/golden.py --record

`expected/` holds one transcript per scenario: command, exit code, output and
every file the command created, changed or removed. Recorded from migrate
`7fde9da`, Python 3.12.

- To check a moved tool, edit `command()` in `golden.py`; leave `expected/`
  alone and read the diff.
- Text that names old paths (`mods/migrate/tools/...`) is compared as is, so
  renaming commands will show up. Re-record only after reviewing the diff.
- Not covered: tools that need a server run (load, probe, legacy tips reports),
  craft_diff, history coverage, Skyblock Zero data.
