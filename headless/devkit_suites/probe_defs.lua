-- Load-time registrations for suite `probe` (loaded by init.lua when the
-- suite is `probe`). Phase comes from `migrate_probe_phase`:
--   build   world run 1: old names registered, nodes/stacks/entities saved.
--   verify  world run 2: old names gone, aliases + targets + LBMs registered.
--   heal    world run 3: verify plus the unknown node registered again.
--   dup_lbm heal plus two LBMs sharing one name (probe 10).
--   replay  HEAD against a kept fixture world: LBMs on real names only.
--   baked   plain registrations only; the game dir decides whether migrate loads (probe 12).
--   single  no setting: a lone run, registered like verify.
-- Test names use the `migrate_probe` namespace and a ":" prefix, so the probes
-- never touch game names. Exposes the state as global `migrate_probe_defs`.

-- Game names for phase replay, from probe_data.lua in a suite dir.
local data = ...
local G = data and data("probe") or {}
local phase = core.settings:get("migrate_probe_phase") or "single"
-- The runner mod that loads this file.
local RUNNER = core.get_current_modname()
local P = {
    phase = phase,
    game = G,
    runner = RUNNER,
    load_obs = {}, -- observations made at load time: { probe, key, ok, evidence }
    fired = {}, -- lbm name -> count
    fired_at = {}, -- lbm name -> "x,y,z" -> node name seen by the action
    activated = {}, -- staticdata strings seen by the colon entity
    errors = {},
    storage = core.get_mod_storage(), -- only valid while the mod loads
}
rawset(_G, "migrate_probe_defs", P)

