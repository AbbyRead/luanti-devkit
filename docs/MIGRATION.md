# Migration Tools

[Index](../README.md)

`devkit migration` checks that old worlds of a game keep loading. It reads
registry dumps of past releases and the manifests (`mods/*/migrations.lua`)
that the in-game [`migrate` mod](https://github.com/AbbyRead/migrate) (not
public yet) loads. To declare an outcome, start with the mod's own docs
(`<mods_dir>/migrate/docs/QUICKSTART.md`).

    devkit migration dump REF...
    devkit migration manifest [--check | --status | --todo | --why NAME |
        --history | --diff OLD NEW | --add rename|swap|draft ... |
        --index [--check] | --bake [--dry-run] | --baked-check |
        --ledger check|write | --scaffold | --import MOD]
    devkit migration lint [aliases|leftovers|converters|compat|reports]
    devkit migration check
    devkit migration verify [boot|load|probe|textures|minimal]
    devkit migration survival [--stdout] [--no-hidden] [--out-dir DIR]
    devkit migration art [--dumps DIR] --out DIR
    devkit migration census RESULT.json [--out-dir DIR]

`devkit migration help COMMAND` shows each command's options.

## Without the Migrate Mod

`devkit migration manifest --diff OLD NEW` works without the mod: it compares
registry dumps, so it sees plain `core.register_alias` calls and LBMs. See
[the walkthrough](WALKTHROUGH.md#a-break-that-boot-misses).

`dump`, `survival`, `art`, `census`, `manifest --todo`, `--why` and `--history`, `lint` and `check`
also run on a game without it (`check` after the `--index` and `--ledger write` of
[step 4](#adopting-on-an-existing-game)). `--bake` needs the mod. `verify boot`
(the default) exits 1 without it, because its `migrate_status` suite needs the
mod's chat commands; run `devkit run HEAD boot_migrate` instead.

## Guides

| I want to | Go to |
| --- | --- |
| Lint, inspect or edit manifests; diff dumps; bake | [Manifest Command](migration/MANIFEST.md) |
| Run the static lints or every check | [Lint and Check](migration/LINT.md) |
| Dump the registries; read the dump format | [Migration Dump](COMMANDS.md#migration-dump), [Dump Format](migration/DUMPS.md) |
| Check a real server | [Verify](migration/VERIFY.md) |
| See what is left of every old name | [Survival Report](migration/SURVIVAL.md) |
| Recover art that releases had | [Lost Art](migration/ART.md) |
| Find the nodes that hold inventories | [Inventory Census](migration/CENSUS.md) |
| Port Skyblock Zero compat code | [Skyblock Zero Data](../games/skyblock_zero/README.md) |

## Which Command Answers Which Question?

| Question | Run |
| --- | --- |
| What is unhandled, and what outcome fits? | `devkit migration manifest --todo` |
| What happened to this name? | `devkit migration manifest --why NAME` |
| Are my manifests valid? | `devkit migration manifest` |
| How do I add a rename? | `devkit migration manifest --add rename FROM TO` |
| Did a release drop names without an outcome? | `devkit migration manifest --diff OLD NEW` |
| Is everything green before I commit? | `devkit migration check` |
| Does the game boot and register what is declared? | `devkit migration verify` |
| What became of each name, and who can still get it? | `devkit migration survival` |
| Which old textures and meshes are gone? | `devkit migration art --out DIR` |
| Which nodes hold an inventory? | `devkit migration census RESULT.json` |

## Game Setup

Devkit finds the mod at `<game>/<mods_dir>/migrate`. Run from the game repo,
or pass `--game-repo DIR`. The game's paths (dumps, reports, ledger, ignore list,
index, headless folders) come from its project file; see
[Project Files](SETUP.md#project-files). Run `python3 <devkit>/paths.py --get KEY`
to print one. In these guides `<devkit>` is this repo and `<dumps>`,
`<reports>` and `<index_dir>` are the game's folders. A sample project file:
[project.example.json](migration/project.example.json).

A game needs (the mod itself only as said [above](#without-the-migrate-mod)):

- git, with one tag that reads as a version (`2`, `2.1`) per release;
- Python 3 (standard library only; `art` also needs Pillow) and bash;
- a Luanti server (`$LUANTI_BIN`) for `dump` and `verify`;
- `busted` on LuaJIT for the Lua specs that `check` runs.

## Adopting on an Existing Game

1. Dump each release: `devkit migration dump TAG... HEAD`.
2. List what is lost: `devkit migration manifest --todo`.
3. Declare each name (`--add`, or `--import MOD` to draft from old aliases).
4. Once, run `devkit migration manifest --index` and `--ledger write`, and
   commit; `check` stops without them.
5. Verify: `devkit migration check`, then `devkit migration verify`.
6. Dump again at each release; `--status` shows the dump's age.

## Tool Tests

    MIGRATE_SRC=<migrate> python3 -m unittest discover -s migration/tests -p 'test_*.py'
    busted spec headless/spec
    MIGRATE_SRC=<migrate> python3 tests/golden/migration/golden.py

See [the goldens](../tests/golden/migration/README.md).
