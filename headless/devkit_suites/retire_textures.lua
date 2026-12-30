-- Suite retire_textures: every texture an inert stand-in (`_migrate` set)
-- references must exist in some mod. Also lists names that several mods provide.
-- Stand-ins come from the migrate mod or from a baked mod; neither is required.

local VISUAL_KEYS = {
    "tiles", "overlay_tiles", "special_tiles",
    "inventory_image", "wield_image", "inventory_overlay", "wield_overlay",
}

local NAMES_SHOWN = 3

-- Ship with the client, so no mod and no headless server has a copy.
local ENGINE_TEXTURES = {
    ["air.png"] = true, ["blank.png"] = true, ["ignore.png"] = true,
    ["no_texture.png"] = true, ["no_texture_airlike.png"] = true,
    ["unknown_item.png"] = true, ["unknown_node.png"] = true, ["unknown_object.png"] = true,
}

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
    local standins, assumed = 0, {}
    for name, def in pairs(core.registered_items) do
        if def._migrate then
            standins = standins + 1
            local files = {}
            for _, key in ipairs(VISUAL_KEYS) do
                collect(def[key], files)
            end
            for file in pairs(files) do
                local mods = providers[file]
                if mods then
                    checked = checked + 1
                    sources[file] = table.concat(mods, ",")
                    if #mods > 1 then
                        shadowed[name .. " " .. file] = mods
                    end
                elseif ENGINE_TEXTURES[file] then
                    assumed[file] = true
                else
                    checked = checked + 1
                    missing[name] = missing[name] or {}
                    table.insert(missing[name], file)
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

    local not_checked = {}
    if standins == 0 then
        local why = core.get_modpath("migrate") and "migrate registered none"
            or "migrate is not loaded and no baked mod registered one"
        not_checked[1] = "textures: no item has `_migrate`, so there are no inert stand-ins (" .. why .. ")"
    end
    local engine = {}
    for file in pairs(assumed) do
        engine[#engine + 1] = file
    end
    table.sort(engine)
    if #engine > 0 then
        not_checked[#not_checked + 1] = table.concat(engine, ", ")
            .. ": engine textures, assumed present (a headless server has no copy)"
    end
    if #not_checked > 0 then
        details.not_checked = not_checked
        details.nothing_checked = checked == 0
    end

    -- Stand-ins that name no texture at all point to a broken check.
    if standins > 0 and checked == 0 and #engine == 0 then
        ctx.fail(standins .. " inert stand-ins name no texture")
    end
    return n_missing == 0 and (checked > 0 or standins == 0 or #engine > 0), details
end
