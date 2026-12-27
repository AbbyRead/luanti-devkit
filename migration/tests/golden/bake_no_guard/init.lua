-- BAKED by migrate bake. Do not edit; regenerate with `devkit migration manifest --bake`.
-- 6 aliases from 2 manifests.

-- mods/g/migrations.lua
if core.settings:get_bool("g_on", false) then
    -- g:x (since 50)
    core.register_alias("g:x", "g:y")
end

-- mods/m/migrations.lua
-- m:old_cable (since 48)
core.register_alias("m:old_cable", "m:cable")
-- m:a (since 48)
core.register_alias("m:a", "m:d")
core.register_alias("m:b", "m:d")
-- m:c (since 49)
core.register_alias("m:c", "m:d")
-- m:rm (since 49)
core.register_alias("m:rm", "m:d")
