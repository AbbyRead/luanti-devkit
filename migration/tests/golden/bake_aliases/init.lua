-- BAKED by migrate bake. Do not edit; regenerate with `devkit migration manifest --bake`.
-- 6 aliases from 2 manifests.

local mg = rawget(_G, "migrate")
local skip = mg and mg.is_replaced or function() return false end

-- mods/g/migrations.lua
if core.settings:get_bool("g_on", false) then
    -- g:x (since 50)
    if not skip("g:x") then
        core.register_alias("g:x", "g:y")
    end
end

-- mods/m/migrations.lua
-- m:old_cable (since 48)
if not skip("m:old_cable") then
    core.register_alias("m:old_cable", "m:cable")
end
-- m:a (since 48)
if not skip("m:a") then
    core.register_alias("m:a", "m:d")
end
if not skip("m:b") then
    core.register_alias("m:b", "m:d")
end
-- m:c (since 49)
if not skip("m:c") then
    core.register_alias("m:c", "m:d")
end
-- m:rm (since 49)
if not skip("m:rm") then
    core.register_alias("m:rm", "m:d")
end
