-- Skyblock Zero data for the load suite.
return {
    -- Entities whose activations and state are recorded (name substrings).
    watch = { "asteroid", "meteor", "attract", "repuls", "drawer", "pipeworks",
        "smartshop", "screen", "sign", "visual", "node_visual" },
    -- Moving entities: forceload a wider area around them.
    movers = { "meteor", "asteroid" },
    -- Nodes and entities for every-load LBMs (screen_respawn, update_block_list,
    -- load_shop, restore_attractors_repulsors).
    seed_nodes = {
        { name = "sbz_luacontroller_devices:screen" },
        { group = "sign" },
        { group = "smartshop" },
    },
    -- A legacy meteorite with unreadable staticdata has to stay, inert.
    seed_entities = { { name = "sbz_meteorites:meteorite", data = "garbage" } },
    recipes = function()
        local api = rawget(_G, "sbz_api")
        local out = {}
        for i, craft in ipairs(api and api.recipe and api.recipe.registered_crafts or {}) do
            local inputs, outputs = {}, {}
            for _, item in ipairs(craft.items or {}) do
                inputs[#inputs + 1] = ItemStack(item):get_name()
            end
            for _, stack in ipairs(craft.output or {}) do
                outputs[#outputs + 1] = stack:get_name()
            end
            out[#out + 1] = { id = tostring(craft.type) .. "#" .. i, kind = "sbz", inputs = inputs, outputs = outputs }
        end
        return out
    end,
}
