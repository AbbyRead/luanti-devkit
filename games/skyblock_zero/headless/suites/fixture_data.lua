-- Skyblock Zero data for the fixture_build and fixture_verify suites.
return {
    -- Releases before the storinator only have the small machine inventories.
    storage = {
        "sbz_resources:storinator",
        "sbz_resources:advanced_matter_extractor",
        "sbz_resources:simple_matter_extractor",
    },
    -- A luacontroller reads "disks" as disk items: anything else there crashes
    -- the power ABM of releases that do not check.
    skip_lists = { "disks" },
    -- Entities that only persist with real staticdata. Ones that remove
    -- themselves on activation or set static_save = false stay recorded gaps.
    entity_setup = {
        ["sbz_meteorites:meteorite"] = {
            -- Far from the attractor nodes, which pull meteorites into the grid.
            at = { x = -30, y = 10, z = -30 },
            make = function() return "matter_blob" end,
            velocity = { x = 0, y = 0.5, z = 0 },
        },
        ["drawers:visual"] = {
            -- Keep a drawer node at its position, or on_activate removes it.
            make = function(pos)
                local drawer
                for name in pairs(core.registered_nodes) do
                    if core.get_item_group(name, "drawer") > 0 and (not drawer or name < drawer) then drawer = name end
                end
                if not drawer then return nil end
                core.swap_node(pos, { name = drawer })
                return core.serialize({
                    drawer_posx = pos.x, drawer_posy = pos.y, drawer_posz = pos.z,
                    texture = "blank.png", drawerType = 1, visualId = "",
                })
            end,
        },
    },
    known_drift = {
        -- meteorite_maker.lua swaps a machine with no power back to _off.
        ["sbz_meteorites:meteorite_maker_on"] = "sbz_meteorites:meteorite_maker_off",
        -- The switching station turns an unpowered controller off.
        ["sbz_logic:lua_controller_on"] = "sbz_logic:lua_controller_off",
    },
    entity_drift = {
        ["pipeworks:tubed_item"] = "re-injects the item on activation",
        ["voxelmodel:cat"] = "static_save = false: never persists",
    },
}
