-- Suite world_reopen: reopen a world made by suite world_grid (same ref) and
-- count the placed nodes that persisted. Reads world_grid_nodes.txt and
-- world_grid_summary.json from the world, cross-checks the position count
-- through the injected devkit, emerges the area, then writes
-- world_reopen_summary.json (results.summary). Changed or missing nodes are
-- data, not failures. No game functions or chat commands: runs on any ref.
-- needs: world-file world_grid_summary.json; run: devkit run --keep-world DIR {ref} world_grid

local summary_lib = dofile(core.get_modpath("migrate_selftest") .. "/world_summary.lua")
local EMERGE_TIMEOUT = 30

---Return the whole text of a world file, or nil.
local function read_world_file(ctx, name)
    local f = io.open(ctx.worldpath .. "/" .. name, "r")
    if not f then return nil end
    local text = f:read("*a")
    f:close()
    return text
end

---Return the min and max corners of the expected nodes.
local function bounds(nodes)
    local lo = vector.new(nodes[1].x, nodes[1].y, nodes[1].z)
    local hi = vector.copy(lo)
    for _, n in ipairs(nodes) do
        lo = vector.new(math.min(lo.x, n.x), math.min(lo.y, n.y), math.min(lo.z, n.z))
        hi = vector.new(math.max(hi.x, n.x), math.max(hi.y, n.y), math.max(hi.z, n.z))
    end
    return lo, hi
end

return function(ctx)
    local grid = ctx.devkit()
    if grid.ok == false then
        ctx.fail("devkit: " .. tostring(grid.reason))
        return false, {}
    end
    local saved = grid.positions()
    if not saved.ok then
        ctx.fail("devkit: positions: " .. tostring(saved.reason))
        return false, {}
    end
    local text = read_world_file(ctx, "world_grid_nodes.txt")
    local made = text and core.parse_json(read_world_file(ctx, "world_grid_summary.json") or "")
    if not text or type(made) ~= "table" then
        ctx.fail("missing data: world_grid_nodes.txt or world_grid_summary.json (not a world_grid world)")
        return false, {}
    end
    local nodes = summary_lib.parse_nodes(text)
    if #nodes == 0 then
        ctx.fail("missing data: no nodes listed in world_grid_nodes.txt")
        return false, {}
    end

    local state = { done = false, failed = false, timed_out = false }
    local function report()
        if state.done then return end
        state.done = true
        local found = {}
        for i, n in ipairs(nodes) do
            found[i] = core.get_node(vector.new(n.x, n.y, n.z)).name
        end
        local r = summary_lib.reopen_report(nodes, found)
        r.format = summary_lib.FORMAT
        r.positions_file_count = #saved.positions
        r.grid_placed = made.placed
        r.engine = core.get_version().string
        r.emerge_failed = state.failed
        r.emerge_timed_out = state.timed_out
        core.safe_file_write(ctx.worldpath .. "/world_reopen_summary.json", core.write_json(r, true))
        local why = summary_lib.reopen_failure(r)
        if why then ctx.fail("devkit: " .. why) end
        ctx.finish(why == nil, { summary = r, meta = { devkit_version = grid.DEVKIT_VERSION } })
    end

    local lo, hi = bounds(nodes)
    core.emerge_area(lo, hi, function(_, action, remaining)
        if action == core.EMERGE_ERRORED or action == core.EMERGE_CANCELLED then state.failed = true end
        if remaining == 0 then report() end
    end)
    core.after(EMERGE_TIMEOUT, function()
        if not state.done then
            state.timed_out = true
            report()
        end
    end)
    return "async"
end
