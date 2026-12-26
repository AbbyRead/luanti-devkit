-- busted spec: run from the repo root, `busted headless/spec`.
local PATH = "headless/devkit_suites/devkit_probe.lua"

-- Run the suite against a grid whose N nodes all vanish; return the grid reason.
local function grid_reason(n)
    local names, nodes = {}, {}
    for i = 1, n do
        names[i] = ("m:n%02d"):format(i)
        nodes[names[i]] = {}
    end
    local function ok(t)
        t = t or {}
        t.ok = true
        return t
    end
    local grid = {
        placeable = function() return { placeable = true } end,
        layout = function() return ok() end,
        offset = function(_, _, i) return ok({ dx = i, dy = 0, dz = 0 }) end,
        plan = function()
            local positions = {}
            for i = 1, #names do
                positions[i] = { x = i, y = 0, z = 0 }
            end
            return ok({ names = names, positions = positions })
        end,
        start = function(_, opts)
            opts.on_done({ ok = true, placed = n })
            return ok()
        end,
        positions = function() return ok({ positions = names }) end,
        clear = function(opts)
            opts.on_done(ok())
            return ok()
        end,
    }
    rawset(_G, "core", {
        registered_nodes = nodes,
        settings = { get = function() return "" end },
        get_worldpath = function() return "/nonexistent" end,
        get_node = function() return { name = "air" } end,
        after = function(_, fn, ...) fn(...) end,
        emerge_area = function() end,
    })
    rawset(_G, "vector", { new = function(x, y, z) return { x = x, y = y, z = z } end })
    rawset(_G, "loadfile", function() return function() return grid end end)
    local out
    local suite = dofile(PATH)
    -- The emerge stub never calls back; its 30 s fallback fires at once.
    suite({
        dump_lib = function() return nil, "none" end,
        finish = function(_, res) out = res end,
    })
    return out.grid.reason
end

local CB = "devkit_selftest:devkit_cb"
local SECTIONS = { "api", "dump_extra", "grid", "emerge", "swap" }

-- Run the suite against a fake engine where every section passes, unless opts
-- breaks one: no_swap (swap_node does nothing), silent (index of the async step
-- that reports no result: 1 grid, 2 emerge, 3 swap). Return ok, results.
local function run_probe(opts)
    opts = opts or {}
    local world = {}
    local function key(p) return p.x .. "," .. p.y .. "," .. p.z end
    local function ok(t)
        t = t or {}
        t.ok = true
        return t
    end
    local calls = { construct = 0, destruct = 0, after_place = 0 }
    local function set(p, node) world[key(p)] = node.name end

    local core = {
        registered_nodes = { [CB] = {} },
        settings = { get = function(_, name) return name == "devkit_dump_lib" and "" or "/suites" end },
        get_worldpath = function() return "/nonexistent" end,
        get_node = function(p) return { name = world[key(p)] or "air" } end,
        set_node = function(p, node)
            set(p, node)
            calls.construct = calls.construct + 1
        end,
        remove_node = function(p)
            set(p, { name = "air" })
            calls.destruct = calls.destruct + 1
        end,
        swap_node = opts.no_swap and function() end or set,
        after = function(_, fn, ...) fn(...) end,
        emerge_area = function(_, _, cb) cb(nil, 0, 0) end,
        EMERGE_ERRORED = 1,
        EMERGE_CANCELLED = 0,
    }
    for _, name in ipairs({ "get_translator", "safe_file_write", "get_us_time", "get_node_timer", "get_meta" }) do
        core[name] = function() end
    end
    local function noop() end
    local at = { x = 1, y = 0, z = 0 }
    local grid = {
        placeable = function() return { placeable = true } end,
        layout = function() return ok() end,
        offset = function(_, _, i) return ok({ dx = i, dy = 0, dz = 0 }) end,
        plan = function() return ok({ names = { CB }, positions = { at } }) end,
        start = function(_, o)
            set(at, { name = CB })
            o.on_done(ok({ placed = 1 }))
            return ok()
        end,
        positions = function() return ok({ positions = { at } }) end,
        clear = function(o)
            o.on_done(ok())
            return ok()
        end,
    }

    local real_xpcall, step = xpcall, 0
    rawset(_G, "core", core)
    rawset(_G, "vector", { new = function(x, y, z) return { x = x, y = y, z = z } end,
        copy = noop, round = noop, to_string = noop })
    rawset(_G, "devkit_probe_calls", calls)
    rawset(_G, "loadfile", function(path)
        if path:find("node_grid.lua", 1, true) then return function() return grid end end
    end)
    rawset(_G, "xpcall", function(fn, handler, ctx, done)
        step = step + 1
        if step ~= opts.silent then return real_xpcall(fn, handler, ctx, done) end
        done(nil)
        return true
    end)

    local passed, results
    dofile(PATH)({
        dump_lib = function() return { build = function() return { nodes = {} } end } end,
        adapter = function() end,
        data = function() return {} end, -- no devkit_probe_data.lua
        finish = function(p, r) passed, results = p, r end,
    })
    rawset(_G, "xpcall", real_xpcall)
    return passed, results
end

local function checks_without(failed)
    local checks = {}
    for _, name in ipairs(SECTIONS) do
        checks[name] = name ~= failed
    end
    return checks
end

describe("devkit_probe", function()
    local names = { "core", "vector", "loadfile", "xpcall", "devkit_probe_calls" }
    local saved = {}
    for _, k in ipairs(names) do
        saved[k] = rawget(_G, k)
    end
    after_each(function()
        for _, k in ipairs(names) do
            rawset(_G, k, saved[k])
        end
    end)

    it("counts the stuck nodes beyond the capped names", function()
        local reason = grid_reason(10)
        assert.truthy(reason:find("m:n08 (+2 more)); placed=10", 1, true))
    end)

    it("adds no count when every name is listed", function()
        assert.is_nil(grid_reason(8):find("more", 1, true))
    end)

    it("passes when every section is ok, with no degraded variants", function()
        local passed, results = run_probe()
        assert.same(checks_without(nil), results.checks)
        assert.is_true(passed)
        assert.same({}, results.dump_extra.degraded)
    end)

    it("fails and names the one failed section", function()
        local passed, results = run_probe({ no_swap = true })
        assert.is_false(passed)
        assert.same(checks_without("swap"), results.checks)
        assert.equals("swapped node did not stick", results.swap.reason)
    end)

    it("fails on a section with no result", function()
        local passed, results = run_probe({ silent = 2 })
        assert.is_false(passed)
        assert.is_nil(results.emerge)
        assert.same(checks_without("emerge"), results.checks)
    end)
end)
