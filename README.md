# The Devkit Guide

`devkit` tests any git ref headlessly: a real server, no window, no player.

## Quick Start

With `devkit` on `PATH` and a Luanti server installed (see [Setup](docs/SETUP.md)),
run from the game folder:

    devkit help               # what commands are there?
    devkit run HEAD           # does this commit boot?
    devkit suites             # what else can be run?
    devkit suites --all       # also those that need prepared input or a mod

Set `LUANTI_ROOT` if your Luanti install or data folder is somewhere unusual
(see [Luanti Folder](docs/SETUP.md#luanti-folder)).

## Which Games

| Works for | What |
| --- | --- |
| Any Luanti game in a git repo | `run`, `suites`, the [generic suites](docs/SUITES.md#run-directly), `sweep`, `release`, `screenshot`, `remove`, `update`, `fixture`, `scan`, `engine`, `fetch`, `sync`. |
| Any game, some parts need the `migrate` mod | [`migration`](docs/MIGRATION.md#without-the-migrate-mod). |
| Skyblock: Zero only | The `crusher`, `habitat`, `visual`, `place_seed` and `place_check` suites, the data in [`games/skyblock_zero/`](games/skyblock_zero/README.md), and `release --layout spiral`. |

`sweep` without REFs and `fixture --all-tags` take version tags (`1`, `2.1`).
The `mapgen` suite, and so `sweep`, needs the game's mapgen aliases.

## Start Here

| I want to | Go to |
| --- | --- |
| Understand what a run does | [What It Is](docs/OVERVIEW.md) |
| Install and do a first run | [Setup](docs/SETUP.md) |
| Try it: break a game, then fix it | [Walkthrough](docs/WALKTHROUGH.md) |
| Pick the game under test | [Choosing the Game (GAME_REPO)](docs/SETUP.md#choosing-the-game-game_repo) |
| Point devkit at your Luanti | [Luanti Folder](docs/SETUP.md#luanti-folder) |
| Configure paths for a game | [Project Files](docs/SETUP.md#project-files) |
| Look up commands and options | [Command Reference](docs/COMMANDS.md) |
| Build a chosen Luanti version | [Luanti Engines](docs/COMMANDS.md#luanti-engines) |
| Update GAME_REPO's submodules | [Sync Submodules](docs/COMMANDS.md#sync-submodules) |
| Decode an exit code | [Outcomes](docs/OUTCOMES.md#outcomes) |
| Find a run's logs and results | [Output Files](docs/OUTCOMES.md#output-files) |
| Choose a suite | [Run Directly](docs/SUITES.md#run-directly) |
| Lay out a node grid | [Grid Layouts](docs/SUITES.md#grid-layouts) |
| Supply a suite's input | [Need Input First](docs/SUITES.md#need-input-first) |
| Write a suite | [Add a Suite](docs/WRITING_SUITES.md) |
| Reopen a grid world | [Reopen a Grid World](docs/RECIPES.md#reopen-a-grid-world) |
| Build a legacy-world fixture | [Build a Fixture](docs/RECIPES.md#build-a-fixture-for-any-ref) |
| Run across all tags | [Scan Every Tag](docs/RECIPES.md#scan-every-tag) |
| Check boot and mapgen on every release | [Sweep](docs/COMMANDS.md#sweep) |
| Dump the registries of releases | [Migration Dump](docs/COMMANDS.md#migration-dump) |
| Keep old worlds loading (migration tools) | [Migration Tools](docs/MIGRATION.md) |
| See what is left of every name and who can get it | [Survival Report](docs/migration/SURVIVAL.md) |
| Recover art that old releases had | [Lost Art](docs/migration/ART.md) |
| Install releases with laid-out worlds | [Playable Release Worlds](docs/RELEASE.md) |
| Install a release without a world | [Install the Game Only](docs/RELEASE.md#install-the-game-only) |
| Screenshot the node grid of a ref | [Screenshot a Node Grid](docs/SCREENSHOTS.md) |
| Remove or update installs | [Remove and Update](docs/COMMANDS.md#remove-and-update) |
| Fix a failure | [Troubleshooting](docs/TROUBLESHOOTING.md) |
| Check known pitfalls | [Gotchas](docs/TROUBLESHOOTING.md#gotchas) |
| See planned work | [Roadmap](docs/ROADMAP.md) |
| Find the source file | [Where the Code Is](docs/CODE_MAP.md) |

## License

0BSD (see [LICENSE](LICENSE)).
