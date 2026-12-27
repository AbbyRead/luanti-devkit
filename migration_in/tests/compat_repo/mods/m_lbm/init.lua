local CONST_NAME = "m:const_lbm"

-- Converts a node; replaces it, so a second pass finds nothing.
core.register_lbm({
    name = "m:fix_state",
    nodenames = { "m:old_switch" },
    run_at_every_load = false,
    action = function(pos, node)
        core.swap_node(pos, { name = "m:switch_off", param2 = node.param2 })
    end,
})

core.register_lbm({
    name = "m:give_items",
    nodenames = { "group:giver" },
    run_at_every_load = true,
    action = function(pos)
        local inv = core.get_meta(pos):get_inventory()
        inv:add_item("main", "m:coin") -- stacks up on every load
    end,
})

core.register_lbm({
    name = "m:respawn_entity",
    nodenames = { "m:keep" },
    run_at_every_load = true,
    action = function(pos)
        for _, obj in ipairs(core.get_objects_inside_radius(pos, 0.5)) do
            if obj:get_luaentity() then return end
        end
        core.add_entity(pos, "m:thing")
    end,
})

core.register_lbm({
    name = CONST_NAME,
    nodenames = { "m:keep" },
    action = function() end, -- set_string("x", "y") in a comment must not count
})

local function reset_meta(pos)
    core.get_meta(pos):set_string("infotext", "")
end

core.register_lbm({
    name = "m:with_helper",
    nodenames = { "m:keep" },
    run_at_every_load = true,
    action = function(pos)
        reset_meta(pos)
    end,
})

core.register_lbm({
    name = "m:convert_v2",
    nodenames = { "m:legacy" },
    run_at_every_load = false,
    action = function(pos)
        core.remove_node(pos)
    end,
})

core.register_lbm({
    name = "m:fix_a2",
    nodenames = { "m:b", "m:c" },
    run_at_every_load = false,
    action = function(pos)
        core.set_node(pos, { name = "m:c" })
    end,
})

core.register_lbm({
    name = "m:fix_retired",
    nodenames = { "m:retired_node" },
    run_at_every_load = false,
    action = function(pos)
        core.set_node(pos, { name = "m:keep" })
    end,
})

core.register_lbm({
    name = "m:fix_ghost",
    nodenames = { "m:ghost" },
    run_at_every_load = true,
    action = function(pos)
        core.get_meta(pos):set_int("n", core.get_meta(pos):get_int("n") + 1)
    end,
})

-- Brand new node, no old blocks can hold it.
core.register_lbm({
    name = "m:fix_brand_new",
    nodenames = { "m:brand_new" },
    run_at_every_load = false,
    action = function(pos)
        core.get_meta(pos):set_string("a", "b")
    end,
})

for _, suffix in ipairs({ "a", "b" }) do
    core.register_lbm({
        name = "m:loop_" .. suffix,
        nodenames = { "m:keep" },
        action = function(pos)
            core.get_meta(pos):set_string("s", suffix)
        end,
    })
end
