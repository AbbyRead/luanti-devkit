-- Stand-in for a registry dump, for item_browser.lua in games without one.
-- Same player-accessible rule as node_grid.lua: description present, not
-- hidden from creative unless it is a craft output.

local M = {}

local function scan(defs)
    local out = {}
    for name, def in pairs(defs or {}) do
        local desc = def.description or ""
        local hidden = (def.groups and def.groups.not_in_creative_inventory or 0) > 0
        out[name] = {
            description = desc,
            modname = name:match("^([^:]+):") or "",
            player_accessible = name ~= ""
                and desc ~= ""
                and (not hidden or core.get_all_craft_recipes(name) ~= nil),
        }
    end
    return out
end

function M.build()
    return {
        nodes = scan(core.registered_nodes),
        craftitems = scan(core.registered_craftitems),
        tools = scan(core.registered_tools),
    }
end

return M
