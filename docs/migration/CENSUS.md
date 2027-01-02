# Inventory Census

[Migration Tools](../MIGRATION.md) | [Suites](../SUITES.md#run-directly)

    devkit run HEAD census --out DIR
    devkit migration census DIR/HEAD.census.result.json [--out-dir DIR]

List the nodes that hold a meta inventory, so a migration knows whose contents
it must convert. Writes `inventory_nodes.md` and `inventory_nodes.json` to the
project's `reports`.

The suite finds inventories made when a node is placed. The report adds every
`set_size` call under `mods_dir`, to find those made later. No server runs for
the report.

A call is classified by rule: docs, specs, `on_construct` and LBMs. Any other
call stops the report until the census file classifies it. All such calls are
listed at once.

## Census File

Optional JSON, named by the project's `census` key (default
`migration/census.json`).

| Key | Meaning |
| --- | --- |
| `overrides` | List of `{"at": "PATH:LINE", "kind": K, "contains": TEXT, "context": C, "note": N}`. |
| `fake_mods` | Mod folders whose calls are on fake inventories. |
| `group` | Group that marks nodes with an inventory. |
| `group_file` | File listing those names as quoted strings; the report compares them. |
| `notes` | Markdown lines added after the census hints. |

`kind` is `node`, `player`, `detached`, `entity`, `fake`, `test`, `doc` or
`helper`. `contains` must be on that line. An override that matches no call, or
whose line changed, is an error, so a moved call cannot pass unseen.

Use `"context": "tube"` for `tube.return_input_invref` and
`"after_place_node"` for lists made there.
