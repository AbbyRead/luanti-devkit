-- Suite census: record which placed nodes get inventories; arg `all` places every node.
--
-- Usage: devkit run REF census [all]    (`devkit run REF census -- all` is the same)
--
-- Nodes are placed in the node_grid layout, on_construct runs in pcall, and the
-- suite records which nodes end up with a meta inventory.
-- Default scope: every placeable player-accessible node, plus the other
-- registered nodes that have an on_construct (machine _on variants, internal
-- nodes), flagged accessible = false, because map LBMs match them too.
-- Scope `all`: every placeable registered node, with or without on_construct.
-- Never placed in either scope: air, ignore, flowing liquids and drawtypes the
-- node_grid cannot show. Any other argument fails the run.
-- Fails ("devkit: dump_extra: ...") when the adapter's dump_extra errored, but
-- still runs and writes results. results.meta: devkit_version, accessibility_rule,
-- scope ("default" or "all").
-- Output: results.* in selftest_census.json.
--
-- Uses the injected node_grid.lua (ctx.devkit) and the injected dump module:
-- no game functions or chat commands, so it runs on any ref.

local SETTLE_SECONDS = 3

-- The rule census uses: dump module's player_accessible (not node_grid's rules).
local ACCESSIBILITY_RULE = "dump: player_accessible (core rule + adapter dump_extra unlocks)"

-- allow_metadata_inventory_* is set on ~every node by a global wrapper, so it
-- says nothing about a node having an inventory and is left out.
local INV_CALLBACKS = {
    "on_metadata_inventory_put",
    "on_metadata_inventory_take",
    "on_metadata_inventory_move",
}

---Return "default" or "all" for the suite args, else nil and the reason.
local function parse_scope(args)
    if #args == 0 then return "default" end
    if #args == 1 and args[1] == "all" then return "all" end
    return nil, "census takes no argument or `all`, got: " .. table.concat(args, " ")
end

---Return {listname = size} for every list of the meta inventory at pos.
local function list_sizes(pos)
    local inv = core.get_meta(pos):get_inventory()
    local sizes = {}
    for listname in pairs(inv:get_lists()) do
        sizes[listname] = inv:get_size(listname)
    end
    return sizes
end

local function has_lists(sizes)
    for _, size in pairs(sizes) do
        if size > 0 then return true end
    end
    return false
end

