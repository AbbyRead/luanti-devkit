# The Devkit Guide

## What It Is

`devkit` tests **any git ref** (tag, branch, commit) **headlessly**: a
real server, no window, no player. It answers "does this version boot, and what
does a test script see in it?". It cannot show textures, UI or sound, and it is
not a way to play an old release (for that, see "Playable Release Worlds").

A **suite** is a Lua test script. A run works like this:

1. `git worktree add --detach` checks out the ref in a temp dir.
2. `headless/run.sh` symlinks it as game `migrate_headless`, makes a scratch
   world, and injects the runner mod, `dump.lua`, `node_grid.lua`, suites and
   the project's game adapter, if any.
3. The server runs the suite, writes a JSON result and shuts down.
4. Results are copied out; the worktree, game and world are deleted.

So the game under test needs neither `migrate` nor `sbz_devtools`. Your working
tree and your own worlds are not used.

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| A Luanti window or main menu opens | `LUANTI_BIN` is a client build and was started without `--server`. `run.sh` adds the flag when `--help` lists it; check the `run.sh: binary:` line on stderr for the mode it chose. |
| `unbootable [crash]` with an odd reason | Open `<ref>.<suite>.log.txt` (its path is printed for every non-`ok` run). The reason prefers `FATAL`, `ModError` and runtime error lines; with none it says no result was written, with the exit status. |
| `error [tool]` or `error [bind]` (exit 70) | Not the ref's fault: no usable server binary or libs (`run.sh: tool error:` line in `run.txt`), or a busy port (only likely with `MIGRATE_HEADLESS_PORT` set). Fix the machine and rerun. |
| `missing_deps` | The ref lists mods it does not contain. Skip that ref. |
| Exit 64 "suite X needs ..." | The suite needs input data first. The message names the command that supplies it; see "Need Input First". |
| Empty world when playing a ref in-game | Expected for a skyblock: the code places one Core block at 0,0,0. Look down, or type `/core`. |
| No dev commands on an old tag | Older refs have no `sbz_devtools`. Make the world with `devkit release`, which injects them. |

## Setup

You need `git`, `python3` (3.8+) and a Luanti **server**. On macOS also:

    brew install gnu-sed coreutils

The runner looks for `$LUANTI_BIN`, then `bin/luantiserver` in the folders above
the tools, then `luantiserver` on `PATH`. See what you have:

    echo "$LUANTI_BIN"; command -v luantiserver

`LUANTI_BIN` may point at a server build or at a normal client build (for
example `/Applications/luanti.app/Contents/MacOS/luanti` on macOS): if
`--help` lists `--server`, the runner passes it, so no wrapper is needed. It
prints the binary and mode on stderr. Client builds are untested here.

## First Run

