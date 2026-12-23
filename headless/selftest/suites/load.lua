-- Suite load (HEAD): replay a fixture world and record what the current game
-- makes of it. The same world may be loaded several times.
-- Async: entities only activate in forceloaded blocks.
--
-- Settings:
--   devkit_load_phase   replay (default): snapshot <world>/fixture_manifest.json
--                    extras: recipe check only, no fixture
--   devkit_load_seed    true on the first replay: also place screen, sign and
--                    smartshop nodes, so the every-load LBMs have work to repeat
--   devkit_load_settle  seconds to wait after forceload (default 4)
-- needs: world-file fixture_manifest.json; run: devkit fixture {ref}

local lib = dofile(core.get_modpath("devkit_selftest") .. "/fixture_lib.lua")

local CENTER = { x = 0, y = 8, z = 0 }
local RADIUS = 80
local WATCH = "asteroid|meteor|attract|repuls|drawer|pipeworks|smartshop|screen|sign|visual|node_visual"

local function watched(name)
    for word in WATCH:gmatch("[^|]+") do
        if name:find(word, 1, true) then return true end
    end
    return false
end

local function round2(v)
    local function r(n) return math.floor(n * 100 + 0.5) / 100 end
    return { x = r(v.x), y = r(v.y), z = r(v.z) }
end

local function keep_loaded(pos)
    core.forceload_block({
        x = math.floor(pos.x / 16) * 16,
        y = math.floor(pos.y / 16) * 16,
        z = math.floor(pos.z / 16) * 16,
    }, true)
end

-- Forceload a cube of blocks around pos: moving entities (asteroids keep their
-- velocity across reloads) must not leave the loaded area and deactivate.
local function keep_loaded_margin(pos, margin)
    for dx = -margin, margin do
        for dy = -margin, margin do
            for dz = -margin, margin do
                keep_loaded({ x = pos.x + dx * 16, y = pos.y + dy * 16, z = pos.z + dz * 16 })
            end
        end
    end
end

-- Classify an item name as the running game sees it.
local function item_state(name)
    if name == "" then return "empty" end
    if rawget(core.registered_items, name) then return "registered" end
    if core.registered_aliases[name] then return "alias" end
    return "unknown"
end

local function snapshot_entities()
    local counts, details = {}, {}
    for _, obj in ipairs(core.get_objects_inside_radius(CENTER, RADIUS)) do
        local ent = obj:get_luaentity()
        if ent then
            counts[ent.name] = (counts[ent.name] or 0) + 1
            if watched(ent.name) then
                local pos = obj:get_pos()
                details[#details + 1] = {
                    name = ent.name,
                    pos = pos and round2(pos),
                    velocity = round2(obj:get_velocity() or vector.zero()),
                }
            end
        end
    end
    table.sort(details, function(a, b)
        if a.name ~= b.name then return a.name < b.name end
        return lib.pos_key(a.pos or vector.zero()) < lib.pos_key(b.pos or vector.zero())
    end)
    return { counts = counts, details = details }
end

