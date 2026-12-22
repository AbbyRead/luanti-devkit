-- Suite fixture_build: fill a world with every legacy node, item and entity of
-- the running tag. Reads <world>/fixture_names.json (from fixture_names.py),
-- writes <world>/fixture_manifest.json. Async: waits for entities to settle.
-- Settings: migrate_fixture_settle (seconds, default 3).
-- needs: world-file fixture_names.json; run: devkit fixture {ref}

local lib = dofile(core.get_modpath("migrate_selftest") .. "/fixture_lib.lua")

local ORIGIN = { x = 0, y = 4, z = 0 }
local SPACING = 3
local PER_ROW = 8
local STORAGE = "sbz_resources:storinator"
local MAX_STORAGE = 8

local function read_json(path)
    local f = io.open(path, "r")
    if not f then return nil end
    local data = core.parse_json(f:read("*a"))
    f:close()
    return data
end

-- Entities that only persist with real staticdata (taken from the tag's own
-- on_activate/get_staticdata). `make(pos)` returns staticdata and may place a
-- prerequisite node; `velocity` is set after spawn. Entities that remove
-- themselves on activation or have static_save = false (emerging_meteorite,
-- smartshop:item, pipeworks:tubed_item) cannot persist and stay recorded gaps.
local ENTITY_SETUP = {
    ["sbz_meteorites:meteorite"] = {
        -- Far from the attractor nodes, which pull meteorites into the grid.
        at = { x = -30, y = 10, z = -30 },
        make = function() return "matter_blob" end,
        velocity = { x = 0, y = 0.5, z = 0 },
    },
    ["drawers:visual"] = {
        -- on_activate removes the entity unless a drawer node is at its position.
        make = function(pos)
            local drawer
            for name in pairs(core.registered_nodes) do
                if core.get_item_group(name, "drawer") > 0 and (not drawer or name < drawer) then drawer = name end
            end
            if not drawer then return nil end
            core.swap_node(pos, { name = drawer })
            return core.serialize({
                drawer_posx = pos.x, drawer_posy = pos.y, drawer_posz = pos.z,
                texture = "blank.png", drawerType = 1, visualId = "",
            })
        end,
    },
}

-- Keep a block active (transient forceload), or entities there deactivate
-- while the suite waits and read as "gone".
local function keep_loaded(pos)
    core.forceload_block({
        x = math.floor(pos.x / 16) * 16,
        y = math.floor(pos.y / 16) * 16,
        z = math.floor(pos.z / 16) * 16,
    }, true)
end

local function make_stack(name)
    local stack = ItemStack(name)
    stack:set_count(stack:get_stack_max())
    return stack
end