From the game folder, with `devkit` (this repo's script, or a symlink to it) on
`PATH`:

    devkit run 4 boot

Expected:

    4 boot: ok - suite passed (verified headless)

No window should appear.

## Choosing the Game (ROOT)

ROOT is the game repo under test. The first of these wins:

1. `devkit --root DIR COMMAND ...` (before the command).
2. `$DEVKIT_ROOT`.
3. The folder of `$MIGRATE_PROJECT`.
4. The nearest folder upward from the current one with `migrate_project.json`,
   or with `mods/` and `.git`; then the same search from the devkit folder.

A ROOT named by 1 or 2 must be a git repo. Relative output paths stay relative
to where you run the command.

    ./devkit --root ~/games/skyblock_zero run HEAD boot

## Command Reference

    devkit run [--timeout SEC] [--out DIR] [--keep-world DIR]
                       [--from-world DIR] REF SUITE [ARGS...]

| Option | Meaning |
| --- | --- |
| `--timeout` | Server limit, 10-270 s (default 200). |
| `--out` | Result folder (default `$TMPDIR/devkit_out`). |
| `--keep-world` | Save map and grid files to `DIR/<ref>.<suite>/`. |
| `--from-world` | Start from a copy of a folder that has `world.mt`. |

Put options **before** `REF`; everything after `SUITE` goes to the suite, so
`run REF SUITE --help` does not print help. `devkit --help`, and `--help` right
after a subcommand (`devkit run --help`, `devkit scan list --help`), does.

    devkit suites
    devkit fixture [--timeout SEC] [--out DIR] [--save] REF
    devkit play [--remove] REF
    devkit release --into DIR [--center X,Y,Z] [--timeout SEC] REF... | --all
    devkit release --into DIR --update [REF... | --all]

`suites` lists every suite with its one-line header and the input it needs.
`play` adds or removes a playable worktree of REF; see "Looking at an Old Release In-Game".
`release` makes installed games and laid-out worlds; see "Playable Release
Worlds".
`fixture` builds and verifies a legacy-world fixture (see Recipes).

### Outcomes

| Exit | Outcome | Meaning |
| --- | --- | --- |
| 0 | `ok` | Booted and passed. |
| 1 | `unsupported` | Booted; the suite or a helper failed. |
| 2 | `unbootable` | No result: hang or crash of the game. |
| 3 | `missing_data` | Booted; required input data was unusable. |
| 4 | `missing_deps` | The ref has unmet mod dependencies. |
| 64 | usage | Bad option, ref or suite. An unknown ref points you to `git tag` and `git branch -a`. |
| 70 | error | The tool or machine failed, not the ref. Kinds: `tool` (bad binary, missing libs, checkout or runner failure), `bind` (port busy). |
| 130 | interrupted | Ctrl-C or SIGTERM. |

A missing or broken server binary and a busy port give exit 70, with the
reason in `run.sh: tool error: MSG` or the log's bind line. `census` and `world_reopen` results carry `meta.devkit_version`. A missing
adapter is fine; a failing one is not: if the adapter's `dump_extra` errors,
suites `dump`, `census` and `world_grid` fail (`unsupported`, exit 1) with
`devkit: dump_extra: <reason>`, but still write their output. The error is also
kept in the dump's `meta.dump_extra_error`, and `dump_history.py` never stores
such a dump.

### Output Files

Each run first deletes the old files of the same REF and SUITE in DIR, then writes
`<ref>.<suite>.` plus:

- `outcome.json`: the verdict. `kind` and `reason` are left out when empty.
- `result.json`: suite output, only if the suite finished.
- `log.txt` and `console.txt`: server logs.
- `run.txt`: runner output; read this for `[setup]` failures.
- `files/` (`<ref>.<suite>.files/`): files the suite wrote in the world root,
  such as `registry_<label>.json` from `dump` or `fixture_manifest.json`.
  Injected inputs (`dump.lua`, `adapter.lua`, `fixture_names.json`, ...), logs,
  the map, and engine and mod state (`luaentities`, `*_data`, ...; see
  `SKIP_FILES` in `devkit_run.py`) are skipped, and so are files a
  `--from-world` start already had unchanged. No files, no folder.

## Suites

### Run Directly

| Suite | Purpose |
| --- | --- |
| `boot` | Boots; counts registrations and log problems. |
| `dump` | Registry dump (see gotchas). |
| `devkit_probe` | Which devkit helpers work on this ref. |
| `census` | Places nodes, records which get inventories. `results.meta`: `devkit_version`, `accessibility_rule` (the rule used: the dump's `player_accessible`). |
| `world_grid` | Fills a world with nodes and summarizes. |
| `crusher` | Multi-output crushing checks. |
| `habitat` | Which wall types seal a habitat. |
| `legacy_tips` | Dumps how retired items look. |
| `recycle_truth` | "Can be recycled" claims match reality. |
| `retire_textures` | Stand-in textures exist. |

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

### Grid Layouts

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
`headless/devkit_suites/`; `boot`, `dump`, `retire_textures` and the fixture
suites in `headless/migrate_selftest/suites/` (the folder name is historic).
`crusher`, `habitat`, `legacy_tips`, `recycle_truth` and `visual` are Skyblock:
Zero suites: they run when ROOT holds them in its suites folder.

### Suites That Need a Mod

A `-- needs: mod NAME` header line hides the suite from `devkit suites` when
ROOT lacks the mod, and `run` exits 64 when REF lacks it. `recycle_truth` needs
`migrate`; so do `boot_ported`, `migrate_status` and `probe` if a project
supplies them (no header required).

### Need Input First

A suite declares its input in a `-- needs:` header line. If the input is
missing, `devkit run` stops before checkout with exit 64 and prints the command
that supplies it. `devkit suites` shows the same needs.

| Suite | Needs | Supplied by |
| --- | --- | --- |
| `fixture_build` | `fixture_names.json` in `--from-world` | `devkit fixture REF` |
| `fixture_verify` | `fixture_manifest.json` in `--from-world` | `devkit fixture REF` |
| `load` | `fixture_manifest.json` in `--from-world` | `devkit fixture REF` |
| `world_reopen` | `world_grid_summary.json` in `--from-world` | `--keep-world` run of `world_grid` |
| `visual` | the `sbz_visual_names` setting | `MIGRATE_HEADLESS_CONF` |

To declare a need in your own suite, add a line to its leading comment block:

    -- needs: world-file NAME; run: devkit fixture {ref}
    -- needs: setting KEY; run: COMMAND

`{ref}` becomes the run's ref. `world-file` checks `--from-world`; `setting`
checks `MIGRATE_HEADLESS_CONF`. The `run:` part is optional.

## Add a Suite

Save it as `util_headless/suites/<name>.lua` (letters, digits, `_`;
not ending in `_defs`). It is read from your working tree, so it need not be
committed or exist in REF. Do not reuse the name of a generic suite:
`devkit suites` then shows your header, but the generic suite runs.

A suite file returns one function, `return function(ctx) -> ok, results`:

```lua
-- Suite node_count: the ref registers at least MIN nodes. Args: MIN (default 1).
return function(ctx)
    local min = tonumber(ctx.args[1]) or 1
    local count = 0
    for _ in pairs(core.registered_nodes) do
        count = count + 1
    end
    local checks = { enough_nodes = count >= min }
    return checks.enough_nodes, { checks = checks, count = count }
end
```

    devkit run HEAD node_count 100

The first sentence of the leading comment is what `devkit suites` shows. The
suite runs once, after mods have loaded and the area around 0,0,0 was emerged.

### Return Value

- `ok` passes only if it is exactly `true` and no error was recorded.
- `results` is plain data for `result.json`, under `results`.
- `results.checks` is an optional `{name = true|false}` table. It does not set
  `ok`; compute that yourself. When `ok` is not `true` and there are no errors,
  the reason lists every check that is not `true` (`unknown` if all are).
- A Lua error in the suite is recorded as an error (`unsupported`).
- To finish later, return `"async"` and call `ctx.finish(ok, results)`. The
  first call wins. If none comes, a watchdog records `timeout` shortly before
  `--timeout`. A loop that never yields is killed instead: `unbootable [hang]`.

### Context Fields

| Field | Meaning |
| --- | --- |
| `ctx.suite` | Suite name. |
| `ctx.args` | List of the words after `SUITE`. |
| `ctx.worldpath` | Scratch world folder; files written in its root are copied to `.files/` (see Output Files). |
| `ctx.mods_loaded` | `true` once all mods loaded. |
| `ctx.read_log()` | Lines of the server log so far. |
| `ctx.dump_lib()` | The registry dump module with the game adapter, or `nil, err`. |
| `ctx.devkit(opts)` | The `node_grid.lua` helpers; if they cannot load, `{ ok = false, reason }`. |
| `ctx.adapter()` | The game adapter table, or `nil`. |
| `ctx.fail(msg)` | Records an error. The suite keeps running, but the run fails. |
| `ctx.finish(ok, results)` | Ends an `"async"` suite. |

A `ctx.fail` message starting with `devkit:` gives kind `devkit`; `missing
data:` gives `missing_data` (exit 3). The first prefixed error decides.

Arguments are joined with spaces and split on whitespace again: `"a b"` arrives
as two words and `""` is dropped. Lua cannot tell an empty list from an empty
table, so returning an empty `ctx.args` in `results` writes `null`, as does any
other empty table.

A `<name>_defs.lua` beside the suite runs at load time, for registrations; a
`-- depends: a, b` line in it loads the runner after those mods.

## Recipes

### Reopen a Grid World

```sh
devkit run --keep-world /tmp/kept HEAD world_grid
devkit run --from-world /tmp/kept/HEAD.world_grid HEAD world_reopen
```

In these folder and result file names, characters of REF other than letters,
digits, `_`, `.` and `-` become `_`: for `origin/master`, pass
`--from-world /tmp/kept/origin_master.world_grid`.

### Build a Fixture for Any Ref

```sh
devkit fixture 47
devkit fixture 4
```

This runs `headless/fixture.sh` in a temp worktree: build a world holding
every legacy node, item and entity of the ref, then reload a copy and compare.
The kept world is `$TMPDIR/devkit_out/fixtures/<ref>` (`--out DIR` changes the
base). Worlds over `$MIGRATE_FIXTURE_MAX_KB` (2048) are not kept.

The names come from `util_headless/fixture_names/<ref>.json` (tags
45, 46, 46.1, 47). For any other ref there is none, so the command makes one in
a temp dir from a fresh `dump` of the ref and the committed `HEAD` dump (only as
current as that file; with no committed dump, `HEAD` is dumped for the run), and copies it to `<out>/<ref>.fixture.names.json`.

The repo is not written unless you pass `--save`: then a made name list goes
to `fixture_names/` and the world to the project's worlds dir. The
`fixture.sh` output is `<out>/<ref>.fixture.txt`. Exit codes follow `devkit
run`: 1 when a fixture suite failed, 2 when setup failed.

Tag 4 gives 4 nodes and no entities; both `4` and `47` were verified headless.

### Scan Every Tag

```sh
devkit scan run --settle 15 --budget 230     # repeat until "left 0"
devkit scan reopen --budget 230
devkit scan list --settle 15                  # refs left, one per line, in scan order
```

Refs run oldest, newest, 2nd oldest, 2nd newest and so on, even when you name
them, so a partial scan covers both ends. `run` skips a ref already recorded
with the same `--settle` (0-30, default 2) and `--scope`. `list` without
`--settle` counts a record of any settle time as done, so pass the value you
scan with to see what `run` still has to do.

A named ref that git cannot resolve stops `scan run`, `reopen` and `list` before
anything runs: exit 64 with the same `git tag` / `git branch -a` hint.

SIGINT or SIGTERM to `scan run` or `reopen` (the scan process or its process
group) stops the current `devkit run`, waits for its cleanup, starts no further
refs, writes no record for that ref and exits 130. Run the command again to
continue. If scan dies some other way (SIGHUP, SIGKILL), the current `devkit
run` carries on alone until it finishes or times out.

Scan, reopen and list are verified on 4, 47 and HEAD, not on all tags.

## Looking at an Old Release In-Game

From the game folder:

    devkit play 4

This adds a detached worktree `sbz_004` next to the game folder and prints
how to open it. It never starts Luanti. Restart Luanti, pick the new entry (it
is also titled "Skyblock: Zero") and make a new world. The game folder's
parent should be named `games`; the command warns if it is not. It refuses if
`sbz_004` already exists.

Remove it when done:

    devkit play --remove 4

`--remove` only deletes a worktree `play` made, and refuses if it has local
changes. It also finds the older `sbz_play_4` name. For a copy made by
`release`, it prints the `release --remove` command instead. The in-game menu
step is not checked headless.

Dev commands such as `/node_grid [layout=NAME] [filter] [spacing]` exist in a `play` game
only on refs that have `sbz_devtools`, and need the `server` privilege.

Versions are padded in the folder name only, so the worktree stays clean. An
older `sbz_4` folder is still removed by `--remove 4`, and `play 4` refuses to
add `sbz_004` beside it.

## Playable Release Worlds

`release` installs a ref and builds a world for it, ready to open:

    devkit release --into ~/.minetest 1 25 49

`--into` is the Luanti user folder (on macOS
`~/"Library/Application Support/minetest"`). For each ref it makes:

- `games/sbz_<name>`: a copy of the ref (not a worktree), titled `SBZ_<name>`.
- `worlds/SBZ_<name>`: `gameid = sbz_<name>`, with a node grid already placed and
  the `showcase` worldmod in `worldmods/`.

`--all` builds every tag. Existing folders are skipped, never overwritten. A
failed build installs nothing and leaves its log under
`DIR/.devkit_release/<name>/`. Each ref takes a few seconds; the games of all
tags need well over a gigabyte. A server binary is needed, found as under
"Setup". Code and textures of the worldmod come from your working tree, so the
ref needs neither `migrate` nor `sbz_devtools`, and no game file is edited.

`--layout NAME` picks a [grid layout](#grid-layouts) (default `diagonal`).
`--center X,Y,Z` moves the grid (default `0,0,0`). The diagonal plane rises
over terrain by itself; for `chains` in such a game, use a center above it,
such as `0,200,0`, and `/teleport` there. `--browser` also puts an item browser
node next to spawn. `--freeze` builds the world with [the freeze](#freeze-the-world)
already on, so nothing in the grid changes before you look at it. `--light`
[lights the grid](#light-the-grid).

The worldmod adds:

| Command | Effect |
| --- | --- |
| `/node_grid [layout=NAME] [filter] [spacing]` | Place nodes. `diagonal` faces the diagonal you look along; `spiral` is always around the Core at `0,0,0`. |
| `/node_grid_clear` | Remove them. |
| `/item_browser` | Place an item browser node; right-click it. |
| `/entity_spawner`, `/entity_spawner_all [filter]` | Entity spawner tools. |
| `/node_remover` | A tool: left-click a node (or liquid) up to 32 away to delete it. |
| `/place_node <node> <distance>` | Place a node 1-200 nodes from your eyes, along your view. |

### Version Names and Icons

`<name>` is the ref, except that a version gets a three-digit major so that
Luanti sorts installs in order: `3` is `sbz_003` / `SBZ_003`, `45.1` is
`sbz_045.1` / `SBZ_045.1`. Type refs unpadded. Other refs (`migrate`, commit
hashes) are unchanged.

The unpadded version is drawn on the installed copy of `menu/icon.png`; the
repo's icon is not edited. This needs ImageMagick, checked before anything is
built: `brew install imagemagick`, `sudo apt install imagemagick` or
`winget install ImageMagick.ImageMagick`. `--update` and `--remove` do not.

An install under the old unpadded name (`sbz_3`) is skipped, with the command
that removes it. `--remove 3` and `--update 3` find both spellings. To rebuild
with the new name, remove it first (this deletes what you built in that world).

### Freeze the World

`/freeze [on|off]` (no argument toggles) stops ABMs, node timers, liquid flow,
falling and attached-node drops, and the Skyblock: Zero switching stations
(where the ref has `sbz_api.enable_switching_station_globalstep`). LBMs,
entities, `core.after` jobs and other globalsteps keep running. The state is
saved with the world. While frozen, the server setting `liquid_loop_max` is 0;
it is put back on unfreeze and on a clean exit. After a crash, check your
`minetest.conf` for a leftover line. A node that should have fallen stays until
something next to it changes.

### Light the Grid

`/light [on|off]` (no argument toggles). On writes full day and night light into
the grid plus 8 nodes around it (without a grid, 24 nodes around you), and keeps
the sky at day for every connected player. A node change recalculates the light
next to it; `/light on` bakes again. Off recalculates the area's light and puts
the sky back. The state and the baked light are saved with the world. In
Skyblock: Zero the players are also listed in `sbz_api.forced_light`, so planets
leave their sky alone.

A command the game already has (refs with `sbz_devtools`) is not replaced. Set
`devkit_command_prefix = dk_` in your `minetest.conf` to get `/dk_node_grid`
and so on instead. A ref's own `/node_grid` may be older and lack `layout=`;
use the prefix to get the current one. The local singleplayer, or the player named by the server
setting `name`, is granted `server`, `fly`, `fast`, `noclip`, `give`,
`teleport` and `settime` on joining; other players are not.

`/place_node` needs the full name, such as `sbz_resources:matter_blob`. It
places as your hand would (callbacks, facing, protection) but needs no
neighbor, and does not stop at walls in between. An occupied spot is refused.
Refs with `sbz_devtools` from your working tree have both commands too.

### Remove Release Installs

    devkit release --into ~/.minetest --remove 1 25

This deletes `games/sbz_<name>` and `worlds/SBZ_<name>`, **including what you
built there**; close the world first. It refuses, deleting neither, when one of
them was not made by `release`.

### Names per Game

`devkit_profile.py` picks names from `name` in `game.conf`. For
`skyblock_zero` they are `sbz_` and `SBZ_`; another game gets `<name>_`.

### Update the Dev Tools

    devkit release --into ~/.minetest --update

This replaces `worldmods/showcase` in every `SBZ_*` world it made (name refs to
limit it). Maps, player data and games are untouched; close the world first.

Grids stay where they were built. To move one, `/teleport` next to it, run
`/node_grid_clear` (it skips unloaded nodes), then `/node_grid` where you want
it. Or delete the world and game and build them again.

Building, reopening and `--update` are verified headless only. Not checked in a
graphical client: joining, the granted privileges, the item browser clicks,
using the spawner, textures, and whether liquids or falling nodes from the grid
reach spawn.

The release build does not apply `util_headless/server.conf`. Nodes
that need it, such as the `sbz_luacontroller_devices` nic with
`secure.http_mods`, are left out of the grid.

## Gotchas

- **Cleanup:** on Ctrl-C, SIGTERM and timeout the runner kills the server tree
  (found via `/proc`, else `ps -A -o pid=,ppid=` on macOS), removes the
  worktree and prunes. A signal that arrives during that cleanup is held until
  it ends. SIGINT is handled explicitly, so this also holds for `cmd &`
  (inherited SIG_IGN). `scan run` and `scan reopen` stop the same way (see
  "Scan Every Tag"). `play` also removes a worktree it was still adding
  (`--remove` sets no handler). If a run was killed harder (SIGKILL), check
  `pgrep -fl migrate_headless`; the next `devkit run` or `fixture` removes its
  worktree. SIGHUP is handled like SIGINT unless ignored (`nohup`). The `ps`
  path is tested with a fake `ps` only, not on macOS.
- **`--keep-world` is for reopening:** it keeps the map and the grid files
  only. Other suite output is in `<ref>.<suite>.files/`.
- **Error reasons:** the one-line reason is a best guess from the logs; the `log:` line gives the full `log.txt`.
- **Network:** headless servers disable IPv6 and listen on `127.0.0.1` only.
- **Port:** each run picks a free UDP port, so runs may go in parallel. Set
  `MIGRATE_HEADLESS_PORT` to fix it; a busy one then gives `error [bind]`.

## Where the Code Is

Paths are relative to the devkit repo:

| File | Role |
| --- | --- |
| `devkit_run.py` | `devkit run` and `devkit suites`: worktree, outcomes, needs, cleanup. |
| `devkit_fixture.py` | `devkit fixture`: names, `fixture.sh`, cleanup. |
| `devkit_play.py` | `devkit play`: playable worktree add and remove. |
| `devkit_icon.py` | Version overlay for release icons (ImageMagick). |
| `devkit_release.py` | `devkit release`: games, worlds, `--update`, `--remove`. |
| `devkit_profile.py` | Per-game defaults: folder names, title, skipped state files. |
| `headless/run.sh` | Scratch world, injection, server launch. |
| `headless/run_outcome.py` | Turns a run into a verdict. |
| `headless/migrate_selftest/` | Runner mod and generic suites. |
| `headless/world_scan.py` | `devkit scan`. |
| `node_grid.lua` | Node placement helpers. |
| `devtools/` | Grid commands, item browser, entity spawner, and the `showcase` worldmod. |

Project suites are in `util_headless/suites/`.
