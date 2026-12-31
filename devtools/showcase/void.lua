-- Void worlds: the game generates nothing, so only what devkit places exists.
-- init.lua loads this in the server environment and registers it as a mapgen
-- script. Empty the callback list instead of clearing nodes afterwards: newer
-- Skyblock: Zero writes The Core into neighboring chunks as well.
-- Run once every mod has registered its generators.
core.register_on_mods_loaded(function()
    local generators = core.registered_on_generateds
    for i = #generators, 1, -1 do
        generators[i] = nil
    end
end)
