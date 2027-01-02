-- Accept a definition table that is registered twice, as engines before the
-- reuse check did. Register a copy, and give the first registration back the
-- name and values it had, which later changes to the shared table would lose.
-- match: Item definition table was reused between registrations
-- older-engine: 5.17.0
local register_item = core.register_item
local first = {} -- definition table -> what its first registration held
local registries = {"registered_items", "registered_nodes", "registered_craftitems", "registered_tools"}

local function remember(def)
    local copy = table.copy(def)
    setmetatable(copy, getmetatable(def))
    first[def] = copy
end

local function restore(def)
    local copy = first[def]
    if not copy then
        return
    end
    for _, registry in ipairs(registries) do
        if core[registry][copy.name] == def then
            core[registry][copy.name] = copy
        end
    end
end

function core.register_item(name, def)
    local mt = type(def) == "table" and getmetatable(def)
    local index = mt and mt.__index
    local reused
    if type(index) == "table" then
        local copy = table.copy(def)
        -- Keep a mod's own base table, as the engine reads `type` through it.
        -- Leave an engine default off, as the engine rejects it.
        if index ~= core.nodedef_default and index ~= core.craftitemdef_default
                and index ~= core.tooldef_default and index ~= core.noneitemdef_default then
            setmetatable(copy, { __index = index })
        end
        core.log("warning", "[devkit_compat] reused_defs: copied the definition of " .. tostring(name))
        reused, def = def, copy
    end
    local result = register_item(name, def)
    if reused then
        restore(reused)
    elseif type(def) == "table" then
        remember(def)
    end
    return result
end
