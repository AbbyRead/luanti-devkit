-- BAKED by migrate bake. Do not edit; regenerate with `devkit migration manifest --bake`.
-- Copied from mods/c/migrations_code.lua; edit that file.

-- Converters.
local KNOWN = { a = true }

return {
    fix_data = function(staticdata)
        if KNOWN[staticdata] then return staticdata end
        return nil, "unknown"
    end,
}
