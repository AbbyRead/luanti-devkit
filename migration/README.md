# Migration Tools

**Audience.** Contributors who maintain migration manifests, check that old
world data still loads, or review the reports in `reports/`.
This is the reference for the scripts; to declare an outcome, start with the
quickstart.

Project data (dumps, reports, the ledger, the ignore list, the index, headless
suites and worlds) is not part of these tools: each project names its paths in
`migrate_project.json` at its root (keys and defaults: `paths.py`;
`python3 mods/migrate/tools/paths.py --get KEY` prints one). Names such as
`dumps/` and `reports/` below mean those project directories. Skyblock Zero's data and
its project-only scripts: [`util/migration/README.md`](../../../util/migration/README.md).

**Start here**

- [`mods/migrate/docs/QUICKSTART.md`](../docs/QUICKSTART.md): first-time walkthrough (pick an outcome, find the manifest, check it).
- [`mods/migrate/docs/TUTORIAL.md`](../docs/TUTORIAL.md): 10-minute hands-on rename in a throwaway sandbox (`tests/tutorial_repo`, replayed by `tests/test_tutorial.py`).
- [`mods/migrate/docs/TROUBLESHOOTING.md`](../docs/TROUBLESHOOTING.md): symptom index for unknown nodes, ignored aliases, empty stacks, stale dumps.
- [`mods/migrate/docs/POLICY.md`](../docs/POLICY.md): which outcome to pick for a name.
- [`mods/migrate/docs/MIGRATE_API_DESIGN.md`](../docs/MIGRATE_API_DESIGN.md): why the API and the checks look the way they do.
- [`mods/migrate/docs/REFERENCE.md`](../docs/REFERENCE.md): manifest and Lua API reference.
- [`mods/migrate/README.md`](../README.md): landing page.
- [`headless/README.md`](headless/README.md): real-server suites and scripts (needs devkit).
- [`util/migration/index/MIGRATION_INDEX.md`](../../../util/migration/index/MIGRATION_INDEX.md): every declared old name (Skyblock Zero).
- [`mods/migrate/docs/GLOSSARY.md`](../docs/GLOSSARY.md): terms used in script output (UNCOVERED, dead, declared, ...).

**Contents**

