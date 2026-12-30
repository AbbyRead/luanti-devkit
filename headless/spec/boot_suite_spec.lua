-- Suite boot on a stubbed core: it waits out the run time before checking.

local root = debug.getinfo(1, "S").source:match("^@(.*)headless/spec/") or "./"

describe("suite boot", function()
    after_each(function() _G.core = nil end)

    local function run(setting, uptime)
        local got = {}
        _G.core = {
            settings = { get = function() return setting end },
            get_server_uptime = function() return uptime end,
            after = function(delay, fn) got.delay, got.job = delay, fn end,
            get_modnames = function() return { "m" } end,
            registered_items = {},
            registered_nodes = { ["m:n"] = {} },
            registered_entities = {},
            registered_aliases = {},
            registered_lbms = {},
            registered_abms = {},
        }
        local log = {}
        local suite = dofile(root .. "headless/selftest/suites/boot.lua")
        got.returned = suite({
            mods_loaded = true,
            read_log = function() return log end,
            finish = function(ok) got.ok = ok end,
        })
        return got, log
    end

    it("runs for 2 s of uptime by default", function()
        local got = run(nil, 0.5)
        assert.are.equal("async", got.returned)
        assert.are.equal(1.5, got.delay)
        assert.is_nil(got.ok)
    end)

    it("takes the run time from the setting", function()
        assert.are.equal(9, run("10", 1).delay)
        assert.are.equal(0, run("1", 3).delay)
        assert.are.equal(2, run("soon", 0).delay)
    end)

    it("fails on an error logged during the wait", function()
        local got, log = run(nil, 0)
        log[1] = "ERROR[Server]: late"
        got.job()
        assert.is_false(got.ok)
    end)
end)
