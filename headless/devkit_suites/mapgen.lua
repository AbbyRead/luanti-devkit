-- Suite mapgen: generate sample areas and summarize the terrain and biomes. Args: samples=N spacing=N.
return function(ctx)
    local samples, spacing = 9, 1500
    for _, word in ipairs(ctx.args) do
        local key, value = word:match("^(%a+)=(%d+)$")
        if key == "samples" then
            samples = tonumber(value)
        elseif key == "spacing" then
            spacing = tonumber(value)
        else
            ctx.fail("unknown argument: " .. word)
            return false
        end
    end

    -- Sample points on a square spiral around the origin.
    local points, x, z, dx, dz = {}, 0, 0, 1, 0
    local leg, done, turns = 1, 0, 0
    while #points < math.max(1, samples) do
        points[#points + 1] = { x = x * spacing, z = z * spacing }
        x, z, done = x + dx, z + dz, done + 1
        if done == leg then
            done, turns, dx, dz = 0, turns + 1, -dz, dx
            if turns % 2 == 0 then leg = leg + 1 end
        end
    end

    local nodes, biomes, areas = {}, {}, {}
    local total, solid = 0, 0

    local function summarize(p1, p2)
        local vm = core.get_voxel_manip()
        local e1, e2 = vm:read_from_map(p1, p2)
        local data = vm:get_data()
        local area = VoxelArea:new({ MinEdge = e1, MaxEdge = e2 })
        local filled = 0
        for i in area:iterp(p1, p2) do
            local name = core.get_name_from_content_id(data[i])
            nodes[name] = (nodes[name] or 0) + 1
            total = total + 1
            if name ~= "air" and name ~= "ignore" then filled = filled + 1 end
        end
        solid = solid + filled
        local here = {}
        for bx = p1.x, p2.x, 16 do
            for bz = p1.z, p2.z, 16 do
                local found = core.get_biome_data({ x = bx, y = 8, z = bz })
                local name = found and core.get_biome_name(found.biome)
                if name then
                    biomes[name] = (biomes[name] or 0) + 1
                    here[name] = true
                end
            end
        end
        local names = {}
        for name in pairs(here) do
            names[#names + 1] = name
        end
        table.sort(names)
        areas[#areas + 1] = { x = p1.x, z = p1.z, solid = filled, biomes = names }
    end

    local function size(t)
        local n = 0
        for _ in pairs(t) do
            n = n + 1
        end
        return n
    end

    local function report()
        local errors = {}
        for _, line in ipairs(ctx.read_log()) do
            if line:find("ERROR[", 1, true) and #errors < 50 then errors[#errors + 1] = line end
        end
        local checks = {
            all_areas = #areas == #points,
            terrain = solid > 0,
            no_ignore = not nodes.ignore,
            no_log_errors = #errors == 0,
        }
        ctx.finish(checks.all_areas and checks.terrain and checks.no_ignore and checks.no_log_errors, {
            checks = checks,
            mapgen = core.get_mapgen_setting("mg_name"),
            seed = core.get_mapgen_setting("seed"),
            registered = {
                biomes = size(core.registered_biomes),
                decorations = size(core.registered_decorations),
                ores = size(core.registered_ores),
            },
            seen = { biomes = size(biomes), nodes = size(nodes) },
            solid_fraction = total > 0 and solid / total or 0,
            areas = areas,
            biomes = biomes,
            nodes = nodes,
            errors = errors,
        })
    end

    local index = 0
    local function next_area()
        index = index + 1
        local at = points[index]
        if not at then return report() end
        local p1 = vector.new(at.x, -32, at.z)
        local p2 = vector.new(at.x + 79, 47, at.z + 79)
        core.emerge_area(p1, p2, function(_, _, remaining)
            if remaining ~= 0 then return end
            -- Read on the next step, after mods' on_generated callbacks ran.
            core.after(0, function()
                local ok, err = pcall(summarize, p1, p2)
                if not ok then ctx.fail(err) end
                next_area()
            end)
        end)
    end
    next_area()
    return "async"
end
