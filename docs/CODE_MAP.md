# Where the Code Is

[Index](../README.md) | [What It Is](OVERVIEW.md)

Paths are relative to the devkit repo:

| File | Role |
| --- | --- |
| `devkit`, `devkit.py` | Command entry point, help, GAME_REPO selection. |
| `paths.py` | GAME_REPO and `devkit_project.json` paths. |
| `devkit_submodules.py` | Fills submodules of a checkout; the submodule cache. |
| `devkit_fetch.py` | `devkit fetch`: cache submodule commits. |
| `devkit_engine.py` | `devkit engine`: fetch, check out and build Luanti by tag or hash. |
| `devkit_sync.py` | `devkit sync`: update GAME_REPO's submodules. |
| `devkit_run.py` | `devkit run` and `devkit suites`: worktree, outcomes, needs, cleanup. |
| `devkit_fixture.py` | `devkit fixture`: names, `fixture.sh`, cleanup. |
| `devkit_sweep.py` | `devkit sweep`: `boot` and `mapgen` per release tag, one table. |
| `migration/` | `devkit migration`: the command group, its tools and scripts ([Migration Tools](MIGRATION.md)). |
| `devkit_icon.py` | Version overlay for release icons (ImageMagick). |
| `devkit_release.py` | `devkit release`: games, worlds (or `--game-only`), ownership checks. |
| `devkit_installs.py` | `devkit remove` and `devkit update`. |
| `devkit_screenshot.py` | `devkit screenshot`: temporary release world per ref, then `capture.py`. |
| `devkit_profile.py` | Per-game defaults: folder names, title, skipped state files. |
| `headless/run.sh` | Scratch world, injection, server launch. |
| `headless/run_outcome.py` | Turns a run into a verdict. |
| `headless/free_port.py` | Picks a free UDP port. |
| `headless/selftest/` | Runner mod and generic suites. |
| `headless/world_scan.py` | `devkit scan`. |
| `headless/devkit_suites/` | `census`, `mapgen`, `world_grid`, `world_reopen`, `devkit_probe`, and the migration suites. |
| `devkit_compat.py`, `compat/` | Opt-in shims for old releases. |
| `headless/fixture.sh` | Build and verify steps of `devkit fixture`. |
| `fixture_names.py` | Name lists for fixtures. |
| `releases.py` | Release tags of a game, in version order. |
| `luanti_releases.py` | Engine-at-release dates from a Luanti git checkout. |
| `repostamp.py` | Repo HEAD stamp for `devkit scan` reports. |
| `dump.lua` | Registry dump. |
| `node_grid.lua` | Node placement helpers. |
| `devtools/` | Grid commands, item browser, entity spawner, and the `showcase` worldmod. |
| `devtools/screenshot/` | `capture.py` and its camera mod: [node grid screenshots](SCREENSHOTS.md). |

Project suites are in the game's `headless_suites` folder ([Setup](SETUP.md)).

## Tests

Python tests run one file at a time, such as `python3 tests/test_paths.py`.
Lua specs (`spec/`, `headless/spec/`) use `busted`. The migration tool tests are
listed in [Migration Tools](MIGRATION.md#tool-tests).
