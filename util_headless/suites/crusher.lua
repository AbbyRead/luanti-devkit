-- Suite crusher: a multi-output crushing craft yields every output through
-- the craft API, the crusher and the giga crusher controller, all-or-nothing.
-- Needs crusher_defs.lua (init.lua loads it for this suite).
-- Output: results.checks.* in selftest_crusher.json.

local IN = "migrate_selftest:crush_in"
local DUST, SAND, FILLER = "sbz_resources:dust", "sbz_resources:sand", "sbz_resources:matter_blob"
local POS = vector.new(0, 5, 0)
local OUT_SLOTS = 16

local function stack_strings(stacks)
    local out = {}
    for i, stack in ipairs(stacks) do
        out[i] = stack:to_string()
    end
    return out
end

---Total count of `name` in the output list.
local function total(inv, name)
    local n = 0
    for _, stack in ipairs(inv:get_list("output")) do
        if stack:get_name() == name then n = n + stack:get_count() end
    end
    return n
end

local function reset(inv, input)
    inv:set_list("input", { ItemStack(input) })
    inv:set_list("output", {})
    inv:set_size("output", OUT_SLOTS)
end

---Fill every output slot with filler, except the last, which holds dust (room for 2).
local function fill_nearly_full(inv)
    for i = 1, OUT_SLOTS - 1 do
        inv:set_stack("output", i, ItemStack(FILLER .. " 99"))
    end
    inv:set_stack("output", OUT_SLOTS, ItemStack(DUST .. " 97"))
end

return function(ctx)
    local results = { checks = {}, detail = {} }
    local checks, detail = results.checks, results.detail

    -- Craft API
    local res, count, consumed = sbz_api.recipe.resolve_single_craft_results(IN .. " 3", "crushing", false)
    detail.results = res and stack_strings(res) or nil
    checks.api_all_results = res ~= nil
        and #res == 2
        and res[1]:get_name() == DUST
        and res[1]:get_count() == 2
        and res[2]:get_name() == SAND
        and res[2]:get_count() == 1
    checks.api_count = count == 3 and consumed == 1
    local first = sbz_api.recipe.resolve_single_craft(IN, "crushing", false)
    checks.api_first_only = first ~= nil and first:to_string() == DUST .. " 2"

    -- Single-output craft keeps its old shape
    local one = sbz_api.recipe.resolve_single_craft_results("sbz_resources:sand", "crushing", false)
    checks.api_single_unchanged = one ~= nil and #one == 1 and one[1]:to_string() == DUST .. " 2"

    -- Crusher machine
    core.set_node(POS, { name = "sbz_chem:crusher_off" })
    local meta = core.get_meta(POS)
    local inv = meta:get_inventory()
    local def = core.registered_nodes["sbz_chem:crusher_on"] or {}
    if type(def.action) ~= "function" then
        ctx.fail("sbz_chem:crusher_on has no action function")
        return false, results
    end

    reset(inv, IN .. " 3")
    local power = def.action(POS, core.get_node(POS), meta, 1000, 0)
    detail.crusher_power = power
    checks.crusher_all_outputs = total(inv, DUST) == 2 and total(inv, SAND) == 1
    checks.crusher_consumed_input = inv:get_stack("input", 1):get_count() == 2

    reset(inv, IN .. " 3")
    fill_nearly_full(inv)
    power = def.action(POS, core.get_node(POS), meta, 1000, 0)
    checks.crusher_all_or_nothing = power == 0
        and total(inv, DUST) == 97
        and total(inv, SAND) == 0
        and inv:get_stack("input", 1):get_count() == 3

    reset(inv, IN .. " 3")
    fill_nearly_full(inv)
    inv:set_stack("output", 1, ItemStack())
    def.action(POS, core.get_node(POS), meta, 1000, 0)
    checks.crusher_fits_after_space = total(inv, DUST) == 99 and total(inv, SAND) == 1

    -- Giga crusher controller (its power port action works on any meta with input/output)
    local giga = core.registered_nodes["sbz_multiblocks:crusher_controller"]
    if not giga or type(giga.power_port_action) ~= "function" then
        ctx.fail("sbz_multiblocks:crusher_controller has no power_port_action")
        return false, results
    end
    meta:set_int("num_of_motor_rows", 1)
    reset(inv, IN .. " 3")
    local ran = giga.power_port_action(POS, meta)
    detail.giga_return = ran
    checks.giga_all_outputs = total(inv, DUST) == 6 and total(inv, SAND) == 3
    checks.giga_consumed_input = inv:get_stack("input", 1):is_empty()

    reset(inv, IN .. " 3")
    fill_nearly_full(inv)
    ran = giga.power_port_action(POS, meta)
    checks.giga_all_or_nothing = ran == false
        and total(inv, DUST) == 97
        and total(inv, SAND) == 0
        and inv:get_stack("input", 1):get_count() == 3

    -- on_recycle hooks
    local function pos_total(name)
        return total(inv, name)
    end
    core.set_node(POS, { name = "sbz_chem:crusher_off" })
    meta = core.get_meta(POS)
    inv = meta:get_inventory()
    local hook_log = rawget(_G, "migrate_selftest_hook_log") or {}

    -- nil result: declared outputs handed out, side effect happened once
    reset(inv, "migrate_selftest:hook_nil 1")
    def.action(POS, core.get_node(POS), meta, 1000, 0)
    checks.hook_nil_outputs = pos_total(DUST) == 2
    checks.hook_nil_side_effect = #hook_log == 1
        and hook_log[1].name == "migrate_selftest:hook_nil"
        and hook_log[1].count == 1
        and hook_log[1].outputs[1] == DUST .. " 2"

    -- list result: replaces the declared outputs
    reset(inv, "migrate_selftest:hook_replace 1")
    def.action(POS, core.get_node(POS), meta, 1000, 0)
    checks.hook_replace = pos_total(SAND) == 5 and pos_total(DUST) == 0

    -- erroring hook: declared outputs handed out, error logged
    reset(inv, "migrate_selftest:hook_error 1")
    def.action(POS, core.get_node(POS), meta, 1000, 0)
    checks.hook_error_outputs = pos_total(DUST) == 2
    checks.hook_error_input_consumed = inv:get_stack("input", 1):is_empty()
    detail.hook_error_logged = "see server log: recycle hook of migrate_selftest:hook_error failed"

    -- normal recipe: function is ignored
    checks.hook_normal_ignored = not sbz_api.recipe.has_recycle_hook("migrate_selftest:hook_normal")
    checks.hook_registered = sbz_api.recipe.has_recycle_hook("migrate_selftest:hook_nil")

    -- giga crusher goes through the same helper
    meta:set_int("num_of_motor_rows", 1)
    reset(inv, "migrate_selftest:hook_nil 2")
    hook_log = rawget(_G, "migrate_selftest_hook_log")
    local before = #hook_log
    giga.power_port_action(POS, meta)
    checks.giga_hook_runs = #hook_log > before and pos_total(DUST) >= 2

    core.set_node(POS, { name = "air" })

    local ok = true
    for _, pass in pairs(checks) do
        ok = ok and pass
    end
    return ok, results
end
