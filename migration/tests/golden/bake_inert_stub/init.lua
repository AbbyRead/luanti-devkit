-- BAKED by migrate bake. Do not edit; regenerate with `devkit migration manifest --bake`.
-- 4 retired names, 4 entity stubs from 1 manifests.

local mg = rawget(_G, "migrate")
local skip = mg and mg.is_replaced or function() return false end

local S = core.get_translator("migrate")

-- Show the status line under the description.
local function with_status(def, recyclable)
    local status = recyclable and S("Retired. Does nothing. Can be recycled.") or S("Retired. Does nothing.")
    if core.get_modpath("where_from") then
        def.where_from = status
    else
        def.description = def.description .. "\n" .. core.colorize("#0080ffff", status)
    end
    return def
end

-- Register an inert stand-in; false when the name is taken.
local function retire(kind, name, def, recyclable)
    if core.registered_items[name] then
        core.log("warning", "[migrate] cannot retire " .. name .. ": already registered")
        return false
    end
    def = with_status(def, recyclable)
    if kind == "node" then
        core.register_node(":" .. name, def)
    else
        core.register_craftitem(":" .. name, def)
    end
    core.log("action", "[migrate] retired " .. kind .. " " .. name)
    return true
end

local function check_outputs(name, outputs)
    for _, entry in ipairs(outputs) do
        if not core.registered_items[ItemStack(entry):get_name()] then
            core.log("warning", "[migrate] recycle output of " .. name .. " is not registered: " .. entry)
        end
    end
end

-- Tell migrate what a recipe hands out, as a live retirement does.
local function record_recycle(name, craft_type, outputs)
    if mg and mg.retirement then mg.retirement.recycle_state[name] = { type = craft_type, outputs = outputs } end
end

local LOG_INTERVAL = 30 -- seconds between failure lines per entry

local function new_counter()
    return { failed = 0, last_log = -math.huge }
end

-- Stand-in for a legacy entity: replaced by `opts.to`, or removed (discard, drop_empty, max_unloaded_time).
local function register_stub(c, label, name, opts)
    if core.registered_entities[name] then
        core.log("warning", "[migrate] " .. label .. ": entity '" .. name .. "' is already registered")
        return
    end

    local function fail(msg)
        c.failed = c.failed + 1
        local now = os.time()
        if now - c.last_log >= LOG_INTERVAL then
            c.last_log = now
            core.log("warning", "[migrate] " .. label .. ": " .. msg .. " (" .. c.failed .. " failed so far)")
        end
    end

    core.register_entity(":" .. name, {
        initial_properties = { physical = false, pointable = false, is_visible = false },
        _migrate = label,
        _name = name,
        on_activate = function(self, staticdata, dtime_s)
            self._staticdata = staticdata or ""

            local function drop(why)
                core.log("action", "[migrate] " .. label .. ": removed legacy entity (" .. why .. ")")
                self.object:remove()
            end

            if opts.discard then return drop(opts.discard) end
            if opts.drop_empty and self._staticdata == "" then return drop("empty staticdata") end
            if opts.max_unloaded_time and dtime_s and dtime_s > opts.max_unloaded_time then
                return drop("unloaded too long")
            end

            local pos = self.object:get_pos()
            if not pos then return fail("legacy entity has no position, kept") end

            local rotation = self.object:get_rotation()
            local velocity = self.object:get_velocity()
            local ok, obj = pcall(core.add_entity, pos, opts.to, self._staticdata)
            if not ok or not obj or not obj:get_luaentity() then
                return fail("could not create '" .. tostring(opts.to) .. "', legacy entity kept")
            end

            if rotation then obj:set_rotation(rotation) end
            if velocity then obj:set_velocity(velocity) end
            self.object:remove()
        end,
        get_staticdata = function(self)
            return self._staticdata or ""
        end,
    })
end

-- mods/r/migrations.lua
-- r:ele (since 1)
if not skip("r:ele") then
    if retire("node", "r:ele", {
        _migrate = "r/r:ele",
        description = S("(Legacy) @1", "Ele Fab"),
        groups = { cracky = 2, legacy = 1, not_in_creative_inventory = 1 },
        light_source = 14,
        sunlight_propagates = true,
        tiles = {
            "top.png",
            "top.png",
            {
                animation = { aspect_h = 16, aspect_w = 16, length = 1, type = "vertical_frames" },
                name = "side.png",
            },
        },
    }, true) then
        core.register_on_mods_loaded(function()
            check_outputs("r:ele", { "r:a 2", "r:b", "r:plain 3" })
            RECYCLE("r:ele", { "r:a 2", "r:b", "r:plain 3" }, "grinding")
            record_recycle("r:ele", "grinding", { "r:a 2", "r:b", "r:plain 3" })
        end)
    end
end
-- r:disk (since 1)
if not skip("r:disk") then
    if retire("item", "r:disk", {
        _migrate = "r/r:disk",
        description = S("(Legacy) @1", "r:disk"),
        groups = { legacy = 1, not_in_creative_inventory = 1 },
        inventory_image = "disk.png",
    }, true) then
        core.register_on_mods_loaded(function()
            check_outputs("r:disk", { "r:dust 2" })
            RECYCLE("r:disk", { "r:dust 2" }, "crushing")
            record_recycle("r:disk", "crushing", { "r:dust 2" })
        end)
    end
end
-- r:bare (since 1)
if not skip("r:bare") then
    retire("item", "r:bare", {
        _migrate = "r/r:bare",
        description = S("(Legacy) @1", "r:bare"),
        groups = { legacy = 1, not_in_creative_inventory = 1 },
        inventory_image = "unknown_item.png",
    }, false)
end
-- r:ti (since 1)
if not skip("r:ti") then
    retire("item", "r:ti", {
        _migrate = "r/r:ti",
        description = S("(Legacy) @1", "r:ti"),
        groups = { legacy = 1, not_in_creative_inventory = 1 },
        inventory_image = "t.png",
        tiles = { "t.png" },
    }, false)
end
-- entity r:visual (since 1)
do
    local c = new_counter()
    if not skip("r:visual") then
        register_stub(c, "r/entity r:visual", "r:visual", { discard = "drawn elsewhere now" })
    end
end
-- entity r:e1 (since 1)
do
    local c = new_counter()
    if not skip("r:e1") then
        register_stub(c, "r/entity r:e1", "r:e1", { to = "r:enew" })
    end
    if not skip("r:e2") then
        register_stub(c, "r/entity r:e1", "r:e2", { to = "r:enew" })
    end
end
-- entity r:e3 (since 1)
do
    local c = new_counter()
    if not skip("r:e3") then
        register_stub(c, "r/entity r:e3", "r:e3", { to = "r:enew" })
    end
end
