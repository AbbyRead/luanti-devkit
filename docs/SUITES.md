# Suites

[Index](../README.md) | [Add a Suite](WRITING_SUITES.md) | [Command Reference](COMMANDS.md) | [Recipes](RECIPES.md)

## Run Directly

| Suite | Purpose |
| --- | --- |
| `boot` | Boots; counts registrations and log problems. |
| `dump` | Registry dump (see [gotchas](TROUBLESHOOTING.md#gotchas)). |
| `devkit_probe` | Which devkit helpers work on this ref. |
| `census` | Places nodes, records which get inventories. `results.meta`: `devkit_version`, `accessibility_rule` (the rule used: the dump's `player_accessible`). |
| `world_grid` | Fills a world with nodes and summarizes. |
| `crusher` | Multi-output crushing checks. |
| `habitat` | Which wall types seal a habitat. |

`fixture_build`, `fixture_verify`, `load`, `world_reopen` and `visual` need
input first. `devkit suites` hides all of these but `visual`; `devkit suites
--all` lists them. See [Need Input First](#need-input-first).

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

For example, `devkit run HEAD world_grid filter=sbz_resources:matter`.

In a game with terrain (hills, a `v7` mapgen), the diagonal plane rises until
every node is in air. `chains` does not: spots that are not air are skipped and
counted as `occupied`, so put it above the landscape (`center=0,200,0`).

## Grid Layouts

| Name | Shape | Default spacing |
| --- | --- | --- |
| `diagonal` | One sloped plane facing a body diagonal, like a pyramid side. Every node shows three faces and touches its neighbors along edges. About as many columns as rows. | 1 |
| `spiral` | Skyblock: Zero only. A flat square spiral level with The Core, one gap between nodes. Never places a second Core. | 2 |
| `chains` | A compact block of diagonal chains. | 2 |

- **diagonal:** the first row is at foot level (the Core's Y+1 by default), 6
  nodes away counting X plus Z. It rises up to 512 nodes to find a height where
  the whole plane is air, and fails if there is none. Rows fill left to right,
  then upward. Liquid sources go in the bottom row, so they do not spill down
  the plane; with more sources than one row holds, some still can.
- **spiral:** starts 2 nodes along +X from the Core and winds counterclockwise.
  An occupied spot is passed over and the node goes further along.
- **spacing:** `diagonal` spreads rows and columns by it, `spiral` uses it as
  the lattice step (2 leaves one gap), `chains` as the distance between chains.

`census`, `world_grid`, `world_reopen` and `devkit_probe` ship in
`headless/devkit_suites/`; `boot`, `dump` and the fixture suites in
`headless/selftest/suites/`. `crusher`, `habitat` and `visual` are Skyblock: Zero
suites: they run when ROOT holds them in its suites folder.

## Suites That Need a Mod

A `-- needs: mod NAME` header line hides the suite from `devkit suites` (not
from `--all`) when ROOT lacks the mod, and `run` exits 64 when REF lacks it.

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
| `visual` | the `sbz_visual_names` setting | `DEVKIT_HEADLESS_CONF` |

To declare a need in your own suite, add a line to its leading comment block:

    -- needs: world-file NAME; run: devkit fixture {ref}
    -- needs: setting KEY; run: COMMAND

`{ref}` becomes the run's ref. `world-file` checks `--from-world`; `setting`
checks `DEVKIT_HEADLESS_CONF`. The `run:` part is optional. A `world-file` line
also hides the suite from `devkit suites` without `--all`.
