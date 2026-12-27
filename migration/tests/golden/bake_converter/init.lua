-- BAKED by migrate bake. Do not edit; regenerate with `devkit migration manifest --bake`.
-- 2 entity stubs from 1 manifests.

local mg = rawget(_G, "migrate")
local skip = mg and mg.is_replaced or function() return false end

local LOG_INTERVAL = 30 -- seconds between failure lines per entry

local function new_counter()
    return { failed = 0, last_log = -math.huge }
end

-- Stand-in for a legacy entity: replaced by `opts.to`, or removed (discard, drop_empty, max_unloaded_time).
local function register_stub(c, label, name, opts, convert)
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

            local to, data = opts.to, self._staticdata
            if convert then
                local ctx = { pos = pos, label = label, from = name, to = opts.to, dtime_s = dtime_s }
                local ok, new_data, new_name = pcall(convert, data, ctx)
                if not ok then return fail("converter failed: " .. tostring(new_data)) end
                if new_data == nil or new_data == false then
                    return fail("converter declined" .. (type(new_name) == "string" and (": " .. new_name) or ""))
                end
                if type(new_data) ~= "string" then return fail("converter must return a string") end
                data = new_data
                if type(new_name) == "string" then to = new_name end
            end

            local rotation = self.object:get_rotation()
            local velocity = self.object:get_velocity()
            local ok, obj = pcall(core.add_entity, pos, to, data)
            if not ok or not obj or not obj:get_luaentity() then
                return fail("could not create '" .. tostring(to) .. "', legacy entity kept")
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

local modpath = core.get_modpath(core.get_current_modname())
local code_c = dofile(modpath .. "/converters/c.lua")

-- mods/c/migrations.lua
-- entity c:old_ent (since 1)
do
    local c = new_counter()
    if not skip("c:old_ent") then
        register_stub(c, "c/entity c:old_ent", "c:old_ent", { drop_empty = true, to = "c:new_ent" }, code_c.fix_data)
    end
end
-- entity c:plain (since 1)
do
    local c = new_counter()
    if not skip("c:plain") then
        register_stub(c, "c/entity c:plain", "c:plain", { to = "c:new_ent" })
    end
end
