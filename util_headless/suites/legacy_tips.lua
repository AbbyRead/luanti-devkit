-- Suite legacy_tips: what retired (group `legacy`) items look like at runtime.
-- Output: <world>/legacy_tips_<label>.json, rendered by ../legacy_tips_report.py.
-- Setting: migrate_selftest_label.

local function setting(key)
    local v = core.settings:get(key)
    if v == nil or v == "" then return nil end
    return v
end

-- Make escape bytes visible, e.g. "\27(T@x)" becomes the text \27(T@x).
local function escaped(s)
    if type(s) ~= "string" then return s end
    return (s:gsub("[%z\1-\31\127]", function(c)
        if c == "\n" then return "\\n" end
        return "\\" .. c:byte()
    end))
end

local function count(s, pat)
    local _, n = s:gsub(pat, "")
    return n
end

-- Translation escapes: each \27(T@ and \27F needs a \27E. Color escapes
-- need a well-formed color and no closer (a reset is another color escape).
local function balanced(s)
    local opens = count(s, "\27%(T@") + count(s, "\27F")
    local closes = count(s, "\27E")
    local colors_ok = count(s, "\27%(c@") == count(s, "\27%(c@#%x+%)")
    return opens == closes and colors_ok, opens, closes
end

local function stack_strings(output)
    local list = type(output) == "table" and output or { output }
    local out = {}
    for _, o in ipairs(list) do
        out[#out + 1] = type(o) == "string" and o or ItemStack(o):to_string()
    end
    return out
end

local function plain(v, depth)
    depth = depth or 0
    local t = type(v)
    if t == "function" or t == "userdata" or t == "thread" then return nil end
    if t ~= "table" then return v end
    if depth > 8 then return nil end
    local copy = {}
    for k, val in pairs(v) do
        copy[k] = plain(val, depth + 1)
    end
    return copy
end

local function set_of(list)
    local set = {}
    for _, name in ipairs(list or {}) do
        set[name] = true
    end
    return set
end

local function load_order()
    local order = {}
    for i, name in ipairs(core.get_modnames()) do
        order[name] = i
    end
    return order
end

-- Registered machine crafts that take `name` as their only input.
local function recycle_crafts(name)
    local found = {}
    local recipe = rawget(_G, "sbz_api") and sbz_api.recipe
    for _, craft in ipairs(recipe and recipe.registered_crafts or {}) do
        local first = craft.items and craft.items[1]
        if type(first) == "string" and ItemStack(first):get_name() == name and #craft.items == 1 then
            found[#found + 1] = { type = tostring(craft.type), output = stack_strings(craft.output) }
        end
    end
    return found
end

local ui = rawget(_G, "sbz_ui")

local function describe(name, def, ctx)
    local sbz_api = rawget(_G, "sbz_api")
    local desc = def.description or ""
    local rendered = core.get_translated_string and core.strip_colors(core.get_translated_string("en", desc))
        or "(no get_translated_string)"
    local ok_bal, opens, closes = balanced(desc)
    local state = rawget(_G, "migrate") and migrate.retirement.recycle_state[name]
    local form = "none"
    if state then
        form = (sbz_api and sbz_api.recipe.has_recycle_hook(name)) and "function" or "list"
        if not state.outputs and state.err then form = form .. " (unresolved)" end
    end

    local entry = {
        name = name,
        kind = def.type,
        origin = def.mod_origin,
        synthetic = def._migrate == "synthetic",
        description_raw = escaped(desc),
        description_rendered = rendered,
        description_lines = #rendered:split("\n", true),
        balanced = ok_bal,
        escape_opens = opens,
        escape_closes = closes,
        short_description = escaped(def.short_description),
        where_from = def.where_from,
        groups = plain(def.groups),
        not_in_creative_inventory = (def.groups and def.groups.not_in_creative_inventory) or 0,
        stack_max = def.stack_max,
        on_recycle_form = form,
        recycle_type = state and state.type,
        recycle_outputs = state and state.outputs,
        recycle_err = state and state.err,
        recycle_crafts = recycle_crafts(name),
        craftguide_name = ui and ui.get_item_description and escaped(ui.get_item_description(name)) or nil,
        in_all_items = ctx.all[name] == true,
        in_most_everything = ctx.most[name] == true,
    }
    return entry
end

return function(ctx)
    local label = setting("migrate_selftest_label") or "dev"
    local c = {
        all = set_of(ui and ui.all_items_list),
        most = set_of(ui and ui.items_list),
    }
    local order = load_order()
    local items = {}
    for name, def in pairs(core.registered_items) do
        if def.groups and def.groups.legacy then items[#items + 1] = describe(name, def, c) end
    end
    table.sort(items, function(a, b)
        return a.name < b.name
    end)

    local doc = {
        meta = {
            label = label,
            engine = core.get_version().string,
            ported = core.settings:get_bool("migrate_ported_manifests", false),
            load_order = {
                where_from = order.where_from,
                migrate = order.migrate,
                sbz_ui = order.sbz_ui,
            },
            synthetic_only = #items > 0 and items[1].synthetic or false,
        },
        items = items,
    }
    local path = ctx.worldpath .. "/legacy_tips_" .. label .. ".json"
    local wrote = core.safe_file_write(path, core.write_json(doc, true) .. "\n")
    if not wrote then ctx.fail("could not write " .. path) end

    local checks = { written = wrote, has_items = #items > 0, mods_found = order.where_from ~= nil }
    local ok = wrote and #items > 0
    return ok, { checks = checks, file = path, count = #items }
end
