-- Worldmod that makes a release world inspectable: dev chat commands, item
-- browser, entity spawner, node tools and, on the first build, a node grid. Engine API only.
-- devkit_release.py copies it into <world>/worldmods/showcase with the
-- modules it loads. Settings:
--   devkit_command_prefix  prefix for the chat commands (letters, digits, _)
--   showcase_build         true: lay out the world once, report, shut down
--   showcase_center        X,Y,Z of the grid (default 0,0,0)
--   showcase_layout        diagonal (default), spiral or chains
--   showcase_browser       true: put an item browser node next to spawn
--   showcase_freeze        true: a new world starts frozen (see freeze.lua)
--   showcase_light         true: light the grid on the first build (see light.lua)
--   showcase_void          true: a new world is empty but for the grid (see void.lua)

local modname = core.get_current_modname()
local path = core.get_modpath(modname)
local store = core.get_mod_storage()
local S = core.get_translator(modname)

local function load_part(name, ...)
    return assert(loadfile(path .. "/" .. name))(...)
end

local prefix = core.settings:get("devkit_command_prefix") or ""
if not prefix:match("^[%w_]*$") then
    core.log("warning", "[showcase] ignoring bad devkit_command_prefix: " .. prefix)
    prefix = ""
end

-- Leave commands the game already has (sbz_devtools on newer releases).
local function command(name, def)
    local full = prefix .. name
    if core.registered_chatcommands[full] then
        core.log("action", "[showcase] /" .. full .. " exists, not replaced")
        return
    end
    core.register_chatcommand(full, def)
end

-- Saved, so the world stays empty when reopened.
local void = core.settings:get_bool("showcase_void") or store:get_int("void") == 1
if void then
    store:set_int("void", 1)
    -- A game may allow only a mapgen with terrain of its own.
    core.set_mapgen_setting("mg_name", "singlenode", true)
    load_part("void.lua")
    if core.register_mapgen_script then core.register_mapgen_script(path .. "/void.lua") end
    -- There may be no ground at spawn.
    core.register_on_joinplayer(function(player)
        local monoids = rawget(_G, "player_monoids")
        if monoids and monoids.gravity then
            monoids.gravity:add_change(player, 0, modname .. ":void")
        else
            player:set_physics_override({ gravity = 0 })
        end
        player:add_velocity(-player:get_velocity())
        core.chat_send_player(player:get_player_name(),
            S("This world is empty apart from what devkit placed, so gravity is off. Press K to fly."))
    end)
end

local opts = { modname = modname, command = command }
local grid = load_part("node_grid.lua", {})
load_part("grid_commands.lua", grid, opts)
local registry = load_part("core_registry.lua")
load_part("item_browser.lua", registry, opts)
load_part("entity_spawner.lua", {
    modname = modname,
    command = command,
    entity_data = { load_part("entity_data.lua"), load_part("entity_data_skyblock_zero.lua") },
})
load_part("node_tools.lua", opts)
-- Loaded before build() is queued, so a freeze is in place before the grid.
-- A game's own /freeze does not toggle this one, so never leave it without a command.
local freeze_command = prefix .. "freeze"
if core.registered_chatcommands[freeze_command] then
    freeze_command = prefix .. "showcase_freeze"
end
local freeze = load_part("freeze.lua", {
    modname = modname,
    command = function(_, def)
        core.register_chatcommand(freeze_command, def)
    end,
    storage = store,
})
local light = load_part("light.lua", {
    modname = modname,
    command = command,
    storage = store,
    positions = function()
        return grid.positions().positions or {}
    end,
})

-- Grant dev privileges to the local player or the server owner only.
core.register_on_joinplayer(function(player)
    local name = player:get_player_name()
    if not (core.is_singleplayer() or name == core.settings:get("name")) then return end
    local privs = core.get_player_privs(name)
    for _, priv in ipairs({ "server", "fly", "fast", "noclip", "give", "teleport", "settime" }) do
        privs[priv] = true
    end
    core.set_player_privs(name, privs)
    if freeze.is_frozen() then
        core.chat_send_player(name, S("The world is frozen: ABMs, node timers, liquids and falling nodes "
            .. "are stopped. Type /@1 off to let it run.", freeze_command))
        local note = freeze.texture_note()
        if note then core.chat_send_player(name, note) end
    end
end)

local function report(text)
    core.safe_file_write(core.get_worldpath() .. "/showcase_report.txt", text .. "\n")
    core.request_shutdown()
end

local function build()
    local center = grid.parse_pos(core.settings:get("showcase_center") or "0,0,0")
    if not center.ok then return report("FAIL " .. center.reason) end
    local c = center.pos
    local layout_name = core.settings:get("showcase_layout") or "diagonal"
    local plan = grid.plan({ center = c, layout_name = layout_name })
    if not plan.ok then return report("FAIL " .. plan.reason) end
    local started = grid.start(plan, {
        on_done = function(res)
            if not res.ok then return report("FAIL " .. res.reason) end
            -- Stand the browser beside the spawn block; in the spiral, a
            -- diagonal cell touches no grid node.
            local pos = vector.new(c.x + 1, c.y, c.z)
            -- The spiral's center is part of its layout; no mapgen places it.
            if void and layout_name == "spiral" then
                core.emerge_area(c, c, function(_, _, remaining)
                    if remaining == 0 then core.set_node(c, { name = "sbz_resources:the_core" }) end
                end)
            end
            if layout_name == "spiral" then pos = vector.new(c.x - 1, c.y, c.z - 1) end
            core.emerge_area(pos, pos, function(_, _, remaining)
                if remaining > 0 then return end
                if core.settings:get_bool("showcase_browser") then
                    core.set_node(pos, { name = modname .. ":item_browser" })
                end
                store:set_int("built", 1)
                local lines = {
                    ("%s placed %d/%d, occupied %d, errors %d, grid at %s"):format(
                        res.placed > 0 and "OK" or "FAIL",
                        res.placed,
                        res.total,
                        res.occupied,
                        #res.errors,
                        core.pos_to_string(plan.origin)
                    ),
                }
                for _, e in ipairs(res.errors) do
                    lines[#lines + 1] = e.name .. ": " .. e.err
                end
                local text = table.concat(lines, "\n")
                if not core.settings:get_bool("showcase_light") then return report(text) end
                local started_light, reason = light.set(true, nil, function(ok, err)
                    report(ok and text or "FAIL light: " .. tostring(err))
                end)
                if not started_light then report("FAIL light: " .. reason) end
            end)
        end,
    })
    if not started.ok then report("FAIL " .. started.reason) end
end

if core.settings:get_bool("showcase_build") and store:get_int("built") == 0 then
    core.register_on_mods_loaded(function()
        core.after(1, build)
    end)
end
