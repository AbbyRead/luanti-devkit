-- /freeze: hold the world still so a node grid stays as placed. Stops ABMs,
-- node timers, liquid flow, falling nodes and the Skyblock: Zero switching
-- stations. LBMs, entities, core.after jobs and other globalsteps keep running.
--
-- Engine API (`core.*`) only. Load with
--   assert(loadfile(path))(opts)
-- opts.modname prefixes translations (default: the current mod);
-- opts.command registers chat commands (default: core.register_chatcommand);
-- opts.storage keeps the state (default: this mod's storage).
-- The setting showcase_freeze seeds the state of a world that has none.

local opts = ... or {}
local MODNAME = opts.modname or core.get_current_modname()
local register_command = opts.command or core.register_chatcommand
local store = opts.storage or core.get_mod_storage()

local S = core.get_translator(MODNAME)

local M = {}

local LIQUID_KEY = "liquid_loop_max"

local frozen = false
local power_was -- switching station flag from before the freeze

---Wrap def[key] so it does nothing but return `idle` while frozen.
---@param def table
---@param key string
---@param idle any
local function guard(def, key, idle)
    local fn = def[key]
    if not fn then return end
    def[key] = function(...)
        if frozen then return idle end
        return fn(...)
    end
end

local function install()
    for _, abm in ipairs(core.registered_abms) do
        guard(abm, "action")
    end
    for _, def in pairs(core.registered_nodes) do
        -- Returning true restarts the timer, so it survives the freeze.
        guard(def, "on_timer", true)
    end
    guard(core, "check_for_falling")
    guard(core, "check_single_for_falling", false)
end

---Stop liquid flow, or put the server's own limit back.
---The record survives a crash that left 0 in the config file.
local function hold_liquids(on)
    local saved = core.deserialize(store:get_string("liquid_saved"))
    if on then
        if not saved then
            saved = { had = core.settings:has(LIQUID_KEY), value = core.settings:get(LIQUID_KEY) }
            store:set_string("liquid_saved", core.serialize(saved))
        end
        core.settings:set(LIQUID_KEY, "0")
    elseif saved then
        if saved.had then
            core.settings:set(LIQUID_KEY, saved.value)
        else
            core.settings:remove(LIQUID_KEY)
        end
        store:set_string("liquid_saved", "")
    end
end

local function hold_power(on)
    local api = rawget(_G, "sbz_api")
    if not api then return end
    if on then
        if power_was == nil then power_was = api.enable_switching_station_globalstep end
        if power_was ~= nil then api.enable_switching_station_globalstep = false end
    elseif power_was ~= nil then
        api.enable_switching_station_globalstep = power_was
        power_was = nil
    end
end

local function apply(on)
    frozen = on
    hold_liquids(on)
    hold_power(on)
end

---@param on boolean
function M.set(on)
    store:set_string("frozen", on and "1" or "0")
    apply(on)
end

function M.is_frozen()
    return frozen
end

core.register_on_mods_loaded(function()
    install()
    local saved = store:get_string("frozen")
    if saved == "" then saved = core.settings:get_bool("showcase_freeze") and "1" or "0" end
    store:set_string("frozen", saved)
    apply(saved == "1")
end)

-- The engine saves changed settings on exit, so hand the limit back first.
core.register_on_shutdown(function()
    hold_liquids(false)
end)

register_command("freeze", {
    params = "[on|off]",
    description = S("Stop or resume ABMs, node timers, liquids, falling nodes and switching stations. Debugging only."),
    privs = { server = true },
    func = function(_, param)
        local word = param:match("^%s*(.-)%s*$")
        if word ~= "" and word ~= "on" and word ~= "off" then return false, S("Usage: /freeze [on|off]") end
        local on = word == "on" or (word == "" and not frozen)
        M.set(on)
        return true, on and S("World frozen.") or S("World running.")
    end,
})

return M
