-- busted spec: run from the repo root, `busted headless/spec`.
local lib = dofile("headless/migrate_selftest/world_summary.lua")

local regs = {
    ["a:stone"] = { drawtype = "normal" },
    ["a:water_flowing"] = { liquidtype = "flowing", drawtype = "flowingliquid" },
    ["a:odd"] = { drawtype = "color" },
}
local function placeable(name)
    return name == "a:stone"
end

describe("world_summary", function()
    it("takes a layout name", function()
        assert.equals("spiral", lib.parse_args({ "layout=spiral" }).layout)
        assert.is_nil(lib.parse_args({ "layout=" }))
    end)

    it("takes one center or origin", function()
        assert.equals("0,200,0", lib.parse_args({ "center=0,200,0" }).center)
        assert.equals("-1,2,-3", lib.parse_args({ "origin=-1,2,-3", "scope=all" }).origin)
        assert.is_nil(lib.parse_args({ "origin=1,2" }))
        assert.is_nil(lib.parse_args({ "origin=a,b,c" }))
        assert.is_nil(lib.parse_args({ "center=0,0,0", "origin=0,0,0" }))
    end)

    it("records the grid area", function()
        local s = lib.build({ origin = "(0,2,0)", maxp = "(3,3,3)" })
        assert.equals("(0,2,0)", s.origin)
        assert.equals("(3,3,3)", s.maxp)
    end)

    it("explains skip reasons", function()
        assert.is_nil(lib.skip_reason(regs["a:stone"], true))
        assert.equals("not registered", lib.skip_reason(nil, false))
        assert.equals("flowing liquid", lib.skip_reason(regs["a:water_flowing"], false))
        assert.equals("drawtype color not placeable", lib.skip_reason(regs["a:odd"], false))
        assert.equals("drawtype normal not placeable", lib.skip_reason({}, false))
    end)

    it("splits names into candidates and sorted skips", function()
        local names = { "a:stone", "a:odd", "a:gone", "a:water_flowing" }
        local candidates, skipped = lib.split(names, regs, placeable)
        assert.same({ "a:stone" }, candidates)
        assert.same({ "a:gone", "a:odd", "a:water_flowing" }, { skipped[1].name, skipped[2].name, skipped[3].name })
        assert.equals("not registered", skipped[1].reason)
    end)

    it("builds an ok summary with exact counts", function()
        local s = lib.build({ accessible = 5, placed = 4, occupied = 0, skipped = { { name = "x", reason = "r" } },
            devkit_version = 1, rule = "adapter: x" })
        assert.equals(lib.FORMAT, s.format)
        assert.equals("ok", s.outcome)
        assert.equals(1, s.skipped_count)
        assert.equals(0, s.vanished_count)
        assert.is_false(s.skipped_truncated)
        assert.is_nil(lib.failure(s))
    end)

    it("caps listed entries but keeps counts", function()
        local many = {}
        for i = 1, lib.MAX_LISTED + 7 do
            many[i] = { name = "n" .. i, reason = "r" }
        end
        local s = lib.build({ placed = 1, skipped = many })
        assert.equals(lib.MAX_LISTED, #s.skipped)
        assert.equals(lib.MAX_LISTED + 7, s.skipped_count)
        assert.is_true(s.skipped_truncated)
    end)

    it("fails on emerge problems and empty grids", function()
        local extra = lib.build({ placed = 3, dump_extra_error = "boom" })
        assert.equals("unsupported", extra.outcome)
        assert.equals("dump_extra: boom", lib.failure(extra))
        assert.equals("emerge failed", lib.failure(lib.build({ placed = 3, emerge_failed = true })))
        assert.equals("emerge timed out", lib.failure(lib.build({ placed = 3, emerge_timed_out = true })))
        local s = lib.build({ placed = 0 })
        assert.equals("unsupported", s.outcome)
        assert.equals("no node was placed", lib.failure(s))
    end)

    describe("parse_args", function()
        it("defaults to settle 2 and accessible scope", function()
            assert.same({ settle = lib.SETTLE_DEFAULT, scope = "accessible" }, lib.parse_args(nil))
            assert.same({ settle = 2, scope = "accessible" }, lib.parse_args({}))
        end)

        it("reads settle, scope and filter words", function()
            local a = lib.parse_args({ "settle=15", "scope=all", "filter=sbz_planets:snow_layer" })
            assert.equals(15, a.settle)
            assert.equals("all", a.scope)
            assert.equals("sbz_planets:snow_layer", a.filter)
            assert.equals(0, lib.parse_args({ "settle=0" }).settle)
            assert.equals(lib.SETTLE_MAX, lib.parse_args({ "settle=30" }).settle)
        end)

        it("rejects bad words with a message", function()
            for _, bad in ipairs({ "settle=31", "settle=-1", "settle=x", "settle=", "scope=some", "filter=a b",
                    "filter=", "nope=1", "plain" }) do
                local a, err = lib.parse_args({ bad })
                assert.is_nil(a, bad)
                assert.is_string(err)
            end
        end)
    end)

    describe("error_lines", function()
        local lines = { "ERROR[Main]: a", "info", "WARNING[Main]: w", "ERROR[Server]: b", "ERROR[Server]: c" }

        it("counts ERROR lines after the placement mark", function()
            local n, first = lib.error_lines(lines, 1)
            assert.equals(2, n)
            assert.same({ "ERROR[Server]: b", "ERROR[Server]: c" }, first)
            assert.equals(3, (lib.error_lines(lines)))
            assert.equals(0, (lib.error_lines(lines, #lines)))
        end)

        it("lists at most five lines, cut to 200 chars, and keeps the exact count", function()
            local many = {}
            for i = 1, 9 do many[i] = "ERROR[Main]: " .. string.rep("x", 300) .. i end
            local n, first = lib.error_lines(many, 0)
            assert.equals(9, n)
            assert.equals(lib.MAX_LATE_ERRORS, #first)
            assert.equals(200, #first[1])
        end)
    end)

    describe("late_meta", function()
        it("lists names whose flag turned on", function()
            local out = lib.late_meta({ "a", "b", "c", "d" }, { false, true, false }, { true, true, false, true })
            assert.same({ { name = "a" }, { name = "d" } }, out)
            assert.same({}, lib.late_meta({}, {}, {}))
        end)
    end)

    describe("late fields in build", function()
        it("carries settle, scope and caps late errors", function()
            local errs = { "e1", "e2", "e3", "e4", "e5", "e6", "e7" }
            local s = lib.build({ placed = 1, settle = 15, scope = "all", late_error_count = 7, late_errors = errs,
                late_meta = { { name = "m:n" } }, vanished = { { name = "p:q", to = "air", early = true } } })
            assert.equals(15, s.settle)
            assert.equals("all", s.scope)
            assert.equals(7, s.late_error_count)
            assert.equals(lib.MAX_LATE_ERRORS, #s.late_errors)
            assert.equals(1, s.late_meta_count)
            assert.equals(1, s.vanished_count)
            local d = lib.build({ placed = 1 })
            assert.equals(lib.SETTLE_DEFAULT, d.settle)
            assert.equals("accessible", d.scope)
            assert.equals(0, d.late_error_count)
        end)
    end)

    describe("node files", function()
        it("round-trips and skips bad lines", function()
            local nodes = { { x = 0, y = -3, z = 12, name = "a:b" }, { x = -1, y = 0, z = 0, name = "c:d" } }
            assert.same(nodes, lib.parse_nodes(lib.format_nodes(nodes)))
            local text = "1 2 3 ok:name\nbad line\n1 2 x no:pe\n\n4 5 6 two words\n7 8 9 last:one"
            local out = lib.parse_nodes(text)
            assert.equals(2, #out)
            assert.equals("last:one", out[2].name)
            assert.same({}, lib.parse_nodes(nil))
        end)
    end)

    describe("reopen_report", function()
        local want = { { name = "a" }, { name = "b" }, { name = "c" }, { name = "d" } }

        it("separates persisted, changed and missing", function()
            local r = lib.reopen_report(want, { "a", "x", "air", false })
            assert.equals(4, r.expected)
            assert.equals(1, r.persisted)
            assert.equals(1, r.changed)
            assert.equals(2, r.missing)
            assert.same({ { name = "b", to = "x" } }, r.changed_list)
            assert.same({ { name = "c", to = "air" }, { name = "d", to = "unreadable" } }, r.missing_list)
        end)

        it("treats ignore as missing and caps the lists", function()
            assert.equals(1, lib.reopen_report({ { name = "a" } }, { "ignore" }).missing)
            local many, found = {}, {}
            for i = 1, lib.MAX_REOPEN_LISTED + 5 do many[i], found[i] = { name = "n" }, "air" end
            local r = lib.reopen_report(many, found)
            assert.equals(lib.MAX_REOPEN_LISTED + 5, r.missing)
            assert.equals(lib.MAX_REOPEN_LISTED, #r.missing_list)
        end)

        it("fails the run only on emerge problems or nothing expected", function()
            assert.is_nil(lib.reopen_failure({ expected = 3 }))
            assert.equals("emerge failed", lib.reopen_failure({ expected = 3, emerge_failed = true }))
            assert.equals("emerge timed out", lib.reopen_failure({ expected = 3, emerge_timed_out = true }))
            assert.equals("no expected nodes", lib.reopen_failure({ expected = 0 }))
        end)
    end)
end)
