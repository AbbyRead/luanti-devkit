-- Converters.
local KNOWN = { a = true }

return {
    fix_data = function(staticdata)
        if KNOWN[staticdata] then return staticdata end
        return nil, "unknown"
    end,
}
