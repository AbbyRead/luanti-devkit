-- Suite world_grid: fill a fresh singlenode world with every accessible node.
-- Emerges the area, places the nodes in batches with the on_construct pass
-- (injected node_grid.lua, via ctx.devkit), lets timers/ABMs/LBMs run for
-- `settle` seconds, then writes a per-tag summary: selftest_world_grid.json
-- (results.summary), world_grid_summary.json and world_grid_nodes.txt (for
-- suite world_reopen). Args: settle=SECONDS (0..30, default 2),
-- scope=accessible|all, filter=SUBSTRING (node names containing it; [%w_:] only),
-- layout=diagonal|spiral|chains (default diagonal, see node_grid.lua),
-- center=X,Y,Z (default 0,0,0) or origin=X,Y,Z (minimum corner).
-- No game functions or chat commands: runs on any ref.

local summary_lib = dofile(core.get_modpath("migrate_selftest") .. "/world_summary.lua")

---Return the node-name list of the dump module, or nil without one.
local function adapter_names(ctx, seen)
    local registry = ctx.dump_lib()
    if not registry or type(registry.accessible_nodes) ~= "function" then return nil end
    return function()
        local names, extra_error = registry.accessible_nodes()
        seen.dump_extra_error = extra_error
        return names
    end
end

---Return every registered node name (scope=all); the grid keeps the placeable ones.
local function registered_names()
    local names = {}
    for name in pairs(core.registered_nodes) do
        names[#names + 1] = name
    end
    table.sort(names)
    return function() return names end
end

---List planned names whose node is gone or changed; `early` marks those already
---gone when `seen_early` (a name set by index) was taken, i.e. before the settle wait.
local function find_vanished(p, seen_early)
    local gone = {}
    for i, name in ipairs(p.names) do
        local pos = p.positions[i]
        local now = pos and core.get_node(pos).name
        if now and now ~= name and now ~= "ignore" then
            gone[#gone + 1] = { name = name, to = now, early = seen_early and seen_early[i] == true or false }
        end
    end
    return gone
end

---Return {[i] = true} for planned nodes that are not in place right now.
local function gone_set(p)
    local set = {}
    for i, name in ipairs(p.names) do
        local pos = p.positions[i]
        local now = pos and core.get_node(pos).name
        if now and now ~= name and now ~= "ignore" then set[i] = true end
    end
    return set
end

---Return {[i] = true} for planned nodes that hold meta fields or inventory items.
local function meta_set(p)
    local set = {}
    for i = 1, #p.names do
        local pos = p.positions[i]
        if pos then
            local t = core.get_meta(pos):to_table()
            local has = next(t.fields or {}) ~= nil
            for _, list in pairs(t.inventory or {}) do
                for _, stack in ipairs(list) do
                    if tostring(stack) ~= "" then has = true end
                end
            end
            set[i] = has
        end
    end
    return set
end

---Return the "x y z name" rows of the planned nodes, for suite world_reopen.
local function node_rows(p)
    local rows = {}
    for i, name in ipairs(p.names) do
        local pos = p.positions[i]
        if pos then rows[#rows + 1] = { x = pos.x, y = pos.y, z = pos.z, name = name } end
    end
    return rows
end

return function(ctx)
    local args, args_err = summary_lib.parse_args(ctx.args)
    if not args then
        ctx.fail("devkit: bad args: " .. tostring(args_err))
        return false, {}
    end
    local seen = {}
    local picker = args.scope == "all" and registered_names() or adapter_names(ctx, seen)
    local grid = ctx.devkit({ accessible_nodes = picker })
    if grid.ok == false then
        ctx.fail("devkit: " .. tostring(grid.reason))
        return false, {}
    end

    local picked = grid.accessible_nodes()
    if not picked.ok then
        ctx.fail("devkit: accessible_nodes: " .. tostring(picked.reason))
        return false, {}
    end
    local is_placeable = function(name, def)
        local res = grid.placeable(name, def)
        return res.ok and res.placeable == true
    end
    local _, skipped = summary_lib.split(picked.names, core.registered_nodes, is_placeable)

    local params = { layout_name = args.layout, filter = args.filter }
    for _, key in ipairs({ "center", "origin" }) do
        if args[key] then
            local parsed = grid.parse_pos(args[key])
            if not parsed.ok then
                ctx.fail("devkit: bad args: " .. parsed.reason)
                return false, {}
            end
            params[key] = parsed.pos
        end
    end
    local p = grid.plan(params)
    if not p.ok then
        ctx.fail("devkit: plan: " .. tostring(p.reason))
        return false, {}
    end

    local started = grid.start(p, {
        on_done = function(res)
            if not res.ok then
                ctx.fail("devkit: " .. tostring(res.reason))
                return ctx.finish(false, {})
            end
            local log_mark = #ctx.read_log()
            local meta_before = meta_set(p)
            local early = gone_set(p)
            core.after(args.settle, function()
                local late_count, late_first = summary_lib.error_lines(ctx.read_log(), log_mark)
                local s = summary_lib.build({
                    accessible = #picked.names,
                    skipped = skipped,
                    placed = res.placed,
                    occupied = res.occupied,
                    errors = res.errors,
                    vanished = find_vanished(p, early),
                    settle = args.settle,
                    scope = args.scope,
                    layout = p.layout_name,
                    origin = core.pos_to_string(p.origin),
                    maxp = core.pos_to_string(p.maxp),
                    late_error_count = late_count,
                    late_errors = late_first,
                    late_meta = summary_lib.late_meta(p.names, meta_before, meta_set(p)),
                    devkit_version = res.meta and res.meta.devkit_version,
                    rule = res.meta and res.meta.accessibility_rule,
                    adapter_error = picked.meta and picked.meta.adapter_error,
                    dump_extra_error = seen.dump_extra_error,
                    emerge_failed = res.emerge_failed,
                    emerge_timed_out = res.emerge_timed_out,
                    engine = core.get_version().string,
                })
                core.safe_file_write(ctx.worldpath .. "/world_grid_summary.json", core.write_json(s, true))
                local rows = summary_lib.format_nodes(node_rows(p))
                core.safe_file_write(ctx.worldpath .. "/world_grid_nodes.txt", rows)
                local why = summary_lib.failure(s)
                if why then ctx.fail("devkit: " .. why) end
                ctx.finish(why == nil, { summary = s })
            end)
        end,
    })
    if not started.ok then
        ctx.fail("devkit: start: " .. tostring(started.reason))
        return false, {}
    end
    return "async"
end