local function sorted_keys(t)
    local keys = {}
    for k in pairs(t) do
        keys[#keys + 1] = k
    end
    table.sort(keys)
    return keys
end

---Return the callbacks of def that can hint at a lazily created inventory.
local function callback_names(def)
    local found = {}
    for _, cb in ipairs(INV_CALLBACKS) do
        if def[cb] then found[#found + 1] = cb end
    end
    if type(def.tube) == "table" and def.tube.return_input_invref then
        found[#found + 1] = "tube.return_input_invref"
    end
    return found
end

---Return true if the grid helper says the node can be placed.
local function can_place(grid, name, def)
    local res = grid.placeable(name, def)
    return res.ok and res.placeable == true
end

---Return {lbm_name = {matched node names}} for every registered LBM.
local function lbm_matches()
    local out = {}
    for _, lbm in ipairs(core.registered_lbms) do
        local matched = {}
        for _, pattern in ipairs(lbm.nodenames or {}) do
            local group = pattern:match("^group:(.+)$")
            if group then
                for name, def in pairs(core.registered_nodes) do
                    if (def.groups or {})[group] and (def.groups[group] or 0) > 0 then matched[name] = true end
                end
            elseif rawget(core.registered_nodes, pattern) then
                matched[pattern] = true
            end
        end
        out[lbm.name or "?"] = sorted_keys(matched)
    end
    return out
end

-- Groups worth reporting per node: `groups` in census_data.lua.
local report_groups = {}

local function marked_groups(def)
    local found = {}
    for _, group in ipairs(report_groups) do
        if (def.groups or {})[group] then found[#found + 1] = group end
    end
    return found[1] and found or nil
end

return function(ctx)
    local scope, args_err = parse_scope(ctx.args)
    if not scope then
        ctx.fail(args_err)
        return false, {}
    end
    report_groups = ctx.data("census").groups or {}
    local registry, lib_err = ctx.dump_lib()
    if not registry then
        ctx.fail("missing data: " .. tostring(lib_err))
        return false, {}
    end
    local grid = ctx.devkit()
    if grid.ok == false then
        ctx.fail("devkit: " .. tostring(grid.reason))
        return false, {}
    end

    local names, unplaceable = {}, 0
    local accessible = {}
    local picked, extra_error = registry.accessible_nodes()
    if extra_error then ctx.fail("devkit: dump_extra: " .. extra_error) end
    for _, name in ipairs(picked) do
        accessible[name] = true
        if can_place(grid, name, core.registered_nodes[name]) then
            names[#names + 1] = name
        else
            unplaceable = unplaceable + 1
        end
    end
    local n_accessible = #names
    -- pairs() skips alias fallbacks of registered_nodes; sort for a stable layout.
    local extra = {}
    for name, def in pairs(core.registered_nodes) do
        local wanted = scope == "all" or def.on_construct
        if not accessible[name] and wanted and can_place(grid, name, def) then extra[#extra + 1] = name end
    end
    table.sort(extra)
    for _, name in ipairs(extra) do
        names[#names + 1] = name
    end

    local spacing = 2
    local layout = grid.layout(#names, spacing)
    if not layout.ok then
        ctx.fail("devkit: layout failed: " .. tostring(layout.reason))
        return false, {}
    end
    local origin = vector.new(0, 1, 0)
    local maxp = vector.new(origin.x + layout.extent, origin.y + layout.len, origin.z + layout.extent)

    local function run()
        local entries = {} -- {name, pos, sizes, errors}
        local occupied = 0
        for i, name in ipairs(names) do
            local off = grid.offset(layout, spacing, i)
            if not off.ok then
                ctx.fail("devkit: offset failed: " .. tostring(off.reason))
                return ctx.finish(false, {})
            end
            local pos = vector.new(origin.x + off.dx, origin.y + off.dy, origin.z + off.dz)
            if core.get_node(pos).name ~= "air" then
                occupied = occupied + 1
            else
                -- swap_node skips on_construct; call it in pcall like /node_grid.
                core.swap_node(pos, { name = name })
                local entry = { name = name, pos = pos, accessible = accessible[name] == true }
                local construct = core.registered_nodes[name].on_construct
                entry.has_on_construct = construct ~= nil
                if construct then
                    local ok, err = pcall(construct, vector.copy(pos))
                    if not ok then entry.error = tostring(err):match("^[^\n]*"):sub(1, 300) end
                end
                local ok_meta, sizes = pcall(list_sizes, pos)
                entry.sizes = ok_meta and sizes or {}
                if not ok_meta then entry.error = (entry.error or "") .. " | meta: " .. tostring(sizes):sub(1, 200) end
                entries[#entries + 1] = entry
            end
        end

        -- Let timers and queued callbacks run, then look for late lists.
        core.after(SETTLE_SECONDS, function()
            local with_inv, late, errors, cb_only = {}, {}, {}, {}
            local swapped = {}
            local list_count = 0
            for _, entry in ipairs(entries) do
                local def = core.registered_nodes[entry.name]
                local final = core.get_node(entry.pos).name
                if final ~= entry.name and final ~= "ignore" then
                    swapped[#swapped + 1] = { name = entry.name, accessible = entry.accessible, to = final }
                end
                if entry.error then
                    errors[#errors + 1] = { name = entry.name, accessible = entry.accessible, error = entry.error }
                end

                local ok_meta, now = pcall(list_sizes, entry.pos)
                now = ok_meta and now or {}
                if has_lists(entry.sizes) then
                    list_count = list_count + 1
                    with_inv[#with_inv + 1] = {
                        name = entry.name,
                        accessible = entry.accessible,
                        callbacks = callback_names(def),
                        lists = entry.sizes,
                        groups = marked_groups(def),
                    }
                end
                if has_lists(now) then
                    local fresh = {}
                    for list, size in pairs(now) do
                        if entry.sizes[list] == nil and size > 0 then fresh[list] = size end
                    end
                    if next(fresh) then
                        late[#late + 1] = { name = entry.name, accessible = entry.accessible, lists = fresh }
                    end
                end
                if not has_lists(entry.sizes) and not has_lists(now) then
                    local cbs = callback_names(def)
                    if #cbs > 0 then
                        cb_only[#cb_only + 1] = { name = entry.name, accessible = entry.accessible, callbacks = cbs }
                    end
                end
            end

            local by = function(a, b) return a.name < b.name end
            table.sort(with_inv, by)
            table.sort(late, by)
            table.sort(errors, by)
            table.sort(cb_only, by)
            table.sort(swapped, by)

            local results = {
                meta = {
                    devkit_version = grid.DEVKIT_VERSION,
                    accessibility_rule = ACCESSIBILITY_RULE,
                    scope = scope,
                    dump_extra_error = extra_error,
                },
                accessible = n_accessible + unplaceable,
                placeable = n_accessible,
                unplaceable = unplaceable,
                extra_placeable = #extra,
                placed = #entries,
                occupied = occupied,
                settle_seconds = SETTLE_SECONDS,
                counts = {
                    with_inventory = #with_inv,
                    late_lists = #late,
                    on_construct_errors = #errors,
                    callbacks_without_inventory = #cb_only,
                    swapped = #swapped,
                },
                with_inventory = with_inv,
                late_lists = late,
                on_construct_errors = errors,
                callbacks_without_inventory = cb_only,
                swapped = swapped,
                lbm_matches = lbm_matches(),
            }
            local checks = {
                placed_all = #entries == #names,
                has_inventory_nodes = #with_inv > 0,
                dump_extra = extra_error == nil,
            }
            local ok = true
            for _, pass in pairs(checks) do
                ok = ok and pass
            end
            results.checks = checks
            ctx.finish(ok, results)
        end)
    end

    local emerged = false
    local function go()
        if emerged then return end
        emerged = true
        run()
    end
    core.emerge_area(origin, maxp, function(_, _, remaining)
        if remaining == 0 then go() end
    end)
    core.after(30, go)
    return "async"
end
