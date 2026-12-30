# Verify on a Real Server

[Migration Tools](../MIGRATION.md)

A suite runs in a throwaway world, writes one JSON file and shuts the server
down: no player, no client. Report results as "verified headless";
look-and-feel and player-join behavior need a person in game.

    devkit migration verify [boot|load|probe|textures|minimal] [ARGS...]

| Mode | Runs |
| --- | --- |
| `boot [--ported] [GAME]` (default) | `boot_migrate` and `migrate_status` (which fails without the mod); `--ported` runs `boot_ported` on a copy without the baked mod. |
| `load [ARGS...]` | `load.sh ARGS`; without ARGS, `extras` then `replay` of every release, each with the ported manifests off and on. |
| `probe [OPTIONS] [GAME]` | Engine assumptions (`--bare`, `--refs A,B`, `--worlds DIR`; an OUT_DIR may follow GAME). |
| `textures [GAME]` | `retire_textures`. |
| `minimal [OUT_DIR]` | The mod on a game of its own, the acceptance run. |

Set `LUANTI_BIN` to the server, else `bin/luantiserver` above the mod is used.
Exit codes: 0 passed, 1 a check failed, 2 setup failed, 64 usage error.

## Suites

The suites are in `headless/devkit_suites/` (`load` is in
`headless/selftest/suites/`) and also run with `devkit run REF SUITE`.

| Suite | Result |
| --- | --- |
| `boot_migrate` | `boot`, plus a finished `migrate` with 0 errors and the [baked mod](#without-the-mod), when present. |
| `boot_ported` | The same with `migrate_ported_manifests = true`; needs a game without the baked mod. |
| `load` | With `migrate` present it also checks stubs, dropped names and failure cases. |
| `migrate_status` | `/migrate_status` and `/migrate_lookup` in the engine; chat delivery is not covered. |
| `retire_textures` | Each texture of an inert stand-in (live or baked) exists in some mod; engine placeholders are assumed. `shadowed` lists names several mods provide. |
| `probe` | Engine assumptions of the mod's `docs/MIGRATE_API_DESIGN.md` section 11. |

### Without the Mod

A baked game needs no `migrate`. `textures` checks its stand-ins. `probe` skips
the runs that load `migrate` (probe 12 is then UNKNOWN) unless `MIGRATE_SRC`
names it. A lone `devkit run REF probe` records only what one fresh world shows.
`not checked:` lines name what was left out and why. The legacy world replay
places only names HEAD no longer registers, so stand-ins are not replayed.

`boot_migrate` checks a baked mod, with or without `migrate`:

| Check | Passes when |
| --- | --- |
| `baked_one_mod` | Only one mod holds `migrate_baked.lua`. |
| `baked_marker_valid` | The marker loads and has the expected keys and types. |
| `baked_names_registered` | Each marker name is an alias, item or entity. |
| `baked_aliases_resolve` | Each baked alias leads to a registered item. |
| `baked_lbms_registered` | Each marker LBM is registered. |

A check with nothing to look at is left out. `not checked:` also covers names
behind a setting that is off, item converter names (they register nothing) and
old-world conversion. Whether the bake still matches its manifests is not checked.

Game suites, server config, adapter and replay worlds come from the project's
`headless_*` paths; a game suite of the same name wins. To write one, see
[Add a Suite](../WRITING_SUITES.md).

## Scripts Behind the Modes

In `<devkit>/migration/headless/`; run them from the game repo.

### Load and Reload

    load.sh replay [TAGS] off|on [RELOADS] [OUT_DIR]
    load.sh extras off|on [OUT_DIR]
    load.sh dump off|on [OUT_DIR]

`off|on` is `migrate_ported_manifests`. `replay` loads each release's legacy
world and reloads it to check idempotence; `extras` checks the failure paths on
a fresh world. `python3 <devkit>/migration/load_report.py OUT_DIR` turns a
folder with all three, each run `off` and `on`, into a report.

### Live vs Baked

    live_vs_baked.py GAME_DIR [--refs A,B | --worlds DIR] [--glue MODS] [--out DIR]

Compares registries and reloaded worlds of the game without the baked mod,
with only the bake, and as is. The one exception: `container_group` tags that
`migrate` adds are ignored while the baked mod does not read them.
Reloads are compared on the checks, the found contents of every differing list
and every entity with its staticdata, converted ones included.
`replaces_baked` is not covered. Run many releases in batches with `--refs`.

### Engine Probes

`probe.sh` runs `probe` on one synthetic world (old names saved, then aliased,
then registered again) and on each release world. `probe_report.py` merges the
results into `<reports>/engine_probes.md` (`REPORT` overrides the path): PASS,
FAIL or UNKNOWN per assumption.

### Legacy Fixture Worlds

A release is a git tag that reads as a version. `worlds.py` builds each
release's world with `devkit fixture` and caches it outside git; a first run
takes minutes. `--refs A,B` (`MIGRATE_WORLD_REFS`), `--worlds DIR`
(`MIGRATE_WORLDS`) and `--jobs N` (`MIGRATE_WORLD_JOBS`) narrow or replace it.
A release without a world is named with the reason.

### Crafts

To show a craft API change left every recipe alone, dump before and after and
run `python3 <devkit>/migration/craft_diff.py BEFORE.json AFTER.json`.

## Minimal Game

`verify minimal` builds a game with only `migrate` and one demo mod and runs
`boot_migrate`, `migrate_status`, `dump` and `probe --bare`. Expected: probe 5
FAIL (aliases resolve one hop) and probe 8 UNKNOWN (needs game content).

## Limits

- No player joins: join sweeps, inventories and formspecs are not exercised.
- Runs may go in parallel; `MIGRATE_HEADLESS_PORT` fixes the port, so then only
  one at a time.
- `boot` counts what the registry holds, not behavior.
- A hard crash leaves no result; the parser shows the last ERROR lines.
