-- busted spec: run from the repo root, `busted headless/spec`.
local PATH = "headless/devkit_suites/mapgen.lua"
local NAMES = { "air", "default:stone", "ignore" }
local AIR, STONE, IGNORE = 1, 2, 3

describe("mapgen suite", function()
    local saved
    local emerged, queue, run

    -- Fake engine and ctx. opts: args, data (content ids), log, get_data(n).
    local function start(opts)
        opts = opts or {}
        emerged, queue = {}, {}
        run = { fails = {}, finishes = {}, reads = 0 }
        rawset(_G, "vector", { new = function(x, y, z) return { x = x, y = y, z = z } end })
        -- Visit one index per data entry, not every node of the box.
        rawset(_G, "VoxelArea", {
            new = function(_, edges)
                assert.equals("e1", edges.MinEdge)
                assert.equals("e2", edges.MaxEdge)
                return {
                    iterp = function()
                        local i, n = 0, #(opts.data or { STONE, AIR })
                        return function()
                            i = i + 1
                            if i <= n then return i end
                        end
                    end,
                }
            end,
        })
        rawset(_G, "core", {
            registered_biomes = { a = 1, b = 2 },
            registered_decorations = { 1 },
            registered_ores = {},
            get_mapgen_setting = function(key) return "setting:" .. key end,
            emerge_area = function(p1, p2, callback)
                emerged[#emerged + 1] = { p1 = p1, p2 = p2, callback = callback }
                queue[#queue + 1] = function()
                    callback(nil, nil, 1)
                    callback(nil, nil, 0)
                end
            end,
            after = function(_, fn) queue[#queue + 1] = fn end,
            get_voxel_manip = function()
                return {
                    read_from_map = function() return "e1", "e2" end,
                    get_data = function()
                        run.reads = run.reads + 1
                        if opts.get_data then opts.get_data(run.reads) end
                        return opts.data or { STONE, AIR }
                    end,
                }
            end,
            get_name_from_content_id = function(id) return NAMES[id] end,
            get_biome_data = function() return { biome = 5 } end,
            get_biome_name = function() return "grassland" end,
        })
        run.returned = dofile(PATH)({
            args = opts.args or {},
            read_log = function() return opts.log or {} end,
            fail = function(msg) run.fails[#run.fails + 1] = tostring(msg) end,
            finish = function(ok, results) run.finishes[#run.finishes + 1] = { ok = ok, results = results } end,
        })
    end

    -- Run queued emerges and next-step callbacks, then return the one finish.
    local function drain()
        local i = 1
        while queue[i] do
            queue[i]()
            i = i + 1
        end
        assert.equals(1, #run.finishes)
        return run.finishes[1].ok, run.finishes[1].results
    end

    local function points()
        local out = {}
        for i, e in ipairs(emerged) do
            out[i] = { e.p1.x, e.p1.z }
        end
        return out
    end

    before_each(function()
        saved = { core = rawget(_G, "core"), vector = rawget(_G, "vector"), VoxelArea = rawget(_G, "VoxelArea") }
    end)

    after_each(function()
        for _, k in ipairs({ "core", "vector", "VoxelArea" }) do
            rawset(_G, k, saved[k])
        end
    end)

    describe("arguments", function()
        it("defaults to 9 samples spaced 1500 apart", function()
            start()
            assert.equals("async", run.returned)
            drain()
            assert.equals(9, #emerged)
            assert.same({ 1500, 0 }, points()[2])
        end)

        it("reads samples= and spacing=", function()
            start({ args = { "samples=3", "spacing=100" } })
            drain()
            assert.same({ { 0, 0 }, { 100, 0 }, { 100, 100 } }, points())
        end)

        it("takes samples=0 as 1", function()
            start({ args = { "samples=0" } })
            drain()
            assert.same({ { 0, 0 } }, points())
        end)

        for _, word in ipairs({ "depth=3", "samples", "samples=-1", "spacing=1.5" }) do
            it("fails on " .. word, function()
                start({ args = { "samples=2", word } })
                assert.is_false(run.returned)
                assert.same({ "unknown argument: " .. word }, run.fails)
                assert.same({}, emerged)
                assert.same({}, run.finishes)
            end)
        end
    end)

    it("samples along a square spiral", function()
        start({ args = { "samples=10", "spacing=1000" } })
        drain()
        local want = {
            { 0, 0 }, { 1, 0 }, { 1, 1 }, { 0, 1 }, { -1, 1 },
            { -1, 0 }, { -1, -1 }, { 0, -1 }, { 1, -1 }, { 2, -1 },
        }
        for _, p in ipairs(want) do
            p[1], p[2] = p[1] * 1000, p[2] * 1000
        end
        assert.same(want, points())
        assert.same({ x = 0, y = -32, z = 0 }, emerged[1].p1)
        assert.same({ x = 79, y = 47, z = 79 }, emerged[1].p2)
    end)

    it("reads an area once, on the step after its emerge ends", function()
        start({ args = { "samples=1" } })
        emerged[1].callback(nil, nil, 1)
        assert.equals(1, #queue)
        queue = {}
        emerged[1].callback(nil, nil, 0)
        assert.equals(0, run.reads)
        drain()
        assert.equals(1, run.reads)
    end)

    it("summarizes terrain and biomes", function()
        start({ args = { "samples=2", "spacing=100" }, log = { "ACTION[Main]: fine" } })
        local ok, res = drain()
        assert.is_true(ok)
        assert.same({}, run.fails)
        assert.same({ all_areas = true, terrain = true, no_ignore = true, no_log_errors = true }, res.checks)
        assert.same({ ["default:stone"] = 2, air = 2 }, res.nodes)
        assert.same({ biomes = 1, nodes = 2 }, res.seen)
        assert.same({ grassland = 50 }, res.biomes)
        assert.equals(0.5, res.solid_fraction)
        assert.same({ x = 100, z = 0, solid = 1, biomes = { "grassland" } }, res.areas[2])
        assert.same({ biomes = 2, decorations = 1, ores = 0 }, res.registered)
        assert.equals("setting:mg_name", res.mapgen)
        assert.equals("setting:seed", res.seed)
        assert.same({}, res.errors)
    end)

    describe("checks", function()
        it("fails without terrain", function()
            start({ args = { "samples=1" }, data = { AIR } })
            local ok, res = drain()
            assert.is_false(ok)
            assert.same({ all_areas = true, terrain = false, no_ignore = true, no_log_errors = true }, res.checks)
            assert.equals(0, res.solid_fraction)
        end)

        it("fails when ignore is present", function()
            start({ args = { "samples=1" }, data = { STONE, IGNORE } })
            local ok, res = drain()
            assert.is_false(ok)
            assert.same({ all_areas = true, terrain = true, no_ignore = false, no_log_errors = true }, res.checks)
            assert.equals(0.5, res.solid_fraction)
        end)

        it("fails on ERROR[ in the log and keeps the first 50 lines", function()
            local log = { "WARNING[Main]: not this" }
            for i = 1, 60 do
                log[#log + 1] = "ERROR[Main]: " .. i
            end
            start({ args = { "samples=1" }, log = log })
            local ok, res = drain()
            assert.is_false(ok)
            assert.same({ all_areas = true, terrain = true, no_ignore = true, no_log_errors = false }, res.checks)
            assert.equals(50, #res.errors)
            assert.equals("ERROR[Main]: 1", res.errors[1])
        end)
    end)

    it("sends a summarize error to ctx.fail and still finishes", function()
        start({
            args = { "samples=3" },
            get_data = function(n)
                if n == 2 then error("boom") end
            end,
        })
        local ok, res = drain()
        assert.is_false(ok)
        assert.is_false(res.checks.all_areas)
        assert.equals(1, #run.fails)
        assert.truthy(run.fails[1]:find("boom", 1, true))
        assert.equals(3, #emerged)
        assert.equals(2, #res.areas)
    end)
end)
