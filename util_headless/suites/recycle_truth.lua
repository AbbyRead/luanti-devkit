-- Suite recycle_truth: the "Can be recycled" claim of every retired item
-- (group `legacy`) matches the registry, and recycle hooks behave.
-- Needs recycle_truth_defs.lua (init.lua loads it for this suite).
-- needs: mod migrate
-- Output: results.checks.* and results.detail.bad_items in selftest_recycle_truth.json.

local CLAIM = "Can be recycled"
local DUST, SAND = "sbz_resources:dust", "sbz_resources:sand"
local POS = vector.new(0, 5, 0)

local function plain(s)
    if type(s) ~= "string" then return "" end
    local rendered = core.get_translated_string and core.get_translated_string("en", s) or s
    return core.strip_colors(rendered)
end

---True when the tooltip (description or where_from line) claims recycling.
local function claims(def)
    return plain(def.description):find(CLAIM, 1, true) ~= nil or plain(def.where_from):find(CLAIM, 1, true) ~= nil
end

---Is a craft of `rtype` with `name` as its only input registered?
local function has_craft(name, rtype)
    if rtype == "normal" or rtype == "regular" then
        local out = core.get_craft_result({ method = "normal", width = 1, items = { ItemStack(name) } })
        return out.item ~= nil and not out.item:is_empty()
    end
    local recipe = sbz_api.recipe
    for _, craft in ipairs(recipe.registered_crafts or {}) do
        local first = craft.items and craft.items[1]
        if
            tostring(craft.type) == rtype
            and #craft.items == 1
            and type(first) == "string"
            and ItemStack(first):get_name() == name
        then
            return true
        end
    end
    return false
end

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
    inv:set_size("output", 16)
end

return function(ctx)
    local results = { checks = {}, detail = { bad_items = {} } }
    local checks, detail = results.checks, results.detail
    local state = migrate.retirement.recycle_state
    local bad = detail.bad_items

    -- Claim <=> registry, for every retired item (real manifests and fixtures).
    local seen, with_claim = 0, 0
    for name, def in pairs(core.registered_items) do
        if def.groups and def.groups.legacy then
            seen = seen + 1
            local st = state[name]
            local real = st ~= nil and st.outputs ~= nil and #st.outputs > 0 and has_craft(name, st.type)
            local claim = claims(def)
            if claim then with_claim = with_claim + 1 end
            if claim ~= real then
                bad[#bad + 1] = ("%s: claim=%s but registered recycle=%s"):format(name, tostring(claim), tostring(real))
            end
            for _, entry in ipairs(st and st.outputs or {}) do
                local out = ItemStack(entry):get_name()
                if not core.registered_items[out] then
                    bad[#bad + 1] = ("%s: output %s is not a registered item"):format(name, out)
                end
            end
        end
    end
    detail.legacy_items, detail.with_claim = seen, with_claim
    checks.claims_match_registry = #bad == 0
    for _, msg in ipairs(bad) do
        ctx.fail(msg)
    end

    -- Fixture claims (guards the check itself: both polarities occur).
    local function def_of(n)
        return core.registered_items["migrate_selftest:" .. n] or {}
    end
    checks.fixture_claims = claims(def_of("rt_list"))
        and claims(def_of("rt_fn"))
        and claims(def_of("rt_normal"))
        and not claims(def_of("rt_plain"))

    -- Hooks through the crusher (list outputs, function, replace, error fallback).
    core.set_node(POS, { name = "sbz_chem:crusher_off" })
    local meta = core.get_meta(POS)
    local inv = meta:get_inventory()
    local def = core.registered_nodes["sbz_chem:crusher_on"] or {}
    if type(def.action) ~= "function" then
        ctx.fail("sbz_chem:crusher_on has no action function")
        return false, results
    end
    local function crush(input)
        reset(inv, input)
        def.action(POS, core.get_node(POS), meta, 1000, 0)
    end

    crush("migrate_selftest:rt_list 1")
    checks.list_outputs = total(inv, DUST) == 2 and total(inv, SAND) == 1
    checks.list_consumed = inv:get_stack("input", 1):is_empty()

    local log = rawget(_G, "migrate_selftest_recycle_log") or {}
    crush("migrate_selftest:rt_fn 1")
    checks.fn_outputs = total(inv, DUST) == 2
    checks.fn_ran_once = #log == 1 and log[1] == "migrate_selftest:rt_fn"

    crush("migrate_selftest:rt_fn_replace 1")
    checks.fn_replace = total(inv, SAND) == 5 and total(inv, DUST) == 0

    crush("migrate_selftest:rt_fn_error 1")
    checks.fn_error_falls_back = total(inv, DUST) == 2 and inv:get_stack("input", 1):is_empty()

    -- `normal` type: one shapeless craft, no hook kept.
    checks.normal_has_no_hook = not sbz_api.recipe.has_recycle_hook("migrate_selftest:rt_normal")
    checks.hook_kept_for_fn = sbz_api.recipe.has_recycle_hook("migrate_selftest:rt_fn")

    core.set_node(POS, { name = "air" })

    local ok = true
    for _, pass in pairs(checks) do
        ok = ok and pass
    end
    return ok, results
end
