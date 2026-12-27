local storage = core.get_mod_storage()
local old = "m_a:old_node" -- local assignment

core.register_alias("m_a:old_item", "m_a:new_item")

core.register_craft({
	output = "m_a:new_item",
	recipe = { { "m_a:old_node", "m_a:old_tool" } },
})

core.register_ore({
	ore = "m_a:old_node",
	wherein = "m_a:stone",
})

core.register_lbm({
	name = "m_a:fix",
	nodenames = { "m_a:old_tool" },
	action = function(pos) end,
})

core.register_abm({
	nodenames = { "m_a:old_node" },
	action = function(pos) end,
})

core.register_entity("m_a:old_item", {})
game_api.register_machine(
	"m_a:old_tool",
	{}
)

local function f(pos, node)
	if node.name == "m_a:old_node" then
		storage:set_string("m_a:old_item", "x")
		storage:get_int("m_a:old_item")
		local def = core.registered_nodes["m_a:old_node"]
		local g = { ["m_a:old_tool"] = "x" }
		meta:set_string("item", "m_a:old_tool")
		core.set_node(pos, { name = "m_a:old_node_extra" })
	end
end

core.register_node("m_a:old_tool", {
	groups = {
		cracky = 1,
		["m_a:old_node"] = 1,
	},
	drop = "m_a:old_item",
})

-- see m_a:old_node for details
--[[
block m_a:old_item
]]
local x = [[
-- not a comment m_a:old_item
]]
local fs = "item_image[0,0;1,1;m_a:old_item]"
local rec = "group:m_a:old_node"
local after = 1 -- m_a:old_tool

local ignored_here = "m_a:ign_me"