local function names_of(list)
    local out = {}
    for _, e in ipairs(list) do
        out[#out + 1] = e.name
    end
    return out
end

-- Place a node, run on_construct in pcall, return an error string or nil.
-- swap_node skips on_construct; set_node would run it unprotected.
local function place(pos, name)
    core.swap_node(pos, { name = name })
    local construct = core.registered_nodes[name].on_construct
    if not construct then return nil end
    local ok, err = pcall(construct, vector.copy(pos))
    return not ok and tostring(err) or nil
end

local function fill_node(pos, items)
    local inv = core.get_meta(pos):get_inventory()
    local skipped = {}
    for listname in pairs(inv:get_lists()) do
        local _, left = lib.fill_list(inv, listname, items, make_stack)
        skipped[listname] = #left
    end
    return lib.snapshot_lists(inv), skipped
end

-- Spawn with on_activate wrapped, so a Lua error there is recorded, not fatal.
local function spawn(pos, name, staticdata)
    local def = core.registered_entities[name]
    local orig = def and def.on_activate
    local caught, activated
    if orig then
        def.on_activate = function(...)
            activated = true
            local ok, err = xpcall(orig, debug.traceback, ...)
            if not ok then caught = tostring(err) end
        end
    end
    local ok, obj = pcall(core.add_entity, pos, name, staticdata)
    if orig then def.on_activate = orig end
    if not ok then return nil, lib.first_line(obj) end
    return obj, caught, activated
end

return function(ctx)
    local names = read_json(ctx.worldpath .. "/fixture_names.json")
    if type(names) ~= "table" or type(names.items) ~= "table"
        or type(names.nodes) ~= "table" or type(names.entities) ~= "table" then
        ctx.fail("missing data: fixture_names.json missing or unusable in the world dir")
        return false, {}
    end
    local settle = tonumber(core.settings:get("migrate_fixture_settle")) or 3
    local item_names = names_of(names.items)
    local manifest = {
        tag = names.tag,
        label = core.settings:get("migrate_selftest_label"),
        items = item_names,
        nodes = {},
        entities = {},
        gaps = {},
    }
    local results = { construct_errors = {}, skipped_items = {}, checks = {} }

    -- Legacy nodes on the grid, then storage nodes after them.
    local nodes = names.nodes
    local pos_list = lib.grid(#nodes + MAX_STORAGE, ORIGIN, SPACING, PER_ROW)
    local slot = 0
    local function add_node(name, role, items)
        slot = slot + 1
        local pos = pos_list[slot]
        local err = place(pos, name)
        if err then results.construct_errors[#results.construct_errors + 1] = name .. ": " .. err end
        local lists = fill_node(pos, items)
        manifest.nodes[#manifest.nodes + 1] = { name = name, role = role, pos = pos, lists = lists }
        return lists
    end
    for _, node in ipairs(nodes) do
        if core.registered_nodes[node.name] then
            add_node(node.name, "legacy", item_names)
        else
            manifest.gaps[#manifest.gaps + 1] = "node not registered: " .. node.name
        end
    end
    local storage_ok = core.registered_nodes[STORAGE] ~= nil
    if not storage_ok then
        -- With nothing to store (no legacy items), no storage is needed.
        if #item_names > 0 then ctx.fail("storage node not registered: " .. STORAGE) end
    else
        -- Overflow storage nodes only get what the earlier ones could not hold.
        local pending = item_names
        for _ = 1, MAX_STORAGE do
            local lists = add_node(STORAGE, "storage", pending)
            local held = {}
            for _, l in pairs(lists) do
                for n in pairs(l.counts) do
                    held[n] = true
                end
            end
            local left = {}
            for _, n in ipairs(pending) do
                if not held[n] then left[#left + 1] = n end
            end
            pending = left
            if #pending == 0 then break end
        end
    end

    -- Entities one row above the grid.
    local ents = {}
    local epos = lib.grid(#names.entities, { x = ORIGIN.x, y = ORIGIN.y + 6, z = ORIGIN.z }, SPACING, PER_ROW)
    for _, p in ipairs(epos) do
        keep_loaded(p)
    end
    for i, e in ipairs(names.entities) do
        if core.registered_entities[e.name] then
            local setup = ENTITY_SETUP[e.name]
            if setup and setup.at then
                epos[i] = setup.at
                keep_loaded(epos[i])
            end
            local data = setup and setup.make(epos[i])
            local obj, err, activated = spawn(epos[i], e.name, data)
            if obj and setup and setup.velocity then obj:set_velocity(setup.velocity) end
            ents[#ents + 1] = { name = e.name, obj = obj, err = err, activated = activated, pos = epos[i] }
        else
            manifest.entities[#manifest.entities + 1] =
                { name = e.name, status = "not_registered", reason = "no registered entity", count = 0 }
        end
    end

    core.after(settle, function()
        -- Count by name in the whole area: nodes (LBMs, timers) may spawn entities too.
        local area = {}
        for _, obj in ipairs(core.get_objects_inside_radius({ x = 0, y = 8, z = 0 }, 80)) do
            local ent = obj:get_luaentity()
            if ent then area[ent.name] = (area[ent.name] or 0) + 1 end
        end
        for _, e in ipairs(ents) do
            local alive = e.obj ~= nil and e.obj:get_pos() ~= nil
            local status, reason = lib.entity_outcome(e.obj ~= nil, e.err, alive, e.activated)
            manifest.entities[#manifest.entities + 1] =
                { name = e.name, status = status, reason = reason, pos = e.pos, count = area[e.name] or 0 }
            if status ~= "alive" then
                if (area[e.name] or 0) > 0 then reason = (reason or "") .. "; area holds " .. area[e.name] end
                manifest.gaps[#manifest.gaps + 1] = ("entity %s: %s (%s)"):format(e.name, status, tostring(reason))
            end
        end
        table.sort(manifest.entities, function(a, b) return a.name < b.name end)
        local missing = 0
        local stored = {}
        for _, node in ipairs(manifest.nodes) do
            if node.role == "storage" then
                for _, l in pairs(node.lists) do
                    for n in pairs(l.counts) do
                        stored[n] = true
                    end
                end
            end
        end
        for _, n in ipairs(item_names) do
            if not stored[n] then
                missing = missing + 1
                results.skipped_items[#results.skipped_items + 1] = n
            end
        end
        results.checks.manifest_written =
            core.safe_file_write(ctx.worldpath .. "/fixture_manifest.json", core.write_json(manifest, true))
        results.checks.all_nodes_placed = #manifest.nodes >= #nodes
        results.checks.items_in_storage = missing == 0
        results.checks.no_construct_errors = #results.construct_errors == 0
        results.nodes = #manifest.nodes
        results.entities = #manifest.entities
        results.gaps = manifest.gaps
        ctx.finish(results.checks.manifest_written and results.checks.items_in_storage, results)
    end)
    return "async"
end
