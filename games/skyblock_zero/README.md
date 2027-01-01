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
  recipes for suite `load`.
- `util_headless/suites/load_failures_data.lua`, `probe_data.lua`: failure-path
  entities for suite `load` (read only with migrate) and real names for `probe`.
- `util_headless/suites/census_data.lua`, `devkit_probe_data.lua`: groups to
  report and the game global the probe degrades.
- `util_headless/suites/`: the `crusher`, `habitat` and `visual` suites.
- `util_headless/placement.py` (suites `place_seed`, `place_check`): seeds
  legacy entities and stacks with old tags' own code, then checks that `live` and
  `baked` convert them, with ported manifests off and on. It reloads twice and
  repeats on an aged world. `placement.py <game> --tags 44` (about 3 min a tag;
  needs `LUANTI_BIN`; not run by `devkit migration check`).
- `util_headless/server.conf`: settings every headless run of this game needs.
- `spec/`: busted specs that need this game's facts. `port_spec.lua` compares
  the ported manifests with the game's old code; `load_spec.lua` runs
  suite `load` on a stubbed core; `dump_build_spec.lua` runs `dump.lua` with the
  game's adapter. By hand:
  `cd games/skyblock_zero && MIGRATE_SRC=<game>/mods/migrate busted spec`.

## Porting Compat Code to Manifests

Pattern used for the first slice (`sbz_asteroids`, `sbz_resources`,
`drawers`). Reference: the
mod's `docs/MIGRATE_API_DESIGN.md`.

1. **Pick the outcome per call.** Write a `swap` entry (`schema = 2`).
   Literal `core.register_alias(old, new)`: `swap = old, to = new` (the kind
   is inferred from the registry; add `as = "node"` or `"item"` when the target
   loads later). Entity stub that only removes itself: `swap` with `discard`.
   Entity stub that rebuilds the object: `swap` with `to`, plus `convert`,
   `max_unloaded_time` and `drop_empty` as needed. The old
   `kind = ...` entries (`rename_node`, `replace_entity`, ...) are gone; only
   `kind = "adopt"` stays.
2. **Write `<mod>/migrations.lua`** (data only, grammar in
   the mod's `datafile.lua`). `since` is the release that shipped the
   rename; when unknown use the oldest dump that has it and say so in a comment.
   Converters go in `<mod>/migrations_code.lua`, keyed by `convert` id, and
   must not touch the entity object (they get `staticdata, ctx`).
3. **Adopt what the API cannot express.** `kind = "adopt"` declares hand-written
   code (`outcome` alias, lbm or stub, `impl` = file) so validation checks it is
   registered. Use it for hand-written aliases and for stubs with
   node-dependent logic. Declared alias chains flatten on their own.
4. **Gate it while unverified.** Top-level `when_setting = "<bool setting>"`
   loads the manifest only when the setting is true. The old code goes inside
   `if not <same setting> then ... end` (in a file with no `core.settings`, such
   as a standalone test, guard with `core.settings ~= nil and`). Mark
   multi-line blocks with `-- BEGIN legacy compat` / `-- END legacy compat` so
   `port_spec.lua` can run them. Never leave both paths active: they would
   register the same names twice.
5. **Prove equivalence.** Add the old files and names to `port_spec.lua`: it
   parses every literal alias, runs the old entity code in a sandbox and the new
   stubs side by side over a table of staticdata cases, and validates the
   manifests against the HEAD dump. Mutate a target, a name, a limit and a flag
   once to see it fail.
6. **Retire the old code** only after an in-engine check with the setting on:
   delete the gated blocks, the `when_setting` line, the setting in
   `settingtypes.txt` and the matching part of `port_spec.lua`.

Current gate: `migrate_ported_manifests` (default false, so the old code
runs and nothing changes until it is switched on). Set it in `minetest.conf`
and restart. Mods with a gated manifest: `sbz_asteroids`, `sbz_resources`,
`drawers`.

### What the Port Changes (with the Setting On)

Compared with the hand-written code, per `port_spec.lua` and a read of both:

- Same: alias set and targets, entity names, removal rules, conversion order,
  motion copy, the stub keeps its data when the new entity cannot be created.
- Different, by design: each removal logs one `action` line
  (`[migrate] <label>: removed legacy entity (<why>)`), failures are
  rate-limited and name the entry, `add_entity` runs under `pcall` (the old
  code would raise), stubs carry `_migrate` and `_name` fields and a
  `get_staticdata`, stub properties are `physical/pointable/is_visible = false`
  (`drawers:visual` and `emerging_meteorite` were sprites; they remove
  themselves in `on_activate`, so the look is never shown).
- Registered earlier: aliases and stubs are registered when `migrate`
  loads, not when the owning mod loads. Aliases do not need their target yet;
  an alias that points at another mod's alias is not allowed (hence the adopted
  `meteorite_maker`).
- Not ported: `sbz_meteorites:meteorite_maker` (chain, stays hand-written) and `sbz_meteorites:gravitational_attractor_entity` (waits for
  the node, deduplicates; stays hand-written). Both are `adopt` entries.

## Load Report Notes

Extras (screen, sign and smartshop nodes, a garbage-staticdata meteorite) are
seeded in run0 to exercise the every-load LBMs; the smartshop sprite appears on
the first reload and stays at 1. Asteroids keep their velocity, so the harness
forceloads a margin to keep them counted. Check asteroid, drawer visual and
attractor looks by eye.

## Survival Report Markers

`devkit_project.json` here holds the `survival` object for
[`devkit migration survival`](../../docs/migration/SURVIVAL.md): the `(Legacy)`
and `Deprecated` descriptions, the `legacy` and `chem_disabled` groups, the
`ui_logic` menu category, and how CNC shapes, tube states, storinator fill and
crop stages derive from their base.

## Dev Tool Copies

The game's `mods/sbz_devtools/devkit_copy/` holds copies of `node_grid.lua` and
files from `devtools/`, loaded when there is no `util/devkit`. After changing one
of those files here, copy it there: the game's specs fail while they differ.
