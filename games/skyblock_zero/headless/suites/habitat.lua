-- Suite habitat: build sealed rooms with set_node, run the assembly function
-- the habitat regulator calls (sbz_api.assemble_habitat) and record per wall
-- type whether the room seals. Runs unchanged on release tags and HEAD.
-- Also records a per-node conduct table (the rule of each version) so the
-- removal of the habitat_conducts group can be compared node by node.
-- Output: results.* in selftest_habitat.json; rendered by habitat_report.py.

-- Rooms: 5x5x5 shell, 3x3x3 interior, regulator in the center. The tested wall
-- replaces the whole top face. Leak room runs last: its flood records
-- boundary nodes in HEAD's persistent search tree.
local STEP = 12
local BASE = vector.new(0, 10, 0)

local function pick_walls()
    local plain = "sbz_resources:matter_blob"
    return {
        { id = "plain", node = plain, expect = true },
        { id = "stairs", node = "sbz_resources:matter_blob_stair", expect = false },
        { id = "slab", node = "sbz_resources:matter_blob_slab", expect = false },
        { id = "tube", node = "pipeworks:tube_1", expect = false },
        { id = "airlock", node = "sbz_bio:airlock", expect = true },
        { id = "leak", node = plain, expect = false, leak = true },
    }
end

local function in_shell(d, v)
    return math.abs(v.x) == d or math.abs(v.y) == d or math.abs(v.z) == d
end

local function build_room(center, wall_node, plain, leak)
    for x = -2, 2 do
        for y = -2, 2 do
            for z = -2, 2 do
                local v = vector.new(x, y, z)
                local name = "air"
                if in_shell(2, v) then
                    name = (y == 2) and wall_node or plain
                end
                core.set_node(vector.add(center, v), { name = name })
            end
        end
    end
    if leak then core.set_node(vector.add(center, vector.new(2, 0, 0)), { name = "air" }) end
    core.set_node(center, { name = "sbz_bio:habitat_regulator" })
end

-- Conduct rule as each version codes it (start position excluded).
local function conduct_rule(name, def)
    local IG = core.get_item_group
    local base = name == "air" or def.walkable == false or def.collision_box ~= nil or def.node_box ~= nil
    if rawget(sbz_api, "assemble_habitat_tree") then
        return (base or IG(name, "habitat_conducts") > 0) and IG(name, "habitat_solid") <= 0
    end
    return (base or IG(name, "habitat_conducts") > 0) and name ~= "sbz_bio:airlock"
end

local function conduct_table()
    local out = {}
    for name, def in pairs(core.registered_nodes) do
        out[name] = {
            g = core.get_item_group(name, "habitat_conducts"),
            s = core.get_item_group(name, "habitat_solid"),
            c = conduct_rule(name, def),
        }
    end
    return out
end

return function(ctx)
    local results = { rooms = {}, checks = {} }
    if type(sbz_api) ~= "table" or type(sbz_api.assemble_habitat) ~= "function" then
        ctx.fail("sbz_api.assemble_habitat missing")
        return false, results
    end
    results.engine_variant = rawget(sbz_api, "assemble_habitat_tree") and "tree" or "flood"
    local walls = pick_walls()
    local minp = vector.add(BASE, vector.new(-24, -24, -24))
    local maxp = vector.add(BASE, vector.new(#walls * STEP + 24, 24, 24))

    local function run()
        local ok = true
        for i, w in ipairs(walls) do
            local room = { id = w.id, node = w.node, expect_sealed = w.expect }
            results.rooms[#results.rooms + 1] = room
            if not w.node or not rawget(core.registered_nodes, w.node) then
                room.error = "wall node not registered"
                ok = false
            else
                local center = vector.add(BASE, vector.new((i - 1) * STEP, 0, 0))
                build_room(center, w.node, "sbz_resources:matter_blob", w.leak)
                local good, res = pcall(sbz_api.assemble_habitat, center)
                if not good then
                    room.error = tostring(res):sub(1, 300)
                    ok = false
                else
                    room.sealed = res ~= nil
                    if res then room.size, room.storage = res.size, res.storage end
                    room.as_expected = room.sealed == w.expect
                end
            end
        end
        -- Controls: plain room sealed, leak room not.
        local by_id = {}
        for _, r in ipairs(results.rooms) do
            by_id[r.id] = r
        end
        results.checks.plain_seals = by_id.plain ~= nil and by_id.plain.sealed == true
        results.checks.leak_leaks = by_id.leak ~= nil and by_id.leak.sealed == false
        results.checks.no_errors = ok
        results.conduct = conduct_table()
        for _, pass in pairs(results.checks) do
            ok = ok and pass
        end
        ctx.finish(ok, results)
    end

    local done = false
    local function go()
        if done then return end
        done = true
        run()
    end
    core.emerge_area(minp, maxp, function(_, _, remaining)
        if remaining == 0 then go() end
    end)
    core.after(30, go)
    return "async"
end
