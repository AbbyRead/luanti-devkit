-- Suite load (HEAD): replay a fixture world and record what the current game
-- makes of it. The same world may be loaded several times.
-- Async: entities only activate in forceloaded blocks.
--
-- Settings:
--   devkit_load_phase   replay (default): snapshot <world>/fixture_manifest.json
--                    extras: recipe check only, no fixture
--   devkit_load_seed    true on the first replay: also place the data's seed nodes
--                    and entities, so the every-load LBMs have work to repeat
--   devkit_load_settle  seconds to wait after forceload (default 4)
-- needs: world-file fixture_manifest.json; run: devkit fixture {ref}

local lib = dofile(core.get_modpath("devkit_selftest") .. "/fixture_lib.lua")

local CENTER = { x = 0, y = 8, z = 0 }
local RADIUS = 80
-- Game facts, from load_data.lua in a suite dir (see docs/SUITES.md).
local data = {}

local function has_word(name, words)
    for _, word in ipairs(words or {}) do
        if name:find(word, 1, true) then return true end
    end
    return false
end

local function watched(name)
    return has_word(name, data.watch)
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

-- Forceload a cube of blocks around pos: moving entities (projectiles keep their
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

-- Classify an item name as the running game sees it. The engine resolves one
-- alias hop on saved data, so a chain is unknown.
local function item_state(name)
    if name == "" then return "empty" end
    if rawget(core.registered_items, name) then return "registered" end
    local to = core.registered_aliases[name]
    if to and (to == "" or rawget(core.registered_items, to)) then return "alias" end
    return "unknown"
end

-- BEGIN migrate section
-- Extra checks for a game that runs the migrate mod, nil for any other game:
-- leftover stubs, dropped names, and in extras the failure cases.
-- failures: from load_failures_data.lua, { name, data, expect }.
-- expect: removed | kept (alive, inert, staticdata unchanged) | converted | any
local function migration_checks(ctx, data)
    local migrate = core.get_modpath("migrate") and rawget(_G, "migrate")
    if not migrate then return nil end
    local failures = ctx.data("load_failures")
    local M = { ported_setting = core.settings:get_bool("migrate_ported_manifests", false) }

    -- Names with a declared `dropped` outcome: expected to stay unknown.
    function M.dropped_names()
        local set = {}
        for _, name in ipairs(migrate.dropped_names()) do
            set[name] = true
        end
        return set
    end

    function M.describe_entity(ent, detail)
        detail.stub = ent._migrate
        detail.data = ent._migrate and ent.get_staticdata and ent:get_staticdata():sub(1, 40) or nil
    end

    function M.is_stub(ent)
        return ent._migrate
    end

    function M.add_log_key(out)
        out.migrate, out.n_migrate = {}, 0
    end

    function M.scan_line(low, keep)
        if low:find("migrate", 1, true) then keep("migrate") end
    end

    -- A seeded entity stays as an inert stub by design; any other is a leak.
    function M.no_stubs_left(details)
        for _, detail in ipairs(details) do
            local seeded = false
            for _, want in ipairs(data.seed_entities or {}) do
                seeded = seeded or detail.data == want.data
            end
            if detail.stub and not seeded then return false end
        end
        return true
    end

    -- Failure path: old-name entities with empty, garbage and valid staticdata.
    function M.run_failure_cases(lib, keep_loaded, settle, on_done)
        local runs = {}
        for i, case in ipairs(failures) do
            local pos = { x = -28 + (i % 8) * 4, y = 20 + math.floor(i / 8) * 4, z = -20 }
            keep_loaded(pos)
            local run = { name = case.name, data = case.data, expect = case.expect, pos = pos }
            runs[#runs + 1] = run
            if not core.registered_entities[case.name] then
                run.outcome = "not_registered"
            else
                local ok, obj = pcall(core.add_entity, pos, case.name, case.data)
                run.spawn_ok = ok
                if not ok then
                    run.outcome = "spawn_error"
                    run.detail = lib.first_line(obj)
                else
                    run.obj = obj
                end
            end
        end
        core.after(settle, function()
            for _, run in ipairs(runs) do
                run.obj = nil
                if not run.outcome then
                    -- add_entity returns nil when the stub removed itself, so scan the spot.
                    local found
                    for _, o in ipairs(core.get_objects_inside_radius(run.pos, 1.5)) do
                        local e = o:get_luaentity()
                        if e and (not found or e.name == run.name) then found = { obj = o, ent = e } end
                    end
                    if not found then
                        run.outcome = "removed"
                    elseif found.ent.name ~= run.name then
                        run.outcome = "converted"
                        run.detail = found.ent.name
                    else
                        run.outcome = "kept"
                        run.detail = found.ent.name
                        local ent = found.ent
                        run.data_kept = ent.get_staticdata ~= nil and ent:get_staticdata() == run.data
                        local props = found.obj:get_properties()
                        run.inert = props.is_visible == false and props.physical == false
                    end
                end
                run.pass = run.expect == "any" or run.outcome == run.expect
                if run.pass and run.outcome == "kept" and run.expect ~= "any" then
                    run.pass = run.data_kept == true and run.inert == true
                end
            end
            on_done(runs)
        end)
    end

    return M
end
-- END migrate section

-- Set per run: migration_checks(), nil without that mod.
local mig

local function snapshot_entities()
    local counts, details, stubs = {}, {}, 0
    for _, obj in ipairs(core.get_objects_inside_radius(CENTER, RADIUS)) do
        local ent = obj:get_luaentity()
        if ent then
            counts[ent.name] = (counts[ent.name] or 0) + 1
            if mig and mig.is_stub(ent) then stubs = stubs + 1 end
            if watched(ent.name) then
                local pos = obj:get_pos()
                local detail = {
                    name = ent.name,
                    pos = pos and round2(pos),
                    velocity = round2(obj:get_velocity() or vector.zero()),
                }
                if mig then mig.describe_entity(ent, detail) end
                details[#details + 1] = detail
            end
        end
    end
    table.sort(details, function(a, b)
        if a.name ~= b.name then return a.name < b.name end
        return lib.pos_key(a.pos or vector.zero()) < lib.pos_key(b.pos or vector.zero())
    end)
    return { counts = counts, details = details, stub_objects = mig and stubs or nil }
end

local function snapshot_nodes(manifest)
    local dropped = mig and mig.dropped_names() or {}
    local hist, changed, bad = {}, {}, {}
    local dropped_stacks, dropped_nodes = {}, {}
    local stack_names, stack_state, unknown_stacks = {}, {}, {}
    local stacks_total = 0
    for _, n in ipairs(manifest.nodes) do
        local now = core.get_node(n.pos).name
        hist[now] = (hist[now] or 0) + 1
        if now ~= n.name then changed[#changed + 1] = n.name .. " -> " .. now end
        if now == n.name and dropped[now] and item_state(now) == "unknown" then
            dropped_nodes[now] = true
        elseif now == "ignore" or item_state(now) == "unknown" then
            bad[#bad + 1] = n.name .. " -> " .. now
        end
        local inv = core.get_meta(n.pos):get_inventory()
        for listname in pairs(inv:get_lists()) do
            for name, count in pairs(lib.count_list(inv, listname)) do
                stack_names[name] = (stack_names[name] or 0) + count
                stacks_total = stacks_total + 1
                local state = item_state(name)
                stack_state[state] = (stack_state[state] or 0) + 1
                if state == "unknown" then
                    if dropped[name] then dropped_stacks[name] = true else unknown_stacks[name] = true end
                end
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
        dropped_stacks = mig and lib.sorted_keys(dropped_stacks) or nil,
        dropped_nodes = mig and lib.sorted_keys(dropped_nodes) or nil,
    }
end

-- Log lines about unknown items and errors (this run only).
local function scan_log(ctx)
    local out = { errors = {}, unknown = {}, n_errors = 0, n_unknown = 0 }
    if mig then mig.add_log_key(out) end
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
        if mig then mig.scan_line(low, keep) end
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

-- Seeded nodes and entities give every-load LBMs work that has to stay
-- idempotent. Positions are assigned in data order.
local SEED_NODE_ORIGIN = { x = 0, y = 4, z = -12 }
local SEED_ENTITY_ORIGIN = { x = -28, y = 20, z = -20 }

local function offset(origin, i)
    return { x = origin.x + (i - 1) * 3, y = origin.y, z = origin.z }
end

-- Transient forceloads do not persist: repeat them on every run.
local function keep_seed_loaded()
    for i in ipairs(data.seed_nodes or {}) do
        keep_loaded(offset(SEED_NODE_ORIGIN, i))
    end
    if data.seed_entities then keep_loaded_margin(SEED_ENTITY_ORIGIN, 1) end
end

local function seed_nodes()
    local placed = {}
    for i, want in ipairs(data.seed_nodes or {}) do
        local name = want.name or first_in_group(want.group)
        local pos = offset(SEED_NODE_ORIGIN, i)
        if name and core.registered_nodes[name] then
            place(pos, name)
            placed[#placed + 1] = { name = name, pos = pos }
        else
            placed[#placed + 1] = { name = name or "group:" .. want.group, pos = pos, missing = true }
        end
    end
    for i, want in ipairs(data.seed_entities or {}) do
        local pos = offset(SEED_ENTITY_ORIGIN, i)
        if core.registered_entities[want.name] then
            pcall(core.add_entity, pos, want.name, want.data or "")
            placed[#placed + 1] = { name = want.name, pos = pos, data = want.data }
        end
    end
    return placed
end

-- Every craft output and ingredient has to be a registered item or a group.
local function check_recipes()
    local missing, total = {}, 0
    local function known(name)
        if name == "" or name:sub(1, 6) == "group:" then return true end
        return item_state(ItemStack(name):get_name()) ~= "unknown"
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
    -- Recipes the engine does not know: data.recipes() lists
    -- { id = s, kind = s, outputs = { name }, inputs = { name } }.
    local custom = data.recipes and data.recipes() or {}
    for _, craft in ipairs(custom) do
        for _, out in ipairs(craft.outputs or {}) do
            check(craft.kind or "custom", craft.id, out, craft.inputs or {})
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
    data = ctx.data("load")
    local settings = core.settings
    local phase = settings:get("devkit_load_phase") or "replay"
    local settle = tonumber(settings:get("devkit_load_settle")) or 4
    mig = migration_checks(ctx, data)
    local results = { phase = phase, checks = {} }
    if mig then results.ported_setting = mig.ported_setting end
    trace_activations(results)

    if phase == "extras" then
        results.recipes = check_recipes()
        results.checks.recipes_registered = #results.recipes.missing == 0
        local function finish_extras()
            results.log = scan_log(ctx)
            results.checks.no_log_errors = results.log.n_errors == 0
        end
        if not mig then
            finish_extras()
            return results.checks.recipes_registered, results
        end
        mig.run_failure_cases(lib, keep_loaded, settle, function(runs)
            results.failure_path = runs
            local ok = true
            for _, run in ipairs(runs) do
                ok = ok and run.pass == true
            end
            results.checks.failure_path_as_expected = ok
            finish_extras()
            ctx.finish(results.checks.recipes_registered and ok, results)
        end)
        return "async"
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
            keep_loaded_margin(e.pos, has_word(e.name, data.movers) and 2 or 0)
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
                if mig then results.checks.no_stub_objects_left = mig.no_stubs_left(r.entities.details) end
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
