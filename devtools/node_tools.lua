-- Node tools: /node_remover gives a tool that removes the pointed node, and
-- /place_node puts a node a given distance along the view, so nothing has to be
-- there to place it against.
--
-- Engine API (`core.*`) only. Load with
--   assert(loadfile(path))(opts)
-- opts.modname prefixes registered names (default: the current mod);
-- opts.command registers chat commands (default: core.register_chatcommand).

local opts = ... or {}
local MODNAME = opts.modname or core.get_current_modname()
local register_command = opts.command or core.register_chatcommand

local S = core.get_translator(MODNAME)

local M = {}

local TOOL = MODNAME .. ":node_remover"
local TOOL_RANGE = 32
local MAX_DISTANCE = 200
local DEFAULT_EYE_HEIGHT = 1.625

---Return the node position `distance` nodes from `eye` along the unit vector `dir`.
---@param eye vector
---@param dir vector
---@param distance number
---@return vector
function M.target_pos(eye, dir, distance)
    return vector.round(vector.add(eye, vector.multiply(dir, distance)))
end

---Split "<node> <distance>".
---@param param string
---@return string? name
---@return integer? distance
function M.parse_param(param)
    local name, text = param:match("^%s*(%S+)%s+(%d+)%s*$")
    local distance = tonumber(text)
    if not name or not distance or distance < 1 or distance > MAX_DISTANCE then return end
    return name, distance --[[@as integer]]
end

---Return the camera position; third-person view cannot be seen by the server.
---@param player PlayerRef
---@return vector
local function eye_pos(player)
    local eye = player:get_pos()
    eye.y = eye.y + (player:get_properties().eye_height or DEFAULT_EYE_HEIGHT)
    -- The offset is in tenths of a node and turns with the player.
    local offset = vector.divide(player:get_eye_offset(), 10)
    return vector.add(eye, vector.rotate_around_axis(offset, vector.new(0, 1, 0), player:get_look_horizontal()))
end

---@param err any
---@return string
local function short(err)
    return (tostring(err):match("^[^\n]*"))
end

---Remove the node at `pos`, running its destructors.
---@param pos vector
---@param player_name string
local function remove_node(pos, player_name)
    local node = core.get_node_or_nil(pos)
    if not node or node.name == "air" then return end
    if core.is_protected(pos, player_name) then
        core.record_protection_violation(pos, player_name)
        return
    end
    local ok, err = pcall(core.remove_node, pos)
    if not ok then
        -- A broken destructor must not leave the node stuck.
        core.swap_node(pos, { name = "air" })
        core.log("warning", "[" .. MODNAME .. "] node remover: " .. node.name .. ": " .. tostring(err))
        core.chat_send_player(player_name, S("Removed @1, but its destructor failed: @2", node.name, short(err)))
    end
end

core.register_tool(TOOL, {
    description = S("Node Remover"),
    inventory_image = "[fill:16x16:#701818^[fill:12x2:2,7:#ffffff",
    range = TOOL_RANGE,
    liquids_pointable = true,
    groups = { not_in_creative_inventory = 1 },
    on_use = function(_, user, pointed)
        if not user or not user:is_player() or pointed.type ~= "node" then return end
        local name = user:get_player_name()
        -- The tool can change hands, so check again.
        if not core.check_player_privs(name, { server = true }) then return end
        remove_node(pointed.under, name)
    end,
})

register_command("node_remover", {
    description = S("Give the node remover tool: click a node to delete it. Debugging only."),
    privs = { server = true },
    func = function(name)
        local player = core.get_player_by_name(name)
        if not player then return false, S("Player not found.") end
        if not player:get_inventory():add_item("main", TOOL):is_empty() then
            return false, S("Your inventory is full.")
        end
        return true, S("Gave you the node remover.")
    end,
})

---Place `node_name` at `pos` as a player would, without needing a neighbor.
---@param pos vector
---@param node_name string
---@param player PlayerRef
---@return boolean ok
---@return string message
local function place_at(pos, node_name, player)
    local name = player:get_player_name()
    local where = core.pos_to_string(pos)
    local old = core.get_node_or_nil(pos)
    if not old then return false, S("The area at @1 is not loaded.", where) end
    local old_def = core.registered_nodes[old.name]
    if not (old_def and old_def.buildable_to) then
        return false, S("@1 is occupied by @2.", where, old.name)
    end
    if core.is_protected(pos, name) then
        core.record_protection_violation(pos, name)
        return false, S("@1 is protected.", where)
    end

    if core.get_item_group(node_name, "attached_node") ~= 0 then
        -- The engine refuses these without support, so skip its placement checks.
        core.set_node(pos, { name = node_name })
        return true, S("Placed @1 at @2; it may drop when a neighbor changes.", node_name, where)
    end
    local def = core.registered_nodes[node_name]
    -- Wallmounted nodes have no face to mount on: use the floor orientation.
    local param2 = (def.paramtype2 == "wallmounted" or def.paramtype2 == "colorwallmounted") and 1 or nil
    -- Pointing into the target itself places there, with the usual callbacks.
    local pointed = { type = "node", under = pos, above = pos }
    local _, placed = core.item_place_node(ItemStack(node_name), player, pointed, param2)
    if not placed then return false, S("Could not place @1 at @2.", node_name, where) end
    return true, S("Placed @1 at @2.", node_name, where)
end

---@param pos vector
---@param node_name string
---@param player PlayerRef
---@return boolean ok
---@return string message
local function place_safely(pos, node_name, player)
    local ran, ok, message = pcall(place_at, pos, node_name, player)
    if ran then return ok, message end
    core.log("warning", "[" .. MODNAME .. "] place_node: " .. node_name .. ": " .. tostring(ok))
    return false, S("Placing @1 raised an error: @2", node_name, short(ok))
end

register_command("place_node", {
    params = "<node> <distance>",
    description = S("Place a node that many nodes away, where you are looking. Debugging only."),
    privs = { server = true },
    func = function(name, param)
        local player = core.get_player_by_name(name)
        if not player then return false, S("Player not found.") end
        local wanted, distance = M.parse_param(param)
        if not wanted or not distance then
            return false, S("Usage: /place_node <node> <distance 1-@1>", MAX_DISTANCE)
        end
        local node_name = core.registered_aliases[wanted] or wanted
        if not core.registered_nodes[node_name] or node_name == "ignore" then
            return false, S("Unknown node: @1", wanted)
        end

        local pos = M.target_pos(eye_pos(player), player:get_look_dir(), distance)
        core.load_area(pos)
        if core.get_node_or_nil(pos) then return place_safely(pos, node_name, player) end

        -- Never generated: make the block first, then report in chat.
        core.emerge_area(pos, pos, function(_, _, remaining)
            if remaining > 0 then return end
            local current = core.get_player_by_name(name)
            if not current then return end
            local _, message = place_safely(pos, node_name, current)
            core.chat_send_player(name, message)
        end)
        return true, S("Loading the area at @1...", core.pos_to_string(pos))
    end,
})

return M
