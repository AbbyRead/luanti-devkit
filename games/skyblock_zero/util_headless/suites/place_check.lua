-- Suite place_check: load a place_seed world and report what it holds now:
-- every entity (name, position, staticdata), the chest stacks and the nodes.
return function(ctx)
    local data = ctx.data("place")
    local keys = { "emerging", "attractor", "repulsor", "orphan", "screen", "drawer", "chest", "drop" }
    local function report()
        local entities = {}
        for _, ent in pairs(core.luaentities) do
            local obj = ent.object
            if obj:get_pos() then
                local p = vector.round(obj:get_pos())
                local e = { name = ent.name, pos = ("%d,%d,%d"):format(p.x, p.y, p.z) }
                if ent.name == "__builtin:item" then
                    e.data = ent.itemstring
                elseif ent.get_staticdata then
                    e.data = ent:get_staticdata()
                end
                entities[#entities + 1] = e
            end
        end
        local stacks = {}
        for listname, list in pairs(core.get_meta(data.chest):get_inventory():get_lists()) do
            for i, stack in ipairs(list) do
                if not stack:is_empty() then
                    stacks[#stacks + 1] = { list = listname, slot = i, name = stack:get_name(),
                        count = stack:get_count(), meta = stack:get_meta():get_string("description") }
                end
            end
        end
        local nodes = {}
        for _, k in ipairs(keys) do nodes[k] = core.get_node(data[k]).name end
        ctx.finish(true, { entities = entities, stacks = stacks, nodes = nodes })
    end
    data.load(function()
        core.after(tonumber(core.settings:get("devkit_place_settle")) or 3, report)
    end)
    return "async"
end
