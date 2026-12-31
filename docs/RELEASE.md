# Playable Release Worlds

[Index](../README.md) | [Suites](SUITES.md)

`release` installs a ref and builds a world for it, ready to open:

    devkit release --luanti-root ~/.minetest 1 25 49

`--luanti-root` is the Luanti user folder (on macOS
`~/"Library/Application Support/minetest"`). Leave it out to use
`$LUANTI_ROOT`, else [your Luanti folder](SETUP.md#luanti-folder); `release`
prints the folder when it had to pick one. For each ref it makes:

- `games/<prefix><name>`: a copy of the ref (not a worktree), with a matching
  title. The prefixes come from [the game's names](#names-per-game).
- `worlds/<world prefix><name>`: `gameid = <prefix><name>`, with a node grid already placed and
  the `showcase` worldmod in `worldmods/`.

`--all` builds every tag. Existing folders are skipped, never overwritten. A
failed build installs nothing and leaves its log under
`DIR/.devkit_release/<name>/`. Each ref takes a few seconds; the games of all
tags need well over a gigabyte. A server binary is needed, found as under
[Setup](SETUP.md). Code and textures of the worldmod come from your working tree, so the
ref needs no dev mod, and no game file is edited.

The world holds only what devkit places: the grid, the `--browser` node and,
for `spiral`, The Core. The game's map generation is switched off and the mapgen
is `singlenode`, so nothing stands in front of or behind the grid. It stays off
when the world is reopened. Spawn may have no ground, so gravity is off for
players; press `K` to fly.

`--terrain` keeps what the game generates (in Skyblock: Zero, The Core and
natural emitters). `--mapgen NAME`, such as `v7` for a game about terrain,
implies it. With `--terrain` alone the mapgen is `singlenode` when the game
allows it.

`--layout NAME` picks a [grid layout](SUITES.md#grid-layouts) (default
`diagonal`). `spiral` works only for Skyblock: Zero here: it needs a center node,
and the build does not take the `devkit_center_node` setting.
`--center X,Y,Z` moves the grid (default `0,0,0`). The diagonal plane rises
over terrain by itself; for `chains` in such a game, use a center above it,
such as `0,200,0`, and `/teleport` there. `--browser` also puts an item browser
node next to spawn. The world is built with [the freeze](#freeze-the-world)
on, so nothing in the grid changes, or crashes the game, before you look at it.
A chat message on joining says so until you type `/freeze off`, which is saved
with the world. A frozen build warns that late errors may be missed: the build
is not a test, so use `devkit run`. `--no-freeze` builds a running world. Full light
is [baked over the grid](#light-the-grid); `--no-light` skips it, and a
`--terrain` world gets it only with `--light`.

The worldmod adds:

| Command | Effect |
| --- | --- |
| `/node_grid [layout=NAME] [filter] [spacing]` | Place nodes. `diagonal` faces the diagonal you look along; `spiral` needs a center node and is always around `0,0,0` (Skyblock: Zero's Core). |
| `/node_grid_clear` | Remove them. |
| `/item_browser` | Place an item browser node; right-click it. |
| `/entity_spawner`, `/entity_spawner_all [filter]` | Entity spawner tools. |
| `/node_remover` | A tool: left-click a node (or liquid) up to 32 away to delete it. |
| `/place_node <node> <distance>` | Place a node 1-200 nodes from your eyes, along your view. |

## Install the Game Only

    devkit release --luanti-root ~/.minetest --game-only 4

This installs `games/<prefix><name>` and nothing else: the same copy, submodules,
title, icon, staging and skip rules as above, with no world and no Luanti server.
Restart Luanti if it is running, pick the new game and make a world yourself.
Such a world has no `showcase` worldmod.

`--layout`, `--center`, `--browser`, `--no-freeze`, `--light`,
`--no-light`, `--terrain`,
`--mapgen`, `--compat` and `--timeout` are usage errors (exit 64) with `--game-only`, and
`$DEVKIT_COMPAT` is ignored.

A ref with its game or world already installed is skipped, so to add a
laid-out world later, `remove` the ref first. A world you name `<world prefix><name>`
yourself is not devkit's: `remove` then refuses the ref until you rename or
delete that world.

## Version Names and Icons

`<name>` is the ref, except that a version ref is named by its number alone:
`3`, `v2.1` and `<game>-2.1` become `3`, `2.1` and `2.1`. Type the ref as git
knows it. Other refs (`main`, commit hashes, a bare `v3`) are unchanged.

| Option | `v1.1.5` when the largest tags are `1.x`, `x.19`, `x.x.7` |
| --- | --- |
| (none) | `1.01.5` |
| `--no-pad` | `1.1.5` |
| `--min-digits 2,3,3` | `01.001.005` |

Names are zero-padded so Luanti's text sort follows version order. Each part
gets as many digits as its largest number among the tags. The width grows when
the tags do (major 9 to 10); a ref installed with the old width is skipped, so
`remove` it first to rename it.

### Padding Check and Minimum Widths

`release` first scans every tag and prints, for each part, the largest number,
the digits it needs and the width used. `--check` prints this and the install
names, then stops: no `--luanti-root` or server is needed.

The scanned digits are the default minimum widths. `--min-digits 2,3,3` sets a
higher minimum for MAJOR, MINOR, PATCH and so on (0: keep the scanned width). It
never narrows a width the tags call for.

    devkit release --semver --min-digits 2,3,3 --check --all

With `--semver`, a dev snapshot such as `0.4.dev-20120326` is read as version
`0.4.0` with the pre-release `-dev-20120326`.

`--semver` reads `MAJOR.MINOR.PATCH[-PRE]`: a missing part is 0 (`1.1` is
`1.1.0`) and `-rc.1` is kept. Luanti sorts `1.0.0-rc.1` after `1.0.0`, not
before it.

### Other Tag Styles

A leading `v` or game name (`asuna-1.2`, `asuna_v1.2`) is understood. For other
styles give `--tag-format`, where `{version}` marks the number and `*` matches
any text:

    devkit release --luanti-root ~/.minetest --tag-format 'release-{version}' --all
    devkit release --luanti-root ~/.minetest --tag-format '{version}_*' --all

To make it stick, set `"tag_format": "release-{version}"` in the game's
`devkit_project.json`. `sweep`, `fixture --all-tags` and `fixture_names.py` read
that key too. A game with a built-in entry in `devkit_profile.py` can carry it
there. Plain tags still count alongside the format.

When two refs give the same name (`45` and `45_hotfix` under `{version}_*`), the
first is installed and the other reported as skipped. `--all` goes in git's
version order.

The unpadded version is drawn on the installed copy of `menu/icon.png`; the
repo's icon is not edited. This needs ImageMagick, checked before anything is
built: `brew install imagemagick`, `sudo apt install imagemagick` or
`winget install ImageMagick.ImageMagick`. `update` and `remove` do not.

`remove` and `update` find an install under any padding, so they need no padding
options or `--semver`. Give them `--tag-format` if `release` had it and it is not in the
config.

## Freeze the World

`/freeze [on|off]` (no argument toggles) stops ABMs, node timers, liquid flow,
falling and attached-node drops, entity spin (`automatic_rotate`, as in the
cube inside a gravitational attractor), and the Skyblock: Zero switching stations
(where the ref has `sbz_api.enable_switching_station_globalstep`). Where the game
has its own `/freeze`, devkit's is `/showcase_freeze`. The state is
saved with the world. While frozen, the server setting `liquid_loop_max` is 0;
it is put back on unfreeze and on a clean exit. After a crash, check your
`minetest.conf` for a leftover line. A node that should have fallen stays until
something next to it changes.

A world that starts frozen also shows animated node textures (including liquids
and nodes inside entities) as their first frame. Clients receive node
definitions once, so `/freeze` changes this only after a server restart; a
rejoin is not enough. A texture whose size cannot be worked out stays animated
and is logged as a `[freeze]` warning.

These still move while frozen:

- LBMs, `core.after` jobs and other globalsteps, and whatever they change.
- Entities: `on_step` movement, sprite frames and mesh animations, and spin set
  after activation (such as a dropped item whose stack grows).
- Particles and particle spawners.
- Animated `inventory_image` and `wield_image` (and their overlays), in the
  hotbar, inventory and hand.
- Formspec `animated_image[]`.
- Client effects such as waving nodes, and the sky and sun if time passes.

## Light the Grid

`/light [on|off]` (no argument toggles). On writes full day and night light into
the grid plus 8 nodes around it (without a grid, 24 nodes around you), and keeps
the sky at day for every connected player. A node change recalculates the light
next to it; `/light on` bakes again. Off recalculates the area's light and puts
the sky back. The state and the baked light are saved with the world. In
Skyblock: Zero the players are also listed in `sbz_api.forced_light`, so planets
leave their sky alone.

A command the game already has (from its own dev mod) is not replaced. Set
`devkit_command_prefix = dk_` in your `minetest.conf` to get `/dk_node_grid`
and so on instead. A ref's own `/node_grid` may be older and lack `layout=`;
use the prefix to get the current one. The local singleplayer, or the player named by the server
setting `name`, is granted `server`, `fly`, `fast`, `noclip`, `give`,
`teleport` and `settime` on joining; other players are not.

`/place_node` needs the full name, such as `default:stone`. It
places as your hand would (callbacks, facing, protection) but needs no
neighbor, and does not stop at walls in between. An occupied spot is refused.
Refs with their own dev mod from your working tree have both commands too.

## Remove Release Installs

    devkit remove --luanti-root ~/.minetest 1 25
    devkit remove --luanti-root ~/.minetest --all --dry-run   # list them
    devkit remove --luanti-root ~/.minetest --all             # list, ask, delete
    devkit remove --all                                       # in release's default folder

This deletes `games/<prefix><name>`, `worlds/<world prefix><name>` (**including what you
built there**; close the world first) and the folder of a failed build. For a
`--game-only` install that is just the game.

Each ref is checked as a whole before anything is deleted. It is left entirely
alone when something at one of its paths was not made by `release` or is a link.
Other refs are still removed. The ref need not exist in git any more. A git
worktree is never removed or overwritten; delete one with `git worktree remove`.

## Names per Game

`devkit_profile.py` picks names from `name` in `game.conf`. For
`skyblock_zero` they are `sbz_` and `SBZ_`; another game gets `<name>_`.

The copy's `game.conf` records the source name as `devkit_game`, so releasing a
copy gives the same names instead of adding a second suffix. Copies made by an
older devkit lack it: restore `name` and `title` in them by hand.

## Update the Dev Tools

    devkit update --luanti-root ~/.minetest

This replaces `worldmods/showcase` in every `<world prefix>*` world it made (name refs to
limit it). Close the world first.

| `update` replaces | `update` keeps |
| --- | --- |
| `worldmods/showcase` | The game copy, map, `world.mt`, other worldmods (such as compat shims), player data and the mod storage |

So a change to how `release` builds (a new default or build step, a different
game copy) does not reach an existing world. The mod storage also keeps the
world's `void`, freeze and light state.

## Rebuild an Install

    devkit update --rebuild --luanti-root ~/.minetest 3

This makes the game and world of each REF again, as `release` does on a clean
folder. **Everything built in the world is deleted.** Close it first.

- At least one REF is needed.
- The new install is built first. If that fails, the old one is left as it was.
- It reuses the `release` options saved in the world's `devkit_release.json`
  (layout, center, mapgen, freeze, light, browser, compat, `--semver`). Older
  worlds have no such file: they get the defaults, plus `$DEVKIT_COMPAT`, and
  the command says so. To give other options, use `remove` and then `release`.
- It needs what `release` needs: a Luanti server, and ImageMagick for version
  refs.

Rebuild when a world misbehaves, or when you want what a newer devkit or a moved
ref would build. See [Troubleshooting](TROUBLESHOOTING.md) to compare first
without touching the old world.

Grids stay where they were built. To move one, `/teleport` next to it, run
`/node_grid_clear` (it skips unloaded nodes), then `/node_grid` where you want
it. Or [rebuild](#rebuild-an-install).

Building, reopening and `update` are verified headless only. Not checked in a
graphical client: joining, the granted privileges, the item browser clicks,
using the spawner, textures, and whether liquids or falling nodes from the grid
reach spawn.

The release build does not apply the project's `headless_conf`. Nodes
that need it, such as ones that only register under `secure.http_mods`, are left out of the grid.
