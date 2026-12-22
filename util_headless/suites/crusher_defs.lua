-- depends: sbz_base
-- Load-time registrations for suite `crusher`: a test item whose crushing
-- craft has two outputs. Names use the `migrate_selftest` namespace.

core.register_craftitem(":migrate_selftest:crush_in", {
    description = "Selftest crusher input",
    inventory_image = "blank.png",
})

sbz_api.recipe.register_craft({
    type = "crushing",
    output = { "sbz_resources:dust 2", "sbz_resources:sand" },
    items = { "migrate_selftest:crush_in" },
})

-- on_recycle hooks: the side-effect log is read by the crusher suite.
local hook_log = {}
rawset(_G, "migrate_selftest_hook_log", hook_log)

local function hooked(name, hook, recycle_type)
    core.register_craftitem(":migrate_selftest:" .. name, {
        description = "Selftest hooked " .. name,
        inventory_image = "blank.png",
    })
    sbz_api.register_recycle_recipe("migrate_selftest:" .. name, {
        recycle_into = "sbz_resources:dust 2",
        recycle_type = recycle_type or "crushing",
        on_recycle = hook,
    })
end

hooked("hook_nil", function(ctx)
    table.insert(hook_log, { name = ctx.name, count = ctx.count, outputs = ctx.outputs })
end)

hooked("hook_replace", function()
    return { "sbz_resources:sand 5" }
end)

hooked("hook_error", function()
    error("selftest hook failure")
end)

-- Warns at registration; the hook must not be kept.
hooked("hook_normal", function() end, "normal")
