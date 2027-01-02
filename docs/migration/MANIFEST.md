# Manifest Command

[Migration Tools](../MIGRATION.md)

`devkit migration manifest [MODE]` reads and edits `mods/*/migrations.lua`.
The fields and finding codes are in the mod's `docs/REFERENCE.md`; `--help`
lists every option and exit code.

| Mode | Does |
| --- | --- |
| `--check` (default) | Lint every manifest, without the game. |
| `--todo` | UNCOVERED names by mod, with a suggested outcome. |
| `--why NAME` | History, HEAD state, outcome, whether it is active, what it covers, next step, and every old name pointing to NAME. |
| `--status` | Dump age, gated manifests, entries per kind, names per status. |
| `--history` | Every name that ever existed and its status at HEAD. |
| `--diff OLD NEW` | Coverage between two dumps (files or git refs). |
| `--add rename\|swap\|draft` | Append entries. |
| `--index [--check]` | Write or verify `MIGRATION_INDEX.md` and `.json`. |
| `--ledger [check\|write]` | Guard LBM names against vanishing. |
| `--scaffold`, `--import MOD` | Start a new manifest. |
| `--bake`, `--baked-check` | Write and verify the baked mod. |

Results are only as fresh as the dumps; `--status` shows their age.

Gated manifests (`when_setting`) are skipped by default, because the game does
not register them with the setting off. `--gates-on` reads them too
(`--check`, `--history`, `--diff`); `--no-manifests` ignores all manifests
(`--history`, `--diff`).

## Check

    devkit migration manifest [--version N] [--old DUMP]... [--new DUMP]

Checks that each file parses as data only, the schema, converter ids, duplicate
and self aliases, chains, `dropped` conflicts and `convert_node` (not
available). `--version N` rejects a later `since`. `--new` checks that targets
exist and dropped names are gone; `--old` warns about a `from` name no dump
had. A rename filed under the mod that owns the OLD name is `wrong_home`. A
name declared only behind a gate is `inert_by_gate`.

It does not check what needs a running game: the live alias table, shadowed
names, the world's LBM ledger, retire groups and recycle outputs. The game
checks those at startup.

## Add

    devkit migration manifest [--dumps DIR] --add rename FROM TO [--since N] [--dry-run]
    devkit migration manifest --add swap NAME --inert|--gone REASON|--convert ID [...]
    devkit migration manifest --add draft [--tag TAG] [--guesses] [--write]

`--add` takes every later word, so put `--dumps` before it.

- `rename` appends a `swap` to the ungated manifest of TO's mod (created if
  missing). `since` defaults to the last release that had FROM, plus one. A
  renamed TO is replaced by its final name.
- `swap --inert` copies the look from the newest dump under `<dumps>/full/`
  that has NAME; without one, give `--as node|item` (unknown texture).
- `swap --gone REASON` records a dropped name; it needs `--since` only when no
  dump has NAME.
- `swap --convert ID` converts an item in place with a converter from
  `migrations_code.lua`; it needs `--since` and `--as item`.
- `draft` previews a `swap` for every UNCOVERED item name; `--guesses` adds
  same-base-name guesses marked `GUESS`. Edit them before `--write`.

`rename` and `swap` refuse (exit 2, nothing written) a target that is missing
or an alias, an old name that is still registered or already declared, and a
gated or unparsable manifest. They lint in memory first and print the diff.

## Scaffold and Import

    devkit migration manifest --scaffold [--out FILE [--force]]
    devkit migration manifest --import MOD [--new DUMP] [--out FILE]

`--scaffold` prints an empty manifest with one commented example per shape.
`--import` drafts `swap` entries from the mod's literal `register_alias` calls
and the dumps' alias tables, and `adopt` entries for its stubs and LBMs.
Targets that do not exist are left as comments. Review the draft, then check it.

## Diff and History

    devkit migration manifest --diff OLD NEW [--strict-desc] [--max-changed N]
    devkit migration manifest --history [--all]

