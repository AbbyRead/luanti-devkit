-- Suite probe: engine assumptions of mods/migrate/docs/MIGRATE_API_DESIGN.md section 11.
-- One run is one phase (setting migrate_probe_phase, see probe_defs.lua). The
-- driver probe.sh chains build -> verify -> heal on one world and replays the
-- kept legacy worlds in phase replay; probe_report.py merges the results into
-- reports/engine_probes.md. This suite only records observations
-- { probe, key, ok, evidence }: ok = true / false / nil (nil = not exercised).
-- Async: waits for forceloaded blocks to activate.
-- Without the setting (a lone `devkit run REF probe`) the phase is "single":
-- verify registrations on a fresh world, saved-world observations left unrecorded.
-- No migrate mod needed. results.not_checked names what a run could not observe.

local D = rawget(_G, "migrate_probe_defs")

local BLOCK = { x = 0, y = 4, z = 4 }
local POS = {
    old_node = { x = 0, y = 4, z = 4 },
    heal_node = { x = 1, y = 4, z = 4 },
    chain_a = { x = 2, y = 4, z = 4 },
    grp_node = { x = 3, y = 4, z = 4 },
    grp_static = { x = 4, y = 4, z = 4 },
    shadow_reg = { x = 5, y = 4, z = 4 },
    colon_node = { x = 6, y = 4, z = 4 },
    inv_node = { x = 7, y = 4, z = 4 },
    floor = { x = 8, y = 3, z = 4 },
    item_spot = { x = 8, y = 4.5, z = 4 },
    entity_spot = { x = 9, y = 4.5, z = 4 },
    scratch = { x = 12, y = 8, z = 8 },
    marker = { x = 15, y = 4, z = 15 },
    dup_alias = { x = 11, y = 4, z = 4 },
    inert_node = { x = 12, y = 4, z = 4 },
    dup_lbm_node = { x = 13, y = 4, z = 4 },
}

local function key(pos)
    return pos.x .. "," .. pos.y .. "," .. pos.z
end

local function nodename(pos)
    return core.get_node(pos).name
end

local function stack_info(stack)
    return stack:get_name() .. " x" .. stack:get_count()
end

-- Final target of a name through every alias hop (replay only, bounded).
local function final_name(name)
    for _ = 1, 10 do
        if rawget(core.registered_items, name) then return name end
        local nxt = core.registered_aliases[name]
        if not nxt or nxt == "" then return name end
        name = nxt
    end
    return name
end

-- Observations that read what the build run saved.
local NEEDS_SAVED = {
    p1_node_inventory = true, p1_detached_inventory = true, p2_node_alias = true,
    p2_unknown_kept = true, p3_alias_lbm_fires = true, p4_saved_node_keeps_name = true,
    p5_map_load = true, p5_inventory_stack = true, p5_item_entity_loaded = true,
    p6_fires_for_older_blocks = true, p7_group_lbm_fires = true, p8_node_persists = true,
    p8_entity_persists = true, p9_first_alias_wins = true,
    p11_lbm_fires_on_migration_node = true, p11_action_converts = true,
}

