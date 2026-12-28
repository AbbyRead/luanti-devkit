# Registry Dump Format

[Migration Tools](../MIGRATION.md) | [Migration Dump](../COMMANDS.md#migration-dump)

`devkit migration dump` writes one JSON file per ref. Game globals are read
with `rawget`, so a release without the game API or `migrate` still dumps.
Readers ignore keys they do not know; older dumps lack some.

| Key | Content |
| --- | --- |
| `nodes`, `craftitems`, `tools`, `other_items` | per item: `description`, `groups`, `modname`, `player_accessible`, `stack_max`; when set: `drawtype`, `tiles`, `inventory_image`, `wield_image`, `mesh`, `paramtype`, `paramtype2`, `made_by`, `used_in` |
| `entities` | per entity: `callbacks`, `modname`, `visual`, `physical`, `pointable`, `is_visible` (engine defaults when a def omits them), `initial_properties` (`visual`, `mesh`, `textures`, `visual_size`, `collisionbox`, `selectionbox`, `static_save`, `hp_max`, `glow`, `use_texture_alpha`, only those set; legacy top-level fields count, `initial_properties` wins) |
| `pipeworks_entities` | as `entities` without the property fields (a different registry) |
| `aliases`, `lbms`, `abms` | the alias table and registered LBMs and ABMs |
| `crafts` | machine crafts (from the game's craft registry, through the adapter) as `{ type, items, output, outputs }`: inputs in order, the first output, the number of outputs. Core crafts are not listed. Sorted by type, output, items. |
| `migrate` | `{ present = false }` without `migrate`; otherwise `migrate.report()` plus `counts` (see the mod's `docs/REFERENCE.md`). `alias_owner` is the entry label `<mod>/<key>` for any alias a `migrate` entry owns (manifest file or `code:` call, see the entry's `source`) and `unmanaged` for the rest. |
| `meta` | `label`, `commit` (full hash), `tag` (the REF if it names a tag), `game_version`, `is_version_dev`, `engine`, `schema`, `mods`; `baked` when the game has a bake marker |

In game, `/migrate_status` and `/migrate_lookup <mod:name>` show the runtime
answer (see the mod's `docs/REFERENCE.md`).

The setting `migrate_selftest_lenient_migrate` makes a dump log the strict-mode
abort of `migrate.finish()` and go on, for example when a gated manifest is
switched on before the old code is removed.
