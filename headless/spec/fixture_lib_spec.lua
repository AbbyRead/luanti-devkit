-- busted spec: run from the repo root, `busted headless/spec`.
local lib = dofile("headless/selftest/fixture_lib.lua")

local function stack(name, count)
    return {
        is_empty = function() return name == "" end,
        get_name = function() return name end,
        get_count = function() return count or 1 end,
    }
end

-- Fake inventory: ordered slots per list, add_item fills the first empty slot.
local function fake_inv(sizes)
    local lists = {}
    for l, n in pairs(sizes) do
        lists[l] = {}
        for i = 1, n do
            lists[l][i] = stack("")
        end
    end
    local inv = {}
    function inv.add_item(_, l, s)
        for i, cur in ipairs(lists[l]) do
            if cur:is_empty() then
                lists[l][i] = s
                return stack("")
            end
        end
        return s
    end
    function inv.get_list(_, l) return lists[l] end
    function inv.set_stack(_, l, i, s) lists[l][i] = s end
    function inv.get_lists() return lists end
    function inv.get_size(_, l) return #lists[l] end
    return inv
end

describe("fixture_lib", function()
    it("lays a grid out by rows", function()
        local g = lib.grid(5, { x = 10, y = 2, z = -4 }, 3, 2)
        assert.same({ x = 10, y = 2, z = -4 }, g[1])
        assert.same({ x = 13, y = 2, z = -4 }, g[2])
        assert.same({ x = 10, y = 2, z = 2 }, g[5])
    end)

    it("fills a list and reports what did not fit", function()
        local inv = fake_inv({ main = 2 })
        local placed, skipped = lib.fill_list(inv, "main", { "a:x", "a:y", "a:z" }, stack)
        assert.same({ "a:x", "a:y" }, placed)
        assert.same({ "a:z" }, skipped)
        assert.same({ ["a:x"] = 1, ["a:y"] = 1 }, lib.count_list(inv, "main"))
    end)

    it("pads empty slots with the stored stacks", function()
        local inv = fake_inv({ main = 5, none = 2 })
        lib.fill_list(inv, "main", { "a:x", "a:y" }, stack)
        lib.pad_list(inv, "main")
        lib.pad_list(inv, "none")
        assert.same({ ["a:x"] = 3, ["a:y"] = 2 }, lib.count_list(inv, "main"))
        assert.same({}, lib.count_list(inv, "none"))
    end)

    it("snapshots every list", function()
        local inv = fake_inv({ src = 1, dst = 2 })
        lib.fill_list(inv, "dst", { "a:x" }, stack)
        local s = lib.snapshot_lists(inv)
        assert.equals(2, s.dst.size)
        assert.same({ ["a:x"] = 1 }, s.dst.counts)
        assert.same({}, s.src.counts)
    end)

    it("writes a value the same way whatever its key order", function()
        local a, b = {}, {}
        a.x, a.y = 1, { "p", "q" }
        b.y, b.x = { "p", "q" }, 1
        assert.equals(lib.canonical(a), lib.canonical(b))
        assert.equals('{x=1,y={1="p",2="q"}}', lib.canonical(a))
    end)

    it("classifies entity outcomes", function()
        assert.equals("spawn_failed", (lib.entity_outcome(false, nil, false)))
        assert.equals("on_activate_error", (lib.entity_outcome(true, "boom", true)))
        assert.equals("self_removed", (lib.entity_outcome(true, nil, false)))
        assert.equals("self_removed", (lib.entity_outcome(false, nil, false, true)))
        assert.equals("spawn_failed", (lib.entity_outcome(false, "x\ntrace", false, true)))
        assert.equals("x", select(2, lib.entity_outcome(false, "x\ntrace", false)))
        assert.equals("alive", (lib.entity_outcome(true, nil, true)))
    end)

    describe("verify", function()
        local manifest = {
            items = { "a:x" },
            nodes = {
                { name = "s:chest", role = "storage", pos = { x = 0, y = 0, z = 0 },
                  lists = { main = { size = 2, counts = { ["a:x"] = 1 } } } },
            },
            entities = {
                { name = "e:one", status = "alive", count = 1 },
                { name = "e:two", status = "self_removed", count = 0 },
                { name = "e:three", status = "on_activate_error", count = 1 },
            },
        }
        local function probe(over)
            local p = {
                node_name = function() return "s:chest" end,
                list_counts = function() return { ["a:x"] = 1 } end,
                entity_counts = function() return { ["e:one"] = 1, ["e:three"] = 1 } end,
            }
            for k, v in pairs(over or {}) do
                p[k] = v
            end
            return p
        end

        it("passes when everything agrees", function()
            local checks, bad = lib.verify(manifest, probe())
            assert.same({}, bad)
            for _, ok in pairs(checks) do
                assert.is_true(ok)
            end
        end)

        it("flags a changed node, list and entity count", function()
            local checks, bad = lib.verify(manifest, probe({
                node_name = function() return "air" end,
                list_counts = function() return { ["a:x"] = 2 } end,
                entity_counts = function() return {} end,
            }))
            assert.is_false(checks.nodes_present)
            assert.is_false(checks.lists_match)
            assert.is_false(checks.entities_match)
            assert.equals(3, #bad)
            -- e:three is a gap: its count change is a drift, not a mismatch.
            local _, _, drifts = lib.verify(manifest, probe({
                entity_counts = function() return { ["e:one"] = 1, ["e:two"] = 2 } end,
            }))
            assert.equals(2, #drifts)
        end)

        it("tells two wrong list contents apart", function()
            local function seen(counts)
                local _, _, _, actual = lib.verify(manifest, probe({ list_counts = function() return counts end }))
                return actual.lists
            end
            assert.same({ "0,0,0 main: a:x=2 a:y=1" }, seen({ ["a:y"] = 1, ["a:x"] = 2 }))
            assert.same({ "0,0,0 main: (empty)" }, seen({}))
            assert.same({ "0,0,0 main: (no list)" }, seen(nil))
            assert.same({}, seen({ ["a:x"] = 1 }))
        end)

        it("records every entity, converted ones included", function()
            local function seen(list)
                local _, _, _, actual = lib.verify(manifest, probe({ all_entities = function() return list end }))
                return actual.entities
            end
            assert.same({ "new:rock emitter", "new:rock emitter", "node:display" }, seen({
                { name = "node:display" },
                { name = "new:rock", data = "emitter" },
                { name = "new:rock", data = "emitter" },
            }))
            assert.same({}, seen({}))
        end)

        it("reports known drift without failing", function()
            local checks, bad, drifts = lib.verify(manifest, probe({ node_name = function() return "s:off" end }),
                { ["s:chest"] = "s:off" })
            assert.same({}, bad)
            assert.is_true(checks.nodes_present)
            assert.equals(1, #drifts)
            local _, bad2 = lib.verify(manifest, probe({ node_name = function() return "s:other" end }),
                { ["s:chest"] = "s:off" })
            assert.equals(1, #bad2)
        end)

        it("reports a listed entity's count change as drift, not a mismatch", function()
            local entities_gone = function() return { ["e:two"] = 2 } end
            local checks = lib.verify(manifest, probe({ entity_counts = entities_gone }))
            assert.is_false(checks.entities_match)
            local checks2, bad2, drifts2 = lib.verify(manifest, probe({ entity_counts = entities_gone }), nil,
                { ["e:one"] = "consumes itself" })
            assert.is_true(checks2.entities_match)
            assert.same({}, bad2)
            local listed = false
            for _, d in ipairs(drifts2) do
                listed = listed or d:find("e:one", 1, true) ~= nil
            end
            assert.is_true(listed)
        end)

        it("reads null lists and counts (empty tables) as empty", function()
            local m = {
                items = {},
                nodes = { { name = "s:chest", role = "legacy", pos = { x = 0, y = 0, z = 0 }, lists = { main = {} } } },
            }
            local checks, bad = lib.verify(m, probe({ list_counts = function() return {} end }))
            assert.same({}, bad)
            assert.is_true(checks.lists_match)
            local bare = { nodes = { { name = "s:chest", pos = { x = 0, y = 0, z = 0 } } } }
            assert.is_true(lib.verify(bare, probe()).nodes_present)
        end)

        it("flags an item missing from storage", function()
            local m = { items = { "a:x", "a:y" }, nodes = manifest.nodes, entities = {} }
            local checks = lib.verify(m, probe())
            assert.is_false(checks.items_in_storage)
        end)
    end)
end)
