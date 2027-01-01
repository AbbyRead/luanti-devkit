-- dump.lua with Skyblock Zero's adapter, on a stubbed core table.

-- MIGRATE_SRC is the mod inside the game: <game>/mods/migrate.
local mods = assert(os.getenv("MIGRATE_SRC"), "set MIGRATE_SRC to <game>/mods/migrate") .. "/.."
local dir = (debug.getinfo(1, "S").source:match("^@(.*)/[^/]*$") or ".") .. "/../../.."

local function load_dump()
    local adapter = dofile(mods .. "/game_migrate/migrate_adapter.lua")
    return assert(loadfile(dir .. "/dump.lua"))({ adapter = adapter })
end

---@param t any
---@return any
local function deep_copy(t)
    if type(t) ~= "table" then return t end
    local r = {}
    for k, v in pairs(t) do r[k] = deep_copy(v) end
    return r
end

describe("dump.lua with the game adapter", function()
    local M, tmp
    local crafted -- names with a core craft

    ---@param path string
    ---@param text string
    local function write(path, text)
        local f = assert(io.open(path, "w"))
        f:write(text)
        f:close()
    end

    before_each(function()
        crafted, tmp = {}, nil
        _G.sbz_api = nil
        _G.core = {
            get_translator = function() return function(s) return s end end,
            register_chatcommand = function() end,
            register_on_mods_loaded = function() end,
            get_modpath = function() return nil end,
            get_all_craft_recipes = function(n) return crafted[n] and { {} } or nil end,
            get_version = function() return { string = "5.x" } end,
            get_modnames = function() return { "zeta", "alpha" } end,
            registered_items = {},
            registered_nodes = {},
            registered_entities = {},
            registered_aliases = {},
            registered_lbms = {},
            registered_abms = {},
        }
        _G.table.copy = deep_copy
        ---@diagnostic disable-next-line: duplicate-set-field
        _G.ItemStack = function(s) return { get_name = function() return s:match("^%S+") or "" end } end
        M = load_dump()
    end)

    after_each(function()
        _G.core, _G.sbz_api, _G.ItemStack = nil, nil, nil
        if tmp then os.remove(tmp .. "/init.lua") os.remove(tmp) end
    end)

    ---Register a node (and its item entry) in the stub.
    local function node(name, def)
        def.type = "node"
        core.registered_nodes[name] = def
        core.registered_items[name] = def
    end

    describe("accessible_nodes", function()
        it("returns sorted names of described nodes only", function()
            node("m:b", { description = "B" })
            node("m:a", { description = "A" })
            node("m:blank", { description = "" })
            node("m:none", {})
            core.registered_items["m:tool"] = { type = "tool", description = "T" }
            assert.same({ "m:a", "m:b" }, M.accessible_nodes())
        end)

        it("hides not_in_creative_inventory nodes by default", function()
            node("m:hidden", { description = "H", groups = { not_in_creative_inventory = 1 } })
            assert.same({}, M.accessible_nodes())
        end)

        it("keeps hidden nodes that a core craft produces", function()
            node("m:hidden", { description = "H", groups = { not_in_creative_inventory = 1 } })
            crafted["m:hidden"] = true
            assert.same({ "m:hidden" }, M.accessible_nodes())
        end)

        it("keeps hidden nodes that a machine craft produces", function()
            node("m:hidden", { description = "H", groups = { not_in_creative_inventory = 1 } })
            node("m:other", { description = "O", groups = { not_in_creative_inventory = 1 } })
            _G.sbz_api = { recipe = { registered_crafts = { { output = "m:hidden 3" }, { items = { "x" } } } } }
            assert.same({ "m:hidden" }, M.accessible_nodes())
        end)

        it("keeps hidden nodes listed in a progression unlock table", function()
            tmp = os.tmpname()
            os.remove(tmp)
            assert(os.execute("mkdir " .. tmp))
            write(tmp .. "/init.lua", '    ["m:quest"] = "qid_one",\n    ["m:plain"] = "not_a_quest",\n')
            ---@diagnostic disable-next-line: duplicate-set-field
            core.get_modpath = function() return tmp end
            for _, n in ipairs({ "m:quest", "m:plain" }) do
                node(n, { description = n, groups = { not_in_creative_inventory = 1 } })
            end
            assert.same({ "m:quest" }, M.accessible_nodes())
        end)
    end)

    describe("build", function()
        it("sorts items into categories with the accessibility flag", function()
            node("m:n", { description = "\27(c@#f00)Red\27E", groups = { cracky = 1 }, mod_origin = "mm" })
            core.registered_items["m:c"] = { type = "craft", description = "C" }
            core.registered_items["m:t"] = { type = "tool", description = "T" }
            core.registered_items["m:o"] = { type = "other", description = "" }
            local d = M.build("x")
            assert.same({
                callbacks = {},
                description = "Red",
                groups = { cracky = 1 },
                modname = "mm",
                player_accessible = true,
            }, d.nodes["m:n"])
            assert.is_not_nil(d.craftitems["m:c"])
            assert.is_not_nil(d.tools["m:t"])
            assert.is_false(d.other_items["m:o"].player_accessible)
        end)

        it("lists entity callbacks sorted and the visual", function()
            core.registered_entities["m:e"] = {
                on_step = print,
                on_activate = print,
                initial_properties = { visual = "cube" },
            }
            local e = M.build("x").entities["m:e"]
            assert.same({ "on_activate", "on_step" }, { e.callbacks[1], e.callbacks[2] })
            assert.equal("cube", e.visual)
            assert.equal("m", e.modname)
        end)

        it("copies aliases and sorts LBM and ABM entries", function()
            core.registered_aliases = { ["a:old"] = "a:new" }
            -- Partial defs on purpose.
            ---@type any
            local lbms = {
                { name = "z:lbm", nodenames = { "b", "a" }, run_at_every_load = true },
                { name = "a:lbm", nodenames = "c" },
            }
            ---@type any
            local abms = { { label = "abm", nodenames = { "n" }, interval = 1, chance = 2 } }
            core.registered_lbms = lbms
            core.registered_abms = abms
            local d = M.build("x")
            assert.same({ ["a:old"] = "a:new" }, d.aliases)
            assert.not_equal(core.registered_aliases, d.aliases)
            assert.equal("a:lbm", d.lbms[1].name)
            assert.same({ "a", "b" }, { d.lbms[2].nodenames[1], d.lbms[2].nodenames[2] })
            assert.is_false(d.lbms[1].run_at_every_load)
            assert.equal(2, d.abms[1].chance)
        end)

        it("records sorted mod names and the label", function()
            local d = M.build("47")
            assert.equal("47", d.meta.label)
            assert.same({ "alpha", "zeta" }, { d.meta.mods[1], d.meta.mods[2] })
            assert.equal("5.x", d.meta.engine)
        end)

        it("encodes to the same text on every run, with empty lists as []", function()
            node("m:b", { description = "B" })
            node("m:a", { description = "A" })
            local first = M.encode(M.build("x"))
            assert.equal(first, M.encode(M.build("x")))
            assert.matches('"abms":%[%]', M.encode(M.build("x"), 0))
            assert.is_true(first:find('"m:a"', 1, true) < first:find('"m:b"', 1, true))
        end)
    end)
    describe("added fields", function()
        -- Stacks with a metatable, as the engine's userdata have; strings stay strings.
        local stack_mt = {}
        stack_mt.__index = stack_mt
        function stack_mt:to_string() return self.str end
        function stack_mt:get_name() return self.str:match("^%S+") or "" end

        ---@param str string
        ---@return table
        local function fake_stack(str) return setmetatable({ str = str }, stack_mt) end

        before_each(function()
            ---@diagnostic disable-next-line: duplicate-set-field
            _G.ItemStack = function(v)
                if type(v) == "string" then return fake_stack(v) end
                return v
            end
        end)

        it("records stack_max", function()
            node("m:n", { description = "N", stack_max = 100 })
            assert.equal(100, M.build("x").nodes["m:n"].stack_max)
        end)

        it("records the commit when given", function()
            assert.equal("abc1234", M.build("x", "abc1234").meta.commit)
            assert.is_nil(M.build("x").meta.commit)
        end)

        describe("entity properties", function()
            it("resolves the flags with engine defaults", function()
                core.registered_entities["m:e"] = { initial_properties = { visual = "cube" } }
                local e = M.build("x").entities["m:e"]
                assert.is_false(e.physical)
                assert.is_true(e.pointable)
                assert.is_true(e.is_visible)
            end)

            it("reads initial_properties over legacy top-level fields", function()
                core.registered_entities["m:e"] = {
                    physical = true,
                    pointable = true,
                    visual = "sprite",
                    textures = { "a.png" },
                    initial_properties = { pointable = false, visual = "cube", static_save = false },
                }
                local e = M.build("x").entities["m:e"]
                assert.is_true(e.physical)
                assert.is_false(e.pointable)
                assert.same({ visual = "cube", textures = { "a.png" }, static_save = false }, e.initial_properties)
            end)

            it("keeps only plain data and skips functions", function()
                core.registered_entities["m:e"] = {
                    initial_properties = { collisionbox = { -1, -1, -1, 1, 1, 1 }, visual = print, mesh = "m.obj" },
                }
                local p = M.build("x").entities["m:e"].initial_properties
                assert.same({ -1, -1, -1, 1, 1, 1 }, p.collisionbox)
                assert.is_nil(p.visual)
                assert.equal("m.obj", p.mesh)
            end)

            it("leaves pipeworks entities without the added fields", function()
                _G.pipeworks = { luaentity = { registered_entities = { ["m:tube"] = { on_step = print } } } }
                local e = M.build("x").pipeworks_entities["m:tube"]
                _G.pipeworks = nil
                assert.is_nil(e.physical)
                assert.is_nil(e.initial_properties)
            end)
        end)

        describe("crafts", function()
            local function crafts(list) _G.sbz_api = { recipe = { registered_crafts = list } } end

            it("summarizes type, inputs and the first output, sorted", function()
                crafts({
                    { type = "melting", items = { "m:b" }, output = { fake_stack("m:z 2"), "m:extra" } },
                    { type = "crushing", items = "m:a 2", output = "m:y" },
                    { type = "crushing", items = { "m:a" }, output = "m:x" },
                })
                local list = M.build("x").crafts
                assert.equal(3, #list)
                assert.same({ type = "crushing", items = { "m:a" }, output = "m:x", outputs = 1 }, list[1])
                assert.same({ "m:a 2" }, { list[2].items[1] })
                assert.same({ type = "melting", items = { "m:b" }, output = "m:z 2", outputs = 2 }, list[3])
            end)

            it("is an empty list without sbz_api", function()
                assert.equal('"crafts":[]', M.encode(M.build("x"), 0):match('"crafts":%[%]'))
            end)

            it("marks hidden items accessible when the output is a list", function()
                node("m:h", { description = "H", groups = { not_in_creative_inventory = 1 } })
                crafts({ { type = "t", items = { "m:a" }, output = { fake_stack("m:h 2") } } })
                assert.is_true(M.build("x").nodes["m:h"].player_accessible)
            end)
        end)

        describe("migrate", function()
            it("is { present = false } without migrate", function()
                assert.same({ present = false }, M.build("x").migrate)
            end)

            it("copies the report and counts, with empty lists as arrays", function()
                _G.migrate = {
                    status = function() return { entries = 1, errors = 2, warnings = 3 } end,
                    report = function()
                        return {
                            entries = { { label = "m/a", from = {} } },
                            gates = {},
                            findings = {},
                            skipped = {},
                            dropped = {},
                            alias_owner = { ["o:old"] = "m/a" },
                        }
                    end,
                }
                local m = M.build("x").migrate
                _G.migrate = nil
                assert.is_true(m.present)
                assert.same({ entries = 1, errors = 2, warnings = 3 }, m.counts)
                assert.equal("m/a", m.alias_owner["o:old"])
                local text = M.encode({ migrate = m }, 0)
                assert.matches('"from":%[%]', text)
                assert.matches('"gates":%[%]', text)
            end)

            it("survives a failing report", function()
                _G.migrate = {
                    status = function() return {} end,
                    report = function() error("boom") end,
                }
                local m = M.build("x").migrate
                _G.migrate = nil
                assert.is_false(m.present)
                assert.matches("boom", m.error)
            end)
        end)
    end)
end)
