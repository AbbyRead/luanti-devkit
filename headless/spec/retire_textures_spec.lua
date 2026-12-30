-- busted spec: run from the devkit root, `busted headless/spec`.
local PATH = "headless/devkit_suites/retire_textures.lua"

-- Run the suite over N stand-ins with a missing texture; return the failures.
local function run(n)
    local items = {}
    for i = 1, n do
        items["m:item" .. i] = { _migrate = "x", inventory_image = "gone.png" }
    end
    rawset(_G, "core", {
        registered_items = items,
        get_modnames = function() return {} end,
        get_modpath = function() end,
    })
    local fails = {}
    dofile(PATH)({ fail = function(msg) fails[#fails + 1] = msg end })
    return fails
end

describe("retire_textures", function()
    after_each(function() rawset(_G, "core", nil) end)

    -- Run the suite over ITEMS; return pass, details and failures.
    local function suite(items)
        rawset(_G, "core", {
            registered_items = items,
            get_modnames = function() return {} end,
            get_modpath = function() end,
        })
        local fails = {}
        local ok, details = dofile(PATH)({ fail = function(msg) fails[#fails + 1] = msg end })
        return ok, details, fails
    end

    it("passes a game with no stand-ins, but says nothing was checked", function()
        local ok, details = suite({})
        assert.is_true(ok)
        assert.is_true(details.nothing_checked)
        assert.same({ "textures: no item has `_migrate`, so there are no inert stand-ins "
            .. "(migrate is not loaded and no baked mod registered one)" }, details.not_checked)
    end)

    it("assumes the engine's placeholder textures and names them", function()
        local ok, details, fails = suite({ ["m:a"] = { _migrate = "x", inventory_image = "unknown_item.png" } })
        assert.is_true(ok)
        assert.same({}, fails)
        assert.equals(0, details.checked)
        assert.is_true(details.nothing_checked)
        assert.same({ "unknown_item.png: engine textures, assumed present (a headless server has no copy)" },
            details.not_checked)
    end)

    it("fails stand-ins that name no texture", function()
        local ok, _, fails = suite({ ["m:a"] = { _migrate = "x" } })
        assert.is_false(ok)
        assert.same({ "1 inert stand-ins name no texture" }, fails)
    end)

    it("names the first stand-ins and counts the rest", function()
        assert.same({ "5 inert stand-ins reference missing textures: m:item1, m:item2, m:item3 (+2 more)" }, run(5))
    end)

    it("adds no count when every name fits", function()
        assert.same({ "3 inert stand-ins reference missing textures: m:item1, m:item2, m:item3" }, run(3))
    end)
end)
