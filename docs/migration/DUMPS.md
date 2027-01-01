# Registry Dump Format

[Migration Tools](../MIGRATION.md) | [Migration Dump](../COMMANDS.md#migration-dump)

`devkit migration dump` writes one JSON file per ref. Game globals are read
with `rawget`, so a release without the game API or `migrate` still dumps.
Readers ignore keys they do not know; older dumps lack some.

| Key | Content |
| --- | --- |
| `nodes`, `craftitems`, `tools`, `other_items` | per item: `description`, `groups`, `modname`, `player_accessible`, `stack_max`; when set: `drawtype`, `tiles`, `inventory_image`, `wield_image`, `mesh`, `paramtype`, `paramtype2`, `made_by`, `used_in`; schema 3: `overlay_tiles`, `special_tiles`, `node_box`, `selection_box`, `drop`, `light_source`, `callbacks` (see [Schema 3](#schema-3)) |
| `entities` | per entity: `callbacks`, `modname`, `visual`, `physical`, `pointable`, `is_visible` (engine defaults when a def omits them), `initial_properties` (`visual`, `mesh`, `textures`, `visual_size`, `collisionbox`, `selectionbox`, `static_save`, `hp_max`, `glow`, `use_texture_alpha`, only those set; legacy top-level fields count, `initial_properties` wins) |
| `pipeworks_entities` | as `entities` without the property fields (a different registry) |
| `aliases`, `lbms`, `abms` | the alias table and registered LBMs and ABMs |
| `crafts` | machine crafts (from the game's craft registry, through the adapter) as `{ type, items, output, outputs }`: inputs in order, the first output, the number of outputs. Core crafts are not listed. Sorted by type, output, items. |
| `migrate` | `{ present = false }` without `migrate`; otherwise `migrate.report()` plus `counts` (see the mod's `docs/REFERENCE.md`). `alias_owner` is the entry label `<mod>/<key>` for any alias a `migrate` entry owns (manifest file or `code:` call, see the entry's `source`) and `unmanaged` for the rest. |
| `meta` | `label`, `commit` (full hash), `tag` (the REF if it names a tag), `game_version`, `is_version_dev`, `engine`, `schema`, `mods`; `baked` when the game has a bake marker |

## Schema 3

`meta.schema` 3 adds the fields below to items, and `ui:` recipes to `made_by`
and `used_in`.

**A field that a schema 2 dump lacks is unknown.** Never report it as removed or
changed. In a schema 3 dump an absent field means the engine default:

| Field | Absent in schema 3 means |
| --- | --- |
| `overlay_tiles`, `special_tiles` | not set |
| `node_box` | not set, or `{"type": "regular"}` |
| `selection_box` (nodes) | `node_box` when `drawtype` is `nodebox` and `node_box` is there (the engine copies it), else `{"type": "regular"}` |
| `drop` | not set: the node drops itself. `""` drops nothing. |
| `light_source` | 0 |

`callbacks` is always there, `[]` if none: the sorted names of the functions the
definition holds itself. Inherited engine defaults are not listed. Functions
that the game adds to every node are.

In Python, `dumplib.field(entry, key, schema)` answers `(known, value)` for
`light_source`.

### Inventory-Guide Recipes

Recipes that only `unified_inventory.register_craft` knows are listed as
`ui:<type>: inputs -> outputs` (Skyblock: Zero's `sbz_ui` answers to that name).
Core crafts that the guide imports and machine crafts from the adapter are not
repeated. Their outputs count as `player_accessible`. That includes the guide's
own entries, such as `ui:digging` from a node's `drop` and `ui:mapgen_ore`; drop
them by prefix if you want authored recipes only
([`survival`](SURVIVAL.md#reach) does). `crafts` does not list them.

So a schema 3 dump can show an item as accessible that a schema 2 dump of the
same code did not. Dump both again before you compare `made_by` or
`player_accessible`.

In game, `/migrate_status` and `/migrate_lookup <mod:name>` show the runtime
answer (see the mod's `docs/REFERENCE.md`).

The setting `migrate_selftest_lenient_migrate` makes a dump log the strict-mode
abort of `migrate.finish()` and go on, for example when a gated manifest is
switched on before the old code is removed.
