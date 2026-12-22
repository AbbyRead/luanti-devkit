-- Suite dump: registry dump as JSON.
-- Loads dump.lua from the devkit (not from the game under test), so any ref
-- dumps. The game adapter
-- (run.sh --adapter) supplies the game's extras.
--
-- Settings (set by run.sh and dump_history.py through MIGRATE_HEADLESS_CONF):
--   migrate_dump_lib      world copy of dump.lua (run.sh sets it; mod
--                         security blocks reads outside game, mod and world)
--   migrate_dump_adapter  world copy of the adapter file, optional
--   migrate_dump_label    meta.label, the tag name (never game_version)
--   migrate_dump_tag      meta.tag, "" for HEAD
--   migrate_dump_commit   meta.commit
-- Output: <world>/registry_<label>.json (also written when dump_extra failed;
-- the suite then fails, so callers must not store the file).

local function setting(key)
    local v = core.settings:get(key)
    if v == nil or v == "" then return nil end
    return v
end

local function count(t)
    local n = 0
    for _ in pairs(t) do
        n = n + 1
    end
    return n
end

return function(ctx)
    local label = setting("migrate_dump_label") or setting("migrate_selftest_label") or "dev"
    if not label:match("^[%w_.%-]+$") then
        ctx.fail("bad label: " .. label)
        return false, {}
    end

    local lib, lib_err = ctx.dump_lib()
    if not lib then
        ctx.fail(lib_err)
        return false, {}
    end

    local dump = lib.build(label, setting("migrate_dump_commit") or "")
    dump.meta.tag = setting("migrate_dump_tag") or ""
    dump.meta.commit = setting("migrate_dump_commit") or ""

    local path = ctx.worldpath .. "/registry_" .. label .. ".json"
    local wrote = core.safe_file_write(path, lib.encode(dump) .. "\n")
    if not wrote then ctx.fail("could not write " .. path) end

    local counts = {
        nodes = count(dump.nodes),
        craftitems = count(dump.craftitems),
        tools = count(dump.tools),
        other_items = count(dump.other_items),
        entities = count(dump.entities),
        aliases = count(dump.aliases),
        lbms = #dump.lbms,
        abms = #dump.abms,
        crafts = #dump.crafts,
        migrate_entries = dump.migrate.present and #dump.migrate.entries or 0,
    }
    local extra_error = dump.meta.dump_extra_error
    if extra_error then ctx.fail("devkit: dump_extra: " .. extra_error) end
    local checks = {
        written = wrote,
        has_nodes = counts.nodes > 0,
        dump_extra = extra_error == nil,
    }
    local ok = true
    for _, pass in pairs(checks) do
        ok = ok and pass
    end
    return ok, { checks = checks, counts = counts, file = path, label = label }
end
