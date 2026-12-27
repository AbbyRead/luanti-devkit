-- BAKED by migrate bake. Do not edit; regenerate with `devkit migration manifest --bake`.
-- 3 item converters from 1 manifests.

local mg = rawget(_G, "migrate")
local skip = mg and mg.is_replaced or function() return false end

local modpath = core.get_modpath(core.get_current_modname())
local code_i = dofile(modpath .. "/converters/i.lua")
local sweep = dofile(modpath .. "/sweep.lua")

-- Item and inventory conversion: `sweep` is a copy of migrate's sweep.lua, fed the same deps.
local SWEEP_LOG_INTERVAL = 30 -- seconds between failure lines per entry

local d = {
    core = core,
    ItemStack = ItemStack,
    log = core.log,
    now = os.time,
    counters = {},
    verbose = core.settings:get_bool("migrate_verbose", false),
    register = {},
}

-- Mirror of migrate's register.lua counters_for (a test keeps them equal).
function d.register.counters_for(dd, entry)
    dd.counters = dd.counters or {}
    local c = dd.counters[entry.label]
    if not c then
        c = { converted = 0, skipped = 0, failed = 0, last_log = -math.huge }
        dd.counters[entry.label] = c
    end
    return c
end

-- Mirror of migrate's register.lua log_failure.
function d.register.log_failure(dd, entry, c, msg)
    c.failed = c.failed + 1
    local now = dd.now()
    if now - c.last_log >= SWEEP_LOG_INTERVAL then
        c.last_log = now
        dd.log("warning", "[migrate] " .. entry.label .. ": " .. msg .. " (" .. c.failed .. " failed so far)")
    end
end

local item_entries = {}

-- Names of an entry that no live entry replaces (`replaces_baked`).
local function keep(names)
    local out = {}
    for _, name in ipairs(names) do
        if not skip(name) then out[#out + 1] = name end
    end
    return out
end

-- Register one item converter: the join sweep reads `item_entries`; containers get an LBM.
local function add_item(entry, convert, nodenames)
    entry.kind, entry.convert_fn = "convert_item", convert
    item_entries[#item_entries + 1] = entry
    if #nodenames == 0 then return end
    -- ":" keeps the "migrate:" name (and its run history) under this mod. The engine
    -- keeps the colon on the spec, so strip it for Lua readers.
    local name = sweep.lbm_name(entry)
    local spec = {
        label = "migrate: " .. entry.label .. " item conversion",
        name = ":" .. name,
        nodenames = nodenames,
        run_at_every_load = false,
        action = sweep.lbm_action(d, entry),
    }
    local ok, err = pcall(core.register_lbm, spec)
    if not ok then
        core.log("warning", "[migrate] " .. entry.label .. ": could not register LBM: " .. tostring(err))
        return
    end
    spec.name = name
end

-- mods/i/migrations.lua
-- fix_gem (since 1)
do
    local names = keep({ "i:old_gem" })
    if #names > 0 then
        add_item({
            containers = { "i:chest" },
            key = "fix_gem",
            label = "i/fix_gem",
            mod = "i",
            names = names,
            rev = 2,
            since = 1,
        }, code_i.fix_gem, { "group:grp", "i:chest" })
    end
end
-- to_dust (since 2)
do
    local names = keep({ "i:old_dust", "i:old_dust2" })
    if #names > 0 then
        add_item({
            guard = { meta_missing = "fixed" },
            key = "to_dust",
            label = "i/to_dust",
            mod = "i",
            names = names,
            rev = 1,
            since = 2,
        }, code_i.to_dust, { "group:grp" })
    end
end
-- fix2 (since 3)
do
    local names = keep({ "i:old_lone" })
    if #names > 0 then
        add_item({
            key = "fix2",
            label = "i/fix2",
            mod = "i",
            names = names,
            rev = 1,
            since = 3,
        }, code_i.fix2, { "group:grp" })
    end
end

-- Players are swept on join; offline players migrate at their next join.
core.register_on_joinplayer(function(player)
    sweep.sweep_player(d, player, sweep.item_entries(item_entries))
end)
