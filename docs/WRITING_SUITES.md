# Add a Suite

[Index](../README.md) | [Suites](SUITES.md) | [Outcomes and Output Files](OUTCOMES.md)

Save it in GAME_REPO as `migration/headless/suites/<name>.lua`, or under
`util_headless/suites/` if the project has that folder ([Setup](SETUP.md));
letters, digits, `_`, not ending in `_defs`. It is read from your working tree, so it need not be
committed or exist in REF.

Avoid the names of generic suites, because a clash behaves in two ways:

- `boot`, `dump`, `load`, `fixture_build`, `fixture_verify`:
  `devkit suites` goes by your header (text and hiding), but the generic suite
  runs.
- Any suite in `headless/devkit_suites/`, such as `census`, `mapgen`,
  `world_grid` or `world_reopen`: yours replaces the generic one, including in
  `devkit sweep` and `devkit scan`.

A suite file returns one function, `return function(ctx) -> ok, results`:

```lua
-- Suite node_count: the ref registers at least MIN nodes. Args: MIN (default 1).
return function(ctx)
    local min = tonumber(ctx.args[1]) or 1
    local count = 0
    for _ in pairs(core.registered_nodes) do
        count = count + 1
    end
    local checks = { enough_nodes = count >= min }
    return checks.enough_nodes, { checks = checks, count = count }
end
```

    devkit run HEAD node_count 100

The first sentence of the leading comment is what `devkit suites` shows. A suite
with a [`-- needs: world-file`](SUITES.md#need-input-first) line in that comment
is listed only by `devkit suites --all`. The
suite runs once, after mods have loaded and the area around 0,0,0 was emerged.

## Return Value

- `ok` passes only if it is exactly `true` and no error was recorded.
- `results` is plain data for `result.json`, under `results`.
- `results.checks` is an optional `{name = true|false}` table. It does not set
  `ok`; compute that yourself. When `ok` is not `true` and there are no errors,
  the reason lists every check that is not `true` (`unknown` if all are).
- A Lua error in the suite is recorded as an error (`unsupported`).
- `results.not_checked`, a list of `"what: why"` strings, is printed as
  `not checked:` lines. Set `results.nothing_checked = true` when nothing was
  checked, so a pass does not read as a plain one.
- To finish later, return `"async"` and call `ctx.finish(ok, results)`. The
  first call wins. If none comes, a watchdog records `timeout` shortly before
  `--timeout`. A loop that never yields is killed instead: `unbootable [hang]`.

## Context Fields

| Field | Meaning |
| --- | --- |
| `ctx.suite` | Suite name. |
| `ctx.args` | List of the words for the suite, without the `--` (see [Run](COMMANDS.md#run)). |
| `ctx.worldpath` | Scratch world folder; files written in its root are copied to `.files/` (see [Output Files](OUTCOMES.md#output-files)). |
| `ctx.mods_loaded` | `true` once all mods loaded. |
| `ctx.read_log()` | Lines of the server log so far. |
| `ctx.dump_lib()` | The registry dump module with the game adapter, or `nil, err`. |
| `ctx.devkit(opts)` | The `node_grid.lua` helpers; if they cannot load, `{ ok = false, reason }`. |
| `ctx.adapter()` | The game adapter table, or `nil`. |
| `ctx.fail(msg)` | Records an error. The suite keeps running, but the run fails. |
| `ctx.finish(ok, results)` | Ends an `"async"` suite. |

A `ctx.fail` message starting with `devkit:` gives kind `devkit`; `missing
data:` gives `missing_data` (exit 3). The first prefixed error decides.

A word that starts with `-` must follow `--`.

Arguments are joined with spaces and split on whitespace again: `"a b"` arrives
as two words and `""` is dropped. Lua cannot tell an empty list from an empty
table, so returning an empty `ctx.args` in `results` writes `null`, as does any
other empty table.

A `<name>_defs.lua` beside the suite runs at load time, for registrations; a
`-- depends: a, b` line in it loads the runner after those mods.
