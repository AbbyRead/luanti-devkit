# Screenshot a Node Grid

[Index](../README.md) | [Playable Release Worlds](RELEASE.md)

`devkit screenshot REF...` photographs the node grid of each ref with a real
Luanti client on a virtual display: square, head-on, the whole grid centered, no
HUD or chat. It runs `devtools/screenshot/capture.py`, which can also be used
[on its own](#run-the-capture-script).

## Requirements

- Linux with `Xvfb` on `PATH`.
- Python 3 with Pillow.
- A Luanti client (tested with 5.18.1, software rendering).

A Luanti server is needed too, found as [`release`](RELEASE.md) finds it
(`$LUANTI_BIN`, `$LUANTI_ROOT/bin`, ...). A client build can serve as both.

## Take a Screenshot

    devkit screenshot [--game-repo DIR] [--client BIN] [--out DIR] [--size N]
                      [--sky COLOR] [--mapgen NAME] [--compat NAMES] REF...

For each ref it builds a release world (frozen, `diagonal` layout) in a
temporary folder, takes the picture, and removes the folder. It does not read or
change your installs, worlds or `minetest.conf`.

| Option | Default | Effect |
| --- | --- | --- |
| `--client BIN` | `$LUANTI_CLIENT` | Client or AppRun that can render; a server build cannot. |
| `--out DIR` | current directory | Where the files go; created if missing. |
| `--size N` | 2160 | Width and height in pixels. |
| `--sky COLOR` | `#808080` | Plain background. `""` keeps the game's sky. |
| `--mapgen NAME` | as `release` | World mapgen. |
| `--compat NAMES` | `$DEVKIT_COMPAT` | [Shims for old releases](COMMANDS.md#compat-shims). |

Each ref gets `<release world name>.png` and `.log` (the client log, or the
server output if the build failed), with version numbers
[padded](RELEASE.md#version-names-and-icons) as `release` pads them. **Files of
those names are replaced**, and are deleted first, so a failed ref leaves no old
picture. All refs are checked before anything is built, and a failed ref does not
stop the rest. One line per ref reports the result:

| Line | Meaning |
| --- | --- |
| `OK` | Saved; looked unchanged over the quiet period. |
| `UNSETTLED` | Saved, but still changing. Look at it. |
| `FAIL` | No picture; the line gives the reason. |

| Exit | When |
| --- | --- |
| 0 | Every ref is `OK`. |
| 1 | A ref is `UNSETTLED` or `FAIL`. |
| 64 | Usage error, including an unknown ref. |
| 70 | Not Linux, or no client, server, Xvfb or Pillow; nothing was built. |
| 130 | Interrupted; temporary files and child processes are gone. |

Luanti looks in its own `games/` folders before the folder devkit points it at.
If it loads an installed game with the same folder name as the ref's, the ref
fails and the line names that folder. An AppImage client may report it under a `/tmp` link to its own `share/`, such as `/tmp/O_YC_/luanti/games/<name>`.

## Run the Capture Script

For other capture options, or a world you keep, build a world with [`release`](RELEASE.md), then point the script at the world
and at the folder holding its game:

    devkit release --into /tmp/shots HEAD
    python3 devtools/screenshot/capture.py \
        /tmp/shots/worlds/WORLD /tmp/shots/games grid.png \
        --client /path/to/luanti --log grid.log

Replace `WORLD` with the world folder `release` made. The world needs
`node_grid_positions.txt` and the default `diagonal`
[layout](SUITES.md#grid-layouts), which the camera angle assumes. Keep the
default freeze on.

The script runs on a temporary copy of the world, with its own home folder, user
folder and client config. It drops saved players and adds a temporary worldmod
that places the camera and hides overlays.

## Script Exit Status

| Status | Meaning |
| --- | --- |
| 0 | Saved. The picture looked unchanged over the quiet period. |
| 3 | Saved, but still changing when `--settle-timeout` ran out. |
| 1 | No picture: the client failed, the frame was one solid color, or `--distance` is too large. |

A usage error exits 2. **Exit 0 does not prove nothing is animating**; see
[below](#exit-0-is-not-proof).

## Script Options

| Option | Default | Effect |
| --- | --- | --- |
| `--size N` | 2160 | Width and height in pixels. 1440, 1080 and 720 also work. |
| `--sky COLOR` | `#808080` | Plain background. `""` keeps the game's sky. |
| `--margin F` | 0.04 | Space around the grid, as a fraction. |
| `--distance N` | from grid size | Camera distance in nodes. Too far for the grid is an error. |
| `--timeout S` | 90 | Wait for the client to report the scene ready, per attempt. |
| `--delay S` | 2 | Wait after that report before comparing frames. |
| `--quiet N` | 5 | Matching frames, grabbed 1 s apart, that count as settled. |
| `--tolerance N` | 1 | Largest channel difference treated as unchanged. |
| `--settle-timeout S` | 90 | Longest wait for a settled picture. |
| `--set KEY=VALUE` | | Extra client or server setting; repeatable. |
| `--log FILE` | | Copy the client log here. |

`--help` lists every option.

## What Can Still Animate

The [freeze](RELEASE.md#freeze-the-world) stops much of the world and shows
animated node textures as their first frame, but only in a world that starts
frozen. These can still move:

- LBMs, `core.after` jobs, other globalsteps and whatever they change.
- Entities: movement, rotation (including dropped items), sprite and mesh
  animation.
- Particles and particle spawners.
- Node textures whose size the freeze could not work out (logged as a
  `[freeze]` warning).
- Everything the freeze covers, in a world built with `--no-freeze`.

HUD elements and formspecs are removed about every half second, so their
animations should not show. While capturing, waving nodes, auto exposure and
dynamic shadows are off. Camera, sky and time of day are reapplied, but a game
that changes them on every server step has not been tested.

## Exit 0 Is Not Proof

"Settled" only means the grabbed frames matched for a few seconds. A client that
renders slowly, or motion slower than that window, passes. At 2160 with one CPU
core, unfrozen worlds produced a new frame only about every 5 seconds, and 2 of
4 runs exited 0 (the other 2 exited 3). Look at the picture. A larger `--quiet`
should lower the risk but cannot remove it.

## Runs May Differ

Pixel-identical output between runs is not guaranteed, even when two runs both
exit 0. Do not compare screenshots byte for byte as a test.

With `--sky ""`, the default sky can be captured before it has finished
changing, so the background can differ from run to run. Use the plain default
sky when the background matters.

## Startup Stall

Sometimes the client starts its server and then never joins. The script waits
`--timeout`, then launches once more on a fresh copy of the world; it does the
same if the client exits before reporting ready. With `--log FILE`, the failed
attempt's log is kept as `FILE.first`. If the second attempt fails too, the
exit status is 1. A retry after a stall adds about `--timeout` seconds. The
cause of the stall is unknown.
