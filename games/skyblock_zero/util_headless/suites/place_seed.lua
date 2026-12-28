-- Suite place_seed: run on an old tag. Place legacy entities and stacks with that
-- release's own registrations, then shut down so the world saves them.
-- A name the release does not register is left out and listed in `absent`.
return function(ctx)
    local data = ctx.data("place")
    local placed, absent = {}, {}

    local function has(kind, name)
        local ok = core["registered_" .. kind][name] ~= nil
        if not ok then absent[#absent + 1] = name end
        return ok
    end
    local function note(key, name) placed[key] = name end

    local function place()
        local METEOR = "sbz_meteorites:meteorite"
        if has("entities", METEOR) then
            for _, m in ipairs(data.meteorites) do
                -- Empty data would make a new meteorite; blank the type after spawning.
                local obj = core.add_entity(m.pos, METEOR, "matter_blob")
                local ent = obj and obj:get_luaentity()
                if ent then
                    ent.type = m.data
                    note("meteorite_" .. m.key, METEOR)
                end
            end
        end
        local EMERGING = "sbz_meteorites:emerging_meteorite"
        if has("entities", EMERGING) then
            local origin = data.emerging
            core.add_entity(origin, EMERGING, core.serialize({ origin = origin, type = "matter_blob" }))
            note("emerging", EMERGING)
        end
        for key, node in pairs({ attractor = "sbz_meteorites:gravitational_attractor",
            repulsor = "sbz_meteorites:gravitational_repulsor",
            orphan = "sbz_meteorites:gravitational_attractor" }) do
            if has("nodes", node) then
                core.set_node(data[key], { name = node })
                note(key, node)
            end
        end
        local SCREEN = "sbz_logic_devices:matrix_screen"
        if has("entities", SCREEN .. "_entity") then
            core.set_node(data.screen, { name = SCREEN })
            note("screen", SCREEN)
        end
        if has("entities", "drawers:visual") then
            local names = {}
            for name in pairs(core.registered_nodes) do
                if core.get_item_group(name, "drawer") > 0 then names[#names + 1] = name end
            end
            table.sort(names)
            if names[1] then
                core.set_node(data.drawer, { name = names[1] })
                note("drawer", names[1])
            end
        end

        local tool
        for _, name in ipairs({ "stairs:leveled_tool", "sbz_stairs:leveled_tool" }) do
            if core.registered_items[name] then tool = name end
        end
        local CHEST = "sbz_resources:storinator"
        if tool and has("nodes", CHEST) then
            core.set_node(data.chest, { name = CHEST })
            local inv = core.get_meta(data.chest):get_inventory()
            local list = next(inv:get_lists())
            for i = 1, 3 do
                local stack = ItemStack(tool)
                stack:get_meta():set_string("description", data.tool_meta .. " " .. i)
                inv:set_stack(list, i, stack)
            end
            inv:set_stack(list, 4, ItemStack("sbz_resources:matter_blob 5"))
            note("chest", tool)
            core.set_node({ x = data.drop.x, y = data.drop.y - 1, z = data.drop.z },
                { name = "sbz_resources:matter_blob" })
            core.add_item(data.drop, ItemStack(tool))
            note("drop", tool)
        end
    end

    local function finish()
        -- Orphan: the node goes away just before the world is saved.
        if placed.orphan then core.swap_node(data.orphan, { name = "air" }) end
        local live = {}
        for _, ent in pairs(core.luaentities) do
            if ent.object:get_pos() then live[ent.name] = (live[ent.name] or 0) + 1 end
        end
        ctx.finish(true, { placed = placed, absent = absent, live = live })
    end

    data.load(function()
        place()
        core.after(tonumber(core.settings:get("devkit_place_settle")) or 3, finish)
    end)
    return "async"
end
