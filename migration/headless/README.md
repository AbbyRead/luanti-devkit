# mods/migrate/tools/headless

Log-based testing with a real Luanti server: no player, no mouse, no visuals.
A suite runs inside a throwaway world, writes one JSON file and shuts the
server down. Results are "verified headless"; look-and-feel and player-join
behavior stay with the user.

The runner and the generic suites (`boot`, `dump`, `fixture_*`, `load`) come
from [devkit](../../docs/DEVKIT_GUIDE.md), a separate download. Everything here
needs it. This folder holds `migrate`'s scripts around that runner; its suites
are in devkit's `headless/devkit_suites/`. A game adds its own suites, server config, adapter
and replay worlds in the directories named by `migrate_project.json`
(`headless_suites`, `headless_conf`, `headless_adapter`).

Without devkit, each script here exits 2 before it does any work, with one
message: `SCRIPT: tool error: needs devkit.` and the ways to supply it (see
[Where devkit Comes From](../../docs/DEVKIT_GUIDE.md#where-devkit-comes-from)).
A `devkit_dir` or `MIGRATE_DEVKIT` that holds no devkit is the same error; no
other copy is tried. So is a devkit that lacks a file the script uses
(`headless/run.sh`, `headless/parse_result.py`): the message names the folder and
the missing files.

## Run

`devkit migration verify [boot|load|probe|textures|minimal]` runs these; see
`devkit migration verify --help`.

    mods/migrate/tools/headless/run.sh GAME_DIR [PRISTINE_WORLD|-] [SUITE] [TIMEOUT]
    python3 mods/migrate/tools/headless/parse_result.py RESULT.json|WORLD_DIR [--suite NAME]

`run.sh` is a shim: it finds devkit (as `migrate devkit` does) and replaces
itself with devkit's `headless/run.sh`, adding `migrate`'s suites and dump
sections, `DEVKIT_ROOT` and `LUANTI_BIN` (`bin/luantiserver` above `migrate`)
unless already set. Arguments, options, environment, output and exit status are
devkit's; read the header of its `headless/run.sh`. `MIGRATE_HEADLESS_CONF` and
`MIGRATE_HEADLESS_PORT` still work.

- `GAME_DIR`: the game repo (HEAD) or a git worktree of a tag, made outside the
  repo: `git worktree add --detach /tmp/wt/TAG TAG`.
- `PRISTINE_WORLD`: a world dir to copy (needs `world.mt`), or `-` for a fresh
  one. The original is never touched.

`parse_result.py` is devkit's printer plus the `migrate` line. It exits 0 when the suite is ok, 1 when it ran but failed, and 2
when the result is missing or invalid (the server died or hung first).

## Suites

| Suite | Result |
| --- | --- |
| `boot_migrate` | `boot` plus a finished `migrate` with 0 errors. |
| `boot_ported` | `boot_migrate` with `migrate_ported_manifests = true`: the gate is open, live entries registered (only without a baked mod, else `results.baked_present` names it) and 0 errors. |
| `load_migrate` | Replays a fixture world at HEAD, plus stubs and dropped names. Driven by `load.sh`. |
| `migrate_status` | Calls `/migrate_status`, `/migrate_lookup` and `/migrate_dump` in-engine. Chat delivery to a player is not covered. |
| `retire_textures` | Every texture named by an inert stand-in (`_migrate` set) must exist in some mod's `textures/`. Fails on `missing`; `shadowed` lists names several mods provide. Existence only, so check `sources`. |
| `probe` | Engine assumptions of `docs/MIGRATE_API_DESIGN.md` section 11, as observations `{ probe, key, ok, evidence }`. Run it with `probe.sh`. |

The setting `migrate_selftest_lenient_migrate` (default false) makes `dump` log
the strict-mode abort of `migrate.finish()` and go on.

## Add a Suite

See devkit's `docs/WRITING_SUITES.md`. A game suite goes in the project
`headless_suites` dir. A suite about `migrate` itself goes in
`headless/devkit_suites/`; add a row above.

## Minimal Game (Agnosticism Check)

    mods/migrate/tools/headless/minimal.sh [OUT_DIR]

Builds a game holding only `migrate` and `minimal_game/mods/demo`, then runs
`boot_migrate`, `migrate_status`, `dump` and `probe --bare` (no project,
adapter or replay worlds) and checks the dumped names. Expected: probe 5 FAIL
(aliases resolve one hop) and probe 8 UNKNOWN (its remaining checks need game
content).

## Load and Reload

    mods/migrate/tools/headless/load.sh replay [TAGS] off|on [RELOADS] [OUT_DIR]
    mods/migrate/tools/headless/load.sh extras off|on [OUT_DIR]
    mods/migrate/tools/headless/load.sh dump off|on [OUT_DIR]

`off|on` is `migrate_ported_manifests`. `replay` loads the [legacy world](#legacy-fixture-worlds)
of each release in `TAGS` (a comma list; default `all`) and reloads it to check
idempotence. `extras` checks the
failure paths on a fresh world. `MIGRATE_LOAD_GAME` overrides the game dir.

## Live vs Baked

    mods/migrate/tools/headless/live_vs_baked.py GAME_DIR [--refs A,B | --worlds DIR] [--glue MODS] [--out DIR]

Runs `dump` and, per [release world](#legacy-fixture-worlds), `fixture_verify` on three copies of the game:
`live` (baked mod removed), `baked` (`migrate` and the `--glue` mods, default
`game_migrate`, stop loading; their files stay for tools that `dofile` them) and
`both` (as is: unflagged manifests are skipped). Registries (without `modname`
and the `migrate` section) and the reload results must be equal. One exception:
the `baked_glue.container_group` tags that `migrate` adds are ignored in `live`
vs `baked` while the baked mod does not read that group (no item LBMs). Exit 0
equal, 1 different, 2 setup failed. Each world takes a few seconds, so with many
releases run it in batches with `--refs`. Verified headless;
`replaces_baked` is not part of it (checked by hand).

## Limits

- No player joins, so on-join sweeps, inventories and formspecs are not
  exercised. Entities and LBMs need placed nodes or objects, which a suite has
  to create itself.
- The mod sandbox applies: file access only under the world and mod dirs.
- Runs may go in parallel: each picks a free port. Setting
  `MIGRATE_HEADLESS_PORT` fixes it, so only one such run at a time.
- `boot` counts what the registry holds; it does not prove behavior.
- A hard hang or crash leaves no result; the parser says so and shows the last
  ERROR lines of `debug.txt`.

## Engine Probes

    mods/migrate/tools/headless/probe.sh [--refs A,B | --worlds DIR] GAME_DIR [OUT_DIR]

Runs suite `probe` on one synthetic world three times (build: old names
saved; verify: old names are aliases; heal: the unknown name is registered
again) and once per [release world](#legacy-fixture-worlds) (phase `replay`, on
a copy).
`../probe_report.py OUT_DIR --game GAME_DIR` merges the result files into
`../reports/engine_probes.md` (`REPORT=path` overrides it). A probe is PASS
when all its observations are true, FAIL when any is false, UNKNOWN when a
required observation is missing or was not exercised (for example a control
LBM did not fire). The suite itself is ok when it ran, whatever the verdicts
are. Output is deterministic: two runs give the same report. The synthetic
steps take about 20 s; each release world adds a few seconds. Needs `LUANTI_BIN` like `run.sh`.

## Legacy Fixture Worlds

A release is a git tag that reads as a version (`2`, `2.1`, `10.0.2`); the
set is open and needs no list. `replay`, `live_vs_baked.py` and `probe.sh` use
the world of every release. `worlds.py` gets them from `migrate devkit fixture`,
which builds each inside its release with that release's own code and caches it
outside git (devkit's `docs/RECIPES.md`). A first run over many releases takes
minutes; later runs are quick.

| Option | Variable | Meaning |
| --- | --- | --- |
| `--refs A,B` | `MIGRATE_WORLD_REFS` | Only these releases. |
| `--worlds DIR` | `MIGRATE_WORLDS` | Replay saved worlds (`DIR/<name>/world.mt`) instead. |
| `--jobs N` | `MIGRATE_WORLD_JOBS` | Worlds built at a time. |

A release without a world is always named with the reason. When that is a tool
or setup failure, or `--budget` left releases out, the check exits 2.

    mods/migrate/tools/headless/worlds.py            # build or list every world
