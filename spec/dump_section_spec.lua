-- dump.lua's built-in section for the migrate mod, with a stubbed core.

local dir = debug.getinfo(1, "S").source:gsub("^@([^/])", "@./%1"):match("^@(.*)/spec/[^/]*$") or "."

describe("dump.lua built-in section", function()
    local function build(opts)
        opts = opts or {}
        opts.devkit = true
        return assert(loadfile(dir .. "/dump.lua"))(opts).build("t")
    end

    before_each(function()
        _G.core = {
            get_all_craft_recipes = function() return nil end,
            get_version = function() return { string = "5.x" } end,
            get_modnames = function() return {} end,
            registered_items = {},
            registered_nodes = {},
            registered_entities = {},
            registered_aliases = {},
            registered_lbms = {},
            registered_abms = {},
        }
        _G.table.copy = function(t)
            local r = {}
            for k, v in pairs(t) do r[k] = v end
            return r
        end
    end)

    after_each(function()
        _G.core, _G.migrate = nil, nil
    end)

    local function fake()
        return {
            report = function()
                return { entries = { { from = { "a:b" } } }, gates = {}, findings = {}, skipped = {}, dropped = {} }
            end,
            status = function() return { entries = 1, errors = 0, warnings = 2 } end,
            baked = function() return { mod = "legacy_content" } end,
        }
    end

    it("is empty for a game without the mod", function()
        local dump = build()
        assert.same({ present = false }, dump.migrate)
        assert.is_nil(dump.meta.baked)
    end)

    it("adds the report, its counts and the bake marker", function()
        _G.migrate = fake()
        local dump = build()
        assert.is_true(dump.migrate.present)
        assert.same({ entries = 1, errors = 0, warnings = 2 }, dump.migrate.counts)
        assert.same({ mod = "legacy_content" }, dump.meta.baked)
        assert.is_nil(dump.meta.dump_extra_error)
    end)

    it("records a failing report without failing the dump", function()
        _G.migrate = { report = function() error("boom") end }
        local dump = build()
        assert.is_false(dump.migrate.present)
        assert.truthy(dump.migrate.error:find("boom", 1, true))
        assert.is_nil(dump.meta.dump_extra_error)
    end)

    it("runs after the adapter and before the extras", function()
        local seen = {}
        build({
            adapter = { dump_extra = function(dump) seen[#seen + 1] = dump.migrate == nil end },
            extras = { { dump_extra = function(dump) seen[#seen + 1] = dump.migrate ~= nil end } },
        })
        assert.same({ true, true }, seen)
    end)
end)
