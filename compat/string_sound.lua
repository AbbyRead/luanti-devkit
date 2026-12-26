-- Accept a string in a definition's `sound` field, as old games used it for
-- their own callbacks. Hide it from the engine, then put it back.
-- match: bad argument #7 to 'register_item_raw' (table expected, got string)
local register_item = core.register_item

function core.register_item(name, def)
    local sound = type(def) == "table" and rawget(def, "sound")
    if type(sound) ~= "string" then
        return register_item(name, def)
    end
    def.sound = nil
    local result = register_item(name, def)
    -- The engine blocks plain assignment after registration.
    rawset(def, "sound", sound)
    core.log("warning", "[devkit_compat] string_sound: kept sound of " .. tostring(name))
    return result
end
