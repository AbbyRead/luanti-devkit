-- /freeze: hold the world still so a node grid stays as placed. Stops ABMs,
-- node timers, liquid flow, falling nodes, spinning entities and the Skyblock:
-- Zero switching stations. LBMs, entity steps, core.after jobs and other
-- globalsteps keep running.
--
-- A world that starts frozen also shows animated node textures as their first
-- frame. Clients get node definitions once, so /freeze cannot change that until
-- the server restarts.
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
local stilled = false -- definitions were loaded without animations
local animated = 0 -- animated nodes found at load
local power_was -- switching station flag from before the freeze
-- automatic_rotate of each stilled entity, to put back on thaw
local spins = setmetatable({}, { __mode = "k" })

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

---Stop the client spinning an entity; it keeps the angle it was placed at.
local function still(entity)
    local props = entity.object:get_properties() -- nil once removed
    local spin = props and props.automatic_rotate
    if not spin or spin == 0 then return end
    spins[entity] = spin
    entity.object:set_properties({ automatic_rotate = 0 })
end

local function hold_entities(on)
    for _, entity in pairs(core.luaentities) do
        if on then
            still(entity)
        elseif spins[entity] then
            entity.object:set_properties({ automatic_rotate = spins[entity] })
            spins[entity] = nil
        end
    end
end

local function install()
    -- Object properties are not saved, so every activation needs this.
    for _, def in pairs(core.registered_entities) do
        local on_activate = def.on_activate
        def.on_activate = function(self, ...)
            if on_activate then on_activate(self, ...) end
            if frozen then still(self) end
        end
    end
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

local TILE_KEYS = { "tiles", "special_tiles", "overlay_tiles" }

---Width and height from a PNG header.
local function png_size(path)
    local file = io.open(path, "rb")
    if not file then return end
    local head = file:read(24)
    file:close()
    if not head or #head < 24 or head:sub(1, 8) ~= "\137PNG\r\n\26\n" then return end
    local function u32(i)
        local a, b, c, d = head:byte(i, i + 3)
        return ((a * 256 + b) * 256 + c) * 256 + d
    end
    return u32(17), u32(21)
end

---Map texture file names to paths. The game's textures win, as in the engine.
local function media_index()
    local index = {}
    local function scan(dir)
        for _, name in ipairs(core.get_dir_list(dir, false)) do
            index[name] = index[name] or dir .. "/" .. name
        end
        for _, name in ipairs(core.get_dir_list(dir, true)) do
            scan(dir .. "/" .. name)
        end
    end
    scan(core.get_game_info().path .. "/textures")
    for _, mod in ipairs(core.get_modnames()) do
        scan(core.get_modpath(mod) .. "/textures")
        scan(core.get_modpath(mod) .. "/media")
    end
    return index
end

