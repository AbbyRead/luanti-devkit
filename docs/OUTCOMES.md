# Outcomes and Output Files

[Index](../README.md) | [Command Reference](COMMANDS.md) | [Troubleshooting](TROUBLESHOOTING.md)

## Outcomes

| Exit | Outcome | Meaning |
| --- | --- | --- |
| 0 | `ok` | Booted, passed and shut down cleanly. |
| 1 | `unsupported` | Booted; the suite, a helper or the server failed. |
| 2 | `unbootable` | No result: hang or crash of the game. |
| 3 | `missing_data` | Booted; required input data was unusable. |
| 4 | `missing_deps` | The ref has unmet mod dependencies. |
| 64 | usage | Bad or misplaced option, ref or suite. An unknown ref points you to `git tag` and `git branch -a`. |
| 70 | error | The tool or machine failed, not the ref. Kinds: `tool` (bad binary, missing libs, checkout or runner failure), `bind` (port busy). |
| 130 | interrupted | Ctrl-C or SIGTERM. |

## Reasons

A reason taken from a log drops the timestamp and `ERROR[...]` prefix. A Lua
runtime error starts with its message; the mod, callback and any location under
`mods/` follow in parentheses.

## Server Failures After a Pass

A suite can pass and the server still fail while shutting down. Such a run is
`unsupported`, in every suite:

- `[crash]`: the server exited non-zero, or logged `new AsyncErr during
  shutdown` or `ModError while shutting down` (the engine exits 0 after these).
  The reason names the error, such as a `ServerError`.
- `[hang]`: the server did not shut down and was killed by the timeout (status
  124 or 137).

Other `ERROR` lines do not fail a run. A suite that failed keeps its own kind and
reason. Runs that devkit itself kills are `error` or `interrupted`.
`devkit release` does not use this verdict: it reads only its build report.

Recorded passes from older verdict rules are not reused: `sweep` and `fixture`
rerun them, and so does `scan`. The `scan` report shows old records until they
are rerun.

## Exit Code Notes

A missing or broken server binary and a busy port give exit 70, with the
reason in `run.sh: tool error: MSG` or the log's bind line. `census` and `world_reopen` results carry `meta.devkit_version`. A missing
adapter is fine; a failing one is not: if the adapter's `dump_extra` errors,
suites `dump`, `census` and `world_grid` fail (`unsupported`, exit 1) with
`devkit: dump_extra: <reason>`, but still write their output. The error is also
kept in the dump's `meta.dump_extra_error`; treat such a dump as incomplete.

`devkit scan` covers many refs, so its exit code does not
give the outcomes: see [Scan](COMMANDS.md#scan).

## Output Files

DIR is `--out`, else `$TMPDIR/devkit_out/<game>` (`/tmp` when `$TMPDIR` is
unset). `<game>` is the `name` in game.conf, else the repo's folder name, with
characters other than letters, digits, `_`, `.` and `-` replaced by `_`.

Each run first deletes the old files of the same REF and SUITE in DIR, then writes
`<ref>.<suite>.` plus:

- `outcome.json`: the verdict and the [engine version](COMMANDS.md#engine-version).
  `kind` and `reason` are left out when empty.
- `result.json`: suite output, only if the suite finished.
- `log.txt` and `console.txt`: server logs.
- `run.txt`: runner output; read this for `[setup]` failures.
- `files/` (`<ref>.<suite>.files/`): files the suite wrote in the world root,
  such as `registry_<label>.json` from `dump` or `fixture_manifest.json`.
  Injected inputs (`dump.lua`, `adapter.lua`, `fixture_names.json`, ...), logs,
  the map, and engine and mod state (`luaentities`, `*_data`, ...; see
  `SKIP_FILES` in `devkit_run.py`) are skipped, and so are files a
  `--from-world` start already had unchanged. No files, no folder.

`devkit scan` keeps its records, worlds and results apart, in
`$TMPDIR/devkit_out/<game>/scan` unless `--out` says otherwise.
