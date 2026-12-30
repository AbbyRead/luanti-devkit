# Setup

[Index](../README.md) | [Command Reference](COMMANDS.md) | [Troubleshooting](TROUBLESHOOTING.md)

You need `git`, `python3` (3.8+) and a Luanti **server**. On macOS also:

    brew install gnu-sed coreutils

The runner calls `sed -i` and `timeout` the GNU way, so put the GNU names first
on `PATH` (not checked on macOS):

    export PATH="$(brew --prefix gnu-sed)/libexec/gnubin:$(brew --prefix coreutils)/libexec/gnubin:$PATH"

The runner looks for `$LUANTI_BIN`, then `$LUANTI_ROOT/bin/` (`luantiserver` or
`minetestserver`), then `bin/luantiserver` in the folders above the tools, then
`luantiserver` on `PATH`. See what you have:

    echo "$LUANTI_BIN"; command -v luantiserver

`devkit engine TAG` builds a chosen version and prints a path to use there
(see [Luanti Engines](COMMANDS.md#luanti-engines)).

`LUANTI_BIN` may point at a server build or at a normal client build (for
example `/Applications/luanti.app/Contents/MacOS/luanti` on macOS): if
`--help` lists `--server`, the runner passes it, so no wrapper is needed. It
prints the binary and mode on stderr. Client builds are untested here.

# Luanti Folder

`LUANTI_ROOT` is your Luanti install or user data folder. It is not GAME_REPO, the
game repo under test. Set it for a run-in-place build (the unpacked folder, with
`bin/`, `games/` and `worlds/`) or for data kept somewhere unusual:

    export LUANTI_ROOT=~/luanti-5.18.0

Unset, the data folder is `$LUANTI_USER_PATH`, else `$MINETEST_USER_PATH`, else
Luanti's default for a build that is not run-in-place:

| OS | Default | Also used if it alone holds `games/` or `worlds/` |
| --- | --- | --- |
| macOS | `~/Library/Application Support/minetest` | `.../luanti` |
| Linux, BSD | `~/.minetest` | Flatpak `~/.var/app/<app>/.minetest`, `$XDG_DATA_HOME/luanti` (or `~/.local/share/luanti`), `~/.luanti` |
| Windows | `%APPDATA%\Minetest` | `%APPDATA%\Luanti` |

`<app>` is `org.luanti.luanti` or the older `net.minetest.Minetest`. See what
devkit picks:

    python3 /path/to/devkit/paths.py --luanti-root

`devkit` itself is not tested on Windows. Engine builds and caches ignore
`LUANTI_ROOT`.

# First Run

From the game folder, with `devkit` (this repo's script, or a symlink to it) on
`PATH`:

    devkit run HEAD boot

Expected:

    HEAD boot: ok - suite passed (engine 5.18.0) (verified headless)

The engine version is that of your binary. No window should appear. Next, try
[the walkthrough](WALKTHROUGH.md).

# Choosing the Game (GAME_REPO)

GAME_REPO is the game repo under test. The first of these wins:

1. `--game-repo DIR` or `--game-repo=DIR`, anywhere before a `--`
   (`devkit scan --dry-run --game-repo DIR`).
2. `$DEVKIT_GAME_REPO`.
3. The folder of `$DEVKIT_PROJECT`.
4. A search upward from the current folder: any folder with
   `devkit_project.json` wins, else the nearest one with `mods/` and `.git`.
   Then the same search from the devkit folder, then the current folder.

The old names `--root` and `$DEVKIT_ROOT` still work. When both variables are
set, `$DEVKIT_GAME_REPO` wins. devkit sets both for the processes it starts.

A GAME_REPO named by 1 or 2 must be a git repo. Relative output paths stay relative
to where you run the command.

    ./devkit --game-repo ~/games/my_game run HEAD boot

# Project Files

All are optional. Paths are relative to GAME_REPO:

| `devkit_project.json` key | Default name | Used for |
| --- | --- | --- |
| `headless_suites` | `suites` | The game's own [suites](WRITING_SUITES.md). |
| `headless_adapter` | `adapter.lua` | Game adapter for dumps. |
| `headless_conf` | `server.conf` | Extra server settings for runs. |
| `headless_worlds` | `worlds` | Worlds you save by hand. `devkit fixture` does not use it. |

An unset `headless_*` key takes its name from `util_headless/` if that has it,
else from `migration/headless/`. A new file goes in `util_headless/` when that
folder exists, else in `migration/headless/`. When a project has both folders,
`devkit` says once per run which files it uses.

devkit also loads its own `games/<name>/`, where `<name>` comes from the game's
`game.conf` (else the folder name). That folder is laid out like a game repo and
gives defaults: config keys merge with the game's value winning; suites and data
files replace by file name; adapter tables merge with the game's keys winning;
both `server.conf` files apply, the game's lines last. See
[Skyblock Zero](../games/skyblock_zero/README.md).

Other tools that launch `devkit` may record its folder under `devkit_dir`;
`devkit` accepts that key and ignores it.

The adapter is a Lua file that returns a table of game-specific functions, such
as `version`, `is_dev` and `dump_extra` (see `dump.lua`).

A tool that wraps devkit can add dump sections without replacing that adapter:
set `DEVKIT_DUMP_EXTRA` to one or more Lua files (absolute paths, `:`-separated),
each returning `{ dump_extra = function(dump, lib) ... end }`. They run after the
adapter's, in order. An error is recorded like the adapter's.

It can add suites too: set `DEVKIT_SUITES_PATH` to one or more folders (absolute
paths, `:`-separated). Generic and project suites of the same name win. A suite
that needs a setting before mods load puts `-- conf: key = value` in its
`<suite>_defs.lua`.

## Compatibility Names

Callers that still use the old names keep working:

- Env vars: `$MIGRATE_PROJECT`, `$MIGRATE_HEADLESS_PORT`, `$MIGRATE_HEADLESS_CONF`,
  `$MIGRATE_FIXTURE_MAX_KB` and `$MIGRATE_FIXTURE_NAMES`. The `DEVKIT_` name wins.
- Project file: `migrate_project.json`. `devkit_project.json` wins.
- Settings lines: `migrate_selftest_*`, `migrate_dump_*`, `migrate_load_*`,
  `migrate_fixture_*` and `migrate_devkit_lib`. Among settings lines the last one
  wins. Suites also see each `devkit_*` setting of the first four groups under its
  old name.
- Old fixture worlds: leftover `migrate_selftest` worldmods are removed per run.

The runner mod is `devkit_selftest`: a suite that calls
`core.get_modpath("migrate_selftest")` must use that name.

For one run, `DEVKIT_HEADLESS_CONF` adds settings, one `key = value` per line:

    DEVKIT_HEADLESS_CONF='my_setting = A,B' devkit run HEAD my_suite
