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

describe("devkit_probe", function()
    local saved = { core = rawget(_G, "core"), vector = rawget(_G, "vector"), loadfile = loadfile }
    after_each(function()
        for k in pairs({ core = 1, vector = 1, loadfile = 1 }) do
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
end)
