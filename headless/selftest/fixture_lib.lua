-- Pure helpers for the fixture suites. No engine globals: everything the
-- engine provides is passed in, so busted can test this with fakes.

local M = {}

-- Return `count` positions on a flat grid: `per_row` columns along x, rows along z.
function M.grid(count, origin, spacing, per_row)
    local out = {}
    for i = 0, count - 1 do
        out[#out + 1] = {
            x = origin.x + (i % per_row) * spacing,
            y = origin.y,
            z = origin.z + math.floor(i / per_row) * spacing,
        }
    end
    return out
end

function M.pos_key(p)
    return p.x .. "," .. p.y .. "," .. p.z
end

-- Add one stack per name with inv:add_item. Return placed names, skipped names.
function M.fill_list(inv, listname, names, make_stack)
    local placed, skipped = {}, {}
    for _, name in ipairs(names) do
        local left = inv:add_item(listname, make_stack(name))
        if left:is_empty() then
            placed[#placed + 1] = name
        else
            skipped[#skipped + 1] = name
        end
    end
    return placed, skipped
end

-- Fill empty slots with copies of the stored stacks, so a node that produces
-- items on its own (an ABM or timer) has no room to change the list.
function M.pad_list(inv, listname)
    local list = inv:get_list(listname) or {}
    local held = {}
    for _, stack in ipairs(list) do
        if not stack:is_empty() then held[#held + 1] = stack end
    end
    if #held == 0 then return end
    local n = 0
    for i, stack in ipairs(list) do
        if stack:is_empty() then
            inv:set_stack(listname, i, held[n % #held + 1])
            n = n + 1
        end
    end
end

-- Map item name -> total count for one list.
function M.count_list(inv, listname)
    local counts = {}
    for _, stack in ipairs(inv:get_list(listname) or {}) do
        if not stack:is_empty() then
            local n = stack:get_name()
            counts[n] = (counts[n] or 0) + stack:get_count()
        end
    end
    return counts
end

-- Snapshot every list of an inventory: { list = { size = n, counts = {...} } }.
function M.snapshot_lists(inv)
    local out = {}
    for listname in pairs(inv:get_lists()) do
        out[listname] = { size = inv:get_size(listname), counts = M.count_list(inv, listname) }
    end
    return out
end

-- First line of an error message, without the traceback.
function M.first_line(msg)
    return (tostring(msg):match("^[^\n]*"))
end

-- Classify an entity spawn attempt. `alive` is the state after settling,
-- `activated` whether on_activate ran (a nil add_entity result then means the
-- entity removed itself).
function M.entity_outcome(spawned, err, alive, activated)
    if not spawned then
        if err then return "spawn_failed", M.first_line(err) end
        if activated then return "self_removed", "removed itself during on_activate" end
        return "spawn_failed", "add_entity returned nil"
    elseif err then
        return "on_activate_error", M.first_line(err)
    elseif not alive then
        return "self_removed", "object gone after settling"
    end
    return "alive", nil
end

function M.counts_equal(a, b)
    for k, v in pairs(a) do
        if b[k] ~= v then return false end
    end
    for k in pairs(b) do
        if a[k] == nil then return false end
    end
    return true
end

local function sorted_keys(t)
    local keys = {}
    for k in pairs(t) do
        keys[#keys + 1] = k
    end
    table.sort(keys)
    return keys
end
M.sorted_keys = sorted_keys

-- A value as text that does not depend on table key order.
function M.canonical(value)
    if type(value) ~= "table" then
        return type(value) == "string" and ("%q"):format(value) or tostring(value)
    end
    local keys = {}
    for k in pairs(value) do
        keys[#keys + 1] = k
    end
    table.sort(keys, function(a, b) return tostring(a) < tostring(b) end)
    local out = {}
    for i, k in ipairs(keys) do
        out[i] = tostring(k) .. "=" .. M.canonical(value[k])
    end
    return "{" .. table.concat(out, ",") .. "}"
end

local function counts_text(counts)
    if not counts then return "(no list)" end
    local out = {}
    for _, name in ipairs(sorted_keys(counts)) do
        out[#out + 1] = name .. "=" .. counts[name]
    end
    return #out > 0 and table.concat(out, " ") or "(empty)"
end

-- Compare a manifest with what the reloaded world holds.
-- probe.node_name(pos) -> string, probe.list_counts(pos, list) -> map or nil,
-- probe.entity_counts() -> map name -> count. `known_drift` maps a node name to
-- the one name the game itself may turn it into on load; such a node is
-- reported in `drifts`, not failed (its lists must still match).
-- `entity_drift` maps an entity name to the reason it may change count on load.
-- Optional probe.all_entities() -> list of { name, data = string? }.
-- Return checks (name -> bool), mismatches, drifts (strings) and `actual`:
-- the found contents of each differing list, and every entity, as sorted
-- strings, so two loads can be compared beyond pass or fail.
function M.verify(manifest, probe, known_drift, entity_drift)
    local checks = { nodes_present = true, lists_match = true, items_in_storage = true, entities_match = true }
    local bad, drifts = {}, {}
    local actual = { lists = {}, entities = {} }
    local function fail(check, msg)
        checks[check] = false
        bad[#bad + 1] = msg
    end

    local stored = {}
    for _, node in ipairs(manifest.nodes) do
        local got = probe.node_name(node.pos)
        if got ~= node.name and known_drift and known_drift[node.name] == got then
            drifts[#drifts + 1] = ("%s -> %s at %s"):format(node.name, got, M.pos_key(node.pos))
        elseif got ~= node.name then
            local where = M.pos_key(node.pos)
            fail("nodes_present", ("node at %s: want %s, got %s"):format(where, node.name, tostring(got)))
        end
        -- write_json turns empty tables into null, so read them back as {}.
        local lists = node.lists or {}
        for _, listname in ipairs(sorted_keys(lists)) do
            local want = lists[listname].counts or {}
            local have = probe.list_counts(node.pos, listname)
            if not have or not M.counts_equal(want, have) then
                fail("lists_match", ("list %s at %s (%s) differs"):format(listname, M.pos_key(node.pos), node.name))
                actual.lists[#actual.lists + 1] =
                    ("%s %s: %s"):format(M.pos_key(node.pos), listname, counts_text(have))
            end
            if node.role == "storage" then
                for name in pairs(want) do
                    stored[name] = true
                end
            end
        end
    end
    for _, name in ipairs(manifest.items or {}) do
        if not stored[name] then fail("items_in_storage", "item not in storage: " .. name) end
    end

    -- Only entities that were alive at build time must persist. The others are
    -- recorded gaps (they need a node or other context): report, do not fail.
    local found = probe.entity_counts()
    for _, ent in ipairs(manifest.entities or {}) do
        local want = ent.count or 0
        local have = found[ent.name] or 0
        if ent.status ~= "alive" or (entity_drift and entity_drift[ent.name]) then
            if have ~= want then
                drifts[#drifts + 1] = ("entity %s: gap (%s), build count %d, reload count %d"):format(
                    ent.name, ent.status, want, have)
            end
        elseif have ~= want then
            local msg = "entity %s: want %d, got %d"
            fail("entities_match", msg:format(ent.name, want, have))
        end
    end
    for _, e in ipairs(probe.all_entities and probe.all_entities() or {}) do
        actual.entities[#actual.entities + 1] = e.data and (e.name .. " " .. e.data) or e.name
    end
    table.sort(actual.lists)
    table.sort(actual.entities)
    return checks, bad, drifts, actual
end

return M
