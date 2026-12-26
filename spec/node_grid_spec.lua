-- node_grid.lua with a stubbed core: layout, filters, batching, fallbacks.

local dir = debug.getinfo(1, "S").source:match("^@(.*)/spec/[^/]*$") or "."

describe("node_grid.lua", function()
    local world, nodes, queue, clock, step_us, grid, world_n = nil, nil, nil, 0, 0, nil, 0
    local swapped, destructed

    local function load_grid(opts)
        return assert(loadfile(dir .. "/node_grid.lua"))(opts)
    end

    -- Run queued core.after jobs in time order until idle.
    local function pump()
        local guard = 0
        while #queue > 0 and guard < 10000 do
            guard = guard + 1
            table.sort(queue, function(a, b) return a.t < b.t or (a.t == b.t and a.id < b.id) end)
            local job = table.remove(queue, 1)
            job.fn(unpack(job.args))
        end
    end

    local function add_nodes(n, extra)
        for i = 1, n do
            nodes[("t:n%03d"):format(i)] = { description = "Node " .. i, drawtype = "normal" }
        end
        for k, v in pairs(extra or {}) do nodes[k] = v end
    end

    before_each(function()
        world_n = world_n + 1
        world = os.tmpname()
        os.remove(world)
        os.execute("mkdir -p " .. world)
        nodes, queue, clock, step_us = {}, {}, 0, 0
        swapped, destructed = {}, {}
        local map = {}
        local id = 0
        _G.vector = {
            new = function(x, y, z) return { x = x, y = y, z = z } end,
            copy = function(p) return { x = p.x, y = p.y, z = p.z } end,
            round = function(p)
                local function r(v) return math.floor(v + 0.5) end
                return { x = r(p.x), y = r(p.y), z = r(p.z) }
            end,
        }
        local function key(p) return p.x .. "," .. p.y .. "," .. p.z end
        _G.core = {
            registered_nodes = nodes,
            EMERGE_ERRORED = 1,
            EMERGE_CANCELLED = 2,
            log = function() end,
            get_worldpath = function() return world end,
            get_us_time = function()
                clock = clock + step_us
                return clock
            end,
            after = function(delay, fn, ...)
                id = id + 1
                queue[#queue + 1] = { t = delay, id = id, fn = fn, args = { ... } }
            end,
            get_node = function(p) return { name = map[key(p)] or "air" } end,
            swap_node = function(p, n)
                map[key(p)] = n.name ~= "air" and n.name or nil
                swapped[#swapped + 1] = n.name
            end,
            get_meta = function() return { from_table = function() end } end,
            get_node_timer = function() return { stop = function() end } end,
            emerge_area = function(_, _, cb) cb(nil, 0, 0) end,
        }
        _G.core.safe_file_write = function(path, text)
            local f = io.open(path, "w")
            f:write(text)
            f:close()
            return true
        end
        grid = load_grid({})
    end)

    after_each(function()
        os.execute("rm -rf " .. world)
        _G.core, _G.vector = nil, nil
    end)

    describe("result contract", function()
        it("sets devkit_version on success and failure", function()
            local ok = grid.parse_param("")
            local bad = grid.parse_param("a b")
            assert.is_true(ok.ok)
            assert.is_false(bad.ok)
            assert.equals(grid.DEVKIT_VERSION, ok.meta.devkit_version)
            assert.equals(grid.DEVKIT_VERSION, bad.meta.devkit_version)
        end)

        it("turns a thrown error into ok = false", function()
            local r = grid.offset({}, 2, 1)
            assert.is_false(r.ok)
            assert.matches("bad layout", r.reason)
        end)

        it("fails on a bad index", function()
            local r = grid.offset({ len = 2, width = 2 }, 2, 0)
            assert.is_false(r.ok)
            assert.matches("bad index", r.reason)
        end)

        it("keeps pure helpers working without core", function()
            _G.core = nil
            local g = load_grid({})
            assert.is_true(g.parse_param("x 3").ok)
            assert.is_true(g.layout(10, 2).ok)
            local r = g.accessible_nodes()
            assert.is_false(r.ok)
            assert.is_string(r.reason)
            assert.is_false(g.plan({}).ok)
            assert.is_false(g.start({ ok = true }).ok)
        end)
    end)

    describe("parse_param", function()
        it("defaults to the diagonal layout, no filter and spacing 1", function()
            local r = grid.parse_param("")
            assert.equals("diagonal", r.layout_name)
            assert.equals("", r.filter)
            assert.equals(1, r.spacing)
        end)

        it("treats non-strings as empty", function()
            assert.equals(1, grid.parse_param(nil).spacing)
        end)

        it("reads layout= anywhere, with that layout's spacing", function()
            local r = grid.parse_param("stone layout=spiral")
            assert.equals("spiral", r.layout_name)
            assert.equals("stone", r.filter)
            assert.equals(2, r.spacing)
            assert.equals(3, grid.parse_param("layout=chains 3").spacing)
        end)

        it("rejects an unknown or repeated layout", function()
            assert.matches("Layout must be", grid.parse_param("layout=ring").reason)
            assert.matches("Layout must be", grid.parse_param("layout=").reason)
            assert.matches("Usage", grid.parse_param("layout=spiral layout=chains").reason)
        end)

        it("reads filter and trailing spacing", function()
            local r = grid.parse_param("stone 4")
            assert.equals("stone", r.filter)
            assert.equals(4, r.spacing)
        end)

        it("reads a lone number as spacing", function()
            local r = grid.parse_param("3")
            assert.equals("", r.filter)
            assert.equals(3, r.spacing)
        end)

        it("rejects bad spacing", function()
            for _, p in ipairs({ "0", "9", "1.5", "stone -1" }) do
                assert.is_false(grid.parse_param(p).ok, p)
            end
        end)

        it("rejects more than one filter", function()
            local r = grid.parse_param("a b 2")
            assert.is_false(r.ok)
            assert.matches("Usage", r.reason)
        end)
    end)

    describe("placeable", function()
        local function p(name, def) return grid.placeable(name, def).placeable end

        it("accepts normal and defaulted drawtypes", function()
            assert.is_true(p("a:b", {}))
            assert.is_true(p("a:b", { drawtype = "plantlike" }))
        end)

        it("rejects air, ignore, empty, flowing and unknown drawtypes", function()
            assert.is_false(p("air", {}))
            assert.is_false(p("ignore", {}))
            assert.is_false(p("", {}))
            assert.is_false(p("a:b", { liquidtype = "flowing" }))
            assert.is_false(p("a:b", { drawtype = "airlike" }))
        end)

        it("keeps liquid sources", function()
            assert.is_true(p("a:b", { liquidtype = "source", drawtype = "liquid" }))
        end)

        it("rejects bad arguments without erroring", function()
            assert.is_false(p(nil, {}))
            assert.is_false(p("a:b", nil))
        end)
    end)

    describe("layout and offset", function()
        it("handles zero and one node", function()
            local z = grid.layout(0, 2)
            assert.equals(0, z.chains)
            assert.equals(1, z.extent)
            local one = grid.layout(1, 2)
            assert.equals(1, one.len)
            assert.equals(1, one.chains)
        end)

        it("caps chain length at 40", function()
            assert.is_true(grid.layout(5000, 2).len <= 40)
        end)

        it("gives every node a distinct offset inside the extent", function()
            for _, count in ipairs({ 7, 50, 333 }) do
                local lay = grid.layout(count, 2)
                local seen = {}
                for i = 1, count do
                    local o = grid.offset(lay, 2, i)
                    assert.is_true(o.ok)
                    local k = o.dx .. "," .. o.dy .. "," .. o.dz
                    assert.is_nil(seen[k], k)
                    seen[k] = true
                    assert.is_true(o.dx < lay.extent and o.dz < lay.extent and o.dy < lay.len)
                end
            end
        end)

        it("steps diagonally along a chain", function()
            local lay = { len = 3, width = 2 }
            local a, b = grid.offset(lay, 2, 1), grid.offset(lay, 2, 2)
            assert.same({ 1, 1, 1 }, { b.dx - a.dx, b.dy - a.dy, b.dz - a.dz })
        end)

        it("keeps chain starts exactly spacing apart", function()
            local lay = grid.layout(60, 3)
            local a = grid.offset(lay, 3, 1)
            local b = grid.offset(lay, 3, lay.len + 1)
            assert.equals(3, b.dx - a.dx)
            assert.equals(a.dz, b.dz)
        end)

        it("is deterministic", function()
            assert.same(grid.layout(77, 2), grid.layout(77, 2))
        end)

        it("falls back to spacing 2 for a bad spacing", function()
            assert.equals(grid.layout(10, nil).extent, grid.layout(10, 2).extent)
        end)
    end)

    describe("accessible_nodes", function()
        it("uses the core rule without an adapter", function()
            add_nodes(2, {
                ["t:nodesc"] = { description = "" },
                ["t:escapes"] = { description = "\27(c@#fff)\27E" },
                ["t:hidden"] = { description = "Hidden", groups = { not_in_creative_inventory = 1 } },
            })
            local r = grid.accessible_nodes()
            assert.is_true(r.ok)
            assert.same({ "t:n001", "t:n002" }, r.names)
            assert.matches("^core:", r.meta.accessibility_rule)
            assert.equals(grid.DEVKIT_VERSION, r.meta.devkit_version)
            assert.is_nil(r.meta.adapter_error)
        end)

        it("keeps hidden nodes that are craft outputs", function()
            add_nodes(0, {
                ["t:crafted"] = { description = "C", groups = { not_in_creative_inventory = 1 } },
                ["t:plain"] = { description = "P", groups = { not_in_creative_inventory = 1 } },
            })
            core.get_all_craft_recipes = function(name)
                if name == "t:crafted" then return { {} } end
            end
            assert.same({ "t:crafted" }, grid.accessible_nodes().names)
        end)

        it("survives missing get_all_craft_recipes and a throwing one", function()
            add_nodes(0, { ["t:h"] = { description = "H", groups = { not_in_creative_inventory = 1 } } })
            assert.same({}, grid.accessible_nodes().names)
            core.get_all_craft_recipes = function() error("nope") end
            assert.same({}, grid.accessible_nodes().names)
        end)

        it("tolerates defs without groups, tiles or drawtype", function()
            add_nodes(0, { ["t:bare"] = { description = "Bare" }, ["t:junk"] = "x" })
            assert.same({ "t:bare" }, grid.accessible_nodes().names)
        end)

        it("prefers the adapter, sorted and deduplicated", function()
            local g = load_grid({ accessible_nodes = function() return { "t:b", "t:a", "t:b", 5 } end })
            local r = g.accessible_nodes()
            assert.same({ "t:a", "t:b" }, r.names)
            assert.matches("^adapter:", r.meta.accessibility_rule)
        end)

        it("falls back and records a failing adapter", function()
            add_nodes(1)
            local g = load_grid({ accessible_nodes = function() error("adapter broke") end })
            local r = g.accessible_nodes()
            assert.is_true(r.ok)
            assert.same({ "t:n001" }, r.names)
            assert.matches("adapter broke", r.meta.adapter_error)
            assert.matches("^core:", r.meta.accessibility_rule)
        end)

        it("falls back when the adapter returns a non-table", function()
            add_nodes(1)
            local r = load_grid({ accessible_nodes = function() return "x" end }).accessible_nodes()
            assert.matches("returned string", r.meta.adapter_error)
        end)

        it("fails without a node registry", function()
            core.registered_nodes = nil
            local r = grid.accessible_nodes()
            assert.is_false(r.ok)
            assert.matches("no core registry", r.reason)
        end)
    end)

    describe("plan", function()
        it("filters by plain substring", function()
            add_nodes(0, {
                ["a:stone"] = { description = "S" },
                ["a:stone_brick"] = { description = "SB" },
                ["a:wood"] = { description = "W" },
            })
            local r = grid.plan({ filter = "stone" })
            assert.is_true(r.ok)
            assert.same({ "a:stone", "a:stone_brick" }, r.names)
        end)

        it("treats the filter as plain text, not a pattern", function()
            add_nodes(0, { ["a:x"] = { description = "X" } })
            assert.is_false(grid.plan({ filter = "." }).ok)
        end)

        it("counts unplaceable nodes", function()
            add_nodes(1, { ["t:flow"] = { description = "F", liquidtype = "flowing" } })
            local r = grid.plan({})
            assert.equals(1, r.unplaceable)
            assert.equals(1, #r.names)
        end)

        it("fails with meta when nothing matches", function()
            add_nodes(2)
            local r = grid.plan({ filter = "zzz" })
            assert.is_false(r.ok)
            assert.matches("No placeable", r.reason)
            assert.matches("^core:", r.meta.accessibility_rule)
        end)

        it("rejects bad spacing", function()
            add_nodes(1)
            assert.is_false(grid.plan({ spacing = 0 }).ok)
            assert.is_false(grid.plan({ spacing = 2.5 }).ok)
        end)

        it("centers the chains origin", function()
            add_nodes(9)
            local r = grid.plan({ layout_name = "chains" })
            assert.is_true(r.ok)
            assert.equals(2, r.origin.y)
            local c = grid.plan({ layout_name = "chains", center = { x = 100, y = 10, z = -100 } })
            assert.equals(12, c.origin.y)
            assert.equals(100 - math.floor(c.layout.extent / 2), c.origin.x)
            assert.equals(c.origin.x + c.layout.extent, c.maxp.x)
        end)

        it("honors an explicit origin", function()
            add_nodes(1)
            local r = grid.plan({ origin = { x = 5, y = 6, z = 7 } })
            assert.same({ x = 5, y = 6, z = 7 }, r.origin)
        end)
    end)

    describe("placement", function()
        local function run_job(count, extra_hooks, extra_nodes)
            add_nodes(count, extra_nodes)
            local p = grid.plan({ origin = { x = 0, y = 0, z = 0 } })
            local done, events = nil, {}
            local hooks = {
                on_done = function(r) done = r end,
                on_event = function(kind) events[#events + 1] = kind end,
            }
            for k, v in pairs(extra_hooks or {}) do hooks[k] = v end
            local s = grid.start(p, hooks)
            return s, p, function()
                pump()
                return done
            end, events
        end

        it("places every node over several batches", function()
            step_us = 0
            local s, _, finish = run_job(450)
            assert.is_true(s.ok)
            local done = finish()
            assert.is_true(done.ok)
            assert.equals(450, done.placed)
            assert.equals(450, #swapped)
            assert.equals(0, #done.errors)
            assert.is_false(done.emerge_timed_out)
            assert.matches("^core:", done.meta.accessibility_rule)
        end)

        it("caps a batch at 200 nodes", function()
            step_us = 0
            run_job(450)
            -- emerge callback ran the first batch synchronously
            assert.equals(200, #swapped)
        end)

        it("yields when the time budget runs out", function()
            step_us = 20000
            run_job(10)
            assert.equals(1, #swapped)
        end)

        it("reports progress and ready events", function()
            step_us = 0
            local _, _, finish, events = run_job(450)
            finish()
            assert.equals("ready", events[1])
            assert.is_true(#events > 1)
        end)

        it("runs on_construct and records its failures", function()
            step_us = 0
            local constructed = 0
            local s, _, finish = run_job(0, nil, {
                ["t:ok"] = { description = "O", on_construct = function() constructed = constructed + 1 end },
                ["t:bad"] = { description = "B", on_construct = function() error("ctor boom") end },
            })
            assert.is_true(s.ok)
            local done = finish()
            assert.equals(1, constructed)
            assert.equals(1, #done.errors)
            assert.equals("t:bad", done.errors[1].name)
            assert.equals("on_construct", done.errors[1].stage)
            assert.equals(2, done.placed)
        end)

        it("counts occupied cells and does not overwrite them", function()
            step_us = 0
            add_nodes(3)
            local p = grid.plan({ origin = { x = 0, y = 0, z = 0 } })
            local first = p.positions[1]
            local real_get = core.get_node
            core.get_node = function(pos)
                if pos.x == first.x and pos.y == first.y and pos.z == first.z then
                    return { name = "t:other" }
                end
                return real_get(pos)
            end
            local done
            grid.start(p, { on_done = function(r) done = r end })
            pump()
            assert.equals(1, done.occupied)
            assert.equals(2, done.placed)
        end)

        it("ignores a throwing hook", function()
            step_us = 0
            local _, _, finish = run_job(3, {
                on_event = function() error("hook boom") end,
            })
            assert.is_true(finish().ok)
        end)

        it("flags an emerge timeout and still places", function()
            step_us = 0
            add_nodes(3)
            core.emerge_area = function() end
            local done
            local timed = false
            grid.start(grid.plan({}), {
                on_done = function(r) done = r end,
                on_event = function(kind) timed = timed or kind == "emerge_timeout" end,
            })
            pump()
            assert.is_true(timed)
            assert.is_true(done.emerge_timed_out)
            assert.equals(3, done.placed)
        end)

        it("flags an errored emerge", function()
            step_us = 0
            add_nodes(2)
            core.emerge_area = function(_, _, cb) cb(nil, core.EMERGE_ERRORED, 0) end
            local done
            grid.start(grid.plan({}), { on_done = function(r) done = r end })
            pump()
            assert.is_true(done.emerge_failed)
        end)

        it("allows one job at a time", function()
            step_us = 20000
            add_nodes(5)
            local p = grid.plan({})
            assert.is_true(grid.start(p, {}).ok)
            local again = grid.start(p, {})
            assert.is_false(again.ok)
            assert.matches("still running", again.reason)
            assert.is_true(grid.status().running)
        end)

        it("refuses a failed plan", function()
            local r = grid.start({ ok = false }, {})
            assert.is_false(r.ok)
            assert.matches("no valid plan", r.reason)
        end)

        it("fails when engine APIs are missing", function()
            core.emerge_area = nil
            local r = grid.start({ ok = true }, {})
            assert.is_false(r.ok)
            assert.matches("engine API missing", r.reason)
        end)

        it("refuses a second grid until cleared", function()
            step_us = 0
            local _, _, finish = run_job(3)
            finish()
            local again = grid.start(grid.plan({}), {})
            assert.is_false(again.ok)
            assert.matches("exists already", again.reason)
        end)

        it("saves positions to the world dir", function()
            step_us = 0
            local _, _, finish = run_job(3)
            finish()
            local f = assert(io.open(world .. "/node_grid_positions.txt"))
            local n = 0
            for _ in f:lines() do n = n + 1 end
            f:close()
            assert.equals(3, n)
        end)
    end)

    describe("clear", function()
        it("fails when nothing is placed", function()
            local r = grid.clear({})
            assert.is_false(r.ok)
            assert.matches("Nothing to clear", r.reason)
        end)

        it("removes nodes, runs on_destruct and deletes the position file", function()
            step_us = 0
            add_nodes(0, {
                ["t:a"] = { description = "A", on_destruct = function() destructed[#destructed + 1] = "a" end },
                ["t:b"] = { description = "B", on_destruct = function() error("dtor boom") end },
            })
            grid.start(grid.plan({}), { on_done = function() end })
            pump()
            local done
            local r = grid.clear({ on_done = function(x) done = x end })
            pump()
            assert.is_true(r.ok)
            assert.equals(2, r.positions)
            assert.is_true(done.ok)
            assert.equals(2, done.removed)
            assert.same({ "a" }, destructed)
            assert.equals("on_destruct", done.errors[1].stage)
            assert.is_nil(io.open(world .. "/node_grid_positions.txt"))
            assert.equals(0, grid.status().placed)
        end)

        it("reloads positions saved by an earlier run", function()
            step_us = 0
            add_nodes(2)
            grid.start(grid.plan({}), { on_done = function() end })
            pump()
            local g2 = load_grid({})
            local done
            assert.is_true(g2.clear({ on_done = function(x) done = x end }).ok)
            pump()
            assert.equals(2, done.removed)
        end)

        it("counts unloaded positions", function()
            step_us = 0
            add_nodes(2)
            grid.start(grid.plan({}), { on_done = function() end })
            pump()
            core.get_node = function() return { name = "ignore" } end
            local done
            grid.clear({ on_done = function(x) done = x end })
            pump()
            assert.equals(2, done.unloaded)
            assert.equals(0, done.removed)
        end)

        it("spreads a large clear over batches", function()
            step_us = 0
            add_nodes(450)
            grid.start(grid.plan({}), { on_done = function() end })
            pump()
            local before = #swapped
            local done
            grid.clear({ on_done = function(x) done = x end })
            assert.equals(200, #swapped - before)
            pump()
            assert.equals(450, done.removed)
        end)
    end)

    describe("origin and center", function()
        it("parses X,Y,Z", function()
            assert.same({ x = -5, y = 0, z = 12 }, grid.parse_pos("-5,0,12").pos)
        end)

        it("rejects malformed or far positions", function()
            for _, text in ipairs({ "", "1,2", "1,2,3,4", "1.5,0,0", "1, 2, 3", "a,b,c", "40000,0,0" }) do
                assert.is_false(grid.parse_pos(text).ok, text)
            end
            assert.is_false(grid.parse_pos(nil).ok)
        end)

        it("starts chains 2 above the default center", function()
            add_nodes(4)
            local p = grid.plan({ layout_name = "chains" })
            assert.equals(2, p.origin.y)
        end)

        it("uses origin as the exact minimum corner", function()
            add_nodes(4)
            local p = grid.plan({ origin = { x = 10, y = 50, z = -10 } })
            assert.same({ x = 10, y = 50, z = -10 }, p.origin)
        end)

        it("fails on a bad or out-of-map position", function()
            add_nodes(4)
            assert.is_false(grid.plan({ origin = { x = 0 } }).ok)
            assert.is_false(grid.plan({ center = "0,0,0" }).ok)
            assert.is_false(grid.plan({ origin = { x = 31000, y = 0, z = 0 } }).ok)
        end)
    end)

    describe("diagonal layout", function()
        local quadrants = { { x = 1, z = 1 }, { x = -1, z = 1 }, { x = -1, z = -1 }, { x = 1, z = -1 } }

        local function cells(offsets)
            local seen = {}
            for _, o in ipairs(offsets) do
                seen[o.dx .. "," .. o.dy .. "," .. o.dz] = true
            end
            return seen
        end

        it("lies on one sloped plane with the three viewer faces open", function()
            for _, f in ipairs(quadrants) do
                local r = grid.diagonal_offsets(120, 1, f)
                local seen = cells(r.offsets)
                assert.equals(11, r.width)
                assert.equals(11, r.rows)
                for _, o in ipairs(r.offsets) do
                    assert.equals(o.dx * f.x + o.dz * f.z - 6, o.dy)
                    assert.is_nil(seen[(o.dx - f.x) .. "," .. o.dy .. "," .. o.dz])
                    assert.is_nil(seen[o.dx .. "," .. o.dy .. "," .. (o.dz - f.z)])
                    assert.is_nil(seen[o.dx .. "," .. (o.dy + 1) .. "," .. o.dz])
                end
            end
        end)

        it("joins neighbors along edges, in rows and between rows", function()
            local r = grid.diagonal_offsets(100, 1)
            local function step(i, j)
                local a, b = r.offsets[i], r.offsets[j]
                local d = { math.abs(a.dx - b.dx), math.abs(a.dy - b.dy), math.abs(a.dz - b.dz) }
                table.sort(d)
                return d
            end
            for i = 1, 90 do
                if i % r.width ~= 0 then assert.same({ 0, 1, 1 }, step(i, i + 1)) end
                assert.same({ 0, 1, 1 }, step(i, i + r.width))
            end
        end)

        it("fills rows from the viewer's left", function()
            for _, f in ipairs(quadrants) do
                local o = grid.diagonal_offsets(9, 1, f).offsets
                -- Right of a viewer looking along (x, z) is (z, -x).
                local function right(q) return q.dx * f.z - q.dz * f.x end
                assert.is_true(right(o[1]) < right(o[2]) and right(o[2]) < right(o[3]))
            end
        end)

        it("starts at foot level, a few nodes away", function()
            add_nodes(9)
            local p = grid.plan({ feet = { x = 10, y = 20, z = 30 } })
            assert.equals("diagonal", p.layout_name)
            assert.equals(20, p.origin.y)
            for _, q in ipairs(p.positions) do
                assert.is_true((q.x - 10) + (q.z - 30) >= 6)
            end
            assert.equals(1, grid.plan({}).origin.y)
        end)

        it("puts liquid sources in the bottom row", function()
            add_nodes(4, { ["t:water"] = { description = "W", liquidtype = "source", drawtype = "liquid" } })
            local p = grid.plan({})
            assert.equals("t:water", p.names[1])
            assert.equals(p.origin.y, p.positions[1].y)
            assert.equals(5, #p.names)
        end)

        it("rises to the lowest height with no node in terrain", function()
            step_us = 0
            add_nodes(9)
            local real_get = core.get_node
            core.get_node = function(pos)
                if pos.y <= 5 then return { name = "t:ground" } end
                return real_get(pos)
            end
            local p = grid.plan({})
            local done
            grid.start(p, { on_done = function(r) done = r end })
            pump()
            assert.equals(5, done.lift)
            assert.equals(6, p.origin.y)
            assert.equals(9, done.placed)
            assert.equals(0, done.occupied)
        end)

        it("searches past the first window", function()
            step_us = 0
            add_nodes(4)
            local real_get = core.get_node
            core.get_node = function(pos)
                if pos.y <= 100 then return { name = "t:ground" } end
                return real_get(pos)
            end
            local done
            grid.start(grid.plan({}), { on_done = function(r) done = r end })
            pump()
            assert.equals(100, done.lift)
            assert.equals(4, done.placed)
        end)

        it("fails without placing when there is no room", function()
            add_nodes(4)
            core.get_node = function() return { name = "t:ground" } end
            local done
            grid.start(grid.plan({}), { on_done = function(r) done = r end })
            pump()
            assert.is_false(done.ok)
            assert.matches("No clear space", done.reason)
            assert.equals(0, #swapped)
            assert.is_false(grid.status().running)
        end)

        it("does not lift an explicit origin", function()
            add_nodes(4)
            local p = grid.plan({ origin = { x = 1, y = 2, z = 3 } })
            assert.is_nil(p.lift)
            assert.same({ x = 1, y = 2, z = 3 }, p.origin)
        end)
    end)

    describe("spiral layout", function()
        local CORE = "sbz_resources:the_core"

        local function add_core(n)
            add_nodes(n, { [CORE] = { description = "The Core" } })
        end

        it("walks a square spiral with a one-node gap", function()
            local o = grid.spiral_offsets(24, 2).offsets
            assert.same({ dx = 2, dy = 0, dz = 0 }, o[1])
            assert.same({ dx = 2, dy = 0, dz = 2 }, o[2])
            assert.same({ dx = 0, dy = 0, dz = 2 }, o[3])
            local seen = {}
            for i, c in ipairs(o) do
                seen[c.dx .. "," .. c.dz] = true
                assert.equals(0, c.dx % 2 + c.dz % 2)
                local ring = math.max(math.abs(c.dx), math.abs(c.dz))
                assert.equals(i <= 8 and 2 or 4, ring)
                if i > 1 then assert.equals(2, math.abs(c.dx - o[i - 1].dx) + math.abs(c.dz - o[i - 1].dz)) end
            end
            assert.is_nil(seen["0,0"])
            local n = 0
            for _ in pairs(seen) do
                n = n + 1
            end
            assert.equals(24, n)
        end)

        it("is level with The Core and never adds another", function()
            add_core(9)
            local p = grid.plan({ layout_name = "spiral" })
            assert.is_true(p.ok)
            assert.equals(9, #p.names)
            for i, q in ipairs(p.positions) do
                assert.are_not.equals(CORE, p.names[i])
                assert.equals(0, q.y)
            end
        end)

        it("moves past occupied spots, keeping every node", function()
            step_us = 0
            add_core(9)
            local real_get = core.get_node
            core.get_node = function(pos)
                if pos.x == 2 and pos.z == 0 then return { name = "t:built" } end
                return real_get(pos)
            end
            local p = grid.plan({ layout_name = "spiral" })
            local done
            grid.start(p, { on_done = function(r) done = r end })
            pump()
            assert.equals(9, done.placed)
            assert.equals(0, done.occupied)
            assert.same({ x = 2, y = 0, z = 2 }, p.positions[1])
        end)

        it("needs The Core to be registered", function()
            add_nodes(3)
            assert.matches("needs a center node", grid.plan({ layout_name = "spiral" }).reason)
        end)

        it("refuses an origin", function()
            add_core(3)
            local p = grid.plan({ layout_name = "spiral", origin = { x = 0, y = 0, z = 0 } })
            assert.is_false(p.ok)
        end)
    end)

    describe("status", function()
        it("starts idle", function()
            local s = grid.status()
            assert.is_true(s.ok)
            assert.is_false(s.running)
            assert.equals(0, s.placed)
        end)
    end)
end)
