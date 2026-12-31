-- /light: full light over the node grid, for Skyblock: Zero's dark space.
-- Writes light into the map (again with /light on, since a node change
-- recalculates it) and sets day for connected players. /light off recalculates
-- the light and gives the sky back.
--
-- Engine API (`core.*`) only. Load with
--   assert(loadfile(path))(opts)
-- opts.modname prefixes translations (default: the current mod);
-- opts.command registers chat commands (default: core.register_chatcommand);
-- opts.storage keeps the state (default: this mod's storage);
-- opts.positions returns the grid's node positions.

local opts = ... or {}
local MODNAME = opts.modname or core.get_current_modname()
local register_command = opts.command or core.register_chatcommand
local store = opts.storage or core.get_mod_storage()

local S = core.get_translator(MODNAME)

local M = {}

local CHUNK = 48 -- whole mapblocks
local MARGIN = 8 -- lit border around the grid
local PLAYER_RADIUS = 24 -- used when there is no grid
local FULL_LIGHT = 255 -- day and night banks both 15
local SPREAD = 16 -- one mapblock: reach of mapgen and of light updates
local CHECK_INTERVAL = 0.5
local EMERGE_TRIES = 20

local lit = false
local busy = false
local saved = {} -- per player: what to restore

---Return the box around `positions`, or around `center` when there are none.
---@param positions vector[]
---@param center vector?
---@return vector? lo
---@return vector? hi
function M.area(positions, center)
    local first = positions[1] or center
    if not first then return end
    local lo, hi = vector.copy(first), vector.copy(first)
    for _, p in ipairs(positions) do
        lo, hi = vector.combine(lo, p, math.min), vector.combine(hi, p, math.max)
    end
    local pad = positions[1] and MARGIN or PLAYER_RADIUS
    return vector.subtract(lo, pad), vector.add(hi, pad)
end

---Cut a box into pieces aligned to mapblocks and clipped to the box.
---@param lo vector
---@param hi vector
---@return {lo: vector, hi: vector}[]
function M.chunks(lo, hi)
    local out = {}
    local function start(v)
        return math.floor(v / 16) * 16
    end
    for z = start(lo.z), hi.z, CHUNK do
        for y = start(lo.y), hi.y, CHUNK do
            for x = start(lo.x), hi.x, CHUNK do
                local a = vector.new(x, y, z)
                out[#out + 1] = {
                    lo = vector.combine(a, lo, math.max),
                    hi = vector.combine(vector.add(a, CHUNK - 1), hi, math.min),
                }
            end
        end
    end
    return out
end

---Load an area, then call `done(ok)`.
local function emerge(lo, hi, done, try)
    try = try or 1
    local ok = true
    core.emerge_area(lo, hi, function(_, action, remaining)
        if action == core.EMERGE_ERRORED or action == core.EMERGE_CANCELLED then ok = false end
        if remaining > 0 then return end
        if ok or try >= EMERGE_TRIES then return done(ok) end
        -- Another emerge thread was still generating part of it.
        core.after(0.1, emerge, lo, hi, done, try + 1)
    end)
end

---@return table<integer, boolean> ids of nodes whose param1 is light
local function light_ids()
    local ids = {}
    for name, def in pairs(core.registered_nodes) do
        if def.paramtype == "light" then ids[core.get_content_id(name)] = true end
    end
    return ids
end

local function light_chunk(box, ids)
    local vm = VoxelManip()
    local emin, emax = vm:read_from_map(box.lo, box.hi)
    local data, light = vm:get_data(), vm:get_light_data()
    local va = VoxelArea(emin, emax)
    for i in va:iterp(box.lo, box.hi) do
        if ids[data[i]] then light[i] = FULL_LIGHT end
    end
    vm:set_light_data(light)
    vm:write_to_map(false)
end

---Write full light into the box, one chunk per server step.
---@param done fun(ok: boolean, err: string?)
local function bake(lo, hi, done)
    local list, ids, n = M.chunks(lo, hi), light_ids(), 0
    local function step()
        n = n + 1
        if not list[n] then return done(true) end
        local ok, err = pcall(light_chunk, list[n], ids)
        if not ok then return done(false, tostring(err)) end
        core.after(0, step)
    end
    -- Generate everything first: mapgen recalculates the light of its neighbors.
    emerge(vector.subtract(lo, SPREAD), vector.add(hi, SPREAD), function(loaded)
        if not loaded then return done(false, "could not load the area") end
        step()
    end)
end

local function baked_area()
    return core.deserialize(store:get_string("light_area"))
end

---Recalculate the light of the box. core.fix_light would keep baked values
---inside mapblocks, and going by chunks would let baked neighbors bleed back in.
---Load one mapblock more than gets recalculated: unloaded neighbors give and
---take no light.
local function unbake(done)
    local area = baked_area()
    if not area then return done(true) end
    local lo, hi = vector.subtract(area.lo, SPREAD), vector.add(area.hi, SPREAD)
    emerge(vector.subtract(lo, SPREAD), vector.add(hi, SPREAD), function(loaded)
        if not loaded then return done(false, "could not load the area") end
        local ok, err = pcall(function()
            local vm = VoxelManip()
            vm:read_from_map(lo, hi)
            vm:write_to_map(true)
        end)
        if not ok then return done(false, tostring(err)) end
        store:set_string("light_area", "")
        done(true)
    end)
end

local function brighten(player)
    local name = player:get_player_name()
    local api = rawget(_G, "sbz_api")
    local forced = api and api.forced_light
    if not saved[name] then saved[name] = { ratio = player:get_day_night_ratio(), forced = forced and forced[name] } end
    -- sbz_planets leaves the sky of these players alone.
    if forced then forced[name] = true end
    if player:get_day_night_ratio() ~= 1 then player:override_day_night_ratio(1) end
end

local function restore(player)
    local name = player:get_player_name()
    local was = saved[name]
    if not was then return end
    saved[name] = nil
    local api = rawget(_G, "sbz_api")
    if api and api.forced_light then api.forced_light[name] = was.forced end
    if was.forced then return end
    player:override_day_night_ratio(was.ratio)
    -- Effects added by others outrank the value from before.
    local monoids = rawget(_G, "player_monoids")
    local light = monoids and monoids.light
    if light and light.player_map[name] and next(light.player_map[name]) then
        light.def.apply(light:value(player), player)
    end
end

---Turn the light on (again) or off.
---@param on boolean
---@param center vector? where to light when there is no grid
---@param done fun(ok: boolean, err: string?)?
---@return boolean started
---@return string? reason
function M.set(on, center, done)
    if busy then return false, "A light job is still running." end
    local function finish(ok, err)
        busy = false
        if not ok then core.log("warning", "[" .. MODNAME .. "] light: " .. tostring(err)) end
        if done then done(ok, err) end
    end
    local lo, hi
    if on then
        lo, hi = M.area(opts.positions and opts.positions() or {}, center)
        if not lo then return false, "No node grid to light." end
    end
    busy, lit = true, on
    store:set_string("light", on and "1" or "0")
    if on then
        -- Remember every baked box, so off also reverts a moved grid's old one.
        local old = baked_area()
        local all = { lo = lo, hi = hi }
        if old then
            all.lo, all.hi = vector.combine(lo, old.lo, math.min), vector.combine(hi, old.hi, math.max)
        end
        store:set_string("light_area", core.serialize(all))
        for _, player in ipairs(core.get_connected_players()) do
            brighten(player)
        end
        bake(lo, hi, finish)
    else
        for _, player in ipairs(core.get_connected_players()) do
            restore(player)
        end
        unbake(finish)
    end
    return true
end

function M.is_on()
    return lit
end

core.register_on_mods_loaded(function()
    lit = store:get_string("light") == "1"
end)

core.register_on_joinplayer(function(player)
    local name = player:get_player_name()
    -- Run after the game's own join callbacks, which set the sky.
    core.after(0, function()
        local current = lit and core.get_player_by_name(name)
        if current then brighten(current) end
    end)
end)

core.register_on_leaveplayer(function(player)
    local name = player:get_player_name()
    restore(player)
    saved[name] = nil
end)

-- Keep the day against whatever else sets the sky.
local timer = 0
core.register_globalstep(function(dtime)
    if not lit then return end
    timer = timer + dtime
    if timer < CHECK_INTERVAL then return end
    timer = 0
    for _, player in ipairs(core.get_connected_players()) do
        brighten(player)
    end
end)

register_command("light", {
    params = "[on|off]",
    description = S("Light up the node grid and the sky; on again relights after changes. Debugging only."),
    privs = { server = true },
    func = function(name, param)
        local word = param:match("^%s*(.-)%s*$")
        if word ~= "" and word ~= "on" and word ~= "off" then return false, S("Usage: /light [on|off]") end
        local on = word == "on" or (word == "" and not lit)
        local player = core.get_player_by_name(name)
        local center = player and vector.round(player:get_pos())
        local started, reason = M.set(on, center, function(ok, err)
            local text = on and S("Area lit.") or S("Light restored.")
            core.chat_send_player(name, ok and text or S("Light failed: @1", err))
        end)
        if not started then return false, reason end
        return true, on and S("Lighting...") or S("Restoring light...")
    end,
})

return M
