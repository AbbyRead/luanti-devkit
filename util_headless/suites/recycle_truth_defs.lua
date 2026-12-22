-- Load-time registrations for suite `recycle_truth`: synthetic retired items
-- (harness only, never in mods/). Setting migrate_selftest_recycle_bad adds a
-- deliberately broken one so the suite can be seen to fail.
local legacy = rawget(_G, "migrate") and migrate.retirement
if not legacy then return end

local visual = { tiles = { "blank.png" }, inventory_image = "blank.png" }
local DUST, SAND = "sbz_resources:dust", "sbz_resources:sand"

local log = {}
rawset(_G, "migrate_selftest_recycle_log", log)

legacy.retire_item("migrate_selftest:rt_list", {
    description = "RT list",
    visual = visual,
    on_recycle = { DUST .. " 2", SAND },
    marker = "synthetic",
})
legacy.retire_item("migrate_selftest:rt_fn", {
    description = "RT function",
    visual = visual,
    on_recycle = function(ctx)
        table.insert(log, ctx.name)
    end,
    recycle_outputs = { DUST .. " 2" },
    marker = "synthetic",
})
legacy.retire_item("migrate_selftest:rt_fn_replace", {
    description = "RT function replacing outputs",
    visual = visual,
    on_recycle = function()
        return { SAND .. " 5" }
    end,
    recycle_outputs = { DUST .. " 2" },
    marker = "synthetic",
})
legacy.retire_item("migrate_selftest:rt_fn_error", {
    description = "RT erroring function",
    visual = visual,
    on_recycle = function()
        error("recycle_truth hook failure")
    end,
    recycle_outputs = { DUST .. " 2" },
    marker = "synthetic",
})
legacy.retire_item("migrate_selftest:rt_normal", {
    description = "RT normal type",
    visual = visual,
    on_recycle = { DUST },
    recycle_type = "normal",
    marker = "synthetic",
})
legacy.retire_item("migrate_selftest:rt_plain", {
    description = "RT no recycle",
    visual = visual,
    marker = "synthetic",
})

if core.settings:get_bool("migrate_selftest_recycle_bad", false) then
    -- Claims "Can be recycled" but the output does not exist.
    legacy.retire_item("migrate_selftest:rt_bad_output", {
        description = "RT bad output",
        visual = visual,
        on_recycle = { "migrate_selftest:does_not_exist" },
        marker = "synthetic",
    })
end
