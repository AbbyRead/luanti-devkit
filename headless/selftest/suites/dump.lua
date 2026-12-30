-- Suite dump: registry dump as JSON.
-- Loads dump.lua from the devkit (not from the game under test), so any ref
-- dumps. The game adapter (run.sh --adapter) supplies the game's extras.
--
-- Settings (run.sh sets some; pass others through DEVKIT_HEADLESS_CONF):
--   devkit_dump_lib      world copy of dump.lua (run.sh sets it; mod
--                         security blocks reads outside game, mod and world)
--   devkit_dump_adapter  world copy of the adapter file, optional
--   devkit_dump_label    meta.label, the tag name (never game_version)
--   devkit_dump_tag      meta.tag, "" for HEAD
--   devkit_dump_commit   meta.commit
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
    -- run.sh takes its label from git describe; a tag may hold "/" or "+".
    local fallback = (setting("devkit_selftest_label") or "dev"):gsub("[^%w_.%-]", "_"):sub(1, 64)
    local label = setting("devkit_dump_label") or fallback
    if not label:match("^[%w_.%-]+$") then
        ctx.fail("bad label: " .. label)
        return false, {}
    end

    local lib, lib_err = ctx.dump_lib()
    if not lib then
        ctx.fail(lib_err)
        return false, {}
    end

    local dump = lib.build(label, setting("devkit_dump_commit") or "")
    dump.meta.tag = setting("devkit_dump_tag") or ""
    dump.meta.commit = setting("devkit_dump_commit") or ""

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
