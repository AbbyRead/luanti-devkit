-- Suite load_migrate: a declared dropped node left in the world is not a failure.
-- Runs the suite on a stubbed core, without an engine. MIGRATE_SRC is the mod.

local dir = assert(os.getenv("MIGRATE_SRC"), "set MIGRATE_SRC to the migrate mod")
local game = debug.getinfo(1, "S").source:gsub("^@([^/])", "@./%1"):match("^@(.*)/spec/[^/]*$")
local devkit = game .. "/../.."

-- The game's entries for the names releases 18 and 36 place as nodes.
local MIGRATIONS = [[
return {
    schema = 2,
    migrations = {
        {
            swap = "sbz_power:interactor",
            since = 36,
            gone = "deprecated cheat node, no recipe, hidden from creative",
            decided = "2026-12-19",
        },
        {
            swap = { "voxelmodel:table", "voxelmodel:voxel", "voxelmodel:cat" },
            since = 41,
            gone = "test content, no recipe, hidden from creative; the cat entity never saved",
            decided = "2026-12-19",
        },
    },
}
]]

describe("load_migrate dropped nodes", function()
    local real_open, real_dofile = io.open, dofile

    after_each(function()
        rawset(io, "open", real_open)
        _G.dofile = real_dofile
        _G.migrate = nil
    end)

    -- cases: { { placed = name, now = name }, ... }; `now` defaults to `placed`.
    local function replay(tag, cases, baked)
        local nodes, world = {}, {}
        for i, case in ipairs(cases) do
            nodes[i] = { name = case.placed, pos = { x = i, y = 0, z = 0 } }
            world[i] = case.now or case.placed
        end

        local files = {
            ["WORLD/fixture_manifest.json"] = "{}",
            ["GAME/migrations.lua"] = MIGRATIONS,
        }
        rawset(io, "open", function(path, mode)
            local text = files[path]
            if not text then return real_open(path, mode) end
            return { read = function() return text end, close = function() end }
        end)

        -- Stand in for devkit's fixture_lib.
        local lib = {
            sorted_keys = function(t)
                local keys = {}
                for k in pairs(t) do keys[#keys + 1] = k end
                table.sort(keys)
                return keys
            end,
            pos_key = function(p) return p.x .. "," .. p.y .. "," .. p.z end,
        }
        _G.dofile = function(path)
            if path == "DEVKIT/fixture_lib.lua" then return lib end
            return real_dofile(path)
        end

        local paths = { devkit_selftest = "DEVKIT", migrate = dir, game_migrate = "GAME" }
        _G.migrate = real_dofile(dir .. "/api.lua")({
            core = { registered_aliases = {}, registered_entities = {} },
            load = function(name) return real_dofile(dir .. "/" .. name .. ".lua") end,
            modnames = function() return { "game_migrate" } end,
            modpath = function(name) return paths[name] end,
            read_file = function(path) return files[path] end,
            load_code = function() return nil end,
            log = function() end,
            now = function() return 0 end,
            baked = baked and { mod = "baked", marker = { set = {}, names = {} } } or nil,
        })
        _G.migrate.start()
        local function no_value() return nil end
        _G.vector = { zero = function() return { x = 0, y = 0, z = 0 } end }
        _G.core = {
            registered_nodes = {},
            registered_items = {},
            registered_entities = {},
            registered_aliases = {},
            settings = { get = no_value, get_bool = function(_, _, default) return default end },
            get_modpath = function(name) return paths[name] end,
            get_modnames = function() return { "game_migrate" } end,
            parse_json = function() return { tag = tag, nodes = nodes, entities = {} } end,
            forceload_block = function() end,
            after = function(_, fn) fn() end,
            get_node = function(pos) return { name = world[pos.x] } end,
            get_meta = function()
                return { get_inventory = function() return { get_lists = function() return {} end } end }
            end,
            get_objects_inside_radius = function() return {} end,
        }

        local ok, results
        local suite = real_dofile(devkit .. "/headless/devkit_suites/load_migrate.lua")
        suite({
            worldpath = "WORLD",
            read_log = function() return {} end,
            data = function(name) return real_dofile(game .. "/util_headless/suites/" .. name .. "_data.lua") end,
            finish = function(passed, r) ok, results = passed, r end,
        })
        return ok, results
    end

    for _, release in ipairs({
        { tag = "18", name = "sbz_power:interactor" },
        { tag = "36", name = "voxelmodel:voxel" },
    }) do
        it("passes release " .. release.tag .. " with " .. release.name .. " left in place", function()
            local ok, results = replay(release.tag, { { placed = release.name } })
            assert.is_true(ok)
            assert.is_true(results.checks.nodes_known)
            for _, phase in ipairs({ results.replay, results.final }) do
                assert.same({}, phase.nodes.node_bad)
                assert.same({ release.name }, phase.nodes.dropped_nodes)
            end
        end)
    end

    it("knows the dropped names of manifests a bake skips", function()
        local ok, results = replay("18", { { placed = "sbz_power:interactor" } }, true)
        assert.same({}, _G.migrate.report().dropped)
        assert.is_true(ok)
        assert.same({ "sbz_power:interactor" }, results.replay.nodes.dropped_nodes)
    end)

    it("fails an unknown node without a dropped declaration", function()
        local ok, results = replay("18", { { placed = "sbz_power:undeclared" } })
        assert.is_false(ok)
        assert.same({ "sbz_power:undeclared -> sbz_power:undeclared" }, results.replay.nodes.node_bad)
        assert.same({}, results.replay.nodes.dropped_nodes)
    end)

    it("fails a node that changed into a dropped name", function()
        local ok, results = replay("36", { { placed = "voxelmodel:table", now = "voxelmodel:voxel" } })
        assert.is_false(ok)
        assert.same({ "voxelmodel:table -> voxelmodel:voxel" }, results.replay.nodes.node_bad)
        assert.same({}, results.replay.nodes.dropped_nodes)
    end)
end)
