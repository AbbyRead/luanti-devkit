# Playable Release Worlds

[Index](../README.md) | [Looking at an Old Release In-Game](PLAY.md) | [Suites](SUITES.md)

`release` installs a ref and builds a world for it, ready to open:

    devkit release --into ~/.minetest 1 25 49

`--into` is the Luanti user folder (on macOS
`~/"Library/Application Support/minetest"`). For each ref it makes:

- `games/sbz_<name>`: a copy of the ref (not a worktree), titled `SBZ_<name>`.
- `worlds/SBZ_<name>`: `gameid = sbz_<name>`, with a node grid already placed and
  the `showcase` worldmod in `worldmods/`.

`--into` defaults to `$DEVKIT_INTO`. `--all` builds every tag. Existing folders are skipped, never overwritten. A
failed build installs nothing and leaves its log under
`DIR/.devkit_release/<name>/`. Each ref takes a few seconds; the games of all
tags need well over a gigabyte. A server binary is needed, found as under
[Setup](SETUP.md). Code and textures of the worldmod come from your working tree, so the
ref needs no `sbz_devtools`, and no game file is edited.

`--layout NAME` picks a [grid layout](SUITES.md#grid-layouts) (default `diagonal`).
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

## Version Names and Icons

`<name>` is the ref, except that a version gets a three-digit major so that
Luanti sorts installs in order: `3` is `sbz_003` / `SBZ_003`, `45.1` is
`sbz_045.1` / `SBZ_045.1`. Type refs unpadded. Other refs (`main`, commit
hashes) are unchanged.

The unpadded version is drawn on the installed copy of `menu/icon.png`; the
repo's icon is not edited. This needs ImageMagick, checked before anything is
built: `brew install imagemagick`, `sudo apt install imagemagick` or
`winget install ImageMagick.ImageMagick`. `update` and `remove` do not.

An install under the old unpadded name (`sbz_3`) is skipped, with the command
that removes it. `remove 3` and `update 3` find both spellings. To rebuild
with the new name, remove it first (this deletes what you built in that world).

## Freeze the World

`/freeze [on|off]` (no argument toggles) stops ABMs, node timers, liquid flow,
falling and attached-node drops, and the Skyblock: Zero switching stations
(where the ref has `sbz_api.enable_switching_station_globalstep`). LBMs,
entities, `core.after` jobs and other globalsteps keep running. The state is
saved with the world. While frozen, the server setting `liquid_loop_max` is 0;
it is put back on unfreeze and on a clean exit. After a crash, check your
`minetest.conf` for a leftover line. A node that should have fallen stays until
something next to it changes.

## Light the Grid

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

## Remove Release Installs

    devkit remove --into ~/.minetest 1 25

This deletes `games/sbz_<name>`, `worlds/SBZ_<name>` (**including what you
built there**; close the world first) and the folder of a failed build. It also
removes the [`play`](PLAY.md) worktree of that ref beside the game folder.

Each ref is checked as a whole before anything is deleted. It is left entirely
alone when something at one of its paths was not made by `release` or `play`, is
a link, or is a worktree with local changes, a lock or submodules. Other refs
are still removed. The ref need not exist in git any more.

## Names per Game

`devkit_profile.py` picks names from `name` in `game.conf`. For
`skyblock_zero` they are `sbz_` and `SBZ_`; another game gets `<name>_`.

## Update the Dev Tools

    devkit update --into ~/.minetest

This replaces `worldmods/showcase` in every `SBZ_*` world it made (name refs to
limit it). Maps, player data and games are untouched; close the world first.

Grids stay where they were built. To move one, `/teleport` next to it, run
`/node_grid_clear` (it skips unloaded nodes), then `/node_grid` where you want
it. Or delete the world and game and build them again.

Building, reopening and `update` are verified headless only. Not checked in a
graphical client: joining, the granted privileges, the item browser clicks,
using the spawner, textures, and whether liquids or falling nodes from the grid
reach spawn.

The release build does not apply the project's `headless_conf`. Nodes
that need it, such as the `sbz_luacontroller_devices` nic with
`secure.http_mods`, are left out of the grid.
