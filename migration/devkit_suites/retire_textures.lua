-- Suite retire_textures: every texture an inert stand-in (`_migrate` set)
-- references must exist in some mod. Also lists names that several mods provide.

local VISUAL_KEYS = {
    "tiles", "overlay_tiles", "special_tiles",
    "inventory_image", "wield_image", "inventory_overlay", "wield_overlay",
}

local NAMES_SHOWN = 3

local function collect(v, out)
    if type(v) == "string" then
        for file in v:gmatch("([%w_%-%.]+%.png)") do
            out[file] = true
        end
    elseif type(v) == "table" then
        for _, x in pairs(v) do
            collect(x, out)
        end
    end
end

return function(ctx)
    -- file name -> providing mods
    local providers = {}
    for _, mod in ipairs(core.get_modnames()) do
        for _, file in ipairs(core.get_dir_list(core.get_modpath(mod) .. "/textures", false)) do
            providers[file] = providers[file] or {}
            table.insert(providers[file], mod)
        end
    end

    local checked, missing, shadowed, sources = 0, {}, {}, {}
    local standins = 0
    for name, def in pairs(core.registered_items) do
        if def._migrate then
            standins = standins + 1
            local files = {}
            for _, key in ipairs(VISUAL_KEYS) do
                collect(def[key], files)
            end
            for file in pairs(files) do
                checked = checked + 1
                local mods = providers[file]
                if not mods then
                    missing[name] = missing[name] or {}
                    table.insert(missing[name], file)
                else
                    sources[file] = table.concat(mods, ",")
                    if #mods > 1 then
                        shadowed[name .. " " .. file] = mods
                    end
                end
            end
        end
    end
    for _, list in pairs(missing) do
        table.sort(list)
    end

    local names = {}
    for name in pairs(missing) do
        names[#names + 1] = name
    end
    table.sort(names)
    local n_missing = #names
    if n_missing > 0 then
        local msg = n_missing .. " inert stand-ins reference missing textures: "
            .. table.concat(names, ", ", 1, math.min(n_missing, NAMES_SHOWN))
        if n_missing > NAMES_SHOWN then msg = msg .. " (+" .. n_missing - NAMES_SHOWN .. " more)" end
        ctx.fail(msg)
    end
    local details = { standins = standins, checked = checked, missing = missing, shadowed = shadowed, sources = sources }
    -- A game without stand-ins has nothing to check.
    return n_missing == 0 and (checked > 0 or standins == 0), details
end
