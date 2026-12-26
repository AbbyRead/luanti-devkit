-- Accept a definition table that is registered twice, as engines before the
-- reuse check did. Register a copy, so the first registration keeps its name.
-- match: Item definition table was reused between registrations
-- older-engine: 5.17.0
local register_item = core.register_item

function core.register_item(name, def)
    local mt = type(def) == "table" and getmetatable(def)
    local index = mt and mt.__index
    if type(index) == "table" then
        local copy = {}
        for key, value in pairs(def) do
            copy[key] = value
        end
        -- Keep a mod's own base table, as the engine reads `type` through it.
        -- Leave an engine default off, as the engine rejects it.
        if index ~= core.nodedef_default and index ~= core.craftitemdef_default
                and index ~= core.tooldef_default and index ~= core.noneitemdef_default then
            setmetatable(copy, { __index = index })
        end
        core.log("warning", "[devkit_compat] reused_defs: copied the definition of " .. tostring(name))
        def = copy
    end
    return register_item(name, def)
end
