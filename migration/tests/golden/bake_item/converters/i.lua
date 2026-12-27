-- BAKED by migrate bake. Do not edit; regenerate with `devkit migration manifest --bake`.
-- Copied from mods/i/migrations_code.lua; edit that file.

-- Item converters.
local DUST = "i:dust"

return {
    fix_gem = function(stack)
        stack:set_name("i:gem")
        return stack
    end,
    fix2 = function(stack)
        stack:set_name("i:gem")
        return stack
    end,
    to_dust = function(stack)
        if stack:get_count() == 7 then error("seven") end
        return DUST .. " " .. stack:get_count()
    end,
}
