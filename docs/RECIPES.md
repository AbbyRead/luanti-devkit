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
devkit fixture 4
devkit fixture main
```

This runs `headless/fixture.sh` in a temp worktree: build a world holding
every legacy node, item and entity of the ref, then reload a copy and compare.
Legacy means registered in the ref and gone from `HEAD`, so the ref's dump and
the `HEAD` dump decide the names. A committed `dumps/registry_<label>.json` is
used when it was made at the same commit, else the ref is dumped for the run.

Worlds are kept in a cache outside git, never in the repo: `--cache DIR`, else
`$DEVKIT_CACHE`, else `~/.cache/devkit`. The cache key covers the ref's commit,
the names, the suite and runner files and the engine binary, so a change to any
of them rebuilds the world. The command prints each world's path.

`devkit fixture --all-tags` does the same for every git tag that reads as a
version, oldest first. New tags need no setup; other tags are listed as ignored.
`--jobs N` builds several at once, and `--budget SEC` stops starting new ones,
so a long sweep can be run again until it is done. `--json FILE` gives the
results to other tools.

Expected gaps and drifts per ref live in `fixture_expected.json` beside the
project's suites folder. A difference from the record fails the run; `--record`
writes what was observed. Exit codes follow [`devkit
run`](OUTCOMES.md#outcomes): 1 when a fixture suite failed or a ref differs from
its record.

## Scan Every Tag

```sh
devkit scan --settle 15 --budget 230     # repeat until both passes say "tool errors 0, left 0"
devkit scan --settle 15 --dry-run        # work left, in scan order
devkit scan index                         # --luanti DIR adds engine-at-release
devkit scan --match-engine --luanti DIR   # rerun on built engines of that time
```

A scan first builds a world per ref (`world_grid`), then reopens the kept worlds
(`world_reopen`); `--no-reopen` stops after the first pass. `--budget` covers
both passes, so one call may end partway through either.

Refs run oldest, newest, 2nd oldest, 2nd newest and so on, even when you name
them, so a partial scan covers both ends. The grid pass skips a ref already
recorded with the same `--settle` (0-30, default 2) and `--scope`; a ref is
reopened again only when its world was made again. A recorded `ok` from older
verdict rules runs again in either pass. Leave `--force` off when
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

The two passes were verified as separate commands on a few refs, not on
all tags.
