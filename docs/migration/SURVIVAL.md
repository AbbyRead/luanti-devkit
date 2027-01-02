# Survival Report

[Migration Tools](../MIGRATION.md) | [Dump Format](DUMPS.md)

    devkit migration survival [--game-repo DIR] [--dumps DIR] [--out-dir DIR]
        [--stdout] [--no-hidden]

Say what is left today of every name a game ever registered, and who can still
get it. Writes `survival.md` and `survival.json` to the project's `reports`,
grouped by status, with the first and last release of each name.

Needs the dumps (`devkit migration dump TAG... HEAD`) and git. The Lua source is
read at each dump's commit; no server runs.

- `--no-hidden` leaves out names nobody could hold or see (test content).
- `--stdout` prints the Markdown and writes nothing.

Alias keys that no dump ever registered are counted but not listed.

## Status

One per name, about HEAD. For a name still registered, the first match wins.

| Status | Registered in HEAD | Meaning |
| --- | --- | --- |
| `inert` | yes | Marked by config; a manifest stub or retire; a blank definition (no description, callbacks or drop table) an LBM converts; from the baked mod; or an entity that only removes itself. |
| `disabled` | yes | Marked by config. |
| `no-source` | yes | A dump of an earlier release has a recipe or machine output and HEAD has none. |
| `live` | yes | None of the above. |
| `dropped` | no | A manifest declares it dropped. |
| `renamed` | no | An alias, or declared rename, to an equivalent definition. |
| `changed` | no | Its target lost groups, drawtype, light or entity callbacks. |
| `gone` | no | No alias and no declaration, or a broken alias. Check [settings](#setting-gated-content) first. |
| `undetermined` | any | The data cannot tell; the evidence says why. |

`no-source` is about recipes only: the evidence notes when code or drops still
supply the name.

## Setting-Gated Content

A name shows as `gone` here, or as removed in
[`manifest --diff`](MANIFEST.md#diff-and-history), when HEAD registers it only
with a setting on and the dump was made with it off. Before you believe either,
turn the setting on in the game repo's `util_headless/server.conf` (or
`migration/headless/server.conf`, see [Project Files](../SETUP.md#project-files))
and dump again. Minetest Game needs:

    enable_tnt = true
    enable_stairs_replace_abm = true

Dump every ref you compare again, not only HEAD. devkit never changes settings
itself.

Both reports warn when the source at HEAD suggests such a gate. The warning is
a hint from reading Lua, so check the lines it names:

- It follows `if` branches, early returns, variables that hold a setting, and
  calls to functions that register. It does not follow `dofile`, or engine
  functions kept in local variables under another name.
- Where the gated name can be read from the source, the warning stops once the
  HEAD dump has it. Where the name is computed (`tnt:tnt`), it stops once
  `server.conf` turns the setting on, whether or not you have dumped again.
- No warning does not prove that no setting is involved.

## Reach

`held` is an inventory, `seen` is the world. State variants and entities can be
seen and never held. Each release has its own reach; overall is the best one.

| Reach | Meaning |
| --- | --- |
| `survival` | A recipe, drop, mapgen or game code supplies it. |
| `creative` | Listed in creative, no survival route found. |
| `unknown` | Code names it, but what it supplies is computed at run time. |
| `hidden` | Not listed and no route: privileged commands only. |

A route that goes through a node or item is no better than the owner: a drop
from a creative-only block is `creative`.

Recipes come from the dump's `made_by` (core and machine crafts) and from source
(`unified_inventory.register_craft`, and machine recipes a dump lacks). The
`ui:` entries of a [schema 3](DUMPS.md#schema-3) dump count only when HEAD's dump
is schema 3 too. Its `ui:digging*` and `ui:mapgen_*` entries never count: drops
and mapgen are read from source, which knows who owns them. The
dumps' `player_accessible` is not used: it does not prove a survival route.

## Limits

The report lists those that apply to its own run. In general:

- Recipe inputs are not followed. A recipe that needs something unobtainable
  still counts.
- Call paths and conditions are not followed, so code behind a setting or a
  privilege check counts. Chat commands that ask for `privs` do not.
- The source reader is a tokenizer. A supply route it does not know shows as
  `hidden`: check before you delete on the strength of it.
- A stub that does anything besides removing itself is `live` unless a manifest
  or marker says otherwise.
- Art, sounds and behavior are not compared. `renamed` means the dumped fields
  above were kept.
- `light_source` is compared only if both dumps record it: a
  [schema 3](DUMPS.md#schema-3) dump, or a value in a hand-made one. Item
  callbacks are not compared.

## Config

Game-specific markers live in the `survival` object of the project file, which
may be devkit's `games/<name>/devkit_project.json`. The game's own `survival`
object replaces devkit's whole one.

```json
{
  "survival": {
    "inert": {"description": ["^Deprecated"], "groups": ["legacy"], "mods": []},
    "disabled": {"description": [], "groups": ["disabled"], "mods": []},
    "ignore_groups": ["ui_tab"],
    "ignore_mods": ["my_devtools"],
    "state_suffixes": ["_on"],
    "derived": [
      {"match": "^(?P<base>.+)_slab$", "via": "my_mod:saw", "how": "cut from"},
      {"match": "^(?P<base>my_mod:tube)_[0-9]+$", "base": "\\g<base>_1",
       "held": false, "how": "connection state of"}
    ]
  }
}
```

| Key | Meaning |
| --- | --- |
| `inert`, `disabled` | Description patterns, groups and mods that mark a status. |
| `ignore_groups` | Groups whose loss is not a change, such as menu categories. |
| `ignore_mods` | Mods whose code supplies nothing, such as dev tools. |
| `state_suffixes` | Suffixes of state variants (default `_on`). |
| `derived` | Names that follow from another: shapes, states, growth stages. `match` is a pattern, `base` its replacement (default the `base` group), `via` the item needed, `held: false` for world-only states. |
