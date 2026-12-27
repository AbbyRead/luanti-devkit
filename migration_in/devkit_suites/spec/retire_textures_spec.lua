-- busted spec: run from the repo root, `busted mods/migrate/tools/devkit_suites/spec`.
local PATH = "mods/migrate/tools/devkit_suites/retire_textures.lua"

-- Run the suite over N stand-ins with a missing texture; return the failures.
local function run(n)
    local items = {}
    for i = 1, n do
        items["m:item" .. i] = { _migrate = "x", inventory_image = "gone.png" }
    end
    rawset(_G, "core", {
        registered_items = items,
        get_modnames = function() return {} end,
    })
    local fails = {}
    dofile(PATH)({ fail = function(msg) fails[#fails + 1] = msg end })
    return fails
end

describe("retire_textures", function()
    after_each(function() rawset(_G, "core", nil) end)

    it("passes on a game with no stand-ins", function()
        rawset(_G, "core", { registered_items = {}, get_modnames = function() return {} end })
        assert.is_true((dofile(PATH)({ fail = error })))
    end)

    it("names the first stand-ins and counts the rest", function()
        assert.same({ "5 inert stand-ins reference missing textures: m:item1, m:item2, m:item3 (+2 more)" }, run(5))
    end)

    it("adds no count when every name fits", function()
        assert.same({ "3 inert stand-ins reference missing textures: m:item1, m:item2, m:item3" }, run(3))
    end)
end)
