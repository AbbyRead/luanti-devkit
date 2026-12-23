# Command Reference

[Index](../README.md) | [Outcomes and Output Files](OUTCOMES.md) | [Suites](SUITES.md) | [Recipes](RECIPES.md)

## Help

    devkit help                  # or --help, -h: every command in one line each
    devkit help COMMAND          # or devkit COMMAND --help: all its options
    devkit help scan index

Help exits 0. It needs no valid ROOT when `-h` or `--help` is the only word
after the command; with other options as well, a ROOT you named is checked first.
`run REF --help` and
`run REF SUITE --help` are usage errors. An unknown command is named on stderr
(`devkit: unknown command: WORD`) and exits 64. Plain `devkit` prints the
overview to stderr and exits 64.

## ROOT Selection

`--root DIR` or `--root=DIR` picks the game (see
[Choosing the Game](SETUP.md#choosing-the-game-root)). It works for every command,
anywhere before a `--`. Giving it twice or empty is a usage error (exit 64).

## Run

    devkit run [--root DIR] [--timeout SEC] [--out DIR] [--keep-world DIR]
               [--from-world DIR] REF [SUITE] [ARGS...] [-- ARGS...]

| Option | Meaning |
| --- | --- |
| `--timeout` | Server limit, 10-270 s (default 200). |
| `--out` | Result folder (default `$TMPDIR/devkit_out`). |
| `--keep-world` | Save map and grid files to `DIR/<ref>.<suite>/`. |
| `--from-world` | Start from a copy of a folder that has `world.mt`. |

`SUITE` defaults to `boot`. Put `run` options **before** `REF`; `--root` is the
exception. Plain words after `SUITE`, such as `scope=all`, go to the suite; name
`SUITE` to pass them. A word after `REF` that starts with `-` is never a suite
name: it is a usage error (exit 64), so a misplaced `--timeout` is not silently
ignored. To give the suite such a word, put it after `--`; the words after that
`--` go to the suite, without it:

    devkit run --timeout 20 HEAD
    devkit run HEAD -- --verbose
    devkit run HEAD node_count -- --verbose
    devkit run HEAD boot --root ~/games/skyblock_zero

## Other Commands

    devkit suites [--root DIR] [--all]
    devkit fixture [--root DIR] [--timeout SEC] [--out DIR] [--save] REF
    devkit play [--root DIR] REF
    devkit release [--root DIR] [--into DIR] [--layout NAME] [--center X,Y,Z]
                   [--timeout SEC] [--browser] [--freeze] [--light] REF... | --all
    devkit remove [--root DIR] [--into DIR] REF...
    devkit update [--root DIR] [--into DIR] [REF...]
    devkit scan [--root DIR] [--dry-run] [--no-reopen] [OPTIONS] [REF...]
    devkit scan index [--root DIR] [--out DIR] [--file PATH]
    devkit sync [--root DIR]

`suites` lists suites with their one-line headers and the input each needs. It
hides suites that need a world file another command prepares, or a mod ROOT
lacks; `--all` lists those too. `run` accepts a hidden suite by name (the mod
must be in REF).
`play` adds a playable worktree of REF; see [Looking at an Old Release In-Game](PLAY.md).
`release` makes installed games and laid-out worlds; see [Playable Release
Worlds](RELEASE.md).
`fixture` builds and verifies a legacy-world fixture (see [Recipes](RECIPES.md#build-a-fixture-for-any-ref));
its `--timeout` is 10-270 s and covers both of its server steps, so it defaults
to 250. For `release`, `--timeout` is per ref, 10-270 s (default 200).
`remove` and `update` are described next, then `scan`.

## Remove and Update

`remove` deletes whatever `play` and `release` made for each REF and prints each
path it removed. `update` refreshes the dev tools of release worlds, all of them
when no REF is given.

For `release`, `remove` and `update`, `--into DIR` is the Luanti user folder and
defaults to `$DEVKIT_INTO`; it is never guessed. `release` and `update` need it.
`remove` without it removes only worktrees and says release installs were not
checked. **With `$DEVKIT_INTO` set, `devkit remove 4` also deletes world
`SBZ_004` and what you built there.** `remove` and `update` refuse a DIR that
does not exist.

Both exit 1 when a ref failed (for `remove`, also when it had nothing to
remove). `remove` exits 70 when git failed. The old forms `play --remove`,
`release --remove` and `release --update` are usage errors (exit 64).

See [Remove Release Installs](RELEASE.md#remove-release-installs) for the checks.

## Scan

    devkit scan [--root DIR] [--dry-run] [--no-reopen] [--out DIR] [--timeout SEC]
                [--budget SEC] [--force] [--settle SEC] [--scope accessible|all] [REF...]
    devkit scan index [--root DIR] [--out DIR] [--file PATH]

`scan` runs `world_grid` on each ref, keeping its world, then runs
`world_reopen` on the kept worlds. `scan index` writes a Markdown table of the
records, to stdout unless `--file` names a file.

| Option | Meaning |
| --- | --- |
| `--dry-run` | Run and write nothing; list the pending work of both passes. |
| `--no-reopen` | Run only the `world_grid` pass. |
| `--out` | Records and worlds (default `$TMPDIR/devkit_out/scan`). |
| `--timeout` | Server limit per ref, 10-270 s (default 200). |
| `--budget` | Start no ref after SEC seconds, counted over both passes. |
| `--force` | Redo recorded refs in both passes. |
| `--settle` | Time for timers, ABMs and LBMs, 0-30 s (default 2). |
| `--scope` | `accessible` (default) or `all` placeable nodes. |

Older scans wrote to `$TMPDIR/world_scan` by default. Those records and worlds
are not picked up, so their refs count as not scanned, unless `--out` names the
old folder, for `scan index` too:

    devkit scan --out "${TMPDIR:-/tmp}/world_scan"
    devkit scan index --out "${TMPDIR:-/tmp}/world_scan"

A `--timeout` outside its range is a usage error (exit 64) before any ref runs.
Without REFs, every tag is scanned. The old words `run`, `reopen` and `list` are
usage errors (exit 64) that name the new form; for a ref with such a name, write
`heads/NAME` or `tags/NAME`. See [Scan Every Tag](RECIPES.md#scan-every-tag).

A scan exits 0 when no ref hit a tool error, whatever outcomes were recorded and
even if `--budget` left refs. If any ref hit a tool error, the others still run
and the exit is 70; an interrupt (130) wins over that. A dry run exits 0.
A ref whose `world_grid` run hit a tool error is not reopened in that call.

## Sync Submodules

    devkit sync [--root DIR]

After you switch ROOT to another tag or branch, this brings its submodules to
the recorded commits: `git submodule sync --recursive`, then `git submodule
update --init --recursive`. It may use the network. It never passes `--force` or
`--remote`, and never switches ROOT's own branch or tag.

It first checks every submodule. If one has uncommitted or untracked files (or
files in a folder that is not checked out), it lists them, changes nothing and
exits 1. Ignored files do not count. A git failure exits 70; rerunning is safe,
and helps if a nested submodule's URL changed.

Folders left over from removed submodules are reported, never deleted. An
unchanged leftover does not block a later sync.
