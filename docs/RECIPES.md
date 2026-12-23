# Recipes

[Index](../README.md) | [Command Reference](COMMANDS.md) | [Suites](SUITES.md)

## Reopen a Grid World

```sh
devkit run --keep-world /tmp/kept HEAD world_grid
devkit run --from-world /tmp/kept/HEAD.world_grid HEAD world_reopen
```

In these folder and result file names, characters of REF other than letters,
digits, `_`, `.` and `-` become `_`: for `origin/master`, pass
`--from-world /tmp/kept/origin_master.world_grid`.

## Build a Fixture for Any Ref

```sh
devkit fixture 47
devkit fixture 4
```

This runs `headless/fixture.sh` in a temp worktree: build a world holding
every legacy node, item and entity of the ref, then reload a copy and compare.
The kept world is `$TMPDIR/devkit_out/fixtures/<ref>` (`--out DIR` changes the
base). Worlds over `$DEVKIT_FIXTURE_MAX_KB` (2048) are not kept.

The names come from `fixture_names/<ref>.json` beside the
saved worlds (tags
45, 46, 46.1, 47). For any other ref there is none, so the command makes one in
a temp dir from a fresh `dump` of the ref and the committed `HEAD` dump (only as
current as that file; with no committed dump, `HEAD` is dumped for the run), and copies it to `<out>/<ref>.fixture.names.json`.

The repo is not written unless you pass `--save`: then a made name list goes
to `fixture_names/` and the world to the project's worlds dir. The
`fixture.sh` output is `<out>/<ref>.fixture.txt`. Exit codes follow [`devkit
run`](OUTCOMES.md#outcomes): 1 when a fixture suite failed, 2 when setup failed.

Tag 4 gives 4 nodes and no entities; both `4` and `47` were verified headless.

## Scan Every Tag

```sh
devkit scan --settle 15 --budget 230     # repeat until both passes say "tool errors 0, left 0"
devkit scan --settle 15 --dry-run        # work left, in scan order
devkit scan index
```

A scan first builds a world per ref (`world_grid`), then reopens the kept worlds
(`world_reopen`); `--no-reopen` stops after the first pass. `--budget` covers
both passes, so one call may end partway through either.

Refs run oldest, newest, 2nd oldest, 2nd newest and so on, even when you name
them, so a partial scan covers both ends. The grid pass skips a ref already
recorded with the same `--settle` (0-30, default 2) and `--scope`; a ref is
reopened again only when its world was made again. Leave `--force` off when
rerunning to resume, since it starts over.

`--dry-run` prints `grid REF` lines, then `reopen REF` lines, and nothing when no
work is left. It follows the same defaults and skip rules as a scan, so pass it
the same options. A line ending in `(if grid ok)` runs only if that ref's pending
grid run ends `ok`.

A named ref that git cannot resolve stops the scan or dry run before anything
runs: exit 64 with the same `git tag` / `git branch -a` hint.

A tool error on a ref (exit 70 once the other refs have run) writes no record,
so running the command again retries it. If it keeps failing, see
[Troubleshooting](TROUBLESHOOTING.md).

SIGINT or SIGTERM to a scan (the scan process or its process
group) stops the current `devkit run`, waits for its cleanup, starts no further
refs, writes no record for that ref and exits 130. Run the command again to
continue. If scan dies some other way (SIGHUP, SIGKILL), the current `devkit
run` carries on alone until it finishes or times out.

The two passes were verified on 4, 47 and HEAD (as separate commands), not on
all tags.
