-- Suite load on a stubbed core: alias chains, dropped names, and the checks
-- that appear only with the migrate mod.

local root = debug.getinfo(1, "S").source:match("^@(.*)headless/spec/") or "./"

describe("suite load", function()
    local real_open, real_dofile = io.open, dofile

    after_each(function()
        rawset(io, "open", real_open)
        _G.dofile = real_dofile
        _G.core, _G.vector, _G.ItemStack, _G.migrate = nil, nil, nil, nil
    end)

    -- opts: placed, stacks (names), aliases, dropped (with the mod), phase.
    local function run(opts)
        local nodes, stacks = {}, {}
        for i, name in ipairs(opts.placed or {}) do nodes[i] = { name = name, pos = { x = i, y = 0, z = 0 } } end
        for _, name in ipairs(opts.stacks or {}) do stacks[name] = 1 end

        rawset(io, "open", function(path, mode)
            if path ~= "WORLD/fixture_manifest.json" then return real_open(path, mode) end
            return { read = function() return "{}" end, close = function() end }
        end)
        local lib = {
            pos_key = function(p) return p.x .. "," .. p.y .. "," .. p.z end,
            sorted_keys = function(t)
                local keys = {}
                for k in pairs(t) do keys[#keys + 1] = k end
                table.sort(keys)
                return keys
            end,
            count_list = function() return stacks end,
        }
        _G.dofile = function(path)
            if path == "DEVKIT/fixture_lib.lua" then return lib end
            return real_dofile(path)
        end

        local mod = opts.dropped ~= nil
        if mod then _G.migrate = { dropped_names = function() return opts.dropped end } end
        local function no_value() return nil end
        _G.vector = { zero = function() return { x = 0, y = 0, z = 0 } end }
        _G.ItemStack = function(name) return { get_name = function() return name end } end
        _G.core = {
            registered_nodes = {},
            registered_items = { ["m:new"] = {} },
            registered_entities = {},
            registered_aliases = opts.aliases or {},
            settings = {
                get = function(_, key) return key == "devkit_load_phase" and opts.phase or nil end,
                get_bool = function(_, _, default) return default end,
            },
            get_modpath = function(name)
                if name == "devkit_selftest" then return "DEVKIT" end
                return name == "migrate" and mod and "MIGRATE" or nil
            end,
            parse_json = function() return { nodes = nodes, entities = {} } end,
            forceload_block = function() end,
            after = function(_, fn) fn() end,
            get_node = function(pos) return { name = opts.placed[pos.x] } end,
            get_meta = function()
                local lists = opts.stacks and { main = {} } or {}
                return { get_inventory = function() return { get_lists = function() return lists end } end }
            end,
            get_objects_inside_radius = function() return {} end,
            get_all_craft_recipes = function() return { { items = opts.inputs or {}, output = "m:new" } } end,
        }

        local ok, results, asked = nil, nil, {}
        local passed, returned = real_dofile(root .. "headless/selftest/suites/load.lua")({
            worldpath = "WORLD",
            read_log = function() return { "[migrate] ready" } end,
            data = function(name)
                asked[#asked + 1] = name
                return {}
            end,
            finish = function(p, r) ok, results = p, r end,
        })
        if passed ~= "async" then ok, results = passed, returned end
        return ok, results, asked
    end

    local CHAIN = { ["m:a"] = "m:b", ["m:b"] = "m:new" }

    it("passes a node with a one-hop alias", function()
        local ok, results = run({ placed = { "m:b" }, aliases = CHAIN })
        assert.is_true(ok)
        assert.same({}, results.replay.nodes.node_bad)
    end)

    it("fails a node behind an alias chain", function()
        local ok, results = run({ placed = { "m:a" }, aliases = CHAIN })
        assert.is_false(ok)
        assert.same({ "m:a -> m:a" }, results.replay.nodes.node_bad)
    end)

    -- The engine has applied one hop by the time the suite reads a stack.
    it("fails a stack whose read name still leads into a chain", function()
        local ok, results = run({ placed = { "m:new" }, stacks = { "m:a" }, aliases = CHAIN })
        assert.is_false(ok)
        assert.same({ "m:a" }, results.replay.nodes.unknown_stacks)
    end)

    it("fails a recipe input behind an alias chain", function()
        local ok, results = run({ phase = "extras", inputs = { "m:a" }, aliases = CHAIN })
        assert.is_false(ok)
        assert.equals(1, #results.recipes.missing)
    end)

    it("adds no migration checks without the mod", function()
        local ok, results, asked = run({ placed = { "m:dead" } })
        assert.is_false(ok)
        assert.is_nil(results.checks.no_stub_objects_left)
        assert.is_nil(results.ported_setting)
        assert.is_nil(results.replay.nodes.dropped_nodes)
        assert.is_nil(results.replay.entities.stub_objects)
        assert.is_nil(results.log.migrate)
        assert.same({ "load" }, asked)
    end)

    it("leaves a dropped node and stack unknown without failing", function()
        local ok, results = run({ placed = { "m:dead" }, stacks = { "m:dead" }, dropped = { "m:dead" } })
        assert.is_true(ok)
        assert.same({ "m:dead" }, results.replay.nodes.dropped_nodes)
        assert.same({ "m:dead" }, results.replay.nodes.dropped_stacks)
        assert.is_true(results.checks.no_stub_objects_left)
        assert.equals(1, results.log.n_migrate)
    end)

    it("runs the failure cases in extras with the mod", function()
        local ok, results, asked = run({ phase = "extras", dropped = {} })
        assert.is_true(ok)
        assert.is_true(results.checks.failure_path_as_expected)
        assert.same({ "load", "load_failures" }, asked)
    end)
end)
