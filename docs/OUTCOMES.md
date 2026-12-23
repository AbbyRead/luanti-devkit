# Outcomes and Output Files

[Index](../README.md) | [Command Reference](COMMANDS.md) | [Troubleshooting](TROUBLESHOOTING.md)

## Outcomes

| Exit | Outcome | Meaning |
| --- | --- | --- |
| 0 | `ok` | Booted and passed. |
| 1 | `unsupported` | Booted; the suite or a helper failed. |
| 2 | `unbootable` | No result: hang or crash of the game. |
| 3 | `missing_data` | Booted; required input data was unusable. |
| 4 | `missing_deps` | The ref has unmet mod dependencies. |
| 64 | usage | Bad or misplaced option, ref or suite. An unknown ref points you to `git tag` and `git branch -a`. |
| 70 | error | The tool or machine failed, not the ref. Kinds: `tool` (bad binary, missing libs, checkout or runner failure), `bind` (port busy). |
| 130 | interrupted | Ctrl-C or SIGTERM. |

A missing or broken server binary and a busy port give exit 70, with the
reason in `run.sh: tool error: MSG` or the log's bind line. `census` and `world_reopen` results carry `meta.devkit_version`. A missing
adapter is fine; a failing one is not: if the adapter's `dump_extra` errors,
suites `dump`, `census` and `world_grid` fail (`unsupported`, exit 1) with
`devkit: dump_extra: <reason>`, but still write their output. The error is also
kept in the dump's `meta.dump_extra_error`; treat such a dump as incomplete.

`devkit scan` covers many refs, so its exit code does not
give the outcomes: see [Scan](COMMANDS.md#scan).

## Output Files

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

`devkit scan` keeps its records, worlds and results apart, in
`$TMPDIR/devkit_out/scan` unless `--out` says otherwise.