`--diff` works without the `migrate` mod
([more](../MIGRATION.md#without-the-migrate-mod)).

A ref with no dump of its commit is dumped first. HEAD and release tags are
saved in `<dumps>`; any other ref is dumped to a temporary folder, because every
dump in `<dumps>` counts as a release snapshot.

Each name present in OLD and gone in NEW gets one class:

| Class | Meaning |
| --- | --- |
| aliased | NEW has an alias with a registered target (or an empty one). |
| LBM | A NEW LBM names it, or a `group:` it satisfied. |
| declared | An active manifest entry names it; no trace in the dump. |
| dropped | An active `dropped` entry names it. |
| stubbed entity | Still registered, callbacks reduced to a stub. |
| UNCOVERED | None of the above, an unregistered target, or a chain or loop. |

Exit 1 means something is UNCOVERED. LBM matching is by name only and may
never fire for an unregistered node. The engine follows one alias hop for
saved nodes, so a chain is not coverage. `--history` reports `registered`,
`dropped`, `alias to X`, `LBM`, `declared` or `UNCOVERED` per name.

A name can also look removed because a setting was off when NEW was dumped:
see [Setting-Gated Content](SURVIVAL.md#setting-gated-content). The report
then has a Warnings section naming the setting.

The report's Crafts section has two parts. Neither changes the exit code.

- Machine crafts: added, removed and changed rows of the dumps' `crafts` list.
- Lost recipes: `made_by` lines that OLD had and NEW lacks, for names that both
  register. It shows how many recipes each name has left in NEW and marks those
  with none. A machine craft listed as gone is counted there, not repeated.

A part that a dump has no data for says "not compared". Recipes need dump
schema 2 or later; `ui:` recipes need schema 3 in both dumps. `ui:digging` and
`ui:mapgen_*` lines are not crafting recipes and are skipped.

Limits of the recipe comparison:

- A recipe line has the ingredients in grid order, without the gaps or the
  output count. A change of only the gaps or the count does not show.
- Identical lines, such as two shapes that flatten alike, count once.
- A renamed ingredient shows as a lost line.
- Names gone from NEW are in the removed table; their recipes are not compared.
- Added recipes are not listed.

For three or more dumps, or other pair choices, run
`python3 <devkit>/migration/registry_diff.py DIR` (`--help`). To list only
dead names with a finer HEAD state, run
`python3 <devkit>/migration/dead_names.py [--head DUMP] [--stdout]`.

## Index

`--index` writes one row per old name into `<index_dir>`. `--index --check`
exits 1 when the rows or the HEAD dump commit changed. Order matters: dump,
bake, index, commit; do not dump again afterwards.

## Ledger

`lbm_ledger.txt` lists the LBM names that `convert_item` entries register
(`migrate:<mod>_<converter id>_v<rev>`). `check` fails when a listed name is no
longer registered (a higher `rev` still counts). `write` only adds names; drop
one by hand in a reviewed commit.

## Bake

    devkit migration manifest --bake [--mod DIR] [--game-version N] [--no-guard] [--allow-partial] [--dry-run]
    devkit migration manifest --baked-check [--hash]

Baking turns manifest entries into a plain mod (`baked_mod` in the project
file, default `mods/legacy_content`): `init.lua`, `mod.conf` and the marker
`migrate_baked.lua`, which the mod's `baked.lua` reads. The game must hold a
`migrate` with a supported `api_version`, and be a git repo. Never hand-edit
generated files; a folder whose `init.lua` lacks the `BAKED` header is not
overwritten.

- Aliases, inert stand-ins, entity stubs (with converters) and ungated
  `convert_item` entries bake. `adopt`, `dropped` and entries that set
  `replaces_baked` are left out.
- Anything that cannot be baked (a gated `convert_item`, a function or
  `components_of` recycle, a recycle without `baked_glue.recycle`, a converter
  with a lint error) blocks the bake and is listed. `--allow-partial` bakes the
  rest.
- By default each call is skipped when `migrate` says the name was replaced
  (`optional_depends = migrate`). `--no-guard` writes output with no reference
  to the mod, which cannot be replaced later.
- A name in the LBM ledger that the bake neither registers nor supersedes
  fails it.

`--baked-check` compares the marker's `source_hash`. Editing comments, `note`
or replacing entries never makes it stale; any other manifest or converter
change does, so bake again.

`baked_glue` in the project file stands in for the game's adapter:

| Key | Meaning |
| --- | --- |
| `recycle` | Lua statement run per recycle recipe; `$name`, `$outputs`, `$type` become literals. |
| `status_mod`, `status_field` | When `status_mod` exists, put the status line in this definition field. |
| `dig_groups` | Groups a stand-in keeps. |
| `container_group` | Node group of containers that item LBMs watch. |

It is not part of `source_hash`: bake again after changing it.
