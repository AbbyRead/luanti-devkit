# Command Reference

[Index](../README.md) | [Outcomes and Output Files](OUTCOMES.md) | [Suites](SUITES.md) | [Recipes](RECIPES.md)

## Help

    devkit help                  # or --help, -h: every command in one line each
    devkit help COMMAND          # or devkit COMMAND --help: all its options
    devkit help scan index

Help exits 0. It needs no valid GAME_REPO when `-h` or `--help` is the only word
after the command; with other options as well, a GAME_REPO you named is checked first.
`run REF --help` and
`run REF SUITE --help` are usage errors. An unknown command is named on stderr
(`devkit: unknown command: WORD`) and exits 64. Plain `devkit` prints the
overview to stderr and exits 64.

## Every Ref

`--all` means "everything this command can act on" for `release`, `remove`,
`update`, `screenshot`, `fetch`, `fixture` (also `--all-tags`), `scan` and
`sweep`. `update --rebuild` needs each REF named.

## GAME_REPO Selection

`--game-repo DIR` or `--game-repo=DIR` picks the game (see
[Choosing the Game](SETUP.md#choosing-the-game-game_repo)). It works for every command,
anywhere before a `--`. Giving it twice or empty is a usage error (exit 64).
The old `--root` means the same; giving both counts as twice.

## Run

    devkit run [--game-repo DIR] [--timeout SEC] [--out DIR] [--keep-world DIR]
               [--from-world DIR] [--compat NAMES] REF [SUITE] [ARGS...] [-- ARGS...]

| Option | Meaning |
| --- | --- |
| `--timeout` | Server limit, 10-270 s (default 200). |
| `--out` | Result folder (default `$TMPDIR/devkit_out/<game>`, see [Output Files](OUTCOMES.md#output-files)). |
| `--keep-world` | Save map and grid files to `DIR/<ref>.<suite>/`. |
| `--from-world` | Start from a copy of a folder that has `world.mt`. |
| `--compat` | [Shims for old releases](#compat-shims) (default `$DEVKIT_COMPAT`). |

`run` tests committed files only. When `REF` is the checked-out commit and the
tree has uncommitted or untracked files, a `note:` line says they were not
tested.

`SUITE` defaults to `boot`. Put `run` options **before** `REF`; `--game-repo` is the
exception. Plain words after `SUITE`, such as `scope=all`, go to the suite; name
`SUITE` to pass them. A word after `REF` that starts with `-` is never a suite
name: it is a usage error (exit 64), so a misplaced `--timeout` is not silently
ignored. To give the suite such a word, put it after `--`; the words after that
`--` go to the suite, without it:

    devkit run --timeout 20 HEAD
    devkit run HEAD -- --verbose
    devkit run HEAD node_count -- --verbose
    devkit run HEAD boot --game-repo ~/games/my_game

## Compat Shims

An old release can fail on a newer engine for reasons the release never had.
A shim patches the engine API from a worldmod; the game's files stay as they
are. Shims are off by default and named in the result line, the outcome file,
the `scan` records and the release report. A pass with a shim says "runs with
help", not "runs".

When an old release crashes on load, check the [engine version](#engine-version)
first. For
example, `reused_defs` covers a check that warns on Luanti 5.12.0 to 5.17.0 and
is an error from 5.18.0.

| Shim | Accepts |
| --- | --- |
| `creative_inventory` | Calls to the removed `add_to_creative_inventory` (no hint: the log only shows a nil call). |
| `reused_defs` | A definition table registered a second time (`Item definition table was reused between registrations`). |
| `string_sound` | A string in a definition's `sound` field (`bad argument #7 to 'register_item_raw'`). |

When a run fails and its log shows an error that a shim handles, `run` prints a
`hint:` line naming it and stores the name as `compat_hint` in `outcome.json`.
`release` adds the line under its `FAIL` line, and `fixture` under its result.
For `reused_defs` the same line also suggests an older engine, which needs no
shim because it only warns:

    hint: a compat shim handles an error in the log; retry with --compat reused_defs, or rerun with LUANTI_BIN=$(devkit engine 5.17.0)

`sweep` puts `try --compat NAME` in the reason column and names the older engine
once, in a line below the table. See
[Rerun on an Older Engine](#rerun-on-an-older-engine).

The hint is only a suggestion: no shim is turned on for you, and a passing run or
a shim that is already on gets no hint. Warning lines are ignored, so the reuse
warning of Luanti 5.12.0 to 5.17.0 does not count. `scan` shows no hint. A cached
`fixture` result keeps the hint it was made with; `--rebuild` looks again.

Pick them with `--compat` on `run`, `release`, `screenshot` and `sweep`, or `$DEVKIT_COMPAT` (comma
separated), which `scan` and `fixture` follow too. `scan` does not rescan a
recorded ref because the shims changed; add `--force`. To add a shim, put
`<name>.lua` in `compat/`. For the hint, give its leading comment block a
`-- match: TEXT` line with the error text it handles (plain text, not a pattern;
one line per text). If an older engine accepts the same thing, name it in an
`-- older-engine: VERSION` line there. With several shims in one hint, the
oldest of their versions is shown, and none if a shim has no such line.

## Engine Version

Every `outcome.json` has an `engine` key, and the result lines of `run`,
`release`, `fixture` and `scan` carry `(engine VERSION)`. It is what the binary's `--version` reports, so a ref that crashes on load
has it too. `unknown` means no version was read: no usable binary, or `run`
stopped before the runner (such as a failed checkout).

## Rerun on an Older Engine

To tell "this old release crashes" from "the engine got stricter", run the same
ref on both engines and keep the outputs apart:

    devkit run --out /tmp/eng_new v1.0.0 boot
    LUANTI_BIN=/opt/luanti-5.17.0/bin/luantiserver \
        devkit run --out /tmp/eng_old v1.0.0 boot

- Give `LUANTI_BIN` as a path, not a bare command name.
- [`devkit engine`](#luanti-engines) can build the other version for you.
- Use a complete install of that version. The binary needs the `builtin/` of
  its own version, so do not copy the binary alone.
- Leave `--compat` off and `$DEVKIT_COMPAT` unset, else a shim hides the
  difference.
- Check the `(engine ...)` note to confirm which engine ran.

| Older engine | Newer engine | Likely reading |
| --- | --- | --- |
| pass | fail | The engine changed, often by getting stricter. |
| fail | fail | Compare the two reasons; the same one points at the release. |
| fail | pass | The release needs something the older engine lacks. |

A pass on the older engine can still log warnings about what the newer one
rejects, so read `<ref>.<suite>.log.txt`. One run does not prove the cause: the
two logs do.

`fixture` caches per engine. `scan` does not: give each engine its own `--out`,
or add `--force`.

## Other Commands

    devkit suites [--game-repo DIR] [--all]
    devkit fixture [--game-repo DIR] [OPTIONS] (--all-tags | REF...)
    devkit release [--game-repo DIR] [--luanti-root DIR] [--layout NAME] [--center X,Y,Z]
                   [--timeout SEC] [--browser] [--no-freeze] [--light | --no-light]
                   [--terrain] [--mapgen NAME] [--compat NAMES] [NAMING] REF... | --all
    devkit release [--game-repo DIR] [--luanti-root DIR] --game-only [NAMING] REF... | --all
    devkit remove [--game-repo DIR] [--luanti-root DIR] [--tag-format FORMAT]
                  [--dry-run] [--yes] (--all | REF...)
    devkit update [--game-repo DIR] [--luanti-root DIR] [--tag-format FORMAT] [--all | REF...]
    devkit update --rebuild [--game-repo DIR] [--luanti-root DIR] [--tag-format FORMAT] REF...
    devkit screenshot [--game-repo DIR] [--client BIN] [--out DIR] [--size N]
                      [--sky COLOR | --transparent] [--terrain] [--mapgen NAME]
                      [--settle-timeout SEC] [--compat NAMES] [--luanti-root DIR]
                      [--tag-format FORMAT] (--all | REF...)
    devkit scan [--game-repo DIR] [--dry-run] [--no-reopen] [OPTIONS] [REF...]
    devkit scan index [--game-repo DIR] [--out DIR] [--file PATH]
    devkit engine [--game-repo DIR] [OPTIONS] REF
    devkit sweep [--game-repo DIR] [--compat NAMES] [--budget SEC] [--force]
                 [--timeout SEC] [--out DIR] [REF...]
    devkit fetch [--game-repo DIR] [--jobs N] (--all | REF...)
    devkit sync [--game-repo DIR]

`suites` lists suites with their one-line headers and the input each needs. It
hides suites that need a world file another command prepares, or a mod GAME_REPO
lacks; `--all` lists those too. `run` accepts a hidden suite by name (the mod
must be in REF).
`NAMING` is `[--no-pad] [--min-digits N,N,...] [--semver] [--tag-format FORMAT] [--check]`: see [Version Names
and Icons](RELEASE.md#version-names-and-icons).
`release` makes installed games and laid-out worlds; see [Playable Release
Worlds](RELEASE.md). With `--game-only` it
[installs the game only](RELEASE.md#install-the-game-only).
`fixture` builds and verifies a legacy-world fixture (see [Recipes](RECIPES.md#build-a-fixture-for-any-ref));
its `--timeout` is 10-270 s and covers both of its server steps, so it defaults
to 250. For `release`, `--timeout` is per ref, 10-270 s (default 200).
`screenshot` writes a PNG of each ref's node grid, or with `--all` of each
release world; see [Screenshot a Node
Grid](SCREENSHOTS.md).
`remove` and `update` are described next, then `scan` and `sweep`.

## Remove and Update

`remove` deletes whatever `release` made for each REF and prints each
path it removed. `update` refreshes the dev tools of release worlds, all of them
with `--all` or when no REF is given.

`remove --all` deletes every install and failed build that `release` made for
this game in the folder. It lists them and asks first; `--yes` (`-y`) skips the
question and is required when stdin is not a terminal. `--dry-run` (`-n`), with
`--all` or REFs, only lists. Folders that `release` did not make are kept.
`update --rebuild REF...` [builds the game and world again](RELEASE.md#rebuild-an-install),
**deleting what you built there**.

For `release`, `remove` and `update`, `--luanti-root DIR` is the Luanti user
folder and defaults to `$LUANTI_ROOT`. The old names `--into` and `$DEVKIT_INTO`
still work; `$DEVKIT_INTO` wins over `$LUANTI_ROOT`. The flag does not change
which server is used. Without any of these, `release` and `remove`
use [Luanti's own folder](SETUP.md#luanti-folder) and print it; `update` stops.
**So `devkit remove 4` alone deletes world `SBZ_004` and what you built there.**
`remove` and `update` refuse a DIR that does not exist.

Both exit 1 when a ref failed (for `remove`, also when it had nothing to
remove). The old forms `release --remove` and `release --update` are usage
errors (exit 64).

See [Remove Release Installs](RELEASE.md#remove-release-installs) for the checks.

## Scan

    devkit scan [--game-repo DIR] [--dry-run] [--no-reopen] [--out DIR] [--timeout SEC]
                [--budget SEC] [--force] [--settle SEC] [--scope accessible|all] [REF...]
    devkit scan --match-engine [--luanti DIR] [--window DAYS] [SCAN OPTIONS] [REF...]
    devkit scan index [--game-repo DIR] [--out DIR] [--file PATH] [--luanti DIR] [--window DAYS] [--json]

`scan` runs `world_grid` on each ref, keeping its world, then runs
`world_reopen` on the kept worlds. `scan index` writes a Markdown table of the
records, to stdout unless `--file` names a file.
`--json` writes the records as JSON instead. For `--luanti`, see
[Engine at Release](#engine-at-release).

| Option | Meaning |
| --- | --- |
| `--dry-run` | Run and write nothing; list the pending work of both passes. |
| `--no-reopen` | Run only the `world_grid` pass. |
| `--out` | Records and worlds (default `$TMPDIR/devkit_out/<game>/scan`). |
| `--timeout` | Server limit per ref, 10-270 s (default 200). |
| `--budget` | Start no ref after SEC seconds, counted over both passes. |
| `--force` | Redo recorded refs in both passes. |
| `--settle` | Time for timers, ABMs and LBMs, 0-30 s (default 2). |
| `--scope` | `accessible` (default) or `all` placeable nodes. |
| `--match-engine` | Run on a matching built engine; see [Engine Matching](#engine-matching). |
| `--luanti` | Luanti checkout for `--match-engine` (default `$DEVKIT_LUANTI`). |
| `--window` | Days around the commit that `--match-engine` searches (default 30). |

Both kinds of record store the [shims](#compat-shims) of `$DEVKIT_COMPAT` that
their pass ran with, and `scan index` shows them in the columns `shims` and
`reopen shims`:

| Cell | Meaning |
| --- | --- |
| Shim names | The pass ran with these shims: "runs with help". |
| `none` | The pass ran without shims. |
| `unknown` | Recorded before `scan` stored shims; they may or may not have been on. |
| `-` | No reopen to show. |

A reopen can run with other shims than the grid run that made its world, for
example after you change `$DEVKIT_COMPAT` between two calls. The index lists
those refs above the table, leaving out any with an `unknown` side. `(older
world)` after `reopen shims` means the grid pass has run again since that reopen,
so the two cells are not about the same world. Run `scan` without `--no-reopen`
to reopen the new one.

Older scans wrote to `$TMPDIR/world_scan` by default. Those records and worlds
are not picked up, so their refs count as not scanned, unless `--out` names the
old folder, for `scan index` too:

    devkit scan --out "${TMPDIR:-/tmp}/world_scan"
    devkit scan index --out "${TMPDIR:-/tmp}/world_scan"

The same applies to the later defaults shared by all games,
`$TMPDIR/devkit_out/scan` and `$TMPDIR/devkit_out/sweep`.

A `--timeout` outside its range is a usage error (exit 64) before any ref runs.
Without REFs, every tag is scanned. The old words `run`, `reopen` and `list` are
usage errors (exit 64) that name the new form; for a ref with such a name, write
`heads/NAME` or `tags/NAME`. See [Scan Every Tag](RECIPES.md#scan-every-tag).

A scan exits 0 when no ref hit a tool error, whatever outcomes were recorded and
even if `--budget` left refs. If any ref hit a tool error, the others still run
and the exit is 70; an interrupt (130) wins over that. A dry run exits 0.
A ref whose `world_grid` run hit a tool error is not reopened in that call.

### Engine at Release

`scan index` can show which Luanti was current when each tag was made. Give it a
Luanti git checkout with full history and tags:

    git clone --filter=tree:0 https://github.com/luanti-org/luanti.git
    devkit scan index --luanti ./luanti     # or set $DEVKIT_LUANTI

The column `engine at release` names the latest release on or before the commit
time of the tag, with its date. Releases of that same day are all listed. Both
sides use the committer time of the tagged commit, and days are UTC. Only plain
numbered Luanti tags count, so `-rc`, `-android` and `dev` tags are left out.

The cell reads `unknown` when the checkout cannot answer:

- no checkout was given, or it is shallow or has no release tags
- the tag is newer than the newest release in the checkout (run
  `git fetch --tags` there if a later release exists) or older than the oldest
- the ref is not a tag

A checkout that lacks only some release tags cannot be detected, and then an
earlier release is named. A `--luanti` path that is not a git checkout is a usage
error (exit 64).

With `--json`, each entry of `records` has `tag_date`, `engine_at_release` (a
list of `tag`, `commit`, `timestamp`, `date`; empty when unknown) and
`engine_at_release_unknown` (the reason, else null). The record's `engine` key is
still the engine the tag ran on.

### Engine Matching

Use this to troubleshoot a ref that may fail only because the engine is from
another time. First look at what was around:

    devkit scan index --luanti ./luanti --window 45

`--window DAYS` adds two columns, and runs nothing:

- `engine candidates`: releases within DAYS before or after the commit time of
  the ref, plus `dev`, the last development commit at or before it. Each has a
  short hash and its offset in days. The cell shows the six nearest; `--json`
  lists all, with full hashes, in `engine_candidates`.
- `matched rerun`: the result of `scan --match-engine` on the ref, else `-`.

Without `--window` the table is unchanged. `engine at release` is unaffected.

`dev` comes from the newest of `master` or `main` (origin's or local) and
`HEAD`. It is left out when a release names the same commit, when it is older
than the window, or when the branch ends before the commit time of the ref.

To rerun, build an engine, then opt in:

    devkit engine 5.9.1                     # a tag or hash from the table
    devkit scan --match-engine --luanti ./luanti --window 45 1.0 1.1

Each ref takes the first built engine of: the exact-or-prior release (even
outside the window), then the candidates, nearest first and earlier on a tie.
Nothing is fetched or built. A ref with no built match prints a `skip` line with
the `devkit engine` command to run, and does not change the exit code. A build
with extra `--cmake` arguments counts when there is no plain one.

Records and worlds go to `OUT/engine_match`, so the baseline records stay. The
index has a row per baseline record, and names matched refs that have none. A ref
is run again when a better match has been built. `--match-engine` replaces
`$LUANTI_BIN` for its runs, and combines with the other scan options. It needs a
usable checkout, else it is a usage error (exit 64). `sweep` and `run` do not
match engines.

## Sweep

    devkit sweep [--game-repo DIR] [--compat NAMES] [--budget SEC] [--force]
                 [--timeout SEC] [--out DIR] [REF...]

`sweep` runs suite `boot` on each ref, then `mapgen` if boot passed, and prints
one table. Without REFs it takes every git tag that parses as a version, oldest
first, and lists the other tags on stderr. Named REFs keep their order. It is a
command of its own because `scan` builds, reopens and indexes worlds, and most
of its options and records mean nothing here. Progress goes to stderr, the table
and its summary to stdout.

| Option | Meaning |
| --- | --- |
| `--compat` | [Shims](#compat-shims) to retry a failed ref with (default `$DEVKIT_COMPAT`; `--compat ""` turns that off). |
| `--budget` | Start no run after SEC seconds. |
| `--force` | Ignore recorded results. |
| `--timeout` | Server limit per run, 10-270 s (default 200). |
| `--out` | Records and logs (default `$TMPDIR/devkit_out/<game>/sweep`). |

| Column | Meaning |
| --- | --- |
| `tag` | The ref. |
| `boot`, `mapgen` | The [outcome](OUTCOMES.md); `+shim` when the cell needed shims; `-` when not run; `pending` when left. |
| `shims used` | The shims behind the `+shim` cells, else `-`. |
| `biomes seen` | Biomes in the areas `mapgen` sampled, else `-`. |
| `short reason` | Why a suite did not pass; for a `+shim` row, why it failed without shims. |

A ref always runs without shims first, whatever `$DEVKIT_COMPAT` says. Only if a
suite fails does it run again, from `boot`, with all the named shims. A plain
pass is never replaced by a shim result. **A `+shim` pass means "runs with help",
not "runs".** The summary line counts such refs apart. When the shims do not
help, the cells show the plain run. Without `--compat`, the reason names a shim
that the log calls for.

An `error` cell is a tool failure (see exit 70 in [Outcomes](OUTCOMES.md)) and
says nothing about the ref. For missing submodules run `devkit fetch --all`;
`sweep` never uses the network.

### Resume

Each result is recorded under `--out` as soon as it is known, so run the same
command again after `--budget` or Ctrl-C. One run can take up to `--timeout`
plus 25 s: keep `--budget` that far below a tool-call time limit.

A recorded result is reused only while the ref's commit, the shim names and code,
the engine binary, `--timeout`, the suite files and settings, and the verdict
rules (`RULES` in `headless/run_outcome.py`) are the same. Tool errors are never
recorded. A change to devkit's verdict code that does not bump `RULES` is not
detected: use `--force`. Logs and result files are in `DIR/runs/plain` and
`DIR/runs/compat-<names>`.

### Exit Codes

130 interrupted; else 70 when any ref hit a tool error; else the first of 2
unbootable, 3 missing data, 4 missing deps, 1 (a suite failed, or runs are
pending) that occurred; else 0. Refs that pass only with shims count as 0.
A bad REF or option is 64; a GAME_REPO without version tags is 3.

## Migration Dump

    devkit migration dump [--game-repo DIR] [--timeout SEC] [--compat NAMES] [--out DIR] REF...

Run the `dump` suite on each REF and store the result as
`<dumps>/registry_<label>.json`. `<dumps>` is the `dumps` key of
`devkit_project.json` (default `migration/dumps`). `HEAD` means the last
commit, not the working tree.

- REF is a tag, a branch, `HEAD` (or an expression such as `HEAD~1`), or
  `commit:HASH`. A bare hash is refused. `migration manifest --diff` and
  `fixture` read REF the same way; other commands still take bare hashes.
- A tag is any exact tag name, with no prefix.
- The label is REF (the hash for `commit:`) with characters other than letters,
  digits, `_`, `.` and `-` replaced by `_`. A tag changed that way also gets a
  hash of its name (`release/2` -> `release_2-8de9bf61`). Two REFs with one
  label are a usage error.
- History order: versions as `release` reads them (`v1`, `1.0`, `tag_format`),
  `HEAD` last. A dump with no version number goes after the newest version it
  descends from in git, else before the first that descends from it. One that
  is neither is an error.
- `meta.commit` holds the full commit hash; `meta.tag` holds REF when it is a
  tag, else `""`.
- A failed REF keeps its old dump; the other REFs still run.
- A game without the migrate mod gets `"migrate": {"present": false}`.

`--timeout` and `--compat` work as for [Run](#run); run logs go to `--out`.
The exit code is 0, or that of the worst failed REF.

## Fetch Submodules

    devkit fetch [--game-repo DIR] [--jobs N] (--all | REF...)

For a game whose mods are submodules. It caches every submodule commit that the
refs record and GAME_REPO does not have, in `$DEVKIT_CACHE/submodules` (default
`~/.cache/devkit`). `--all` means every tag plus HEAD. This uses the network;
`run`, `sweep`, `fixture` and `release` then work offline. GAME_REPO is not changed, so
a fresh clone or a bundle clone is enough. Submodule URLs come from each ref's
`.gitmodules`; to use a mirror, set git's `url.<base>.insteadOf`. Exit 70 when a
commit could not be fetched.

The cache can double as a backup of the submodules if a fork or a host
disappears, which a git bundle of the game cannot: a bundle leaves submodules
out. It holds only the commits GAME_REPO lacked, so for a full backup run
`devkit fetch --all` from a fresh clone with no submodules checked out, using
an empty `DEVKIT_CACHE` or one filled only that way.

## Luanti Engines

    devkit engine [--game-repo DIR] [--repo URL]... [--offline] [--refresh]
                  [--no-build] [--rebuild] [--jobs N] [--cmake=ARG]... REF

Fetches one Luanti version, builds its server and prints the binary's path, the
only line on stdout. Use it through `LUANTI_BIN`:

    LUANTI_BIN=$(devkit engine 5.9.1) devkit run HEAD

If `devkit engine` fails there, the shell still runs `devkit run`, with an empty
`LUANTI_BIN` and so the usual binary. In a script, assign it first:

    bin=$(devkit engine 5.9.1) || exit
    LUANTI_BIN=$bin devkit run HEAD

`LUANTI_BIN` wins over `$LUANTI_ROOT/bin/`, and `LUANTI_ROOT` changes nothing
about what `engine` builds or caches.

| Option | Meaning |
| --- | --- |
| `--repo` | Repo or mirror, a URL or a path. Repeatable, tried in order. |
| `--offline` | Use the cache only. |
| `--refresh` | Ask the repos again where a cached tag points. |
| `--no-build` | Check out only; print the source folder. |
| `--rebuild` | Build again from a fresh checkout. |
| `--jobs` | Compile jobs (default: CPU count). |
| `--cmake` | Extra CMake argument, as `--cmake=-DNAME=VALUE`. Repeatable. |

Without `--repo`, the repos are `$DEVKIT_LUANTI_REPO` (separated by spaces),
else `https://github.com/luanti-org/luanti.git`. A game's project file cannot
name one, because what is fetched gets compiled and run.

`REF` is a tag (`5.9.1` or `refs/tags/5.9.1`) or a commit hash of at least 7
digits. Branches are refused. A tag is fetched shallow. So is a full hash when
the server allows it; when it does not, or for a short hash, all branches and
tags are fetched with their history, which is much larger.

A cached tag, commit or binary needs no network. An abbreviated hash is matched
against what is cached first.

The cache is `$DEVKIT_CACHE/engine` (default `~/.cache/devkit/engine`):
`store.git` holds the commits, and `builds/<commit>/` one source folder with its
server and `build.log`. A build with `--cmake` gets its own folder,
`<commit>-<hash of the arguments>`. A finished binary is reused while it still
runs. A failed or interrupted build resumes on the next run. To free space,
delete folders under `builds/`, or all of `engine/`.

Building needs CMake, a C++ compiler and Luanti's libraries. The build log
names what is missing. Releases before 5.9 also need IrrlichtMt, which is not in
their source and is not fetched: supply it through `--cmake`.

Exit 64 when `REF` cannot be resolved, 70 when a repo cannot be reached or the
checkout or build fails.

## Sync Submodules

    devkit sync [--game-repo DIR]

After you switch GAME_REPO to another tag or branch, this brings its submodules to
the recorded commits: `git submodule sync --recursive`, then `git submodule
update --init --recursive`. It may use the network. It never passes `--force` or
`--remote`, and never switches GAME_REPO's own branch or tag.

It first checks every submodule. If one has uncommitted or untracked files (or
files in a folder that is not checked out), it lists them, changes nothing and
exits 1. Ignored files do not count. A git failure exits 70; rerunning is safe,
and helps if a nested submodule's URL changed.

Folders left over from removed submodules are reported, never deleted. An
unchanged leftover does not block a later sync.
