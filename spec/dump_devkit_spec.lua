-- Devkit-only pcall around adapter.dump_extra, with a stubbed core.

local dir = debug.getinfo(1, "S").source:match("^@(.*)/spec/[^/]*$") or "."

describe("dump.lua dump_extra handling", function()
    local function load_dump(opts)
        return assert(loadfile(dir .. "/dump.lua"))(opts)
    end

    before_each(function()
        _G.core = {
            get_all_craft_recipes = function() return nil end,
            get_version = function() return { string = "5.x" } end,
            get_modnames = function() return { "b", "a" } end,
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
        _G.ItemStack = function(s)
            return { get_name = function() return s:match("^%S+") or "" end }
        end
    end)

    after_each(function()
        _G.core, _G.ItemStack = nil, nil
    end)

    it("records the error in meta on the devkit path", function()
        local lib = load_dump({
            devkit = true,
            adapter = { dump_extra = function() error("boom") end },
        })
        local dump = lib.build("t")
        assert.truthy(dump.meta.dump_extra_error:find("boom", 1, true))
    end)

    it("keeps a succeeding dump_extra untouched on the devkit path", function()
        local called
        local lib = load_dump({
            devkit = true,
            adapter = { dump_extra = function() called = true end },
        })
        local dump = lib.build("t")
        assert.is_true(called)
        assert.is_nil(dump.meta.dump_extra_error)
    end)

    it("still raises without the devkit flag", function()
        local lib = load_dump({ adapter = { dump_extra = function() error("boom") end } })
        assert.has_error(function() lib.build("t") end)
    end)

    it("returns the dump_extra error as 2nd value of accessible_nodes", function()
        local lib = load_dump({
            devkit = true,
            adapter = { dump_extra = function() error("boom") end },
        })
        local names, err = lib.accessible_nodes()
        assert.same({}, names)
        assert.truthy(err:find("boom", 1, true))
    end)

    it("returns no error from accessible_nodes when dump_extra works", function()
        local lib = load_dump({ devkit = true, adapter = { dump_extra = function() end } })
        local _, err = lib.accessible_nodes()
        assert.is_nil(err)
    end)

    it("runs extras after the adapter, without replacing it", function()
        local seen = {}
        local lib = load_dump({
            devkit = true,
            adapter = { dump_extra = function() seen[#seen + 1] = "adapter" end },
            extras = { { dump_extra = function(dump, l)
                seen[#seen + 1] = "extra"
                dump.meta.added = l.array()
            end }, {} },
        })
        local dump = lib.build("t")
        assert.same({ "adapter", "extra" }, seen)
        assert.same({}, dump.meta.added)
    end)

    it("keeps every error when the adapter and an extra both fail", function()
        local lib = load_dump({
            devkit = true,
            adapter = { dump_extra = function() error("boom") end },
            extras = { { dump_extra = function() error("bang") end } },
        })
        local err = lib.build("t").meta.dump_extra_error
        assert.truthy(err:find("boom", 1, true))
        assert.truthy(err:find("bang", 1, true))
    end)

    it("builds with no adapter", function()
        local dump = load_dump({ devkit = true }).build("t")
        assert.is_nil(dump.meta.dump_extra_error)
    end)
end)
