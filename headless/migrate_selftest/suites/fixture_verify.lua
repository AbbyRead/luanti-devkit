-- Suite fixture_verify: reload a fixture world and compare it with
-- <world>/fixture_manifest.json. Async: entities only activate in forceloaded
-- blocks, so it forceloads the area (transient) and waits.
-- Settings: migrate_fixture_settle (seconds, default 4).
-- needs: world-file fixture_manifest.json; run: devkit fixture {ref}

local lib = dofile(core.get_modpath("migrate_selftest") .. "/fixture_lib.lua")

-- Names the game itself turns into other names on load, with the source line.
local KNOWN_DRIFT = {
    -- meteorite_maker.lua swap_node: a machine with no power goes back to _off.
    ["sbz_meteorites:meteorite_maker_on"] = "sbz_meteorites:meteorite_maker_off",
}

-- Entities whose own on_activate consumes them when staticdata exists.
local ENTITY_DRIFT = {
    -- legacy tubed_item re-injects its item into the tube network and removes itself.
    ["pipeworks:tubed_item"] = "re-injects the item on activation",
}

return function(ctx)
    local f = io.open(ctx.worldpath .. "/fixture_manifest.json", "r")
    local manifest = f and core.parse_json(f:read("*a"))
    if f then f:close() end
    if not manifest then
        ctx.fail("fixture_manifest.json missing or invalid")
        return false, {}
    end
    -- write_json turns {} into null
    manifest.nodes = manifest.nodes or {}
    manifest.entities = manifest.entities or {}
    local settle = tonumber(core.settings:get("migrate_fixture_settle")) or 4

    -- Forceload every block that holds a node or an entity.
    local seen = {}
    local function load_at(pos)
        local b = { x = math.floor(pos.x / 16), y = math.floor(pos.y / 16), z = math.floor(pos.z / 16) }
        local key = lib.pos_key(b)
        if seen[key] then return end
        seen[key] = true
        core.forceload_block({ x = b.x * 16, y = b.y * 16, z = b.z * 16 }, true)
    end
    for _, n in ipairs(manifest.nodes) do
        load_at(n.pos)
    end
    for _, e in ipairs(manifest.entities) do
        if e.pos then load_at(e.pos) end
    end

    core.after(settle, function()
        local names = {}
        for _, e in ipairs(manifest.entities) do
            names[e.name] = true
        end
        local probe = {
            node_name = function(pos) return core.get_node(pos).name end,
            list_counts = function(pos, listname)
                local inv = core.get_meta(pos):get_inventory()
                if inv:get_size(listname) == 0 then return nil end
                return lib.count_list(inv, listname)
            end,
            entity_counts = function()
                local counts = {}
                for _, obj in ipairs(core.get_objects_inside_radius({ x = 0, y = 8, z = 0 }, 80)) do
                    local ent = obj:get_luaentity()
                    if ent and names[ent.name] then counts[ent.name] = (counts[ent.name] or 0) + 1 end
                end
                return counts
            end,
        }
        local checks, bad, drifts = lib.verify(manifest, probe, KNOWN_DRIFT, ENTITY_DRIFT)
        checks.manifest_read = true
        local ok = true
        for _, v in pairs(checks) do
            ok = ok and v
        end
        ctx.finish(ok, {
            checks = checks,
            mismatches = bad,
            drifts = drifts,
            nodes = #manifest.nodes,
            entities = #manifest.entities,
            gaps = manifest.gaps,
        })
    end)
    return "async"
end