local function lobs(probe, key, ok, evidence)
    P.load_obs[#P.load_obs + 1] = { probe = probe, key = key, ok = ok, evidence = evidence }
end

local function node(name, extra)
    local def = {
        description = name,
        tiles = { "blank.png" },
        groups = { oddly_breakable_by_hand = 1 },
        on_construct = function(pos)
            core.get_meta(pos):get_inventory():set_size("main", 4)
        end,
    }
    for k, v in pairs(extra or {}) do
        def[k] = v
    end
    core.register_node(":" .. name, def)
end

local function item(name)
    core.register_craftitem(":" .. name, { description = name, inventory_image = "blank.png" })
end

local function lbm(name, nodenames, every, extra, lbm_name)
    P.fired[name] = 0
    P.fired_at[name] = {}
    core.register_lbm({
        name = RUNNER .. ":" .. (lbm_name or name),
        nodenames = nodenames,
        run_at_every_load = every,
        action = function(pos, n)
            P.fired[name] = P.fired[name] + 1
            P.fired_at[name][pos.x .. "," .. pos.y .. "," .. pos.z] = n.name
            if extra then extra(pos, n) end
        end,
    })
end

-- Probe 8: ":"-prefixed registrations from a mod outside the namespace.
-- Same pattern as game_migrate (register_node(":" .. name, def)).
local function colon_defs()
    local ok, err = pcall(function()
        node("migrate_probe_ns:colon_node")
        core.register_entity(":migrate_probe_ns:colon_entity", {
            initial_properties = { physical = false, visual = "sprite", textures = { "blank.png" } },
            on_activate = function(_, staticdata)
                P.activated[#P.activated + 1] = staticdata
            end,
            get_staticdata = function()
                return "probe"
            end,
        })
    end)
    lobs(8, "p8_register_ok", ok, ok and "register_node/register_entity with ':' prefix ran" or tostring(err))
    local n = core.registered_nodes["migrate_probe_ns:colon_node"]
    lobs(8, "p8_node_name_stripped", n ~= nil and core.registered_nodes[":migrate_probe_ns:colon_node"] == nil,
        "registered under migrate_probe_ns:colon_node: " .. tostring(n ~= nil))
    lobs(8, "p8_node_mod_origin", n ~= nil and n.mod_origin == RUNNER,
        "mod_origin=" .. tostring(n and n.mod_origin))
    lobs(8, "p8_entity_name_stripped",
        core.registered_entities["migrate_probe_ns:colon_entity"] ~= nil
            and core.registered_entities[":migrate_probe_ns:colon_entity"] == nil,
        "registered_entities has the stripped name: "
            .. tostring(core.registered_entities["migrate_probe_ns:colon_entity"] ~= nil))
end

if phase == "baked" then
    return P
end

if phase == "replay" then
    -- Real names from the kept legacy worlds; alias_node is an alias in HEAD.
    P.fired.lbm_once_real, P.fired.lbm_alias_real = 0, 0
    if G.once_node then lbm("lbm_once_real", { G.once_node }, false) end
    if G.alias_node then lbm("lbm_alias_real", { G.alias_node }, true) end
    return P
end

-- Common to build, verify and heal.
node("migrate_probe:floor")
node("migrate_probe:inv_node")
node("migrate_probe:shadow_reg")
node("migrate_probe:dup_lbm_node")
node("migrate_probe:grp_static", { groups = { oddly_breakable_by_hand = 1, migrate_probe_group_static = 1 } })
-- Registered without the group. verify and heal add it in on_mods_loaded.
node("migrate_probe:grp_node")
colon_defs()

if phase == "build" then
    node("migrate_probe:old_node")
    node("migrate_probe:heal_node")
    node("migrate_probe:chain_a")
    node("migrate_probe:dup_alias")
    node("migrate_probe:inert_old")
    item("migrate_probe:old_item")
    return P
end

-- verify and heal: the old names are gone, only aliases and targets exist.
node("migrate_probe:new_node")
node("migrate_probe:chain_c")
item("migrate_probe:new_item")
core.register_alias("migrate_probe:old_node", "migrate_probe:new_node")
core.register_alias("migrate_probe:old_item", "migrate_probe:new_item")
core.register_alias("migrate_probe:chain_a", "migrate_probe:chain_b")
core.register_alias("migrate_probe:chain_b", "migrate_probe:chain_c")
if phase == "heal" or phase == "dup_lbm" then
    node("migrate_probe:heal_node")
end

-- Probe 4: alias for a registered name is ignored (alias after the node)...
core.register_alias("migrate_probe:shadow_reg", "migrate_probe:new_node")
-- ...and a later registration replaces an earlier alias (alias before the node).
core.register_alias("migrate_probe:shadow_late", "migrate_probe:new_node")
node("migrate_probe:shadow_late")

-- Probe 9: two register_alias calls for one name.
do
    local ok1, e1 = pcall(core.register_alias, "migrate_probe:dup_alias", "migrate_probe:new_node")
    local ok2, e2 = pcall(core.register_alias, "migrate_probe:dup_alias", "migrate_probe:chain_c")
    lobs(9, "p9_second_call_ok", ok1 and ok2,
        "register_alias twice for migrate_probe:dup_alias: first ok=" .. tostring(ok1)
            .. ", second ok=" .. tostring(ok2)
            .. (ok2 and "" or (" (" .. tostring(e2) .. ")")) .. (ok1 and "" or (" (" .. tostring(e1) .. ")")))
    local reg = core.registered_aliases["migrate_probe:dup_alias"]
    lobs(9, "p9_registered_aliases", reg == "migrate_probe:new_node",
        "registered_aliases entry after new_node then chain_c: " .. tostring(reg))
end

-- Probe 11: inert migration node (registered under the old name, no alias).
node("migrate_probe:inert_old", { groups = { oddly_breakable_by_hand = 1, migrate_probe_inert = 1 } })

-- Probe 7: add a group after registration, in on_mods_loaded.
core.register_on_mods_loaded(function()
    local ok, err = pcall(core.override_item, "migrate_probe:grp_node", {
        groups = { oddly_breakable_by_hand = 1, migrate_probe_group = 1 },
    })
    P.override_ok = ok
    P.override_err = not ok and tostring(err) or nil
end)

lbm("lbm_alias", { "migrate_probe:old_node" }, true) -- alias name in nodenames
lbm("lbm_target", { "migrate_probe:new_node" }, true) -- control
lbm("lbm_once", { "migrate_probe:inv_node" }, false) -- run_at_every_load = false
lbm("lbm_group", { "group:migrate_probe_group" }, true) -- group added after registration
lbm("lbm_group_static", { "group:migrate_probe_group_static" }, true) -- control
-- Probe 11: LBM over the migration node converts it to the target.
lbm("lbm_inert", { "migrate_probe:inert_old" }, false, function(pos)
    core.set_node(pos, { name = "migrate_probe:new_node" })
end)

-- Probe 10: duplicate LBM names. The engine may refuse them after all mods
-- have loaded, so this phase can end without a result file.
if phase == "dup_lbm" then
    local ok1, e1 = pcall(lbm, "lbm_dup_a", { "migrate_probe:dup_lbm_node" }, true, nil, "lbm_dup")
    local ok2, e2 = pcall(lbm, "lbm_dup_b", { "migrate_probe:dup_lbm_node" }, true, nil, "lbm_dup")
    lobs(10, "p10_register_calls_ok", ok1 and ok2,
        "register_lbm twice with name " .. RUNNER .. ":lbm_dup: first ok=" .. tostring(ok1) .. ", second ok="
            .. tostring(ok2) .. ((ok1 and ok2) and "" or (" (" .. tostring(e1 or e2) .. ")")))
    local n = 0
    for _, def in ipairs(core.registered_lbms) do
        if def.name == RUNNER .. ":lbm_dup" then n = n + 1 end
    end
    lobs(10, "p10_registered_lbms_count", n == 2,
        "core.registered_lbms holds " .. n .. " entries named " .. RUNNER .. ":lbm_dup")
end

return P