local function snapshot_nodes(manifest)
    local hist, changed, bad = {}, {}, {}
    local stack_names, stack_state, unknown_stacks = {}, {}, {}
    local stacks_total = 0
    for _, n in ipairs(manifest.nodes) do
        local now = core.get_node(n.pos).name
        hist[now] = (hist[now] or 0) + 1
        if now ~= n.name then changed[#changed + 1] = n.name .. " -> " .. now end
        if now == "ignore" or item_state(now) == "unknown" then bad[#bad + 1] = n.name .. " -> " .. now end
        local inv = core.get_meta(n.pos):get_inventory()
        for listname in pairs(inv:get_lists()) do
            for name, count in pairs(lib.count_list(inv, listname)) do
                stack_names[name] = (stack_names[name] or 0) + count
                stacks_total = stacks_total + 1
                local state = item_state(name)
                stack_state[state] = (stack_state[state] or 0) + 1
                if state == "unknown" then unknown_stacks[name] = true end
            end
        end
    end
    return {
        node_names = hist,
        node_changes = changed,
        node_bad = bad,
        stack_names = stack_names,
        stack_state = stack_state,
        stack_entries = stacks_total,
        unknown_stacks = lib.sorted_keys(unknown_stacks),
    }
end

-- Log lines about unknown items and errors (this run only).
local function scan_log(ctx)
    local out = { errors = {}, unknown = {}, n_errors = 0, n_unknown = 0 }
    for _, line in ipairs(ctx.read_log()) do
        local low = line:lower()
        local function keep(key)
            out["n_" .. key] = out["n_" .. key] + 1
            if #out[key] < 40 then out[key][#out[key] + 1] = line:sub(1, 240) end
        end
        if line:find("ERROR[", 1, true) then keep("errors") end
        for _, phrase in ipairs({ "unknown item", "unknown node", "unknown entity" }) do
            if low:find(phrase, 1, true) then
                keep("unknown")
                break
            end
        end
    end
    return out
end

-- Place a node like fixture_build does (swap_node, on_construct in pcall).
local function place(pos, name)
    core.swap_node(pos, { name = name })
    local construct = core.registered_nodes[name].on_construct
    if construct then pcall(construct, vector.copy(pos)) end
end

local function first_in_group(group)
    local best
    for name in pairs(core.registered_nodes) do
        if core.get_item_group(name, group) > 0 and (not best or name < best) then best = name end
    end
    return best
end

-- Nodes (and one garbage entity) whose every-load LBMs (screen_respawn, update_block_list, load_shop,
-- restore_attractors_repulsors) have to stay idempotent.
local SEED_NODE_POS = { { x = 0, y = 4, z = -12 }, { x = 3, y = 4, z = -12 }, { x = 6, y = 4, z = -12 } }
local SEED_ENTITY_POS = { x = -28, y = 20, z = -20 }

-- Transient forceloads do not persist: repeat them on every run.
local function keep_seed_loaded()
    for _, pos in ipairs(SEED_NODE_POS) do
        keep_loaded(pos)
    end
    keep_loaded_margin(SEED_ENTITY_POS, 1)
end

local function seed_nodes()
    local wanted = {
        { "sbz_luacontroller_devices:screen" },
        { first_in_group("sign") },
        { first_in_group("smartshop") },
    }
    local placed = {}
    for i, w in ipairs(wanted) do
        local name = w[1]
        local pos = SEED_NODE_POS[i]
        if name and core.registered_nodes[name] then
            place(pos, name)
            placed[#placed + 1] = { name = name, pos = pos }
        else
            placed[#placed + 1] = { name = tostring(name), pos = pos, missing = true }
        end
    end
    -- A legacy meteorite with unreadable staticdata: it has to stay, inert, with
    -- its data, across every later load.
    local gpos = SEED_ENTITY_POS
    if core.registered_entities["sbz_meteorites:meteorite"] then
        pcall(core.add_entity, gpos, "sbz_meteorites:meteorite", "garbage")
        placed[#placed + 1] = { name = "sbz_meteorites:meteorite", pos = gpos, data = "garbage" }
    end
    return placed
end

-- Every craft output and ingredient has to be a registered item or a group.
local function check_recipes()
    local missing, total = {}, 0
    local function known(name)
        if name == "" or name:sub(1, 6) == "group:" then return true end
        local base = ItemStack(name):get_name()
        return core.registered_items[base] ~= nil or core.registered_aliases[base] ~= nil
    end
    local function check(kind, recipe_id, output, inputs)
        total = total + 1
        local bad = {}
        if not known(output) then bad[#bad + 1] = "output " .. output end
        for _, item in ipairs(inputs) do
            if not known(item) then bad[#bad + 1] = "input " .. item end
        end
        if #bad > 0 then missing[#missing + 1] = ("%s %s: %s"):format(kind, recipe_id, table.concat(bad, ", ")) end
    end
    local seen = {}
    for name in pairs(core.registered_items) do
        for _, r in ipairs(core.get_all_craft_recipes(name) or {}) do
            local flat = {}
            for _, item in pairs(r.items or {}) do
                flat[#flat + 1] = item
            end
            local out = ItemStack(r.output or name):get_name()
            local key = out .. "|" .. table.concat(flat, ",")
            if not seen[key] then
                seen[key] = true
                check("engine", out, out, flat)
            end
        end
    end
    local api = rawget(_G, "sbz_api")
    local custom = api and api.recipe and api.recipe.registered_crafts or {}
    for i, craft in ipairs(custom) do
        local inputs = {}
        for _, item in ipairs(craft.items or {}) do
            inputs[#inputs + 1] = ItemStack(item):get_name()
        end
        for _, stack in ipairs(craft.output or {}) do
            check("sbz", tostring(craft.type) .. "#" .. i, stack:get_name(), inputs)
        end
    end
    return { crafts = total, custom = #custom, missing = missing }
end

-- Log every activation of watched entities (staticdata head, dtime) for the report.
local function trace_activations(results)
    local trace = {}
    results.activations = trace
    for name, def in pairs(core.registered_entities) do
        local orig = def.on_activate
        local orig_explode = def.explode
        if watched(name) and orig_explode then
            def.explode = function(self, pos, ...)
                local at = pos or self.object:get_pos()
                trace[#trace + 1] = { name = name, event = "explode", pos = at and round2(at) }
                return orig_explode(self, pos, ...)
            end
        end
        local orig_deact = def.on_deactivate
        if watched(name) then
            def.on_deactivate = function(self, removal)
                local pos = self.object and self.object:get_pos()
                trace[#trace + 1] = { name = name, event = "deactivate", removal = removal, pos = pos and round2(pos) }
                if orig_deact then return orig_deact(self, removal) end
            end
        end
        if watched(name) and orig then
            def.on_activate = function(self, staticdata, dtime)
                if #trace < 60 then
                    trace[#trace + 1] = { name = name, data = tostring(staticdata):sub(1, 24), dtime = dtime }
                end
                return orig(self, staticdata, dtime)
            end
        end
    end
end

return function(ctx)
    local settings = core.settings
    local phase = settings:get("devkit_load_phase") or "replay"
    local settle = tonumber(settings:get("devkit_load_settle")) or 4
    local results = { phase = phase, checks = {} }
    trace_activations(results)

    if phase == "extras" then
        results.recipes = check_recipes()
        results.checks.recipes_registered = #results.recipes.missing == 0
        results.log = scan_log(ctx)
        results.checks.no_log_errors = results.log.n_errors == 0
        return results.checks.recipes_registered, results
    end

    local f = io.open(ctx.worldpath .. "/fixture_manifest.json", "r")
    local manifest = f and core.parse_json(f:read("*a"))
    if f then f:close() end
    if not manifest then
        ctx.fail("fixture_manifest.json missing or invalid")
        return false, results
    end
    -- write_json turns {} into null
    manifest.nodes = manifest.nodes or {}
    manifest.entities = manifest.entities or {}
    results.tag = manifest.tag

    for _, n in ipairs(manifest.nodes) do
        keep_loaded(n.pos)
    end
    for _, e in ipairs(manifest.entities) do
        if e.pos then
            local mover = e.name:find("meteor", 1, true) or e.name:find("asteroid", 1, true)
            keep_loaded_margin(e.pos, mover and 2 or 0)
        end
    end
    keep_seed_loaded()
    local seed = settings:get_bool("devkit_load_seed", false)

    core.after(settle, function()
        results.replay = {
            nodes = snapshot_nodes(manifest),
            entities = snapshot_entities(),
        }
        local function finish(extra_wait)
            core.after(extra_wait, function()
                local snap = snapshot_entities()
                results.final = { entities = snap, nodes = snapshot_nodes(manifest) }
                if seed then results.seeded = { entities = snap, nodes = results.seeded_nodes } end
                results.log = scan_log(ctx)
                local r = results.replay
                results.checks.nodes_known = #r.nodes.node_bad == 0
                results.checks.stacks_known = #r.nodes.unknown_stacks == 0
                results.checks.no_log_errors = results.log.n_errors == 0
                results.checks.no_unknown_log_lines = results.log.n_unknown == 0
                local ok = true
                for _, v in pairs(results.checks) do
                    ok = ok and v
                end
                ctx.finish(ok, results)
            end)
        end
        if seed then
            results.seeded_nodes = seed_nodes()
            finish(settle)
        else
            finish(0)
        end
    end)
    return "async"
end
