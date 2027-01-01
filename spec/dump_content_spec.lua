-- dump.lua: schema 3 item fields and inventory-guide recipes, with a stubbed core.

local dir = debug.getinfo(1, "S").source:gsub("^@([^/])", "@./%1"):match("^@(.*)/spec/[^/]*$") or "."

describe("dump.lua schema 3", function()
    local items, crafts

    before_each(function()
        items, crafts = {}, {}
        _G.core = {
            get_all_craft_recipes = function(n) return crafts[n] end,
            get_version = function() return { string = "5.x" } end,
            get_modnames = function() return {} end,
            registered_items = items,
            registered_nodes = items,
            registered_entities = {},
            registered_aliases = { ["m:old"] = "m:a" },
            registered_lbms = {},
            registered_abms = {},
        }
        _G.table.copy = function(t)
            local r = {}
            for k, v in pairs(t) do r[k] = v end
            return r
        end
        _G.ItemStack = function(s) return { get_name = function() return s:match("^%S+") or "" end } end
    end)

    after_each(function()
        _G.core, _G.ItemStack, _G.unified_inventory = nil, nil, nil
    end)

    local function build(opts)
        return assert(loadfile(dir .. "/dump.lua"))(opts or {}).build("t")
    end

    -- Register a def whose engine defaults are inherited, as the engine does.
    local function item(name, def, type)
        def.description = def.description or name
        items[name] = setmetatable(def, {
            __index = {
                type = type or "node",
                drawtype = (type or "node") == "node" and "normal" or nil,
                light_source = (type or "node") == "node" and 0 or nil,
                selection_box = (type or "node") == "node" and { type = "regular" } or nil,
                on_place = function() end,
            },
        })
    end

    it("records the new fields and its schema", function()
        local box = { type = "fixed", fixed = { -0.5, -0.5, -0.5, 0.5, 0, 0.5 } }
        item("m:a", {
            overlay_tiles = { "o.png" },
            special_tiles = { { name = "s.png" } },
            node_box = box,
            selection_box = { type = "fixed", fixed = { 0, 0, 0, 1, 1, 1 } },
            drop = { max_items = 1, items = { { items = { "m:b" } } } },
            light_source = 14,
            on_use = print,
            after_use = print,
        })
        local d = build()
        assert.equal(3, d.meta.schema)
        local e = d.nodes["m:a"]
        assert.same({ "o.png" }, e.overlay_tiles)
        assert.same({ { name = "s.png" } }, e.special_tiles)
        assert.same(box, e.node_box)
        assert.same({ 0, 0, 0, 1, 1, 1 }, e.selection_box.fixed)
        assert.same({ max_items = 1, items = { { items = { "m:b" } } } }, e.drop)
        assert.equal(14, e.light_source)
        assert.same({ "after_use", "on_use" }, { (table.unpack or unpack)(e.callbacks) })
    end)

    it("leaves out engine defaults and inherited callbacks", function()
        local box = { type = "fixed", fixed = { 0, 0, 0, 1, 1, 1 } }
        item("m:plain", {})
        -- The engine copies node_box into selection_box of a nodebox.
        item("m:copied", { drawtype = "nodebox", node_box = box, selection_box = box })
        item("m:regular", { drawtype = "nodebox", node_box = box, selection_box = { type = "regular" } })
        item("m:cube", { node_box = { type = "regular" } })
        local n = build().nodes
        assert.is_nil(n["m:plain"].light_source)
        assert.is_nil(n["m:plain"].selection_box)
        assert.same({}, { (table.unpack or unpack)(n["m:plain"].callbacks) })
        assert.is_nil(n["m:copied"].selection_box)
        -- An explicit regular box differs from what a reader would assume.
        assert.same({ type = "regular" }, n["m:regular"].selection_box)
        assert.is_nil(n["m:cube"].node_box)
    end)

    it("writes an empty callback list as []", function()
        item("m:a", {})
        local lib = assert(loadfile(dir .. "/dump.lua"))({})
        assert.truthy(lib.encode(lib.build("t")):find('"callbacks":[]', 1, true))
    end)

    describe("inventory-guide recipes", function()
        local function guide(recipes)
            _G.unified_inventory = { crafts_for = { recipe = recipes } }
        end

        before_each(function()
            item("m:a", {}, "craft")
            item("m:b", { groups = { not_in_creative_inventory = 1 } }, "craft")
            item("m:c", {}, "craft")
        end)

        it("adds them to made_by and used_in and unlocks the output", function()
            local r = { type = "punching", items = { "m:a" }, output = { "m:b 2", "m:c" } }
            guide({ ["m:b"] = { r }, ["m:c"] = { r } })
            local d = build()
            local str = "ui:punching: m:a -> m:b 2 + m:c"
            assert.same({ str }, { (table.unpack or unpack)(d.craftitems["m:b"].made_by) })
            assert.same({ str }, { (table.unpack or unpack)(d.craftitems["m:a"].used_in) })
            assert.is_true(d.craftitems["m:b"].player_accessible)
        end)

        it("keeps the order of a recipe with gaps", function()
            guide({ ["m:b"] = { { type = "ele_fab", items = { [1] = "m:a", [5] = "m:c" }, output = "m:b" } } })
            assert.equal("ui:ele_fab: m:a + m:c -> m:b", build().craftitems["m:b"].made_by[1])
        end)

        it("skips core and machine crafts it copied", function()
            crafts["m:b"] = { { type = "normal", width = 0, items = { "m:a", "m:c" } } }
            guide({
                ["m:b"] = { { type = "shapeless", width = 0, items = { "m:c", "m:old" }, output = "m:b 4" } },
                ["m:c"] = { { type = "crushing", items = { "m:a" }, output = "m:c" } },
            })
            local d = build({
                adapter = {
                    dump_extra = function(dump, lib)
                        lib.add_recipes(dump, { { kind = "crushing", items = { "m:a" }, output = "m:c" } })
                    end,
                },
            })
            assert.equal(1, #d.craftitems["m:b"].made_by)
            assert.equal("core:normal: m:a + m:c -> m:b", d.craftitems["m:b"].made_by[1])
            assert.same({ "crushing: m:a -> m:c" }, { (table.unpack or unpack)(d.craftitems["m:c"].made_by) })
        end)

        it("ignores recipes without an input or an output", function()
            guide({
                [""] = { { type = "fuel", items = { "m:a" }, output = "" } },
                ["m:b"] = { { items = {}, output = "m:b" } },
            })
            local d = build()
            assert.is_nil(d.craftitems["m:a"].used_in)
            assert.is_false(d.craftitems["m:b"].player_accessible)
        end)
    end)
end)
