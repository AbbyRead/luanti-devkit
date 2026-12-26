-- Suite devkit_probe: which devkit building blocks work on this ref?
-- Needs node_grid.lua beside it (the driver copies it in). Engine API only.
-- Sections: api, grid, dump_extra, emerge, swap. Each reports ok plus a reason.
-- The suite passes only when every section is ok; results.checks names them.

local ORIGIN = 3000 -- far from the runner's own emerge area
local SECTIONS = { "api", "dump_extra", "grid", "emerge", "swap" }

local function short(err)
    return (tostring(err):match("^[^\n]*") or ""):sub(1, 300)
end

local function count(t)
    local n = 0
    for _ in pairs(t or {}) do
        n = n + 1
    end
    return n
end

local function sect_api()
    local want = {
        "get_translator", "get_worldpath", "safe_file_write", "get_us_time",
        "emerge_area", "swap_node", "set_node", "remove_node", "get_node_timer",
        "get_meta", "after",
    }
    local missing = {}
    for _, name in ipairs(want) do
        if type(core[name]) ~= "function" then missing[#missing + 1] = "core." .. name end
    end
    for _, name in ipairs({ "EMERGE_ERRORED", "EMERGE_CANCELLED" }) do
        if core[name] == nil then missing[#missing + 1] = "core." .. name end
    end
    for _, name in ipairs({ "new", "copy", "round", "to_string" }) do
        if type(vector[name]) ~= "function" then missing[#missing + 1] = "vector." .. name end
    end
    return {
        ok = #missing == 0,
        reason = #missing > 0 and ("missing: " .. table.concat(missing, ", ")) or nil,
        missing = missing,
        nodes = count(core.registered_nodes),
    }
end

-- Plan, place and clear a grid of every registered node with the injected
-- node_grid.lua (no game commands).
local function sect_grid(_, done)
    local dir = core.settings:get("devkit_selftest_suites_dir") or ""
    local chunk, err = loadfile(dir .. "/node_grid.lua")
    if not chunk then return done({ ok = false, stage = "load", reason = short(err) }) end

    local names = {}
    for name in pairs(core.registered_nodes) do
        names[#names + 1] = name
    end
    table.sort(names)
    local loaded, M = pcall(chunk, { accessible_nodes = function() return names end })
    if not loaded or type(M) ~= "table" then
        return done({ ok = false, stage = "load", reason = short(M) })
    end

    -- Pure part: layout and offsets must be collision free.
    local res = { stage = "pure" }
    local pure_ok, pure_err = pcall(function()
        local placeable = 0
        for _, name in ipairs(names) do
            if M.placeable(name, core.registered_nodes[name]).placeable then placeable = placeable + 1 end
        end
        local layout = M.layout(placeable, 2)
        assert(layout.ok, layout.reason)
        local seen = {}
        for i = 1, placeable do
            local o = M.offset(layout, 2, i)
            assert(o.ok, o.reason)
            local dx, dy, dz = o.dx, o.dy, o.dz
            local key = dx .. "," .. dy .. "," .. dz
            assert(not seen[key], "offset collision at " .. i)
            seen[key] = true
        end
        res.placeable = placeable
    end)
    if not pure_ok then
        res.ok, res.reason = false, short(pure_err)
        return done(res)
    end

    res.stage = "place"
    local p = M.plan({ center = vector.new(ORIGIN, 0, ORIGIN) })
    if not p.ok then
        res.ok, res.reason = false, "plan: " .. short(p.reason)
        return done(res)
    end
    local pos_file = core.get_worldpath() .. "/node_grid_positions.txt"
    local finished = false
    local function finish(r)
        if finished then return end
        finished = true
        done(r)
    end

    local function after_clear(cleared)
        local left = io.open(pos_file, "r")
        if left then left:close() end
        res.clear_finished = cleared
        res.positions_file_left = left ~= nil
        local max_stuck = math.max(2, (res.placed or 0) * 0.02)
        res.ok = cleared and (res.placed or 0) > 0 and res.placed == res.listed and res.stuck <= max_stuck
        if not res.ok then
            res.reason = (not cleared and "clear did not finish; ")
                or (res.stuck > 2 and (res.stuck .. " placed nodes vanished ("
                    .. table.concat(res.stuck_names, ",")
                    .. (res.stuck > #res.stuck_names and (" (+" .. res.stuck - #res.stuck_names .. " more)") or "")
                    .. "); "))
                or "placed/listed mismatch; "
            res.reason = res.reason .. "placed=" .. tostring(res.placed) .. " listed=" .. tostring(res.listed)
        end
        finish(res)
    end

    local function after_place(placed_res)
        local stuck, stuck_names, falling = 0, {}, 0
        for i, name in ipairs(p.names) do
            local at = p.positions[i]
            local n = core.get_node(at).name
            if n == "air" or n == "ignore" then
                local groups = core.registered_nodes[name] and core.registered_nodes[name].groups or {}
                if (groups.falling_node or 0) > 0 then
                    falling = falling + 1 -- falling nodes leave the grid, expected
                else
                    stuck = stuck + 1
                    if #stuck_names < 8 then stuck_names[#stuck_names + 1] = name end
                end
            end
        end
        local saved = M.positions()
        res.placed, res.total, res.occupied = placed_res.placed, placed_res.total, placed_res.occupied
        res.on_construct_errors = #(placed_res.errors or {})
        res.listed = saved.ok and #saved.positions or 0
        res.stuck, res.stuck_names, res.fell = stuck, stuck_names, falling
        res.emerge_timed_out = placed_res.emerge_timed_out
        res.stage = "clear"
        local cleared = M.clear({ on_done = function(c) after_clear(c.ok == true) end })
        if not cleared.ok then
            res.ok, res.reason = false, "clear failed: " .. short(cleared.reason)
            finish(res)
        end
    end

    local started = M.start(p, { on_done = function(r)
        if not r.ok then
            res.ok, res.reason = false, "place: " .. short(r.reason)
            return finish(res)
        end
        core.after(2, function() after_place(r) end)
    end })
    if not started.ok then
        res.ok, res.reason = false, "start: " .. short(started.reason)
        finish(res)
    end
end

-- Registry dump with the injected adapter, with and without game globals.
local function sect_dump(ctx)
    local res = { ok = true }
    local lib, err = ctx.dump_lib()
    if not lib then return { ok = false, reason = "cannot load dump.lua: " .. short(err) } end
    res.adapter_loaded = ctx.adapter() ~= nil
    -- Game global to degrade: `degrade = { global, variants }` in devkit_probe_data.lua.
    local degrade = ctx.data("devkit_probe").degrade

    local function try(label)
        local ok, d = pcall(lib.build, "probe", "")
        res[label] = { ok = ok }
        if ok then
            res[label].nodes = count(d.nodes)
            res[label].game_version = d.meta and d.meta.game_version
        else
            res[label].reason = short(d)
        end
        return ok
    end
    local with_adapter = try("with_adapter")

    -- Core-rule-only dump: no adapter, so no dump_extra.
    local plain_lib = loadfile(core.settings:get("devkit_dump_lib") or "")
    if plain_lib then
        local ok, plain = pcall(plain_lib, { adapter = {} })
        if ok and plain then
            local built, d = pcall(plain.build, "probe", "")
            res.core_only = {
                ok = built,
                nodes = built and count(d.nodes) or nil,
                reason = (not built) and short(d) or nil,
            }
        end
    end

    -- Hide the game global one level at a time.
    res.degraded = {}
    if degrade then
        local saved = rawget(_G, degrade.global)
        res.global = { name = degrade.global, type = type(saved) }
        for name, value in pairs(degrade.variants) do
            rawset(_G, degrade.global, value or nil)
            local ok, e = pcall(lib.build, "probe", "")
            res.degraded[name] = ok and "ok" or short(e)
        end
        rawset(_G, degrade.global, saved)
    end

    local degraded_fail
    for name, v in pairs(res.degraded) do
        if v ~= "ok" then degraded_fail = (degraded_fail and (degraded_fail .. "; ") or "") .. name .. ": " .. v end
    end
    res.ok = with_adapter and degraded_fail == nil
    if not with_adapter then
        res.reason = "build aborted with adapter: " .. res.with_adapter.reason
    elseif degraded_fail then
        res.reason = "adapter breaks when game globals are missing: " .. degraded_fail
    end
    return res
end

local function sect_emerge(_, done)
    local lo = vector.new(ORIGIN * 2, ORIGIN * 2, ORIGIN * 2)
    local hi = vector.new(ORIGIN * 2 + 47, ORIGIN * 2 + 47, ORIGIN * 2 + 47)
    local res = { callbacks = 0, actions = {} }
    local started = os.clock()
    local finished = false
    local function check()
        if finished then return end
        finished = true
        local n = core.get_node(vector.new(ORIGIN * 2 + 20, ORIGIN * 2 + 20, ORIGIN * 2 + 20)).name
        res.node_after = n
        res.ok = res.remaining_zero == true and n ~= "ignore"
        if not res.ok then
            res.reason = (res.remaining_zero and "area still ignore" or "callback never reached remaining=0")
                .. " (callbacks " .. res.callbacks .. ")"
        end
        res.seconds = math.floor((os.clock() - started) * 100) / 100
        done(res)
    end
    local ran, err = pcall(core.emerge_area, lo, hi, function(_, action, remaining)
        res.callbacks = res.callbacks + 1
        res.actions[tostring(action)] = true
        if remaining == 0 then
            res.remaining_zero = true
            core.after(0, check)
        end
    end)
    if not ran then
        res.ok, res.reason = false, short(err)
        return done(res)
    end
    core.after(30, function()
        if not finished then
            res.timed_out = true
            check()
        end
    end)
end

local function sect_swap(_, done)
    local calls = rawget(_G, "devkit_probe_calls")
    local def_err = rawget(_G, "devkit_probe_defs_error")
    if not calls or def_err or not core.registered_nodes["devkit_selftest:devkit_cb"] then
        return done({ ok = false, reason = "probe node not registered: " .. tostring(def_err) })
    end
    local base = ORIGIN * 2 + 4
    local p_swap = vector.new(base, base, base)
    local p_set = vector.new(base + 2, base, base)
    local res = {}
    local ran, err = pcall(function()
        local c0 = { calls.construct, calls.destruct, calls.after_place }
        core.swap_node(p_swap, { name = "devkit_selftest:devkit_cb" })
        res.swap_sticks = core.get_node(p_swap).name == "devkit_selftest:devkit_cb"
        res.swap_construct = calls.construct - c0[1]
        core.set_node(p_set, { name = "devkit_selftest:devkit_cb" })
        res.set_construct = calls.construct - c0[1] - res.swap_construct
        core.remove_node(p_set)
        res.remove_destruct = calls.destruct - c0[2]
        core.swap_node(p_swap, { name = "air" })
        res.swap_air_destruct = calls.destruct - c0[2] - res.remove_destruct
        core.swap_node(p_swap, { name = "devkit_selftest:devkit_cb" })
    end)
    if not ran then
        res.ok, res.reason = false, short(err)
        return done(res)
    end
    -- A swapped node must survive a few server steps.
    core.after(1, function()
        res.swap_sticks_later = core.get_node(p_swap).name == "devkit_selftest:devkit_cb"
        res.ok = res.swap_sticks and res.swap_sticks_later == true
        if not res.ok then res.reason = "swapped node did not stick" end
        done(res)
    end)
end

-- Return ok and the results for ctx.finish; a section with no result fails.
local function verdict(out)
    local ok = true
    out.checks = {}
    for _, name in ipairs(SECTIONS) do
        local passed = type(out[name]) == "table" and out[name].ok == true
        out.checks[name] = passed
        ok = ok and passed
    end
    return ok, out
end

return function(ctx)
    local out = {}
    out.api = sect_api()
    out.dump_extra = select(2, pcall(sect_dump, ctx))
    if type(out.dump_extra) ~= "table" then out.dump_extra = { ok = false, reason = short(out.dump_extra) } end

    local steps = {
        { "grid", sect_grid },
        { "emerge", sect_emerge },
        { "swap", sect_swap },
    }
    local function run(i)
        if i > #steps then return ctx.finish(verdict(out)) end
        local name, fn = steps[i][1], steps[i][2]
        local settled = false
        local function done(res)
            if settled then return end
            settled = true
            out[name] = res
            core.after(0, run, i + 1)
        end
        local ok, err = xpcall(fn, debug.traceback, ctx, done)
        if not ok then done({ ok = false, reason = short(err) }) end
    end
    run(1)
    return "async"
end