---Split a texture string at its top-level "^".
local function parts(name)
    local list, depth, start, i = {}, 0, 1, 1
    while i <= #name do
        local c = name:sub(i, i)
        if c == "\\" then
            i = i + 1
        elseif c == "(" then
            depth = depth + 1
        elseif c == ")" then
            depth = depth - 1
        elseif c == "^" and depth == 0 then
            list[#list + 1] = name:sub(start, i - 1)
            start = i + 1
        end
        i = i + 1
    end
    list[#list + 1] = name:sub(start)
    return list
end

-- Modifiers that leave the image size alone.
local SAME_SIZE = {}
for word in ("brighten colorize colorizehsl contrast crack cracko hardlight hsl invert "
    .. "lowpart makealpha mask multiply noalpha opacity overlay screen"):gmatch("%a+") do
    SAME_SIZE[word] = true
end

---Size of a composed texture, or nil when unsure. The engine scales the
---smaller of two layers up to the larger one.
---@param name string
---@param file_size fun(file: string): integer?, integer?
local function texture_size(name, file_size)
    local width, height
    for _, part in ipairs(parts(name)) do
        local w, h
        local word = part:match("^%[(%a+)")
        if part:sub(1, 1) == "(" then
            w, h = texture_size(part:sub(2, -2), file_size)
            if not w then return end
        elseif word == "combine" or word == "resize" or word == "fill" then
            w, h = part:match("^%[%a+:(%d+)x(%d+)")
            w, h = tonumber(w), tonumber(h)
            if not w then return end
            if word == "resize" then width, height = nil, nil end
        elseif word then
            -- Only the flips and the half turn keep the size.
            local flip = part:match("^%[transform(.*)$")
            if not (SAME_SIZE[word] or flip == "FX" or flip == "FY" or flip == "R180") then return end
        elseif part ~= "" then
            w, h = file_size(part)
            if not w then return end
        end
        if w and (not width or w * h > width * height) then
            width, height = w, h
        end
    end
    return width, height
end

---The first frame of an animated tile as a still texture name.
---Returns false for a tile that does not move and nil when the size is unknown.
local function first_frame(tile, file_size)
    if type(tile) ~= "table" then return false end
    local anim, name = tile.animation, tile.image or tile.name
    if not anim or not name or name == "" then return false end
    if anim.type == "sheet_2d" then
        local w, h = anim.frames_w or 1, anim.frames_h or 1
        if w * h < 2 then return false end
        return ("%s^[sheet:%dx%d:0,0"):format(name, w, h)
    end
    if anim.type ~= "vertical_frames" then return false end
    local width, height = texture_size(name, file_size)
    if not width then return end
    local frame = math.floor(width / (anim.aspect_w or 16) * (anim.aspect_h or 16))
    local count = frame > 0 and math.floor(height / frame) or 0
    if count < 2 then return false end
    return ("%s^[verticalframe:%d:0"):format(name, count)
end

---Count animated nodes and, if `replace`, re-register them without animation.
---Only the loaded definitions change, never the game's files.
local function still_textures(replace)
    local index
    local function file_size(file)
        index = index or media_index()
        if index[file] then return png_size(index[file]) end
    end
    local unknown = {}
    for name, def in pairs(core.registered_nodes) do
        local redef, moves = {}, false
        for _, key in ipairs(TILE_KEYS) do
            local tiles, changed = {}, false
            for i, tile in ipairs(def[key] or {}) do
                local still = first_frame(tile, file_size)
                tiles[i] = tile
                if still == nil then
                    moves = true
                    unknown[#unknown + 1] = name
                elseif still then
                    moves, changed = true, true
                    -- Tile tables are often shared between nodes, so copy.
                    local copy = {}
                    for k, v in pairs(tile) do copy[k] = v end
                    copy.name, copy.image, copy.animation = still, nil, nil
                    tiles[i] = copy
                end
            end
            if changed then redef[key] = tiles end
        end
        if moves then animated = animated + 1 end
        if replace and next(redef) then core.override_item(name, redef) end
    end
    if replace and #unknown > 0 then
        table.sort(unknown)
        core.log("warning", "[freeze] texture size unknown, still animated: " .. table.concat(unknown, ", "))
    end
end

local function apply(on)
    frozen = on
    hold_liquids(on)
    hold_power(on)
    hold_entities(on)
end

---@param on boolean
function M.set(on)
    store:set_string("frozen", on and "1" or "0")
    apply(on)
end

function M.is_frozen()
    return frozen
end

---What a joining player should know about textures, or nil.
function M.texture_note()
    if animated == 0 then return end
    return stilled and S("Animated textures show their first frame until a restart without the freeze.")
        or S("Textures keep animating until the server restarts.")
end

core.register_on_mods_loaded(function()
    install()
    local saved = store:get_string("frozen")
    if saved == "" then saved = core.settings:get_bool("showcase_freeze") and "1" or "0" end
    store:set_string("frozen", saved)
    stilled = saved == "1"
    still_textures(stilled)
    apply(stilled)
end)

-- The engine saves changed settings on exit, so hand the limit back first.
core.register_on_shutdown(function()
    hold_liquids(false)
end)

register_command("freeze", {
    params = "[on|off]",
    description = S("Stop or resume ABMs, node timers, liquids, falling nodes, spinning entities "
            .. "and switching stations. "
        .. "Texture animations follow after a server restart. Debugging only."),
    privs = { server = true },
    func = function(_, param)
        local word = param:match("^%s*(.-)%s*$")
        if word ~= "" and word ~= "on" and word ~= "off" then return false, S("Usage: /freeze [on|off]") end
        local on = word == "on" or (word == "" and not frozen)
        M.set(on)
        local text = on and S("World frozen.") or S("World running.")
        if animated > 0 and on ~= stilled then
            text = text .. " " .. (on and S("Textures keep animating until the server restarts.")
                or S("Textures stay still until the server restarts."))
        end
        return true, text
    end,
})

return M
