-- Suite fixture_verify: reload a fixture world and compare it with
-- <world>/fixture_manifest.json. Async: entities only activate in forceloaded
-- blocks, so it forceloads the area (transient) and waits.
-- Settings: devkit_fixture_settle (seconds, default 4).
-- Optional project data in fixture_data.lua (see docs/SUITES.md):
--   known_drift = { ["mod:node"] = "mod:other" }   renames the game does on load
--   entity_drift = { ["mod:ent"] = "why" }         entities that consume themselves
-- needs: world-file fixture_manifest.json; run: devkit fixture {ref}

local lib = dofile(core.get_modpath("devkit_selftest") .. "/fixture_lib.lua")

-- An entity's saved data as comparable text; nil when it has none.
local function entity_data(ent)
    if ent.name == "__builtin:item" then return ent.itemstring end
    if not ent.get_staticdata then return nil end
    local ok, data = pcall(ent.get_staticdata, ent)
    if not ok or type(data) ~= "string" or data == "" then return nil end
    if data:sub(1, 6) == "return" then
        local value = core.deserialize(data, true)
        if value ~= nil then return lib.canonical(value) end
    end
    return data
end

return function(ctx)
    local config = ctx.data("fixture")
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
    local settle = tonumber(core.settings:get("devkit_fixture_settle")) or 4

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
            -- Every entity, so converted ones (new names) can be compared too.
            all_entities = function()
                local list = {}
                for _, ent in pairs(core.luaentities) do
                    if ent.object:get_pos() then
                        list[#list + 1] = { name = ent.name, data = entity_data(ent) }
                    end
                end
                return list
            end,
        }
        local known, ent_drift = config.known_drift or {}, config.entity_drift or {}
        local checks, bad, drifts, actual = lib.verify(manifest, probe, known, ent_drift)
        checks.manifest_read = true
        local ok = true
        for _, v in pairs(checks) do
            ok = ok and v
        end
        ctx.finish(ok, {
            checks = checks,
            mismatches = bad,
            drifts = drifts,
            actual_lists = actual.lists,
            actual_entities = actual.entities,
            nodes = #manifest.nodes,
            entities = #manifest.entities,
            gaps = manifest.gaps,
        })
    end)
    return "async"
end
