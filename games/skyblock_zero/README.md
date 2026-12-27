# Skyblock Zero Data

Defaults for one game. devkit loads this folder on its own when the game's
`game.conf` has `name = skyblock_zero` (or no name, in a folder of that name).
Nothing needs copying into the game.

The layout is that of a game repo's project files. The game repo wins:

| Here | With the game repo's |
| --- | --- |
| `devkit_project.json` (none yet) | Keys merge; the game's value wins. |
| Suites and data files | Union by file name; the game's file replaces this one. |
| `adapter.lua` (none yet) | Tables merge by key; the game's key wins. |
| `server.conf` | Both apply, the game's lines last. |
| `spec/` | Runs as its own `devkit migration check` step. |
| `fixture_expected.json` (none yet) | The game's replaces this one. |

A game's files are read from its `headless_*` paths, by default
`util_headless/` or `migration/headless/`. devkit never writes here: new files,
including `devkit fixture --record`, go to the game repo. `--bare` skips both.

A game's `migrate_adapter.lua` is runtime code and stays in the game.

## Files

- `util_headless/suites/fixture_data.lua`: storage node, entity setup and known
  drifts for `fixture_build` and `fixture_verify`.
- `util_headless/suites/load_data.lua`: watched entities, seed nodes and custom
  recipes for `load`.
  `load_migrate` reads it too.
- `util_headless/suites/load_failures_data.lua`, `probe_data.lua`: failure-path
  entities and real names for the migration load and probe suites.
- `util_headless/suites/census_data.lua`, `devkit_probe_data.lua`: groups to
  report and the game global the probe degrades.
- `util_headless/suites/`: the `crusher`, `habitat` and `visual` suites.
- `util_headless/server.conf`: settings every headless run of this game needs.
- `spec/`: busted specs that need this game's facts. `port_spec.lua` compares
  the ported manifests with the game's old code; `load_migrate_spec.lua` runs
  the `load_migrate` suite on a stubbed core. By hand:
  `cd games/skyblock_zero && MIGRATE_SRC=<game>/mods/migrate busted spec`.