- [Migration Tools](#migration-tools)
  - [Which Script Answers Which Question?](#which-script-answers-which-question)
  - [Front Door: `migrate`](#front-door-migrate)
  - [Manifests in the Scripts](#manifests-in-the-scripts)
  - [Lua Specs (Busted)](#lua-specs-busted)
  - [Registry Dump Format](#registry-dump-format)
  - [Report Revision Stamp](#report-revision-stamp)
    - [Stale Report Check](#stale-report-check)
  - [history\_names.py](#history_namespy)
  - [dead\_names.py](#dead_namespy)
  - [probe\_report.py](#probe_reportpy)
  - [craft\_diff.py](#craft_diffpy)
  - [registry\_diff.py](#registry_diffpy)
    - [Tests](#tests)
  - [manifest.py](#manifestpy)
    - [--scaffold](#--scaffold)
    - [--import MOD](#--import-mod)
    - [--ledger](#--ledger)
    - [Guard Grammar](#guard-grammar)
  - [bake.py](#bakepy)
  - [alias\_lint.py](#alias_lintpy)
    - [Tests](#tests-1)
    - [alias\_lint.py and manifests](#alias_lintpy-and-manifests)
  - [leftover\_names.py](#leftover_namespy)
    - [ignore.txt](#ignoretxt)
    - [Tests](#tests-2)
    - [leftover\_names.py and manifests](#leftover_namespy-and-manifests)
  - [compat\_inventory.py](#compat_inventorypy)
    - [LBMs](#lbms)
    - [Stub and Legacy-Namespace Entities](#stub-and-legacy-namespace-entities)
    - [on\_joinplayer sweeps](#on_joinplayer-sweeps)
    - [Tests](#tests-3)
    - [compat\_inventory.py and manifests](#compat_inventorypy-and-manifests)
  - [check.sh](#checksh)
  - [check\_all.sh](#check_allsh)
  - [Porting Compat Code to Manifests](#porting-compat-code-to-manifests)
    - [What the Port Changes (with the Setting On)](#what-the-port-changes-with-the-setting-on)

## Which Script Answers Which Question?

| Question | Run | Details |
| --- | --- | --- |
| What is still unhandled, and what should I do about it? | `mods/migrate/tools/migrate todo` | [Front door](#front-door-migrate) |
| What happened to this one name? | `mods/migrate/tools/migrate why NAME` | [Front door](#front-door-migrate) |
| Is my manifest well formed (ids, duplicates, chains, converters)? | `python3 mods/migrate/tools/manifest.py` | [manifest.py](#manifestpy) |
| Is everything green before I commit? | `mods/migrate/tools/migrate check` | [Front door](#front-door-migrate) |
| How do I add an entry for a rename? | `mods/migrate/tools/migrate add rename FROM TO` | [Front door](#front-door-migrate) |
| Which names exist in old releases but are gone at HEAD? | `history_names.py`, then `dead_names.py` | [history_names.py](#history_namespy), [dead_names.py](#dead_namespy) |
| Which removed names have no declared outcome between two dumps? | `registry_diff.py DUMP DUMP` | [registry_diff.py](#registry_diffpy) |
| Can my converters be baked (self-contained, no `migrate.`, guarded)? | `python3 mods/migrate/tools/converter_lint.py` | [converter_lint.py](#converter_lintpy) |
| Is my bake marker current (hash of manifests and converters)? | `python3 mods/migrate/tools/bake.py` | [bake.py](#bakepy) |
| Generate the baked mod (aliases, inert, entity stubs)? | `mods/migrate/tools/migrate bake` | [bake.py](#bakepy) |
| Are my aliases wrong (chains, missing targets, dropped targets)? | `alias_lint.py DUMP.json` | [alias_lint.py](#alias_lintpy) |
| Is an old name still referenced somewhere an alias does not rewrite? | `leftover_names.py DUMP.json` | [leftover_names.py](#leftover_namespy) |
| Which LBMs, stub entities and join sweeps keep old worlds loading? | `compat_inventory.py DUMP...` | [compat_inventory.py](#compat_inventorypy) |
| Did a change alter any craft? | `craft_diff.py BEFORE AFTER` | [craft_diff.py](#craft_diffpy) |
| Which old names did players probably stop holding? (Skyblock Zero) | `util/migration/abandoned_report.py` | [util/migration/README.md](../../../util/migration/README.md) |
| Does the engine really resolve aliases the way the design assumes? | `headless/probe.sh`, then `probe_report.py` | [probe_report.py](#probe_reportpy), [headless](headless/README.md) |
| Does the game boot and register what the manifests declare? | `headless/run.sh GAME_DIR` | [headless](headless/README.md) |
| Does a suite (`dump`, `boot_migrate`, a game suite) run on a branch, tag or commit? | `mods/migrate/tools/migrate devkit run REF SUITE` | [migrate devkit](#migrate-devkit) |
| Verify everything, stop at the first failure? | `mods/migrate/tools/check.sh` | [check.sh](#checksh) |
| Run every static check in one go? | `mods/migrate/tools/check_all.sh` | [check_all.sh](#check_allsh) |
| Do the Lua helpers pass their unit tests? | `busted mods/sbz_devtools/spec ...` | [Lua specs](#lua-specs-busted) |
| A check output looks wrong or stale | [Troubleshooting](../docs/TROUBLESHOOTING.md) | [Symptom index](../docs/TROUBLESHOOTING.md#symptom-index) |

Python 3 stdlib only. Run from the repo root.

Python tests: `python3 -m unittest discover -s mods/migrate/tools/tests -p 'test_*.py'`.
`test_manifest.py` and `test_manifest_tools.py` (scaffold, import, ledger, guard) cover the manifest reader and how each script uses it;
`test_dropped.py` covers the `dropped` kind in the reader and in every script;
`test_docs.py` checks `mods/migrate/docs/REFERENCE.md` against the code (every
function name, kind, field, finding code and setting it mentions must exist,
and every public function must be documented).

## Front Door: `migrate`

Run from the repo root: `mods/migrate/tools/migrate <command>` (logic in `migrate.py`, tests in `tests/test_migrate_cli.py`).

| Command | Does |
| --- | --- |
| `migrate todo` | UNCOVERED names grouped by mod, with a suggested outcome. |
| `migrate why NAME` | History, HEAD state, declared outcome, whether it is active, what it covers, next step; also lists every old name that points to NAME. |
| `migrate index` | Write `MIGRATION_INDEX.md` and `.json` in `index_dir`: one row per old name (new name, kind, outcome, since, mod, active, link to the manifest entry). `--check` writes nothing and exits 1 if stale. Staleness compares the rows and the HEAD dump commit; the repo HEAD is stamped for reference only, so committing the files never makes them stale. Regenerate after changing manifests or dumps. |
| `migrate check` | `manifest.py`, UNCOVERED count, index freshness and the python unit tests on one screen. `--no-tests` skips the tests; `--strict` counts UNCOVERED names as findings. Exit 0/1/2. |
| `migrate status` | Dump age vs repo HEAD, gated manifests, entries per kind, names per status. |
| `migrate add rename FROM TO` | Append a `swap` entry (`schema = 2`; `as` written out) to the UNGATED manifest of TO's mod (created if missing). `--since N` (default: last seen + 1), `--dry-run`. The entry takes no `id`: its label is `<mod>/<from>`, so `m:old` is entry `m/m:old`. |
| `migrate add swap NAME --inert` | Append an inert `swap` entry to the UNGATED manifest of NAME's mod (`--mod` for another). `as` and the visual fields (the keys `retire` keeps; engine defaults and empty values left out) come from the newest `<dumps>/full/registry_*.json` that holds NAME with a usable look; with no dump, `--as node\|item` is required and the entry is `inert = true` (unknown texture, `visual_default` warning). `--since N`, `--dry-run` as for `rename`. The in-memory lint expects `retire_missing` until the HEAD dump is regenerated. Other swap shapes are written by hand, except `--gone` and `--convert`. |
| `migrate add swap NAME --gone REASON` | Append a `gone` (dropped) `swap` entry with `decided` (`--decided`, default today) to the same manifest. Needs no dump; `--since N` is required when NAME is in no dump. `--mod`, `--dry-run` as for `--inert`; `--as` is refused. |
| `migrate add swap NAME --convert ID` | Append an in-place item convert `swap` (`to` = NAME, `convert`, `rev`) to the UNGATED manifest of NAME's mod. Needs `--since N` and `--as item` (the CLI has no registry; a full dump holding NAME replaces `--as`). The entry label key is ID (`<mod>/ID`; permanent: names the LBM and stamp); `--rev N` (default 1), `--guard-meta-missing KEY` or `--guard-meta-present KEY`, `--mod`, `--dry-run`. Write the converter in `migrations_code.lua` first: lint reports `converter_missing` and the refusal line shows it. Nodes are refused (`convert_node_unsupported`, P6). |
| `migrate devkit ...` | Run devkit on the game (headless suites, fixtures, release worlds); see [migrate devkit](#migrate-devkit). |
| `migrate add draft` | Same for every (the entries are written as real `swap` data, not comments; a `GUESS` note says why a pairing was chosen, review means editing them)  UNCOVERED item name seen in the dumps (`--tag TAG`, repeatable). Preview unless `--write`; `--guesses` adds same-base-name guesses (marked `GUESS`). |

`migrate add rename` accepts chains: when TO is itself renamed by a declared entry, FROM is pointed at that final name; when an entry already points at FROM, the loader flattens it and the tool prints a `note:`. `migrate add` refuses, with exit 2 and no write, when TO is missing from the HEAD
dump or is itself an alias, FROM is still registered, aliased or already
declared anywhere (gated manifests, dropped, adopt, literal `register_alias`),
or the manifest of TO's mod is gated or
does not parse. It lints the result in memory (with the dumps) first; new
errors abort, and it prints the diff, the new findings and, after a write, the
`manifest.py` summary. Dropped and retire entries are never scaffolded: `draft`
lists those names as undecided (`migrate why NAME`).

Suggestions are heuristics (old alias target, same base name); the "covers" line
follows from the entry kind and `reports/engine_probes.md`, not from a player test.
Results are only as fresh as `dumps/`; `migrate status` shows the age.

## `migrate devkit`

    mods/migrate/tools/migrate devkit run REF SUITE [ARGS...]
    mods/migrate/tools/migrate devkit help

Runs the separate `devkit` download on any git ref: headless suites, fixtures,
tag scans and release worlds. No other `migrate` command needs it (the
[headless scripts](headless/README.md) and `check.sh --engine` do). How it is
found and what `migrate` adds: [DEVKIT_GUIDE.md](../docs/DEVKIT_GUIDE.md).

## Manifests in the Scripts

`mods/*/migrations.lua` (see `mods/migrate/docs/REFERENCE.md`) is read by
`manifest.py`, a shared reader for the data-only grammar of
`mods/migrate/datafile.lua`. The scripts below take it into account unless
told otherwise. Shared options:

| Option | Effect |
| --- | --- |
| `--no-manifests` | Ignore manifests. |
| `--gates-on` | Also read manifests gated by `when_setting`. Default: skip them, because with the setting off the game does not register them. |
| `--root DIR` | Repo root that holds `mods/` (default `.`). |

## Lua Specs (Busted)

Pure logic of the migrate API, the retire back end and the dev tooling. Needs
`busted` on LuaJIT (Luanti's runtime). Run migrate's own specs from the game root:

    busted mods/migrate/spec

`busted spec` from inside a `migrate` checkout works too.

The Skyblock Zero rows below also need that game's specs:

    busted mods/sbz_devtools/spec mods/game_migrate/spec mods/migrate/spec

Outside that game, `port_spec.lua` comparisons are pending, and the Python tests
that read the game's files are skipped (`tools/tests/hostgame.py`). The
`/node_grid` spec lives in devkit.

No Luanti is needed; `core` is stubbed per spec file. Specs run in about
0.2 s and do not touch the world or the network (one spec makes a temp dir).

| Spec | Covers |
| --- | --- |
| `sbz_devtools/spec/dump_registry_spec.lua` | JSON encoder (sorting, escaping, numbers, depth guard), `is_accessible`, labels, sorting helpers |
| `sbz_devtools/spec/dump_build_spec.lua` | `accessible_nodes` (craft, machine craft and unlock-table rules), `build` with a stubbed `core` (stack_max, entity properties, craft summaries, the `migrate` section, commit), `format_migrate_status`, loading without commands |
| `migrate/spec/retire_spec.lua` | `node_def`, `item_def`, `return_list`, `return_components`, `resolve_on_recycle`, `retire_node`, `retire_item`, adapter defaults |
| `migrate/spec/defaults_spec.lua` | load-time fallbacks without an adapter (version, is_dev, craft_types) |
| `game_migrate/spec/adapter_spec.lua` | the Skyblock Zero adapter: version/is_dev/craft_types, where_from status, canonical craft, recycle registration |
| `sbz_base/spec/recipe_spec.lua` | craft results: `register_craft` keeps every output, `resolve_single_craft_results` and `resolve_single_craft`, `try_add_results` (all or nothing) |
| `migrate/spec/*_spec.lua` | the migrate API: manifest schema, parser, validation, back ends, sweeps |
| `migrate/spec/port_spec.lua` | the first-slice port: real manifests against the hand-written compat code (see "Porting compat code") |

Not covered (needs a running game): chat commands, emerging and placing
nodes, formspecs, entity spawning.

## Registry Dump Format

`/migrate_dump [label]` (priv `server`) and devkit's headless suite `dump`
write the same format. The suite uses devkit's dump module plus
`dump_migrate.lua` of this repo, so old tags need no `migrate`.
Collectors guard game globals with `rawget`, so a tag without the game API or
`migrate` dumps without warnings. Top-level keys:

| Key | Content |
| --- | --- |
| `nodes`, `craftitems`, `tools`, `other_items` | per item: `description`, `groups`, `modname`, `player_accessible`, `stack_max` |
| `entities` | per entity: `callbacks`, `modname`, `visual`, `physical`, `pointable`, `is_visible` (engine defaults when a def omits them), `initial_properties` (`visual`, `mesh`, `textures`, `visual_size`, `collisionbox`, `selectionbox`, `static_save`, `hp_max`, `glow`, `use_texture_alpha`, only those set; legacy top-level fields count, `initial_properties` wins) |
| `pipeworks_entities` | as `entities` without the property fields (a different registry) |
| `aliases`, `lbms`, `abms` | as before |
| `crafts` | machine crafts (from the game's craft registry, through the adapter) as `{ type, items, output, outputs }`: inputs in order, the first output, the number of outputs. Core crafts are not listed. Sorted by type, output, items. |
| `migrate` | `{ present = false }` without `migrate`; otherwise `migrate.report()` plus `counts` (see `mods/migrate/docs/REFERENCE.md`). `alias_owner` is the entry label `<mod>/<key>` for any alias an `migrate` entry owns (manifest file or `code:` call, see the entry's `source`) and `unmanaged` for the rest. |
| `meta` | `label`, `commit` (the `migrate_dump_commit` setting, when set), `game_version`, `is_version_dev`, `engine`, `mods` |

`player_accessible` counts a machine craft output given as a string, an
ItemStack or a list (HEAD stores a list). Older `/dump_registry` output missed the
list form, so its `player_accessible` could differ from the suite's.
Older dumps lack the added keys; the scripts here ignore keys they do not
know.

`/migrate_status` (priv `server`) prints the `status()` counters, every gate
with its state and every finding to chat. `/migrate_lookup <mod:name>` (priv
`server`) prints the runtime answer for one name (registered, alias and chain,
manifest entries touching it, dropped reason) from `migrate.report()` and the
registry; the in-game counterpart of `migrate why`. Entries behind a closed gate are
not loaded, so it reports their count only; use `migrate why` for those.

Toggle check of the ported manifests (gate `migrate_ported_manifests`):

    for m in off on; do
      conf=$(printf '%s\n' "migrate_dump_label = port_$m" \
        "migrate_selftest_lenient_migrate = true" \
        "migrate_ported_manifests = $([ $m = on ] && echo true || echo false)")
      MIGRATE_HEADLESS_CONF="$conf" mods/migrate/tools/headless/run.sh . - dump
    done

`migrate_selftest_lenient_migrate` logs the strict-mode abort of
`migrate.finish()` instead of dying; without it the `on` run aborts on the
20 `old_name_registered` errors and writes no dump.

## Report Revision Stamp

Every generated report (`reports/*.md`, plus the `repo_head` field of
`dead_names.json`, `inventory_nodes.json`, `revival_candidates.json`) records the
repository revision it was produced from, via `repostamp.py`. Markdown reports
carry one line under the title:

    Repo HEAD: `<full 40 digit hash>`

Without git or a commit (not a repo root, no `git`, empty repo) the line reads
`Repo HEAD: unavailable` and the JSON field is `null`. The stamp is the HEAD of
the repo being reported (`--root` or `--repo` where a script has one), with no
timestamp and no dirty flag, so equal HEADs give equal stamps. It is separate
from the dump labels and the short-hash HEAD lines, which name the commit a
registry dump was taken from. A report committed on top of its source carries
the parent commit's hash. Reports are not regenerated just to refresh the stamp.
`MIGRATION_INDEX.*` in `index_dir` is not stamped: `migrate check` compares it byte for byte.

### Stale Report Check

    python3 mods/migrate/tools/report_freshness.py [--strict | --warn-only] [--exact]

Read-only: compares each report's stamp with the repo HEAD and never writes or
regenerates anything. Hand-written reports (`audit_*`, `craft_diff_7h`,
`dump_crosscheck`) carry no stamp by design and are skipped; `reports/visuals/`
is not scanned.

| State | Meaning |
| --- | --- |
| current | stamp equals HEAD, or only commits that touch nothing outside `reports/` came after it (a report committed on top of its source carries the parent hash); `--exact` turns the tolerance off |
| STALE | valid hash that differs from HEAD (commits behind, not an ancestor, or not a commit of this repo) |
| NO STAMP | no `Repo HEAD:` line or `repo_head` field (report predates stamping) |
| UNVERIFIABLE | stamp is `unavailable`/`null` or malformed |

Exit policy: `0` when no report is STALE (NO STAMP and UNVERIFIABLE only warn);
`1` when a report is STALE, or with `--strict` also NO STAMP/UNVERIFIABLE; `2`
for bad usage or an unknown HEAD (no git, no commit, not a repo root).
`--warn-only` never exits 1 and an unknown HEAD only warns.

Inside `check.sh` (step 8) and `migrate check` it is informational: stale reports
warn, and fail only with `--strict`; missing stamps never fail there. The output
lists the regeneration commands in dependency order (engine-driven ones are
flagged); run them yourself, then commit the reports alone so they stay current.
The stamp follows HEAD only, so uncommitted changes are not detected, and
`dumps/registry_HEAD.json` must be refreshed first for reports built from it.

## history_names.py

    python3 mods/migrate/tools/history_names.py > "$(python3 mods/migrate/tools/paths.py --get reports)"/history_names.md

`history_names.py` reads every dump and history file, lists each name that ever
existed (registered, or an alias key) with first and last label, and its HEAD
status: `registered`, `dropped` (a `dropped` manifest entry), `alias to X`, `LBM`,
`declared` or `UNCOVERED`. Items and entities are separate namespaces. Options:
`--all` (list registered names too), `--dumps DIR`, `--root`, `--no-manifests`,
`--gates-on`. Exit 0 nothing UNCOVERED, 1 something UNCOVERED, 2 bad input.
Limits: `group:` LBM patterns are judged only for names seen in a full dump;
alias and LBM coverage is by name, not verified in an engine; a name's gaps
(absent in some tags, present again later) are noted, not judged.
Tests: `tests/test_history_names.py`.

## dead_names.py

    python3 mods/migrate/tools/dead_names.py --head FRESH_HEAD_DUMP.json

Stricter than `history_names.py`: HEAD state is `registered`, `retired` (group
`legacy`), `stub`, `dropped`, `alias`, `converter` or `NONE` (dead). Only
exact-name LBMs and `convert_item` entries count as converters
(`group:` LBMs cannot match unknown nodes). Chains, loops, missing and empty
alias targets keep state `alias` and get a flag; they are listed apart. Names
only ever registered by `--dev-mods` (default `sbz_devtools,migrate_selftest`) are
excluded. `--head` swaps in a fresh `dump` suite run (label must be `HEAD`).
Writes `reports/dead_names.{md,json}` (`--stdout`: markdown only, `--strict`:
exit 1 when dead names exist). Tests: `tests/test_dead_names.py`.

## probe_report.py

Merges the result files of the headless suite `probe` (`headless/probe.sh`)
into `reports/engine_probes.md`: PASS / FAIL / UNKNOWN per engine assumption
of the design doc section 11, with the evidence lines. Run:
`python3 mods/migrate/tools/probe_report.py RESULT_DIR --game GAME_DIR`.
Tests: `python3 mods/migrate/tools/tests/test_probe_report.py`.

## craft_diff.py

    python3 mods/migrate/tools/craft_diff.py BEFORE.json AFTER.json

Compares the `crafts` of two registry dumps as a multiset; lists the crafts
only in one of them and exits 1 when they differ. Use it with two `dump`
suite runs to show a craft API change left every recipe as it was.

## registry_diff.py

Compare `/dump_registry` JSON files and report migration coverage as Markdown
on stdout. Two dumps give one report; three or more (files, or a directory of
`registry_*.json`) give every consecutive
pair plus oldest -> newest.

    python3 mods/migrate/tools/registry_diff.py OLD.json NEW.json > diff.md
    python3 mods/migrate/tools/registry_diff.py "$(python3 mods/migrate/tools/paths.py --get dumps)" > diff.md
    python3 mods/migrate/tools/registry_diff.py --help

Dumps are identified by `meta.label`, else by file name (`registry_2.1.json`
is `2.1`); never by `meta.game_version` (it can lag behind the tag). They are ordered
by label, numeric tags ascending and `HEAD` last (`--keep-order` keeps the
command line order; a label that is not a version also keeps it). If two
distinct files claim the same label, both fall back to their file-name labels;
a collision that remains is an error (exit 2). See `dumplib.py`.

All dumps sit in one flat folder, `registry_<label>.json`. A `full/` subfolder
that still holds dumps (the old layout) is an error: move them up one level.
The releases are the git tags that read as versions, in version order; a new
tag needs no setting. `check.sh` and `check_all.sh` name the tags that have no
dump and the tags that are not versions.

Every item (node, craftitem, tool) in OLD and absent in NEW is classified:

| Class | Meaning |
| --- | --- |
| aliased | NEW has an alias; its final target is registered (chains are followed and noted). An empty target counts as aliased (flag `empty_target`; not `dropped`). |
| LBM | An NEW LBM `nodenames` entry equals the old name, or is a `group:` pattern the old definition satisfies. |
| declared | No alias or LBM in the dump, but an active manifest entry names the old name (alias kinds, `replace_entity`, `rename_entity`, `retire`, or an `adopt` stub). Does not count as UNCOVERED. Shown with the entry label and file:line. |
| dropped | An active `dropped` manifest entry names the old name (item, node or entity). Checked first, shown with the entry label, file:line and reason. Never counts as UNCOVERED and never changes the exit code. |
| UNCOVERED | None of the above. Also used for an alias whose target is not registered, an alias loop, and an entity that disappeared. |

Entities are checked too. An entity still registered in NEW whose callbacks
shrank to a subset of `on_activate`, `on_deactivate`, `on_step`,
`get_staticdata` is reported as `stubbed entity`. The `entities` and
`pipeworks_entities` tables are merged.

The "Changed" section lists names present in both dumps whose groups,
description or `stack_max` differ, plus entities whose `modname` changed.
Group changes read `-g` (removed), `+g=v` (added), `g:a->b` (value).

Aliased rows carry `[owner X]` when the NEW dump's `migrate.alias_owner` says a
manifest or code entry owns the alias. A `stubbed entity` row lists the NEW
dump's `physical`, `pointable` and `is_visible` (`props: ...`) when it carries
them; older dumps show only the callbacks.

With more than two dumps the report starts with a `Pairs` table and a section
"UNCOVERED only in consecutive pairs": names that lived only in a middle dump,
or aliases dropped between two dumps, which oldest -> newest cannot see. Each
is shown with its status against the newest dump (registered, aliased, LBM,
declared, dropped or still UNCOVERED); only still-UNCOVERED names fail the run.
Manifests apply only to pairs that end at the newest dump.

Each pair also has a `Crafts` and a `Migrate section` part. Both are diffed only
when the dumps carry the data (newer dumps: `crafts`; a live `migrate`). The
migrate part lists alias owner changes, aliases added or removed (by
`alias_owner` key), entries and dropped names added or removed. Otherwise the
part says `Not compared: ...` and names the reason.

Options:

- `--pairs all|consecutive|ends`: which pairs to compare (default `all`).
  `consecutive` skips oldest -> newest, so the "only in consecutive pairs"
  section is not computed (the report says so).
- `--keep-order`: keep the command line order instead of ordering by label.
- `--strict-desc`: newer dumps append a mod-label line to descriptions
  (for example `\nDrawers`). By default that alone is not a change.
- `--max-changed N`: cap the changed list (default 200, 0 = no cap). A
  "most common changes" summary is always printed first.

Exit code: 0 nothing UNCOVERED, 1 something UNCOVERED, 2 unreadable input.

Limits:

- Older dumps (taken before the format grew) have no `stack_max`, entity flags, `crafts` or
  `migrate`; those checks stay silent or say `Not compared` (they compare a
  field only when both dumps carry it).
- LBM matching is by name only. Luanti LBMs match registered content ids, so
  an LBM naming a node that is no longer registered may never fire. Treat
  "LBM" as "an LBM was written for it", and confirm in-engine.
- Alias hops: the script follows chains and flags them, but the engine
  resolves only one hop (probe 5, `reports/engine_probes.md`).
- Changes to ABMs and callbacks of non-stub entities are not diffed.

### Tests

    python3 mods/migrate/tools/tests/test_registry_diff.py
    python3 mods/migrate/tools/tests/test_registry_diff_multi.py   # labels, pairs, crafts, migrate
    python3 mods/migrate/tools/tests/test_dumplib.py               # identity, order, duplicate labels

`tests/fixture_old.json` and `tests/fixture_new.json` are a tiny dump pair
that exercises every class, chains, group/description/stack_max changes and
entity stubs.

## manifest.py

Static lint of every `mods/**/migrations.lua`, without the game.

    python3 mods/migrate/tools/manifest.py
    python3 mods/migrate/tools/manifest.py --old dumps/registry_OLD.json --new dumps/registry_HEAD.json

Checks: the file parses as data only (errors carry a line number), schema
(kinds, fields, required fields, types), the removed `id` field, converter id uniqueness per mod,
duplicate `from` names across mods, self aliases, alias and entity chains,
converter ids present in `migrations_code.lua` (text scan), `dropped` entries
(a name named by any other entry or by a second `dropped` entry is an error
`dropped_conflict`; a blank `reason` is the warning `reason_blank`), and
`convert_node` (error `convert_node_unsupported`). `--version N` makes a `since`
above N an error. With `--new DUMP`, alias and stub targets and retired names
must be in that dump, and a dropped name must not be registered or aliased in it
(`dropped_registered`, `dropped_aliased`); with `--old DUMP` (repeatable), each
`from` and each dropped name should appear in one of them as a registered or
aliased name (warning `from_unseen`). A `from` name declared only in a manifest
gated by `when_setting` does nothing with the setting off, so it is the warning
`inert_by_gate` unless an ungated entry, a literal `register_alias` or
`register_entity` call under `mods/`, or (with `--new`) a live registration or
alias covers it. Put such entries in the ungated manifest of the mod that owns
the new name.

A rename, remove or entity entry filed under the mod that owns the OLD name
(not the new one) is the warning `wrong_home`, an error when that manifest is
gated: the old mod may be gated, merged or removed, taking the entry with it.
Same-mod renames and entries without a target are fine.

Not checked here, because it needs the running game: the live alias table,
shadowed names, LBM names against the world ledger, retire groups, recycle
outputs. The game runs those at startup (strict in dev builds).

Exit 0 without errors, 1 with errors, 2 bad input. The kind table in the script
mirrors `KINDS` in `mods/migrate/manifest.lua`; `test_docs.py` fails if
the two drift apart.

### --scaffold

    python3 mods/migrate/tools/manifest.py --scaffold [--out mods/NEW/migrations.lua [--force]]

Prints an empty, valid manifest (`schema = 2`) whose comments show one
`swap` example per common shape (rename, many-to-one, entity convert, inert,
item convert, gone) plus an `adopt` entry. `--out` refuses to overwrite a file unless `--force` is given.

### --import MOD

    python3 mods/migrate/tools/manifest.py --import sbz_asteroids [--new DUMP] [--dumps DIR] [--out FILE]

Drafts `mods/MOD/migrations.lua` and prints it (a one-line summary goes to
stderr). It reads the newest dump (`--new`, default `DIR/registry_HEAD.json`)
and the history dumps in `--dumps` (default `dumps`, read with
`history_names.load_snapshots`). Nothing in the repo is changed.

- Names come from two places: literal `core.register_alias(_force)` calls in
  the mod's Lua files (comments and `spec/` skipped), and dump aliases whose
  final target belongs to MOD but that no literal call explains (loops and
  helpers). Each entry carries a comment with its source.
- Each alias becomes a `swap` entry (the draft is `schema = 2`; `as` is
  `"node"` or `"item"` from the target's kind), grouped by kind, `since` and
  target. The target is the FINAL name; a chain
  is flattened and marked in a comment.
- `since` is the integer part of the label of the oldest snapshot that has the
  old name as an alias key (2.1 gives 2). A name first seen in HEAD gets the
  dev `game_version`. Like the existing ports it is the oldest dump that shows
  the alias; the real release may be older.
- Entities of MOD registered under another mod's namespace (hand-written
  stubs) and the mod's own LBMs become `adopt` (`stub`, `lbm`) with `impl` set
  to the first file that names them. Nothing is converted. Prune LBMs that are
  not compat code.
- Left as comments for a human: alias targets that are not registered, and
  LBM names that are not `mod:name` (the grammar cannot name them yet).

The draft is a starting point: review it, then run `manifest.py --new DUMP`.

### --ledger

    python3 mods/migrate/tools/manifest.py --ledger [check|write]

`lbm_ledger.txt` is the committed list of LBM names that
migrate registers: `migrate:<mod>_<converter id>_v<rev>` for every `convert_item`
entry (gated ones too). It exists so a name cannot vanish unnoticed; the world
ledger in mod storage only knows worlds that ran the LBM.

- `check` (default) fails (exit 1) when a name in the file is no longer
  registered. A higher `rev` of the same converter counts as still registered.
  A name registered but missing from the file is reported and exits 0; run
  `write` and commit.
- `write` adds names and never removes any. To drop one on purpose, delete its
  line by hand in a reviewed commit.
- Exit 2: the file does not exist or a manifest does not parse.

Today no manifest has a `convert_item` entry, so the ledger holds no names.
`check_all.sh` runs the check as step 2f.

### Guard Grammar

`guard` of a `convert_item` entry is `{ meta_missing = "key" }` or
`{ meta_present = "key" }`: exactly one key, a non-empty string naming item
meta. `manifest.py`, `mods/migrate/manifest.lua` and `sweep.lua` agree on
it; `datafile.lua` reads it as plain data.

## converter_lint.py

Lint converter files for bakeability (PLAN.md section 7). Markdown on stdout.

    python3 mods/migrate/tools/converter_lint.py [--root PATH] [--strict]

| Code | Severity | Meaning |
| --- | --- | --- |
| `converter_no_return` | error | `migrations_code.lua` does not end in `return { ... }`. |
| `converter_external` | error | `require`, `dofile` or `loadfile`: the file is not self-contained. |
| `converter_migrate_call` | error | Uses `migrate`, absent in a baked mod. |
| `converter_global` | error | Global outside the allow-list (Lua std plus `stds.luanti` of `tools/luacheckrc`). |
| `converter_not_function` | warning | A returned field is not `id = function`. |
| `converter_unguarded` | warning | A `convert_item` entry has no `guard` and its converter has no `-- idempotent` comment. |
| `unbakeable_inline_function` | warning | A `migrate.*` call passes `convert = function` or a bare name. |

Exit code: 0 clean (warnings allowed), 1 errors (or warnings with `--strict`),
2 no `mods/`. `migrate check` runs it as step `converters`: findings show as
`warn` and fail only under `--strict`, because live converters work either way.

Limits: text scan, not a Lua parser; locals count file-wide, so a global that
shares a name with a local elsewhere in the file is missed. Idempotence cannot
be proven: the comment is a reviewed claim. Entity converters need no guard.

### Tests

    python3 mods/migrate/tools/tests/test_converter_lint.py

## bake.py

Bake marker, tool side (PLAN.md 6.1 and 6.2). The marker is `migrate_baked.lua`
at the root of the baked mod (found by file name); `baked.lua` is the runtime
reader and `bake.py` mirrors its validation.

    python3 mods/migrate/tools/bake.py [--root PATH] [--hash]

Prints the marker state and whether `source_hash` still matches; `--hash`
prints the current hash only. Exit 0 fine or no bake, 1 stale or broken, 2 bad
input. `migrate check` runs it as step `bake`; stale is a finding (exit 1).

`source_hash` is `sha256:` plus the hash of canonical JSON of every manifest
entry (swaps as expanded, file order, mods sorted, gate included) and one token
hash per `migrations_code.lua`. Not hashed: comments and layout in code, the
keys `note` and `replaces_baked`, and every entry that replaces the bake (own
flag or manifest flag). So replacing a name or editing a note never makes the
marker stale; any other field change does. `marker.converters` (`mod/key` ->
hash) only names WHICH converter changed. The bake does not check that
`marker.names` matches the entries (the baker derives both).

Marker names count as managed, not UNCOVERED, in `registry_diff.py`,
`alias_lint.py` and `compat_inventory.py`; a real manifest entry wins over the
managed one. `history_names.py` and `dead_names.py` do not read the marker yet.

### Generating: `migrate bake`

    mods/migrate/tools/migrate bake [--mod DIR] [--game-version N] [--no-guard] [--allow-partial] [--dry-run]

Writes `init.lua`, `migrate_baked.lua` (the marker) and `mod.conf` into the
baked mod (`baked_mod` in `migrate_project.json`, default `mods/legacy_content`;
`--mod` overrides). The game version comes from `--game-version` or the
`version = N` line of `game_version_file`. Never hand-edit the output: every
generated Lua file starts with the `BAKED` header, and a dir whose `init.lua`
lacks it is not overwritten.

T11 bakes pure-data swaps that become `register_alias` calls
(`rename_node/item`, `remove_node/item`; `adopt` and `dropped` do nothing at
runtime and are skipped). Entries that replace the bake (`replaces_baked`) are
left out, as in the hash. Gated manifests bake inside the same
`core.settings:get_bool(setting, false)` check the live loader uses, and their
names still count as covered. Alias chains flatten as live does; a chain that
changes with a gate state, a conflicting duplicate old name, a self alias or
any manifest error stops the bake.

Guard (default): each call is wrapped in `if not skip(name)`, where `skip` is
`migrate.is_replaced` when `migrate` is loaded (read with `rawget`) and a no-op
otherwise; `mod.conf` gets `optional_depends = migrate`. `--no-guard` writes
plain `core.register_alias` calls with no reference to `migrate`; such a bake
cannot be replaced.

T12 also bakes `inert` swaps (kind `retire`) and entity stubs without a
converter. The output holds small local helpers (`retire`, `register_stub`) and
plain `core.register_*` calls; every definition is computed at bake time from
the entry (visual keys, kept dig groups, `description`), so it equals what
`retire.lua` registers live. Log lines keep the `[migrate]` tag and the
translator keeps domain `migrate`, so `--no-guard` output has no reference to
the `migrate` mod (no global, no `optional_depends`) but still says "[migrate]"
in log text. Entity stubs share one rate-limited failure counter per entry
(30 s), as live. Not baked (blocks the bake, listed with the reason):
a gated `convert_item`, a function `recycle`,
`recycle = { { components_of = ... } }` (needs the live registry), and any
recycle at all while `baked_glue.recycle` is unset.

T15b bakes ungated `convert_item` entries: a copy of `sweep.lua`, the join
handler and container LBMs under the live names `migrate:<mod>_<converter id>_v<rev>`,
`baked_glue.container_group`, marker `lbms`, and ledger hashes. Warning
`converter_changed_same_rev` fires when a converter hash changes with the same
`rev` (`bake`, `migrate check`, `manifest.py --ledger`). HEAD has no
`convert_item` entry, so this path is verified with fixtures only.

T15 bakes entity stubs with a converter id. `migrations_code.lua` is copied
whole to `converters/<mod>.lua` (after the BAKED header and a source line);
`init.lua` loads it with `dofile` and passes `code_<mod>.<id>` to
`register_stub`, which runs it under `pcall` with the live `ctx` (`pos`, `label`,
`from`, `to`, `dtime_s`) and keeps the same decline and failure rules.
`marker.converters` holds the token hash of each converter used. A converter
blocks the bake when the file is missing, the id is not a returned field, or
`converter_lint` reports an error (global, `migrate`, `require`). `--no-guard`
output (and the copied file) has no reference to `migrate`. Generated files in
`converters/` that are no longer baked are deleted on re-bake; others stay.

Ledger (PLAN 5.3): `bake` fails, and `migrate check` reports step `bake`, when
a name in `lbm_ledger.txt` is neither in `marker.lbms` nor superseded by a
higher rev. The bake registers no LBMs yet, so any ledger name fails it.

Game glue: the `baked_glue` object in `migrate_project.json` stands in for the
live adapter (it is not part of `source_hash`: re-bake after changing it).

With the guard (default) and `migrate` enabled, the baked mod also records each
recipe in `migrate.retirement.recycle_state`, as a live retirement does; suite
`recycle_truth` reads it. A generator change does not change `source_hash` either.

| Key | Meaning |
| --- | --- |
| `recycle` | Lua statement run once mods loaded per recycle recipe; `$name`, `$outputs`, `$type` become Lua literals (adapter `register_recycle`) |
| `status_mod`, `status_field` | When mod `status_mod` exists, the status line goes in this field of the definition (adapter `show_status`); else it is appended to the description |
| `dig_groups` | Groups a stand-in keeps (default: `retire.lua` `DEFAULT_DIG_GROUPS`) |

A baked world parses no manifest without `replaces_baked`, so entries the baker
cannot bake would silently stop registering. The bake therefore refuses while
any exist and lists them with the reason; `--allow-partial` bakes the rest
anyway. At HEAD of Skyblock Zero nothing blocks and `mods/legacy_content` is
committed (T15).

After any manifest edit that changes the hash, `migrate check` reports step
`bake` as STALE (finding, exit 1) until `migrate bake` is run again. Comments,
`note` and replacing entries never make it stale.

### Tests

    python3 mods/migrate/tools/tests/test_bake_gen.py   # generator, goldens (UPDATE_GOLDEN=1 regenerates)
    python3 mods/migrate/tools/tests/test_bake_t15.py   # converter stubs, ledger, marker hashes
    python3 mods/migrate/tools/tests/test_bake_t12.py   # inert/stub goldens; live-vs-baked harness (needs luajit on PATH)
    python3 mods/migrate/tools/tests/test_bake.py

Hand-written markers: hash stability, stale after manifest or converter edit,
invalid markers, two baked mods, managed names, CLI.

## alias_lint.py

Lint item aliases. Markdown on stdout.

    python3 mods/migrate/tools/alias_lint.py DUMP.json   # full lint
    python3 mods/migrate/tools/alias_lint.py             # static fallback
    python3 mods/migrate/tools/alias_lint.py --root PATH  # repo root (default .)

Dump mode reads the runtime alias table from a `/dump_registry` file, so
aliases made by loops and helpers are included. It reports:

| Check | Meaning |
| --- | --- |
| Alias cycles | Hops lead back to the start (includes `a -> a`). |
| Alias chains | Target is itself an alias. The suggested fix is the final target. |
| Targets that do not exist | The final target is not a registered node, craftitem or tool. |
| Old name still registered | The alias key is a real registered item. |
| Aliases to air / empty name | Items in inventories vanish. Builtin legacy names (`CraftItem`, `node`, ...) are skipped. |
| register_alias_force uses | `git grep` over `mods/` (plain file scan when there is no git repo). Comment-only hits are ignored. |

Static mode (no dump) greps `core.register_alias("a", "b")` calls (either
quote style, multi-line ok, comments ignored) and checks literal problems
only: cycles, chains, air/empty targets, an old name aliased twice to
different targets, and an old name that is also a literal
`register_node/craftitem/tool/item` name. It does NOT check that targets
exist and does NOT see loop- or helper-registered aliases; it lists those
call sites as "non-literal". Use dump mode for anything that matters.

Exit code: 0 clean, 1 findings, 2 unreadable input or no `mods/`.

Limits:

- Chains are errors: the engine resolves one alias hop (probe 5,
  `reports/engine_probes.md`).
- An alias to `air` is flagged even when the old name was only ever a
  world node (where air is a fair outcome). Review each one.
- The dump cannot say which mod registered an alias, so findings give names
  only. Use `git grep` on the old name to find the call.
- "Old name still registered" may stay empty in dumps: the engine can refuse
  or drop such an alias before the dump is taken.

### Tests

    python3 mods/migrate/tools/tests/test_alias_lint.py

`tests/alias_dump.json` plus the tiny `tests/alias_repo/` and
`tests/clean_repo/` trees cover each check in both modes.

### alias_lint.py and Manifests

Static mode adds the aliases of `rename_*` / `remove_*` entries to the literal
`register_alias` calls, so conflicts between a manifest and old code show up
(location is `migrations.lua:LINE`). Dump mode adds one line, "Managed by
manifests: N of M", from the manifests in `--root`. It does not read the
dump's `alias_owner` table; ownership comes from the manifest files.

Both modes also report an alias whose old name, or whose target at any hop, is
declared by a `dropped` entry (section "Aliases that involve a dropped name").

## leftover_names.py

Find references to old names that aliases do not rewrite. Markdown on stdout.

    python3 mods/migrate/tools/leftover_names.py DUMP.json            # names from the alias table
    python3 mods/migrate/tools/leftover_names.py names.txt            # one name per line, '#' comments
    python3 mods/migrate/tools/leftover_names.py DUMP.json names.txt --context --show-compat
    python3 mods/migrate/tools/leftover_names.py --help

Inputs may be mixed. From a dump it takes the alias keys, skipping engine
legacy names and anything that is not `mod:name`. The whole repo under
`--root` (default `.`) is scanned as text, plus `.mts` schematics; binary
assets and the project data dir are skipped (`--exclude DIR` adds more). A name
matches as a whole token, so `m:crusher` does not match `m:crusher_off`.

Output: counts by kind, then a table of old name, `file:line`, kind
(`--context` adds the source line), then names with no references.

| Kind | Where / how it is decided |
| --- | --- |
| recipe, mapgen, schematic (.lua), formspec | Lua line; nearest keyword above it in the same top-level statement (`register_craft`/`recipe`, `register_ore`/`decoration`/`biome`, `schematic`, `formspec`/`item_image`). |
| group | `group:<name>`, or a `<name> = <number>` key under `groups =`. |
| mod storage key | First argument of a `storage...:get_*/set_*` call. |
| registry lookup (alias not followed) | `core.registered_nodes["name"]` and similar: the table has no alias entries, so this returns nil. Fix first. |
| name compare | `x == "name"` or `"name" ~= x`: the engine reports the new name, so the test never matches. |
| meta value, table key, local assignment, string literal | Other Lua uses of the name. |
| registration (still registered) | Old name is still registered as node/craftitem/tool. |
| comment | Inside a Lua comment. |
| schematic (.mts) | Name table of the schematic; the note gives the node count when the data decompresses. |
| locale, docs, data, config, text file, script, other text | By file extension. |
| abm | Inside `register_abm`. |

Hidden by default (compat code itself), shown with `--show-compat`: alias
call, lbm, entity registration (stubs), register helper call (the old name
passed as first argument to some `register_*(` call, for example
`register_stateful_machine`). The header says how many were hidden, and
names whose only references are hidden get their own list.

### ignore.txt

`ignore.txt` (or `--ignore FILE`) lists intentional mentions.
One rule per line, `#` comments: `GLOB`, `GLOB:LINE`, `GLOB:FIRST-LAST`,
optionally prefixed `NAME @ ` to limit it to old names matching NAME
(fnmatch). A trailing `/` makes a directory prefix. The shipped file has
only examples.

Exit code: 0 no references left, 1 references found, 2 bad input.

Limits:

- Heuristics, not a parser. The kind is a best guess from nearby lines; a
  wrong kind never hides a reference, but check the source before acting.
- Names built at runtime (`"m:snow_" .. color`, loops) are not seen. Only
  literal text is matched. Use the dump for registrations; for references,
  grep the stems yourself.
- Engine behavior is not verified here. For example, craft recipes may
  resolve aliases in the engine, so a "recipe" hit can be harmless; the
  report still lists it because the string itself is unchanged.
- `.mts` node counts assume the zlib layout of schematic versions 3 and 4;
  if the data does not decompress the note says "node count unknown".
- Mod storage keys and node/item meta saved in existing worlds cannot be
  seen from source; this only finds code that reads or writes them.

### Tests

    python3 mods/migrate/tools/tests/test_leftover_names.py

`tests/leftover_repo/` is a tiny tree (Lua, locale, docs, json, a generated
`.mts`), with `leftover_names.txt`, `leftover_dump.json` and
`leftover_ignore.txt` beside it.

### leftover_names.py and Manifests

`--manifests` adds the old names of active entries: every `from`, and the
`names` of `adopt` entries with outcome `alias` or `stub`, and the `names` of
`dropped` entries (a reference to a dropped name elsewhere in the repo is still
reported). `retire` names are skipped (they are still registered). Inputs become optional with it. A mention
inside `migrations.lua` or `migrations_code.lua` has kind `manifest entry`, is
compat code and is hidden unless `--show-compat`.

## compat_inventory.py

List the compat code that keeps old worlds loading: LBMs, stub entities and
`on_joinplayer` inventory sweeps. Markdown on stdout.

    python3 mods/migrate/tools/compat_inventory.py DUMP... [--root PATH]
    python3 mods/migrate/tools/compat_inventory.py dumps/registry_1.json dumps/registry_2.json dumps/registry_head.json
    python3 mods/migrate/tools/compat_inventory.py            # source only, no dump

Dumps are identified by `meta.label` (else file name) and ordered by label,
numeric tags ascending and `HEAD` last; the last one must be the version checked
out in `--root` (`--keep-order` keeps the command line order). Two or more dumps
unlock the cross-version flags: LBM renames, removals and re-adds are tracked
over every consecutive pair plus oldest -> newest. A once-LBM that was removed
in one dump and registered again under the same name later is flagged `READDED`
(removing an LBM clears its stored run time, so it runs again on every block).
The dumps' `migrate` section is summarised and checked against the source
manifests when the last dump has one. `mods/**/*.lua`
is scanned as text (`git ls-files` when `--root` is a git repo, else a file
walk); directories named `tests`, `test`, `spec` and `lua_ls` are skipped
(`--include-tests`, `--exclude DIR` change that). The first line after the
title is a `Summary:` line with all counts.

Source is read with a small Lua-aware scanner (comments and strings are
masked, calls are matched by balanced brackets, `function ... end` bodies by
block counting). A name given as a string or as a `local NAME = "..."`
constant is resolved. Registrations with computed names are not guessed:
they are listed under "Source not matched to a dump entry".

### LBMs

One row per LBM in the last dump: name, mod, targets, `run_at_every_load`,
idempotent-looking, source `file:line`, flags. The action body is the inline
function, or the named function in the same file; helpers it calls that are
defined in the same file are followed one level.

Idempotent-looking is a keyword guess:

| Verdict | Meaning |
| --- | --- |
| no | `add_item`, `remove_item`, `add_entity`, `item_drop`, random, or `set_int(k, get_int(k) + n)` style counters |
| yes | only absolute writes (`set_node`, `swap_node`, `set_string`, `set_stack`, ...) |
| unclear | neither seen, or `add_entity` with an existing-object lookup or removal nearby (looks guarded; read it) |
| unknown | the dump has the LBM but no literal `register_lbm` was found (loop or helper) |

Flags:

| Flag | Raised when |
| --- | --- |
| ONCE-LEGACY | `run_at_every_load=false`, the LBM name is not in an older dump, and a target (name or `group:`) is registered in that older dump. Blocks saved by the older version get exactly one pass. |
| ONCE? | Only one dump given: every once-LBM, since "older blocks" cannot be judged. |
| RENAMED from X | The LBM is a once-LBM absent from the older dump and an LBM X that disappeared has the same mod, a shared target and a similar name (difflib ratio >= 0.5). A renamed once-LBM runs again on every block. Shown with the "changed between dumps" table. |
| EVERYLOAD-NONIDEM | `run_at_every_load=true` and the verdict is `no`. |
| TARGET-UNREGISTERED | A target is not a registered node in the last dump (`aliased` = it is an alias key, `missing` = neither; a `group:` that matches nothing). |

LBMs removed between dumps with no renamed counterpart are listed too:
old blocks lose that conversion, so check it is meant to go (policy: do not
drop compat code without confirmation).

### Stub and Legacy-Namespace Entities

An entity is listed when any of these hold:

- its callbacks in the last dump are a subset of `on_activate`,
  `on_deactivate`, `on_step`, `get_staticdata` and an older dump had more
  (same test as `registry_diff.py`);
- its `on_activate` calls `:remove()` at the top block level of the
  function (not inside an `if`), so it can never live (a conditional
  removal, like a validity check, is not a stub);
- it is registered under another mod's namespace: the name prefix differs
  from the registering mod in the dump, or the source name starts with `:`;
- no source was found and its only callbacks are `on_activate`,
  `on_deactivate`, `get_staticdata` ("possible stub").

Kind is `stub`, or `legacy-namespace entity` for the namespace case when it
is not a stub; the latter raises `FULL-COPY` (a legacy name carrying a
full entity, soft spot 2 in PROJECT.md).

Stubs are checked for `physical`, `pointable` and `is_visible` from
`initial_properties` (falling back to top-level fields). A flag reads
`prop!=false (unset|true|not a literal)`. `PROPS-UNKNOWN` means the
definition was not a literal table or no source was found.

- `pointable` and `is_visible` default to true in the engine, so unset is
  flagged.
- `physical` defaults to false, so unset is not flagged. `--strict-physical`
  flags it anyway.
- Values come from the dump when it records them (shown as `(dump)`), else
  from source. Older dumps lack them.

### on_joinplayer Sweeps

`register_on_joinplayer` handlers (inline function or a named function in
the same file, plus same-file helpers one level deep) are listed when they

- read and rewrite inventory lists (`get_inventory` plus `set_stack` /
  `set_list` / `add_item` / `remove_item` and a list read, without
  `create_detached_inventory`): `inventory sweep`; or
- touch player meta and mention `legacy`/`migrat` in an identifier:
  `player meta migration (looks like)`.

Each row gets the same idempotent-looking verdict as LBMs; `no` raises a
flag in the summary. Other handlers are only counted.

Exit code: 0 no flags, 1 flags raised, 2 unreadable input or no `mods/`.

Limits:

- The scanner is heuristic, not a Lua parser. Verdicts are guesses from
  keywords; read the source before acting on `no` or `yes`.
- Registrations by loops or helpers with computed names show up as dump
  rows without source (`unknown`). Their call sites are listed.
- Whether a once-LBM can still reach a block (nodes placed after its pass,
  old items placed later, schematics) needs real worlds. Not verified.
- The probes show an LBM firing for an aliased node name (probe 3). One naming
  a node neither registered nor aliased is not expected to match.
- Entity properties come from source when the dump lacks them.

### Tests

    python3 mods/migrate/tools/tests/test_compat_inventory.py

`tests/compat_repo/` (three tiny mods, one test dir that must be skipped) and
`tests/compat_dump_old.json` / `compat_dump_new.json` cover every flag, rename
pairing, one-dump and no-dump modes.

### compat_inventory.py and Manifests

LBMs named `migrate:...` are versioned once-LBMs made by the API, so they
are reported as idempotent without the keyword guess. `adopt` entries with
outcome `lbm` tag their LBM "adopted by <label>" (idempotence is still the
guess). Entities declared by a `swap` or by `replace_entity` / `rename_entity` count as stubs
with known properties (`physical`, `pointable`, `is_visible` all `false`, set by
`register.lua`). A new section "Manifest declarations" lists entries of kind
`replace_entity`, `rename_entity`, `adopt`, `convert_item`
and whether their names are in the last dump. `dropped` entries are listed with
their reason; the Dump column says `absent` (expected) or `still in dump`.

## check.sh

One command for the whole migration verification. Stops at the first failing
step and exits with that command's exit code. The individual tools are
unchanged; `check_all.sh` and `migrate check` still run everything without stopping.

    mods/migrate/tools/check.sh [--strict] [--no-lua] [--engine] [-d DUMPDIR]

| Step | Runs |
| --- | --- |
| 1 manifest | `manifest.py` with every older dump as `--old`, the newest as `--new` |
| 2 lbm_ledger | `manifest.py --ledger check` |
| 3 registry_coverage | `registry_diff.py DUMPDIR` (fails on UNCOVERED names in pairs ending at HEAD) |
| 4 history_coverage | `history_names.py`; UNCOVERED names are reported only, `--strict` makes them fail |
| 5 index | `migrate.py index --check` |
| 6 python_tests | `unittest discover` over `tests/` |
| 7 busted_specs | `busted` on the devtools, legacy, migrate and base specs; `--no-lua` skips it, a missing `busted` fails |
| 8 report_stamps | `report_freshness.py` (see "Stale Report Check"); stale reports and missing stamps warn, `--strict` makes STALE fail |
| 9 boot_ported | Only with `--engine` (needs devkit and `LUANTI_BIN`): headless `boot_ported` on a copy without the baked mod; fails on a nonzero server exit |

`--engine` without devkit exits 2 before step 1 and says how to supply it, so
step 9 is never skipped silently. Without `--engine`, devkit is not looked for.

Each step prints one line; a failure prints the step name, the exit code, the
tail of its output (the UNCOVERED table for step 4) and the command to rerun.
Works from any directory inside the repo; a relative `-d`, `MIGRATE_PROJECT` or
`MIGRATE_DEVKIT` starts from that directory. Env: `PYTHON`, `BUSTED`. Tests:
`tests/test_check.py`, `tests/test_relative_paths.py`.

## check_all.sh

Run 2a-2f in sequence and print a short summary (one entry per step).

    mods/migrate/tools/check_all.sh                       # dumps from the project dumps dir
    mods/migrate/tools/check_all.sh -d DIR -o OUT         # other dump dir, other report dir
    mods/migrate/tools/check_all.sh OLD.json MID.json NEW.json

Relative paths (`-d`, `-o`, dump files, `MIGRATE_PROJECT`) start from the
directory you run it in.

Defaults:

- Dumps are `registry_*.json` in `dumps/`, identified by
  `meta.label` (else file name) and ordered by `dumplib.py` (numeric tags
  ascending, `HEAD` last), never by `sort -V` (it puts 2.1 before 2).
  Positional files are ordered the same way; `-k` or a label that is not a
  version keeps the given order. Distinct files with one label fall back to
  their file-name labels; a collision that remains stops the run (exit 2). The
  newest must match the checked-out repo.
- 2a: `registry_diff.py` on every dump: each consecutive pair plus oldest ->
  newest (one pair for two dumps; skipped with fewer than two dumps).
- 2b: newest dump (static fallback when there is no dump).
- 2c: alias keys of the newest dump, plus the names 2a reports UNCOVERED,
  plus `names.txt` in the project dir if it exists (skipped when there is nothing
  to look for).
- 2d: `compat_inventory.py` on all dumps (source-only without dumps): LBM
  renames, removals and re-adds per pair.
- 2e: `manifest.py` with every older dump as `--old` and the newest as `--new`;
  the headline shows the entry counts per kind (including `dropped`) and the
  findings. 2c also passes `--manifests`.
- 2f: `manifest.py --ledger check`: no name in `lbm_ledger.txt` may disappear.
- Full Markdown reports go to `$TMPDIR/migrate_check_all/` (`2a.md` ...
  `2f.md`, `names.txt`, and `*.err` for failures).

Each step shows OK, FINDINGS (its exit code was 1), ERROR (exit code >= 2 or
anything on stderr) or SKIPPED, plus a headline taken from its report. Exit
code: 0 all clean, 1 findings somewhere, 2 a step failed. Needs bash. Python
is `python3` or `$PYTHON`.

## Porting Compat Code to Manifests

Pattern used for the first slice (`sbz_asteroids`, `sbz_resources`,
`drawers`). Reference: `mods/migrate/docs/MIGRATE_API_DESIGN.md`.

1. **Pick the outcome per call.** Write a `swap` entry (`schema = 2`).
   Literal `core.register_alias(old, new)`: `swap = old, to = new` (the kind
   is inferred from the registry; add `as = "node"` or `"item"` when the target
   loads later). Entity stub that only removes itself: `swap` with `discard`.
   Entity stub that rebuilds the object: `swap` with `to`, plus `convert`,
   `max_unloaded_time` and `drop_empty` as needed. The old
   `kind = ...` entries (`rename_node`, `replace_entity`, ...) are gone; only
   `kind = "adopt"` stays.
2. **Write `<mod>/migrations.lua`** (data only, grammar in
   `mods/migrate/datafile.lua`). `since` is the release that shipped the
   rename; when unknown use the oldest dump that has it and say so in a comment.
   Converters go in `<mod>/migrations_code.lua`, keyed by `convert` id, and
   must not touch the entity object (they get `staticdata, ctx`).
3. **Adopt what the API cannot express.** `kind = "adopt"` declares hand-written
   code (`outcome` alias, lbm or stub, `impl` = file) so validation checks it is
   registered. Use it for hand-written aliases and for stubs with
   node-dependent logic. Declared alias chains flatten on their own.
4. **Gate it while unverified.** Top-level `when_setting = "<bool setting>"`
   loads the manifest only when the setting is true. The old code goes inside
   `if not <same setting> then ... end` (in a file with no `core.settings`, such
   as a standalone test, guard with `core.settings ~= nil and`). Mark
   multi-line blocks with `-- BEGIN legacy compat` / `-- END legacy compat` so
   `port_spec.lua` can run them. Never leave both paths active: they would
   register the same names twice.
5. **Prove equivalence.** Add the old files and names to `port_spec.lua`: it
   parses every literal alias, runs the old entity code in a sandbox and the new
   stubs side by side over a table of staticdata cases, and validates the
   manifests against the HEAD dump. Mutate a target, a name, a limit and a flag
   once to see it fail.
6. **Retire the old code** only after an in-engine check with the setting on:
   delete the gated blocks, the `when_setting` line, the setting in
   `settingtypes.txt` and the matching part of `port_spec.lua`.

Current gate: `migrate_ported_manifests` (default false, so the old code
runs and nothing changes until it is switched on). Set it in `minetest.conf`
and restart. Mods with a gated manifest: `sbz_asteroids`, `sbz_resources`,
`drawers`.

### What the Port Changes (with the Setting On)

Compared with the hand-written code, per `port_spec.lua` and a read of both:

- Same: alias set and targets, entity names, removal rules, conversion order,
  motion copy, the stub keeps its data when the new entity cannot be created.
- Different, by design: each removal logs one `action` line
  (`[migrate] <label>: removed legacy entity (<why>)`), failures are
  rate-limited and name the entry, `add_entity` runs under `pcall` (the old
  code would raise), stubs carry `_migrate` and `_name` fields and a
  `get_staticdata`, stub properties are `physical/pointable/is_visible = false`
  (`drawers:visual` and `emerging_meteorite` were sprites; they remove
  themselves in `on_activate`, so the look is never shown).
- Registered earlier: aliases and stubs are registered when `migrate`
  loads, not when the owning mod loads. Aliases do not need their target yet;
  an alias that points at another mod's alias is not allowed (hence the adopted
  `meteorite_maker`).
- Not ported: `sbz_meteorites:meteorite_maker` (chain, stays hand-written) and `sbz_meteorites:gravitational_attractor_entity` (waits for
  the node, deduplicates; stays hand-written). Both are `adopt` entries.
