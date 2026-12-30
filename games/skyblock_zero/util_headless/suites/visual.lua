-- Suite visual: dump the visual fields of named items, nodes and entities,
-- plus description, groups and recipes found at runtime.
-- Run it inside the last tag that had the names.
--
-- Settings (DEVKIT_HEADLESS_CONF):
--   sbz_visual_names  comma separated names to dump
--   sbz_visual_label  tag name (never game_version); default devkit_selftest_label
--   (the dump module comes from ctx.dump_lib)
-- Output: <world>/visual_<label>.json
-- needs: setting sbz_visual_names; run: DEVKIT_HEADLESS_CONF='sbz_visual_names = A,B' devkit run {ref} visual

local VISUAL_KEYS = {
    "tiles",
    "overlay_tiles",
    "special_tiles",
    "drawtype",
    "mesh",
    "node_box",
    "selection_box",
    "collision_box",
    "connect_sides",
    "connects_to",
    "paramtype",
    "paramtype2",
    "use_texture_alpha",
    "alpha",
    "post_effect_color",
    "light_source",
    "sunlight_propagates",
    "walkable",
    "pointable",
    "color",
    "palette",
    "visual_scale",
    "inventory_image",
    "inventory_overlay",
    "wield_image",
    "wield_overlay",
    "wield_scale",
}

local ENTITY_KEYS = {
    "visual",
    "visual_size",
    "mesh",
    "textures",
    "colors",
    "use_texture_alpha",
    "spritediv",
    "initial_sprite_basepos",
    "is_visible",
    "makes_footstep_sound",
    "backface_culling",
    "glow",
    "collisionbox",
    "selectionbox",
    "physical",
    "static_save",
}

local function setting(key)
    local v = core.settings:get(key)
    if v == nil or v == "" then return nil end
    return v
end

-- Drop functions and userdata, keep plain data. Strings stay as they are.
local function plain(v, depth)
    depth = depth or 0
    local t = type(v)
    if t == "function" or t == "userdata" or t == "thread" then return nil end
    if t ~= "table" then return v end
    if depth > 12 then return nil end
    local copy = {}
    for k, val in pairs(v) do
        copy[k] = plain(val, depth + 1)
    end
    return copy
end

local function pick(def, keys)
    local out = {}
    for _, key in ipairs(keys) do
        if def[key] ~= nil then out[key] = plain(def[key]) end
    end
    return out
end

-- Core crafts and machine crafts whose output is `name`.
local function recipes_of(name)
    local list = {}
    local ok, core_crafts = pcall(core.get_all_craft_recipes, name)
    for _, r in ipairs(ok and core_crafts or {}) do
        list[#list + 1] = {
            source = "core",
            type = r.type,
            width = r.width,
            items = plain(r.items),
            output = r.output,
        }
    end
    local api = rawget(_G, "sbz_api")
    local crafts = api and api.recipe and api.recipe.registered_crafts or {}
    for _, craft in ipairs(crafts) do
        local outs = craft.output
        if type(outs) ~= "table" then outs = { outs } end
        for _, out in ipairs(outs) do
            if type(out) == "string" and ItemStack(out):get_name() == name then
                list[#list + 1] = {
                    source = "machine",
                    type = tostring(craft.type),
                    items = plain(craft.items),
                    output = plain(craft.output),
                }
                break
            end
        end
    end
    return list
end

-- Craft recipes that use `name` as an ingredient are not collected: the
-- report only needs how the item was made.

local function describe(name)
    local entry = { name = name }
    local items = core.registered_items
    local def = rawget(items, name)
    local ent = core.registered_entities[name]
    local target = rawget(core.registered_aliases or {}, name)
    if target ~= nil then entry.alias_target = target end
    if def then
        entry.type = def.type
        entry.description = def.description
        entry.short_description = def.short_description
        entry.groups = plain(def.groups or {})
        entry.stack_max = def.stack_max
        entry.visual = pick(def, VISUAL_KEYS)
        entry.recipes = recipes_of(name)
        entry.has_on_construct = def.on_construct ~= nil
        entry.has_on_rightclick = def.on_rightclick ~= nil
    end
    if ent then
        entry.entity = pick(ent, ENTITY_KEYS)
        if type(ent.initial_properties) == "table" then
            entry.entity_initial_properties = pick(ent.initial_properties, ENTITY_KEYS)
        end
    end
    entry.exists = def ~= nil or ent ~= nil
    return entry
end

return function(ctx)
    -- run.sh takes its label from git describe; a tag may hold "/" or "+".
    local fallback = (setting("devkit_selftest_label") or "dev"):gsub("[^%w_.%-]", "_"):sub(1, 64)
    local label = setting("sbz_visual_label") or fallback
    if not label:match("^[%w_.%-]+$") then
        ctx.fail("bad label: " .. label)
        return false, {}
    end
    local names_s = setting("sbz_visual_names")
    if not names_s then
        ctx.fail("sbz_visual_names not set")
        return false, {}
    end
    local lib, err = ctx.dump_lib()
    if not lib then
        ctx.fail(err)
        return false, {}
    end

    local entries, missing = {}, {}
    for name in names_s:gmatch("[^,%s]+") do
        local e = describe(name)
        entries[name] = e
        if not e.exists then missing[#missing + 1] = name end
    end
    table.sort(missing)

    local doc = { meta = { label = label, tag = label, engine = core.get_version().string }, names = entries }
    local path = ctx.worldpath .. "/visual_" .. label .. ".json"
    local wrote = core.safe_file_write(path, lib.encode(doc, 3) .. "\n")
    if not wrote then ctx.fail("could not write " .. path) end

    -- A name that is only an alias key in this tag is legitimate (alias only
    -- names); the report reads alias_target from the file.
    local unresolved = {}
    for _, name in ipairs(missing) do
        if entries[name].alias_target == nil then unresolved[#unresolved + 1] = name end
    end
    local checks = { written = wrote, all_names_found = #unresolved == 0 }
    local ok = wrote and #unresolved == 0
    return ok, { checks = checks, file = path, label = label, missing = missing, unresolved = unresolved }
end