local function new_obs(results, single)
    local skipped = {}
    local function obs(probe, k, ok, evidence)
        if single and NEEDS_SAVED[k] then
            skipped[#skipped + 1] = k
            return
        end
        if ok == nil then
            results.not_checked = results.not_checked or {}
            table.insert(results.not_checked, k .. ": " .. evidence)
        end
        results.observations[#results.observations + 1] = {
            probe = probe,
            key = k,
            ok = ok,
            evidence = evidence,
        }
    end
    return obs, skipped
end

-- Run fn later; a Lua error fails the suite at once instead of waiting for the watchdog.
local current_ctx
local function wait_then(seconds, fn)
    core.after(seconds, function()
        local ok, err = xpcall(fn, debug.traceback)
        if not ok then
            current_ctx.fail(err)
            current_ctx.finish(false, {})
        end
    end)
end

----------------------------------------------------------------------------
-- build: put the old names into the world
----------------------------------------------------------------------------

local function build(ctx, results)
    core.forceload_block(BLOCK, true)
    wait_then(1, function()
        core.set_node(POS.floor, { name = "migrate_probe:floor" })
        core.set_node({ x = 9, y = 3, z = 4 }, { name = "migrate_probe:floor" })
        local names = { "old_node", "heal_node", "chain_a", "grp_node", "grp_static", "shadow_reg", "inv_node" }
        for _, name in ipairs(names) do
            core.set_node(POS[name], { name = "migrate_probe:" .. name })
        end
        core.set_node(POS.colon_node, { name = "migrate_probe_ns:colon_node" })
        core.set_node(POS.dup_alias, { name = "migrate_probe:dup_alias" })
        core.set_node(POS.inert_node, { name = "migrate_probe:inert_old" })
        core.set_node(POS.dup_lbm_node, { name = "migrate_probe:dup_lbm_node" })

        local inv = core.get_meta(POS.inv_node):get_inventory()
        inv:set_stack("main", 1, ItemStack("migrate_probe:old_item 7"))
        inv:set_stack("main", 2, ItemStack("migrate_probe:chain_a 2"))

        -- Detached inventories are not saved by the engine: mods save the
        -- item strings and restore them, so store the strings.
        local det = core.create_detached_inventory("migrate_probe_det")
        det:set_size("main", 4)
        det:set_stack("main", 1, ItemStack("migrate_probe:old_item 3"))
        det:set_stack("main", 2, ItemStack("migrate_probe:chain_a 1"))
        local strings = {}
        for _, s in ipairs(det:get_list("main")) do
            strings[#strings + 1] = s:to_string()
        end
        D.storage:set_string("det_list", core.serialize(strings))

        local item_obj = core.add_item(POS.item_spot, ItemStack("migrate_probe:chain_a 1"))
        local ent_obj = core.add_entity(POS.entity_spot, "migrate_probe_ns:colon_entity")
        core.set_node(POS.marker, { name = "migrate_probe:floor" })

        wait_then(2, function()
            local sa = inv:get_stack("main", 1)
            local sb = inv:get_stack("main", 2)
            results.setup = {
                inv_stacks = { stack_info(sa), stack_info(sb) },
                detached_strings = strings,
                item_entity = item_obj ~= nil,
                colon_entity = ent_obj ~= nil,
                item_entity_itemstring = item_obj and item_obj:get_luaentity() and item_obj:get_luaentity().itemstring,
            }
            results.checks.build_stacks = sa:get_name() == "migrate_probe:old_item"
                and sb:get_name() == "migrate_probe:chain_a"
            results.checks.build_nodes = nodename(POS.old_node) == "migrate_probe:old_node"
                and nodename(POS.chain_a) == "migrate_probe:chain_a"
                and nodename(POS.heal_node) == "migrate_probe:heal_node"
            results.checks.build_entities = item_obj ~= nil and ent_obj ~= nil
            ctx.finish(true, results)
        end)
    end)
end

----------------------------------------------------------------------------
-- verify and heal: read the old world back under the new registrations
----------------------------------------------------------------------------

local function find_entities(name_or_fn)
    local found = {}
    for _, o in ipairs(core.get_objects_inside_radius({ x = 8, y = 4, z = 4 }, 12)) do
        local ent = o:get_luaentity()
        if ent and (ent.name == name_or_fn) then found[#found + 1] = ent end
    end
    return found
end

local function check_world(ctx, results, obs, skipped)
    local phase = D.phase
    core.forceload_block(BLOCK, true)
    wait_then(4, function()
        -- Registration-time observations (probe 8, and 4 half of the rest).
        for _, o in ipairs(D.load_obs) do
            obs(o.probe, o.key, o.ok, o.evidence)
        end

        if phase == "dup_lbm" then
            local a, b = D.fired.lbm_dup_a, D.fired.lbm_dup_b
            obs(10, "p10_boot_survives", true,
                "server booted and the suite ran with two LBMs named " .. D.runner .. ":lbm_dup")
            local named = false
            for _, line in ipairs(ctx.read_log()) do
                if line:find("lbm_dup", 1, true) then named = true end
            end
            obs(10, "p10_last_replaces_first", a == 0 and b >= 1,
                "LBM actions on migrate_probe:dup_lbm_node: first registered fired " .. a .. "x, second fired " .. b
                    .. "x; a log line names the duplicate: " .. tostring(named))

            return ctx.finish(true, results)
        end

        if phase == "heal" then
            local m = nodename(POS.inert_node)
            obs(11, "p11_conversion_persists", m == "migrate_probe:new_node",
                "migration node converted by the LBM in the previous run reads " .. m .. " after a reload")
            obs(11, "p11_not_refired", D.fired.lbm_inert == 0,
                "lbm_inert (run_at_every_load=false) fired " .. D.fired.lbm_inert .. "x on the reload")
            local name = nodename(POS.heal_node)
            obs(2, "p2_unknown_heals", name == "migrate_probe:heal_node",
                "after the name was registered again the node reads " .. name)
            local n = D.fired.lbm_once
            obs(6, "p6_not_refired", n == 0,
                "lbm_once (run_at_every_load=false) fired " .. n .. " times on the second load of the same world")
            obs(8, "p8_node_persists_again", nodename(POS.colon_node) == "migrate_probe_ns:colon_node",
                "colon node reads " .. nodename(POS.colon_node))
            return ctx.finish(true, results)
        end

        -- Probe 1: stacks saved under an alias name.
        local inv = core.get_meta(POS.inv_node):get_inventory()
        local s1 = inv:get_stack("main", 1)
        obs(1, "p1_node_inventory", s1:get_name() == "migrate_probe:new_item" and s1:get_count() == 7,
            "node inventory slot saved as migrate_probe:old_item x7 loads as " .. stack_info(s1))
        local det = core.create_detached_inventory("migrate_probe_det2")
        det:set_size("main", 4)
        local strings = core.deserialize(D.storage:get_string("det_list"))
        if type(strings) ~= "table" then
            obs(1, "p1_detached_inventory", nil, "no saved item strings in mod storage (build run missing)")
        else
            det:set_list("main", strings)
            local d1 = det:get_stack("main", 1)
            obs(1, "p1_detached_inventory", d1:get_name() == "migrate_probe:new_item" and d1:get_count() == 3,
                "saved string '" .. tostring(strings[1]) .. "' restored into a detached inventory reads "
                    .. stack_info(d1))
        end
        local direct = ItemStack("migrate_probe:old_item 5")
        obs(1, "p1_itemstack_constructor", direct:get_name() == "migrate_probe:new_item",
            "ItemStack('migrate_probe:old_item 5') reads " .. stack_info(direct)
                .. ", is_known=" .. tostring(direct:is_known()))

        -- Probe 2: node saved under an alias name; unknown node stays.
        local on = nodename(POS.old_node)
        obs(2, "p2_node_alias", on == "migrate_probe:new_node",
            "node saved as migrate_probe:old_node reads " .. on)
        local un = nodename(POS.heal_node)
        obs(2, "p2_unknown_kept", un ~= "air" and un ~= "ignore",
            "node whose name is neither registered nor aliased reads '" .. un .. "'; heal phase decides")

        -- Probe 3: LBM nodenames with an alias name.
        local a = D.fired.lbm_alias
        local c = D.fired.lbm_target
        if c == 0 then
            obs(3, "p3_alias_lbm_fires", nil, "control LBM on the target name did not fire; LBMs not exercised")
        else
            obs(3, "p3_alias_lbm_fires", a >= 1 and D.fired_at.lbm_alias[key(POS.old_node)] == "migrate_probe:new_node",
                "LBM with nodenames {migrate_probe:old_node (alias)} fired " .. a .. "x, saw '"
                    .. tostring(D.fired_at.lbm_alias[key(POS.old_node)])
                    .. "'; control on the target fired " .. c .. "x")
        end

        -- Probe 4: alias vs registered name.
        local reg = ItemStack("migrate_probe:shadow_reg"):get_name()
        local warned = false
        for _, line in ipairs(ctx.read_log()) do
            local msg = "Not registering alias, item with same name is already defined: migrate_probe:shadow_reg"
            if line:find(msg, 1, true) then
                warned = true
            end
        end
        obs(4, "p4_alias_for_registered_ignored",
            reg == "migrate_probe:shadow_reg" and core.registered_aliases["migrate_probe:shadow_reg"] == nil and warned,
            "register_alias(registered name) -> ItemStack name '" .. reg .. "', registered_aliases entry "
                .. tostring(core.registered_aliases["migrate_probe:shadow_reg"])
                .. ", warning logged: " .. tostring(warned))
        local sm = nodename(POS.shadow_reg)
        obs(4, "p4_saved_node_keeps_name", sm == "migrate_probe:shadow_reg",
            "node saved under the registered name reads " .. sm
                .. " (an ignored alias targeted migrate_probe:new_node)")
        local late = ItemStack("migrate_probe:shadow_late"):get_name()
        obs(4, "p4_later_registration_wins", late == "migrate_probe:shadow_late"
            and core.registered_aliases["migrate_probe:shadow_late"] == nil,
            "alias first, node registered after: ItemStack name '" .. late .. "'")

        -- Probe 5: chain alias A -> B -> C.
        core.set_node(POS.scratch, { name = "air" })
        local ok1, ret1 = pcall(core.set_node, POS.scratch, { name = "migrate_probe:chain_b" })
        local one = nodename(POS.scratch)
        obs(5, "p5_control_one_hop", one == "migrate_probe:chain_c",
            "control: set_node(migrate_probe:chain_b), one hop, ran=" .. tostring(ok1) .. " returned " .. tostring(ret1)
                .. ", get_node reads " .. one)
        core.set_node(POS.scratch, { name = "air" })
        local ok2, ret2 = pcall(core.set_node, POS.scratch, { name = "migrate_probe:chain_a" })
        local two = nodename(POS.scratch)
        obs(5, "p5_set_get_node", ok2 and two == "migrate_probe:chain_c",
            "scratch cleared to air, set_node(migrate_probe:chain_a), two hops, ran=" .. tostring(ok2) .. " returned "
                .. tostring(ret2) .. ", get_node reads " .. two)
        local ml = nodename(POS.chain_a)
        obs(5, "p5_map_load", ml == "migrate_probe:chain_c",
            "node saved as migrate_probe:chain_a reads " .. ml .. " after load")
        local cs = inv:get_stack("main", 2)
        obs(5, "p5_inventory_stack", cs:get_name() == "migrate_probe:chain_c" and cs:get_count() == 2,
            "node inventory slot saved as migrate_probe:chain_a x2 loads as " .. stack_info(cs) .. ", is_known="
                .. tostring(cs:is_known()) .. ", get_definition().name=" .. tostring(cs:get_definition().name))
        local saved
        for _, o in ipairs(core.get_objects_inside_radius(POS.item_spot, 6)) do
            local ent = o:get_luaentity()
            if ent and ent.name == "__builtin:item" then saved = ent end
        end
        obs(5, "p5_item_entity_loaded", saved ~= nil and saved.itemstring == "migrate_probe:chain_c 1",
            saved and ("item entity saved with migrate_probe:chain_a loads with itemstring '"
                .. tostring(saved.itemstring) .. "', definition "
                .. tostring(ItemStack(saved.itemstring):get_definition().name))
                or "no saved item entity found near the spot")
        local obj = core.add_entity({ x = 10, y = 4.5, z = 4 }, "__builtin:item",
            core.serialize({ itemstring = "migrate_probe:chain_a 1", age = 0 }))
        local ent = obj and obj:get_luaentity()
        obs(5, "p5_item_entity_staticdata", ent ~= nil and ent.itemstring == "migrate_probe:chain_c 1",
            "item entity activated with staticdata itemstring migrate_probe:chain_a has itemstring '"
                .. tostring(ent and ent.itemstring) .. "'")
        local cstack = ItemStack("migrate_probe:chain_a 1")
        obs(5, "p5_itemstack_constructor", cstack:get_name() == "migrate_probe:chain_c",
            "ItemStack('migrate_probe:chain_a 1') reads " .. stack_info(cstack))

        -- Probe 6: LBM with run_at_every_load = false, block saved earlier.
        local once = D.fired.lbm_once
        obs(6, "p6_fires_for_older_blocks", once >= 1,
            "lbm_once (run_at_every_load=false, first registered this run) fired " .. once
                .. "x on a block saved by the previous run")

        -- Probe 7: groups added by override_item in on_mods_loaded.
        local grp = core.registered_nodes["migrate_probe:grp_node"]
        local static_n = D.fired.lbm_group_static
        local err = D.override_err and (" (" .. D.override_err .. ")") or ""
        local gdetail = "override_item ok=" .. tostring(D.override_ok) .. err
            .. ", registered group value " .. tostring(grp and grp.groups.migrate_probe_group)
            .. ", get_item_group " .. tostring(core.get_item_group("migrate_probe:grp_node", "migrate_probe_group"))
        if static_n == 0 then
            obs(7, "p7_group_lbm_fires", nil, gdetail .. "; control group LBM (group set at registration) did not fire")
        else
            local at = D.fired_at.lbm_group[key(POS.grp_node)]
            obs(7, "p7_group_lbm_fires", D.fired.lbm_group >= 1 and at == "migrate_probe:grp_node",
                gdetail .. "; group: LBM fired " .. D.fired.lbm_group .. "x (saw " .. tostring(at)
                    .. "); control fired " .. static_n .. "x")
        end

        -- Probe 8 at runtime: the node and entity saved under a ":" name.
        obs(8, "p8_node_persists", nodename(POS.colon_node) == "migrate_probe_ns:colon_node",
            "saved colon node reads " .. nodename(POS.colon_node))
        local ents = find_entities("migrate_probe_ns:colon_entity")
        local got = false
        for _, s in ipairs(D.activated) do
            if s == "probe" then got = true end
        end
        obs(8, "p8_entity_persists", #ents >= 1 and got,
            "saved colon entity: " .. #ents .. " alive, on_activate saw staticdata " .. table.concat(D.activated, ","))

        -- Probe 9: second register_alias for the same name is ignored.
        local dn = nodename(POS.dup_alias)
        local ds = ItemStack("migrate_probe:dup_alias"):get_name()
        obs(9, "p9_first_alias_wins", dn == "migrate_probe:new_node" and ds == "migrate_probe:new_node",
            "alias registered twice (new_node, then chain_c): saved node reads " .. dn .. ", ItemStack reads " .. ds)
        core.set_node(POS.scratch, { name = "air" })
        local okd = pcall(core.set_node, POS.scratch, { name = "migrate_probe:dup_alias" })
        local sn = nodename(POS.scratch)
        obs(9, "p9_set_node_follows_first", okd and sn == "migrate_probe:new_node", "set_node(dup alias) reads " .. sn)
        core.set_node(POS.scratch, { name = "air" })
        local dwarn
        local msg = "Not registering alias, item with same name is already defined: migrate_probe:dup_alias"
        for _, line in ipairs(ctx.read_log()) do
            if line:find(msg, 1, true) then
                dwarn = line:match("WARNING") and "WARNING" or "other"
            end
        end
        obs(9, "p9_warning_logged", dwarn == "WARNING",
            "second call logged 'Not registering alias, item with same name is already defined': " .. tostring(dwarn))

        -- Probe 11: LBM over an inert migration node (registered, not aliased).
        local mn = nodename(POS.inert_node)
        local seen = D.fired_at.lbm_inert[key(POS.inert_node)]
        obs(11, "p11_lbm_fires_on_migration_node", D.fired.lbm_inert >= 1 and seen == "migrate_probe:inert_old",
            "LBM nodenames {migrate_probe:inert_old} (registered inert node) fired " .. D.fired.lbm_inert .. "x, saw '"
                .. tostring(seen) .. "'")
        obs(11, "p11_action_converts", mn == "migrate_probe:new_node",
            "after the LBM replaced it with set_node the position reads " .. mn)

        if phase == "single" then
            results.not_checked = results.not_checked or {}
            table.insert(results.not_checked, "need a world saved by an earlier run: " .. table.concat(skipped, ", "))
            table.insert(results.not_checked, "need later runs: p2_unknown_heals, p6_not_refired, "
                .. "p11_conversion_persists, probe 10 (duplicate LBM names)")
            table.insert(results.not_checked, "probe 12 (baked compat) and world replay: need their own games")
            table.insert(results.not_checked, "all of the above: run `devkit migration verify probe`")
        end

        -- Mark the block modified so it is saved again (keeps the unknown
        -- node's name in the file for the heal run).
        core.set_node(POS.marker, { name = "migrate_probe:floor" })
        core.set_node(POS.scratch, { name = "air" })
        ctx.finish(true, results)
    end)
end

----------------------------------------------------------------------------
-- replay: HEAD against a kept legacy world
----------------------------------------------------------------------------

local function replay(ctx, results, obs)
    local f = io.open(ctx.worldpath .. "/fixture_manifest.json", "r")
    local manifest = f and core.parse_json(f:read("*a"))
    if f then f:close() end
    if not manifest then
        ctx.fail("fixture_manifest.json missing or invalid")
        return false, results
    end
    -- An empty list is saved as null.
    local nodes = manifest.nodes or {}
    local G = D.game
    local drift = G.known_drift or {}
    local seen = {}
    local once_count, alias_count = 0, 0
    for _, n in ipairs(nodes) do
        local b = { x = math.floor(n.pos.x / 16), y = math.floor(n.pos.y / 16), z = math.floor(n.pos.z / 16) }
        local k = key(b)
        if not seen[k] then
            seen[k] = true
            core.forceload_block({ x = b.x * 16, y = b.y * 16, z = b.z * 16 }, true)
        end
        if n.name == G.once_node then once_count = once_count + 1 end
        if n.name == G.alias_node then alias_count = alias_count + 1 end
    end
    results.tag = manifest.tag
    wait_then(4, function()
        for _, o in ipairs(D.load_obs) do
            obs(o.probe, o.key, o.ok, o.evidence)
        end
        -- Probe 2 with real names: every legacy node reads as its HEAD target.
        local total, good, bad = 0, 0, {}
        for _, n in ipairs(nodes) do
            if n.role == "legacy" then
                total = total + 1
                local want = final_name(n.name)
                local got = nodename(n.pos)
                if got == want or (drift[n.name] and got == final_name(drift[n.name])) then
                    good = good + 1
                else
                    bad[#bad + 1] = n.name .. " -> " .. got .. " (want " .. want .. ")"
                end
            end
        end
        local p2
        if total > 0 then p2 = good == total end
        obs(2, "p2_replay_" .. tostring(manifest.tag), p2,
            good .. " of " .. total .. " legacy nodes saved under old names read as their HEAD target"
                .. (#bad > 0 and ("; mismatches: " .. table.concat(bad, "; ")) or ""))

        -- Probe 3 with a real alias name.
        local seen_alias = D.fired.lbm_alias_real
        -- Report nil, not false, for a release with no such node.
        local p3
        if alias_count > 0 then p3 = seen_alias >= alias_count end
        obs(3, "p3_replay_" .. tostring(manifest.tag), p3,
            G.alias_node and ("LBM with nodenames {" .. G.alias_node .. " (alias)} fired " .. seen_alias
                .. "x for " .. alias_count .. " such nodes") or "no alias_node in probe_data.lua")

        -- Probe 6 with a real world saved long before the LBM existed.
        local once = D.fired.lbm_once_real
        local p6
        if once_count > 0 then p6 = once >= once_count end
        local label = G.once_node and G.once_node:match("[^:]*$")
        obs(6, "p6_replay_" .. tostring(manifest.tag), p6,
            label and ("lbm_once_real (run_at_every_load=false, new in this run) fired " .. once .. "x for "
                .. once_count .. " " .. label .. " nodes in a world saved by tag " .. tostring(manifest.tag))
                or "no once_node in probe_data.lua")

        -- Probe 5 with a real HEAD chain.
        local chain_from = G.chain_from
        local hop1 = chain_from and core.registered_aliases[chain_from]
        local hop2 = hop1 and core.registered_aliases[hop1]
        if hop1 and hop2 then
            core.set_node(POS.scratch, { name = "air" })
            local ran, ret = pcall(core.set_node, POS.scratch, { name = chain_from })
            local got = nodename(POS.scratch)
            local stack = ItemStack(chain_from)
            obs(5, "p5_head_real_chain_" .. tostring(manifest.tag), ran and got == hop2,
                chain_from .. " -> " .. hop1 .. " -> " .. hop2 .. " (middle name is a registered item: "
                    .. tostring(rawget(core.registered_items, hop1) ~= nil) .. "): set_node ran=" .. tostring(ran)
                    .. " returned " .. tostring(ret) .. ", reads " .. got .. ", ItemStack reads " .. stack:get_name())
            core.set_node(POS.scratch, { name = "air" })
        else
            obs(5, "p5_head_real_chain_" .. tostring(manifest.tag), nil,
                chain_from and ("no two-hop alias at " .. chain_from .. " in this game (checked "
                    .. tostring(hop1) .. ")") or "no chain_from in probe_data.lua")
        end

        -- Probe 8: HEAD's own ":" registrations for a mod that is gone.
        local colon = G.colon
        if colon then
            local missing = {}
            for _, name in ipairs(colon.items) do
                if not rawget(core.registered_items, name) then missing[#missing + 1] = name end
            end
            for _, name in ipairs(colon.entities) do
                if not core.registered_entities[name] then missing[#missing + 1] = name end
            end
            local first = colon.items[1]
            local origin = rawget(core.registered_items, first)
            local loaded = core.get_modpath(colon.absent_mod) ~= nil
            obs(8, "p8_head_colon_names", #missing == 0 and not loaded,
                colon.by .. " ':'-names registered under the stripped name: " .. (#missing == 0 and "all"
                    or ("missing " .. table.concat(missing, ", "))) .. "; mod_origin of " .. first .. " = "
                    .. tostring(origin and origin.mod_origin) .. "; mod '" .. colon.absent_mod .. "' loaded: "
                    .. tostring(loaded))
        else
            obs(8, "p8_head_colon_names", nil, "no colon names in probe_data.lua")
        end
        local legacy = 0
        for _, def in pairs(core.registered_nodes) do
            if def.groups and def.groups.legacy then legacy = legacy + 1 end
        end
        obs(8, "p8_head_retire_node_count", true,
            "nodes with group legacy (migrate retire) in HEAD: " .. legacy)
        ctx.finish(true, results)
    end)
end

----------------------------------------------------------------------------
-- baked: plain compat registrations with and without migrate loaded
----------------------------------------------------------------------------

local function baked(ctx, results, obs)
    local conf = core.settings
    local want = conf:get_bool("migrate_probe_expect_migrate", false)
    local manifest = conf:get_bool("migrate_probe_expect_manifest", false)
    local present = rawget(_G, "migrate") ~= nil and core.get_modpath("migrate") ~= nil
    obs(12, "p12_migrate_presence", present == want,
        "migrate loaded: " .. tostring(present) .. " (run expects " .. tostring(want) .. ")")
    local n = "migrate_probe_baked:"
    local stack = ItemStack(n .. "old_item")
    obs(12, "p12_alias_effective", stack:get_name() == n .. "new_item",
        "ItemStack('" .. n .. "old_item') reads " .. stack:get_name())
    core.set_node(POS.scratch, { name = n .. "old_node" })
    local got = nodename(POS.scratch)
    core.set_node(POS.scratch, { name = "air" })
    obs(12, "p12_alias_set_node", got == n .. "new_node", "set_node(" .. n .. "old_node) reads " .. got)
    obs(12, "p12_entity_registered", core.registered_entities[n .. "old_entity"] ~= nil,
        "baked entity stub registered: " .. tostring(core.registered_entities[n .. "old_entity"] ~= nil))
    local lbms = 0
    for _, def in ipairs(core.registered_lbms) do
        if def.name == n .. "convert_v1" then lbms = lbms + 1 end
    end
    obs(12, "p12_lbm_registered", lbms == 1, "LBM " .. n .. "convert_v1 registered " .. lbms .. "x")
    local lines = {}
    for _, line in ipairs(ctx.read_log()) do
        if line:find("migrate", 1, true) and (line:find("ERROR", 1, true) or line:find("WARNING", 1, true)
            or line:find("outside manifests", 1, true) or line:find("baked", 1, true)) then
            lines[#lines + 1] = (line:gsub("^%S+ ", ""))
        end
    end
    local first = {}
    for i = 1, math.min(#lines, 4) do first[i] = lines[i] end
    if present then
        local aliases = core.registered_aliases[n .. "old_node"]
        obs(12, "p12_with_migrate_ok", aliases == n .. "new_node",
            "alias with migrate loaded -> " .. tostring(aliases) .. "; migrate log lines (" .. #lines .. "): "
                .. (#first > 0 and table.concat(first, " | ") or "none"))
        if manifest then
            local failed = false
            for _, line in ipairs(lines) do
                if line:find("already exists", 1, true) then failed = true end
            end
            obs(12, "p12_duplicate_manifest", aliases == n .. "new_node" and failed,
                "manifest and baked alias both declare old_node; alias -> " .. tostring(aliases)
                    .. "; migrate reports an 'already exists' error: " .. tostring(failed)
                    .. "; migrate log lines (" .. #lines .. "): "
                    .. (#first > 0 and table.concat(first, " | ") or "none"))
        end
    end
    ctx.finish(true, results)
end

return function(ctx)
    local results = { phase = D and D.phase, observations = {}, checks = {} }
    if not D then
        ctx.fail("probe_defs.lua was not loaded (suite probe needs migrate_probe_defs)")
        return false, results
    end
    current_ctx = ctx
    local obs, skipped = new_obs(results, D.phase == "single")
    results.checks.defs_loaded = true
    if D.phase == "build" then
        build(ctx, results)
    elseif D.phase == "single" or D.phase == "verify" or D.phase == "heal" or D.phase == "dup_lbm" then
        check_world(ctx, results, obs, skipped)
    elseif D.phase == "baked" then
        wait_then(1, function()
            baked(ctx, results, obs)
        end)
    elseif D.phase == "replay" then
        local ok = replay(ctx, results, obs)
        if ok == false then return false, results end
    else
        ctx.fail("unknown migrate_probe_phase: " .. tostring(D.phase))
        return false, results
    end
    return "async"
end
