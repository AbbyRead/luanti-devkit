# Suites

[Index](../README.md) | [Add a Suite](WRITING_SUITES.md) | [Command Reference](COMMANDS.md) | [Recipes](RECIPES.md)

## Run Directly

These work for any game:

| Suite | Purpose |
| --- | --- |
| `boot` | Boots and [keeps running](#late-errors); counts registrations and log problems. |
| `dump` | Registry dump (see [gotchas](TROUBLESHOOTING.md#gotchas)). |
| `devkit_probe` | Which devkit helpers work on this ref. Fails unless every section is ok: checks `api`, `dump_extra`, `grid`, `emerge`, `swap`. Without `devkit_probe_data.lua` no degraded variants run, which is not a failure. |
| `census` | Places nodes, records which get inventories. Arg: `all` (see below). A game with no inventory nodes passes with `counts.with_inventory` = 0. `results.meta`: `devkit_version`, `accessibility_rule` (the rule used: the dump's `player_accessible`), `scope` (`default` or `all`). |
| `world_grid` | Fills a world with nodes and summarizes. |
| `mapgen` | Generates sample areas with a real mapgen (`v7`, fixed seed); counts biomes and nodes. Args: `samples=N`, `spacing=N`. Fails a game without the `mapgen_stone` and `mapgen_water_source` aliases. |

The migration suites (`boot_migrate`, `boot_ported`, `migrate_status`, `probe`,
`retire_textures`) are described in [Verify](migration/VERIFY.md#suites).

`fixture_build`, `fixture_verify`, `load` and `world_reopen` need input first.
`devkit suites` hides them; `devkit suites --all` lists them. See
[Need Input First](#need-input-first).

These exist only for Skyblock: Zero, as they ship in
[`games/skyblock_zero/`](../games/skyblock_zero/README.md):

| Suite | Purpose |
| --- | --- |
| `crusher` | Multi-output crushing checks. |
| `habitat` | Which wall types seal a habitat. |
| `visual` | Visual fields of named items, nodes and entities. [Needs input](#need-input-first), yet `devkit suites` lists it. |
| `place_seed`, `place_check` | Seed legacy entities and stacks, then report them; run by `placement.py`. |

`census` takes one optional argument:

    devkit run HEAD census          # default scope
    devkit run HEAD census all      # every placeable registered node
    devkit run HEAD census -- all   # the same

The default scope is the player-accessible nodes plus the other nodes that have
an `on_construct`. `all` adds the rest of the registered nodes. Neither places
`air`, `ignore`, flowing liquids or drawtypes the grid cannot show. Any other
argument fails the run.

`world_grid` accepts these arguments; a bad or unknown one fails the run:

- `settle=SECONDS`: wait after placing, 0-30, default 2.
- `scope=all`: every registered node, not only the player-accessible ones
  (`scope=accessible`, the default).
- `filter=SUBSTRING`: place only nodes whose name contains SUBSTRING. It may
  hold letters, digits, `_` and `:`, and must not be empty. The match is plain
  text and case-sensitive. If no placeable node matches, the run fails. The
  `accessible` and `skipped_count` numbers in the summary still cover the
  unfiltered list; `placed` follows the filter.

- `layout=NAME`: `diagonal` (default), `spiral` or `chains`; see
  [Grid Layouts](#grid-layouts).
- `center=X,Y,Z`: where the layout is built around, default `0,0,0`.
- `origin=X,Y,Z`: use this as the exact minimum corner instead (`diagonal` and
  `chains`; a diagonal plane then does not rise over terrain). Give one of
  `center` and `origin`, as whole numbers without spaces. The summary records
  the layout and area used (`layout`, `origin`, `maxp`).

For example, `devkit run HEAD world_grid filter=default:stone`.

In a game with terrain (hills, a `v7` mapgen), the diagonal plane rises until
every node is in air. `chains` does not: spots that are not air are skipped and
counted as `occupied`, so put it above the landscape (`center=0,200,0`).

## Grid Layouts

| Name | Shape | Default spacing |
| --- | --- | --- |
| `diagonal` | One sloped plane facing a body diagonal, like a pyramid side. Every node shows three faces and touches its neighbors along edges. About as many columns as rows. | 1 |
| `spiral` | A flat square spiral around a center node, one gap between nodes. Needs `devkit_center_node` or a known one (Skyblock: Zero's Core). | 2 |
| `chains` | A compact block of diagonal chains. | 2 |

- **diagonal:** the first row is at foot level (Y=1 by default, on top of Skyblock: Zero's Core), 6
  nodes away counting X plus Z. It rises up to 512 nodes to find a height where
  the whole plane is air, and fails if there is none. Rows fill left to right,
  then upward. Liquid sources go in the bottom row, so they do not spill down
  the plane; with more sources than one row holds, some still can.
- **spiral:** starts 2 nodes along +X from the center node and winds
  counterclockwise.
  An occupied spot is passed over and the node goes further along.
- **spacing:** `diagonal` spreads rows and columns by it, `spiral` uses it as
  the lattice step (2 leaves one gap), `chains` as the distance between chains.

`census`, `mapgen`, `world_grid`, `world_reopen` and `devkit_probe` ship in
`headless/devkit_suites/`; `boot`, `dump`, `load` and the fixture suites in
`headless/selftest/suites/`. A game adds its own suites in its suites folder;
`games/` holds defaults for particular games ([Setup](SETUP.md)).

## Fixture Data

Suites read game facts from optional `<name>_data.lua` files in a suites
folder. Without one, those checks are skipped. See
`games/skyblock_zero/util_headless/suites/` for a full set.

| File | Keys |
| --- | --- |
| `load_failures_data.lua` | List of `name`, `data`, `expect` (`removed`, `kept`, `converted`, `any`): old entities `load` spawns in extras. Read only when the game has the migrate mod. |
| `load_data.lua` | `watch`, `movers` (entity name substrings); `seed_nodes` (`name` or `group`); `seed_entities` (`name`, `data`); `recipes()` returning `id`, `kind`, `inputs`, `outputs`. |
| `census_data.lua` | `groups`: node groups to report. |
| `devkit_probe_data.lua` | `degrade`: a `global` and its `variants` the dump has to survive. |

`fixture_build` and `fixture_verify` read game facts from an optional
`fixture_data.lua` in a suites folder. It returns a table:

| Key | Meaning |
| --- | --- |
| `storage` | Node, or a list of nodes (first registered wins), whose inventory takes legacy items. Empty slots are padded with copies, so a node that produces items cannot change the list. Needed when `fixture_names.json` lists items. |
| `skip_lists` | Inventory lists left empty on legacy nodes, such as lists a game reads as code. |
| `entity_setup` | By entity name: `at` (position), `velocity`, `make(pos)` returning staticdata. |
| `known_drift` | Node names the game itself changes on load: `old = new`. |
| `entity_drift` | Entities that consume themselves on activation: `name = reason`. |

## Late Errors

`boot` checks the log once the server has been up for 2 s, so a `core.after`
job that fails soon after start is seen. A crash in that time is `unbootable`
`[crash]`, as there is no result yet. To change the time:

    DEVKIT_HEADLESS_CONF='devkit_selftest_run_seconds = 10' devkit run HEAD

Keep it well under `--timeout`. A run has no players, so ABMs and node timers
only run in forceloaded blocks. A `--from-world` release world that is still
frozen stops them, and liquids and falling nodes, and the run warns.
`boot_migrate` and `boot_ported` do not wait.

## Suites That Need a Mod

A `-- needs: mod NAME` header line hides the suite from `devkit suites` (not
from `--all`) when GAME_REPO lacks the mod, and `run` exits 64 when REF lacks it.

## Need Input First

A suite declares its input in a `-- needs:` header line. If the input is
missing, `devkit run` stops before checkout with exit 64 and prints the command
that supplies it. `devkit suites --all` shows the same needs.

| Suite | Needs | Supplied by |
| --- | --- | --- |
| `fixture_build` | `fixture_names.json` in `--from-world` | `devkit fixture REF` |
| `fixture_verify` | `fixture_manifest.json` in `--from-world` | `devkit fixture REF` |
| `load` | `fixture_manifest.json` in `--from-world` | `devkit fixture REF` |
| `world_reopen` | `world_grid_summary.json` in `--from-world` | `--keep-world` run of `world_grid` |
| `visual` | the `sbz_visual_names` (Skyblock: Zero) setting | `DEVKIT_HEADLESS_CONF` |

To declare a need in your own suite, add a line to its leading comment block:

    -- needs: world-file NAME; run: devkit fixture {ref}
    -- needs: setting KEY; run: COMMAND

`{ref}` becomes the run's ref. `world-file` checks `--from-world`; `setting`
checks `DEVKIT_HEADLESS_CONF`. The `run:` part is optional. A `world-file` line
also hides the suite from `devkit suites` without `--all`.
