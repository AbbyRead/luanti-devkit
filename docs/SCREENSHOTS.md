# Screenshot a Node Grid

[Index](../README.md) | [Playable Release Worlds](RELEASE.md)

`devkit screenshot REF...` photographs the node grid of each ref with a real
Luanti client: square, head-on, the whole grid centered, no HUD or chat. On
Linux the client runs on a virtual display; on macOS it opens a window on your
desktop. It runs `devtools/screenshot/capture.py`, which can also be used
[on its own](#run-the-capture-script).

## Requirements

Both systems need Python 3, a Luanti client that can render, and a Luanti server,
found as [`release`](RELEASE.md) finds it (`$LUANTI_BIN`, `$LUANTI_ROOT/bin`,
...). A client build can serve as both, so setting `$LUANTI_BIN` to one is
enough.

### Linux

- `Xvfb` on `PATH`.
- Pillow with X support.
- Tested with a 5.18.1 client, software rendering.

### macOS

- Luanti 5.7 or newer. Give the binary inside the app, such as
  `/Applications/Luanti.app/Contents/MacOS/luanti`, not the `.app` folder.
- Pillow and pyobjc, for example in a virtual environment. Activate it before
  running `devkit`:

      python3 -m venv ~/venvs/devkit
      source ~/venvs/devkit/bin/activate
      python3 -m pip install Pillow pyobjc-framework-Quartz

- Screen Recording permission for your terminal (System Settings > Privacy &
  Security). Restart the terminal after allowing it.
- A logged-in, unlocked desktop with the display awake.
- The server steps also need the GNU tools listed in [Setup](SETUP.md).

The client window may be covered by other windows. Do not resize it. The capture
is converted to sRGB; the title bar is cropped off, the top two rows repeat the
third, and the transparent rounded corners are filled with the color of the
left-edge middle pixel.

## Take a Screenshot

    devkit screenshot [--game-repo DIR] [--client BIN] [--out DIR] [--size N]
                      [--sky COLOR | --transparent] [--terrain]
                      [--mapgen NAME] [--settle-timeout SEC] [--compat NAMES] (--all | REF...)

For each ref it builds a release world (frozen, fully lit, `diagonal` layout) in a
temporary folder, takes the picture, and removes the folder. The world holds
only the grid, so nothing stands in front of or behind it. It does not read or
change your installs, worlds or `minetest.conf`.

## Transparent Background

    devkit screenshot --transparent REF...

Saves an RGBA PNG in which the sky is transparent. Works with `--all` too.

One client session shoots the grid on a black sky, a white sky and black again.
How much a pixel changes between black and white gives its transparency, so
glass and water stay partly transparent and no node color is special. The two
black shots must match, or the result is reported `UNSETTLED`: something moved.

All four corners must be plain sky, so this fails if `--terrain` or your own
building covers one. Each of the three shots has its own `--settle-timeout`.

Edges are as smooth as the client renders them, which is not at all by default.

## Photograph Every Release World

    devkit screenshot --all

`--all` photographs the worlds [`release`](RELEASE.md) already made in the Luanti
user folder (`--luanti-root`, else `$LUANTI_ROOT`, else
[Luanti's own](SETUP.md#luanti-folder)). Nothing is built and no server is
needed. Each picture comes from a temporary copy of the world, so what you built
or changed there shows, and the world itself is left alone. Close it first.

Worlds built with `--no-freeze`, `--terrain` or another `--layout` are included.
Capture [holds them still](#what-can-still-animate), but another layout or
terrain may be badly framed. `--terrain`, `--mapgen` and `--compat`
are usage errors with `--all`.

Afterwards it lists the tags that were left out:

| Listed as | What to do |
| --- | --- |
| `not installed` | `devkit release --all` adds them and skips the rest. |
| `game only, no world` | `devkit remove` them, then `devkit release` them. |
| `skipped` | See the `SKIP` line: the game or the node grid is missing. |

Listed tags do not change the exit code, unless there was nothing to photograph.

| Option | Default | Effect |
| --- | --- | --- |
| `--all` | off | [Every release world](#photograph-every-release-world) instead of REFs. |
| `--luanti-root DIR` | `$LUANTI_ROOT` | With `--all`, the Luanti user folder to look in. |
| `--tag-format FORMAT` | | As given to `release`. |
| `--client BIN` | `$LUANTI_CLIENT`, else `$LUANTI_BIN` | Client binary or AppRun that can render; a server build cannot. |
| `--out DIR` | current directory | Where the files go; created if missing. |
| `--size N` | 2160; 1600 on macOS | Width and height in pixels; see [Size Limit on macOS](#size-limit-on-macos). |
| `--sky COLOR` | `#808080` | Plain background. `""` keeps the game's sky. |
| `--transparent` | off | [Transparent background](#transparent-background); not with `--sky`. |
| `--terrain` | off | Keep what the game generates; it may cover the grid. |
| `--mapgen NAME` | `singlenode` | World mapgen; implies `--terrain`. |
| `--settle-timeout SEC` | 90 | Longest wait for an unchanging picture; then it is saved as `UNSETTLED`. |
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
| 70 | Unsupported system, or something needed is missing; nothing was built. |
| 130 | Interrupted; temporary files and child processes are gone. |

Exit 70 covers a system other than Linux or macOS, a missing or unusable client
or server, a missing `Xvfb` (Linux) or `screencapture` (macOS), and Python
modules that cannot be imported. The messages say which.

Exit 1 means at least one ref has no picture or an unsettled one. On macOS,
`capture.py` checks Screen Recording permission, the screen and the size only
after a ref's world is built, so those problems are `FAIL` lines and exit 1, not
70.

Luanti looks in its own `games/` folders before the folder devkit points it at.
If it loads an installed game with the same folder name as the ref's, the ref
fails and the line names that folder. An AppImage client may report it under a `/tmp` link to its own `share/`, such as `/tmp/O_YC_/luanti/games/<name>`.

## Size Limit on macOS

The window is `--size` divided by the display scale, in points (1600 pixels is
800 points at scale 2). It and its title bar must fit the visible area of the
primary screen, the part without the menu bar and Dock. A larger size is refused,
because macOS shrinks a window that does not fit, and the picture would not be
square.

To find the largest size, ask for one that is too large. Use a scratch `--out`,
since files for the ref are [replaced](#take-a-screenshot):

    devkit screenshot --out /tmp/size-check --size 9999 HEAD

The `FAIL` line names the largest size that fits. For example, a 1440 x 870 point
visible area at scale 2 allows 1676. Linux has no such check.

## Run the Capture Script

For other capture options, or a world you keep, build a world with [`release`](RELEASE.md), then point the script at the world
and at the folder holding its game:

    devkit release --luanti-root /tmp/shots HEAD
    python3 devtools/screenshot/capture.py \
        /tmp/shots/worlds/WORLD /tmp/shots/games grid.png \
        --client /path/to/luanti --log grid.log

On macOS, run it with the Python that has the [modules above](#macos).

Replace `WORLD` with the world folder `release` made. The world needs
`node_grid_positions.txt` and the default `diagonal`
[layout](SUITES.md#grid-layouts), which the camera angle assumes.

The script runs on a temporary copy of the world, with its own home folder, user
folder and client config. It drops saved players and adds a temporary worldmod
that places the camera and hides overlays.

## Script Exit Status

| Status | Meaning |
| --- | --- |
| 0 | Saved. The picture looked unchanged over the quiet period. |
| 3 | Saved, but still changing when `--settle-timeout` ran out. |
| 1 | No picture: the client failed, the frame was one solid color, `--distance` is too large, or a [macOS check](#macos-failures) failed. |

A usage error exits 2. **Exit 0 does not prove nothing is animating**; see
[below](#exit-0-is-not-proof).

### macOS Failures

On macOS, status 1 also covers these, and the message says which:

- pyobjc is missing, or the terminal lacks Screen Recording permission.
- There is no screen, or no client window on screen.
- `--size` [does not fit the screen](#size-limit-on-macos).
- The client did not report its window size, or rendered another size.
- `screencapture` failed, the image had an unexpected size, or it could not be
  converted to sRGB.

## Script Options

| Option | Default | Effect |
| --- | --- | --- |
| `--size N` | 2160; 1600 on macOS | Width and height in pixels. |
| `--sky COLOR` | `#808080` | Plain background. `""` keeps the game's sky. |
| `--transparent` | off | [Transparent background](#transparent-background). |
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
animated node textures as their first frame. These can still move:

- LBMs, `core.after` jobs, other globalsteps and whatever they change.
- Entities: movement, and sprite and mesh animation.
- Node textures whose size the freeze could not work out (logged as a
  `[freeze]` warning).

Capture loads the current freeze into its copy of the world, so worlds built
with an older devkit, thawed with `/freeze off` or built with `--no-freeze` are
held still too. It also drops particles and particle spawners, so pictures never
show them, and stops entity spin set later.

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
