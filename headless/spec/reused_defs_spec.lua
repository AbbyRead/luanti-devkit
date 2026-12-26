-- busted spec: run from the repo root, `busted headless/spec`.
local PATH = "compat/reused_defs.lua"
local DEFAULTS = { "nodedef_default", "craftitemdef_default", "tooldef_default", "noneitemdef_default" }

describe("compat reused_defs", function()
    local saved_core, fake
    local seen, logs

    before_each(function()
        saved_core = rawget(_G, "core")
        seen, logs = {}, {}
        fake = {
            register_item = function(name, def)
                seen[#seen + 1] = { name = name, def = def }
                -- Write to the definition, as the engine does.
                if type(def) == "table" then def.name = name end
                return "first", "second"
            end,
            log = function(level, msg) logs[#logs + 1] = { level = level, msg = msg } end,
        }
        for _, key in ipairs(DEFAULTS) do
            fake[key] = {}
        end
        rawset(_G, "core", fake)
        dofile(PATH)
    end)

    after_each(function()
        rawset(_G, "core", saved_core)
    end)

    local function register(def)
        fake.register_item("m:x", def)
        assert.equals(1, #seen)
        assert.equals("m:x", seen[1].name)
        return seen[1].def
    end

    for _, key in ipairs(DEFAULTS) do
        it("copies a definition that uses " .. key .. " and logs a warning", function()
            local def = setmetatable({ description = "d", groups = { a = 1 } }, { __index = fake[key] })
            local got = register(def)
            assert.is_false(rawequal(def, got))
            assert.is_nil(getmetatable(got))
            assert.equals("d", got.description)
            assert.equals(def.groups, got.groups)
            local msg = "[devkit_compat] reused_defs: copied the definition of m:x"
            assert.same({ { level = "warning", msg = msg } }, logs)
        end)
    end

    it("leaves the original untouched", function()
        local mt = { __index = fake.nodedef_default }
        local def = setmetatable({ description = "d" }, mt)
        register(def)
        assert.equals(mt, getmetatable(def))
        assert.is_nil(rawget(def, "name"))
        assert.equals("d", rawget(def, "description"))
    end)

    it("copies a definition on a mod's own base table and keeps the base", function()
        local base = { type = "craft" }
        local mt = { __index = base }
        local def = setmetatable({ description = "d" }, mt)
        local got = register(def)
        assert.is_false(rawequal(def, got))
        assert.equals("d", rawget(got, "description"))
        assert.equals(base, getmetatable(got).__index)
        assert.equals("craft", got.type)
        assert.equals(mt, getmetatable(def))
        assert.is_nil(rawget(def, "name"))
        assert.equals(1, #logs)
    end)

    local passthrough = {
        { "a plain table", { description = "d" } },
        { "a function __index", setmetatable({}, { __index = function() end }) },
        { "a metatable without __index", setmetatable({}, { __tostring = function() return "def" end }) },
        { "a string", "def" },
        { "a number", 7 },
        { "false", false },
    }
    for _, case in ipairs(passthrough) do
        it("passes " .. case[1] .. " through as is", function()
            local mt = getmetatable(case[2])
            assert.is_true(rawequal(case[2], register(case[2])))
            assert.equals(mt, getmetatable(case[2]))
            assert.same({}, logs)
        end)
    end

    it("passes nil through", function()
        assert.is_nil(register(nil))
        assert.same({}, logs)
    end)

    it("forwards every return value", function()
        for _, def in ipairs({ {}, setmetatable({}, { __index = fake.tooldef_default }) }) do
            assert.same({ "first", "second" }, { fake.register_item("m:x", def) })
        end
    end)
end)
