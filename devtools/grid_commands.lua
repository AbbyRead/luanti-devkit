-- /node_grid and /node_grid_clear. Placement lives in ../node_grid.lua; this
-- file only talks to the player.
--
-- Engine API (`core.*`) only. Load with
--   assert(loadfile(path))(grid, opts)
-- opts.modname prefixes registered names (default: the current mod);
-- opts.command registers chat commands (default: core.register_chatcommand).

local grid, opts = ...
assert(grid and grid.plan, "grid_commands.lua needs the node_grid module")
opts = opts or {}
local register_command = opts.command or core.register_chatcommand

local S = core.get_translator(opts.modname or core.get_current_modname())

local LOG_FILE = "/node_grid_errors.log"
local CHAT_ERROR_LIMIT = 15
local CHAT_MSG_LIMIT = 200

local function say(name, msg)
    core.chat_send_player(name, "[node_grid] " .. msg)
end

---@param err any
---@return string
local function short(err)
    return (tostring(err):match("^[^\n]*"):sub(1, CHAT_MSG_LIMIT))
end

---@param list {name: string, err: string}[]
---@param header string
---@return string
local function format_errors(list, header)
    local out = { header }
    for _, e in ipairs(list) do
        out[#out + 1] = e.name .. ": " .. e.err
    end
    return table.concat(out, "\n")
end

---@param name string
---@param list {name: string, err: string}[]
---@param what string
local function report_errors(name, list, what)
    if #list == 0 then return end
    say(name, #list .. " " .. what .. " error(s):")
    for i = 1, math.min(#list, CHAT_ERROR_LIMIT) do
        say(name, "  " .. list[i].name .. ": " .. short(list[i].err))
    end
    if #list > CHAT_ERROR_LIMIT then
        say(name, "  ... and " .. (#list - CHAT_ERROR_LIMIT) .. " more, see " .. LOG_FILE)
    end
end

---@param player string
---@return table hooks
local function place_hooks(player)
    return {
        on_event = function(kind, r, pct)
            if kind == "ready" then
                say(player, "Area ready, placing " .. r.total .. " nodes...")
            elseif kind == "progress" then
                say(player, ("Placing... %d%% (%d/%d)"):format(pct, r.next - 1, r.total))
            elseif kind == "emerge_timeout" then
                say(player, "Emerge timed out, placing anyway.")
            end
        end,
        on_done = function(res)
            if not res.ok then return say(player, "Failed: " .. short(res.reason)) end
            local header = (
                "node_grid %s filter=%q spacing=%d placed=%d/%d occupied=%d on_construct_errors=%d"
            ):format(
                os.date("%Y-%m-%d %H:%M:%S"),
                res.filter,
                res.spacing,
                res.placed,
                res.total,
                res.occupied,
                #res.errors
            )
            core.safe_file_write(core.get_worldpath() .. LOG_FILE, format_errors(res.errors, header) .. "\n")

            say(
                player,
                ("Done: placed %d of %d nodes (occupied/unloaded spots skipped: %d, on_construct errors: %d)."):format(
                    res.placed,
                    res.total,
                    res.occupied,
                    #res.errors
                )
            )
            report_errors(player, res.errors, "on_construct")
            if res.lift and res.lift > 0 then
                say(player, ("Raised %d nodes to clear terrain."):format(res.lift))
            end
            say(player, "Log: <world>" .. LOG_FILE .. ". Remove everything with /node_grid_clear.")
        end,
    }
end

---Return the node the player's feet are in.
local function feet_node(player)
    local p = player:get_pos()
    -- Feet rest on a node boundary; the nudge absorbs float error there.
    return vector.new(math.floor(p.x + 0.5), math.floor(p.y + 0.51), math.floor(p.z + 0.5))
end

---@param p table plan
---@return string
local function describe(p)
    local lay = p.layout
    if p.layout_name == "diagonal" then
        return ("diagonal plane, %d columns x %d rows"):format(lay.width, lay.rows)
    elseif p.layout_name == "spiral" then
        return ("spiral of %d rings around The Core"):format(lay.rings)
    end
    return ("%d chains of up to %d"):format(lay.chains, lay.len)
end

register_command("node_grid", {
    description = S(
        "Place every player-accessible node in a layout: diagonal (default, a sloped plane ahead of you), "
            .. "spiral (around The Core) or chains. Filter is a modname or name substring; a trailing number "
            .. "sets the spacing (1-8). Undo with /node_grid_clear. Debugging only."
    ),
    params = "[layout=NAME] [filter] [spacing]",
    privs = { server = true },
    func = function(name, param)
        local parsed = grid.parse_param(param)
        if not parsed.ok then return false, parsed.reason end

        local player = core.get_player_by_name(name)
        if not player then return false, "This command needs an online player." end

        local params = { layout_name = parsed.layout_name, filter = parsed.filter, spacing = parsed.spacing }
        if parsed.layout_name == "diagonal" then
            local dir = player:get_look_dir()
            params.feet = feet_node(player)
            params.facing = { x = dir.x < 0 and -1 or 1, z = dir.z < 0 and -1 or 1 }
        elseif parsed.layout_name == "chains" then
            params.center = player:get_pos()
        end
        -- The spiral keeps the default center: The Core, at 0,0,0.

        local plan = grid.plan(params)
        if not plan.ok then return false, plan.reason end

        local msg = ("[node_grid] %d nodes (%d unplaceable skipped), %s, from %s. Loading area..."):format(
            #plan.names,
            plan.unplaceable,
            describe(plan),
            vector.to_string(plan.origin)
        )
        local started = grid.start(plan, place_hooks(name))
        if not started.ok then return false, started.reason end
        return true, msg
    end,
})

register_command("node_grid_clear", {
    description = S("Remove the nodes placed by /node_grid (cancels a running placement). Debugging only."),
    privs = { server = true },
    func = function(name)
        local started = grid.clear({
            on_done = function(res)
                if not res.ok then return say(name, "Clear failed: " .. short(res.reason)) end
                say(
                    name,
                    ("Cleared %d nodes (unloaded spots skipped: %d, on_destruct errors: %d)."):format(
                        res.removed,
                        res.unloaded,
                        #res.errors
                    )
                )
                report_errors(name, res.errors, "on_destruct")
            end,
        })
        if not started.ok then return false, started.reason end
        return true, "[node_grid] Clearing " .. started.positions .. " positions..."
    end,
})

return grid
