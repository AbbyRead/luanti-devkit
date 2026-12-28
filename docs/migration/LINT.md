# Lint and Check

[Migration Tools](../MIGRATION.md)

## Lint

    devkit migration lint [NAME...] [--dumps DIR] [--gates-on] [--strict] [--out DIR]

Static checks that need no server. All run when none is named. One NAME prints
its full report; several print a table and write reports to `--out`. Text
scans are heuristic, so read the source before acting on a finding.

| Name | Finds |
| --- | --- |
| `aliases` | Cycles, chains, missing targets, old names still registered, aliases to air, `register_alias_force`, aliases that involve a dropped name. Without a dump it sees only literal calls. |
| `leftovers` | References to old names that aliases do not rewrite. |
| `converters` | `migrations_code.lua` files that cannot be baked. |
| `compat` | LBMs, stub entities and join sweeps that look risky. |
| `reports` | Generated reports stamped with another commit. |

### Leftovers

Names come from the newest dump, the manifests, UNCOVERED names between dumps
and `names.txt` beside the ignore file. A registry lookup
(`core.registered_nodes[name]`) or a name comparison is the first thing to fix:
neither follows aliases. Compat code itself is hidden;
`python3 <devkit>/migration/leftover_names.py --show-compat` lists it. Names built at run time are not seen.

The ignore file holds intentional mentions, one rule per line: `GLOB`,
`GLOB:LINE` or `GLOB:FIRST-LAST`, optionally prefixed `NAME @ `. A trailing
`/` matches a directory.

### Converters

Errors: no `return {...}`, `require`/`dofile`/`loadfile`, use of `migrate`, or
a global outside `migration/luacheckrc`. Warnings: a field that is not
`id = function`, a `convert_item` without a `guard` or `-- idempotent` comment,
and an inline `convert` function.

### Compat

| Flag | Raised when |
| --- | --- |
| ONCE-LEGACY, ONCE? | A `run_at_every_load=false` LBM targets older blocks, which get one pass. |
| RENAMED, READDED | A once-LBM changed or regained its name, so it runs again on every block. |
| EVERYLOAD-NONIDEM | An every-load LBM does not look idempotent. |
| TARGET-UNREGISTERED | A target is not a registered node. |
| FULL-COPY | A legacy-namespace name carries a full entity. |

It also lists stub entities (and whether they stay non-physical, unpointable
and invisible), join sweeps, manifest declarations and removed LBMs. Do not
drop compat code without confirmation.

### Reports

Each generated report records the repo HEAD it came from. A report is STALE
when later commits touch more than the reports folder. The output lists the
commands that regenerate stale ones. Commit reports on their own.

## Check

    devkit migration check [--strict] [--engine] [--keep-going] [--no-tests] [--no-lua]

Runs in order: manifest, LBM ledger, registry coverage, history coverage,
index, bake, the game's Python tests and Lua specs, devkit's specs for the
game, report stamps, then the lints. The first failure stops the run unless
`--keep-going`. Uncovered history names, stale stamps and converter findings
only warn unless `--strict`. `--engine` adds `boot_ported` on a real server.

Exit codes: 0 passed, 1 findings, 2 a step could not run, 64 usage error.
