-- Registry dump for comparing versions: serializer and generic collector.
-- The headless runner and game tools load it with loadfile; no mod is required.
-- Load it as:
--   assert(loadfile(path))({ adapter = adapter })
--
-- Player-accessible rule (field "player_accessible"):
--   1. The item has a non-empty description (escape sequences stripped), and
--   2. it is not in group not_in_creative_inventory, unless it is the output of
--      a core craft or of a unified_inventory.register_craft recipe, or the
--      adapter's `dump_extra` unlocks it.
--
-- Adapter fields read here (all optional): `version`, `is_dev`, and
-- `dump_extra(dump, lib)`, called last to add game facts through `lib.unlock`,
-- `lib.add_recipes`, `lib.craft_summaries` and `lib.collect_entities`.
-- Option `extras`: more `{ dump_extra = fn }` tables, run after the adapter's,
-- so another tool can add its own sections without replacing the adapter.
-- Built-in sections run after the adapter's and before the extras (see below).
-- Option `devkit = true` (injected harness only): a failing `dump_extra` is
-- recorded in `dump.meta.dump_extra_error` instead of aborting the build.

local opts = ... or {}
local adapter = opts.adapter or {}
local devkit = opts.devkit == true
local extras = opts.extras or {}

local M = {}

local ARRAY_MT = {}

---Mark a table as a JSON array so an empty one encodes as [].
---@param t table?
---@return table
function M.array(t)
    return setmetatable(t or {}, ARRAY_MT)
end

---Remove color and translation escape sequences.
---@param s any
---@return string
function M.strip_escapes(s)
    if type(s) ~= "string" then return "" end
    s = s:gsub("\27%b()", ""):gsub("\27%a", "")
    return s
end

local ESCAPES = {
    ['"'] = '\\"',
    ["\\"] = "\\\\",
    ["\n"] = "\\n",
    ["\r"] = "\\r",
    ["\t"] = "\\t",
    ["\b"] = "\\b",
    ["\f"] = "\\f",
}

---@param s string
---@return string
function M.json_string(s)
    return '"'
        .. s:gsub('[%c"\\\127]', function(c)
            return ESCAPES[c] or string.format("\\u%04x", c:byte())
        end)
        .. '"'
end

local function is_array(t)
    if getmetatable(t) == ARRAY_MT then return true end
    local n = 0
    for _ in pairs(t) do
        n = n + 1
    end
    return n > 0 and n == #t
end

local function sorted_keys(t)
    local keys = {}
    for k in pairs(t) do
        keys[#keys + 1] = k
    end
    table.sort(keys, function(a, b)
        return tostring(a) < tostring(b)
    end)
    return keys
end

local function encode_number(n)
    if n ~= n or n == math.huge or n == -math.huge then return "null" end
    if n == math.floor(n) and math.abs(n) < 2 ^ 53 then return string.format("%d", n) end
    return string.format("%.14g", n)
end

---Encode a value as JSON with sorted object keys. Tables nested deeper than
---`expand` levels are written on one line.
---@param v any
---@param expand integer? levels written multi-line (default 2)
---@return string
function M.encode(v, expand)
    expand = expand or 2
    local out = {}

    local function put(val, depth)
        assert(depth < 64, "encode: nesting too deep")
        local t = type(val)
        if t == "string" then
            out[#out + 1] = M.json_string(val)
        elseif t == "number" then
            out[#out + 1] = encode_number(val)
        elseif t == "boolean" then
            out[#out + 1] = tostring(val)
        elseif t ~= "table" then
            out[#out + 1] = "null"
        else
            local arr = is_array(val)
            local keys = arr and nil or sorted_keys(val)
            local n = arr and #val or #keys
            local open, close = "{", "}"
            if arr then
                open, close = "[", "]"
            end
            if n == 0 then
                out[#out + 1] = open .. close
                return
            end

            local multi = depth < expand
            local pad = multi and ("\n" .. string.rep("  ", depth + 1)) or ""
            out[#out + 1] = open
            for i = 1, n do
                out[#out + 1] = (i > 1 and "," or "") .. pad
                if arr then
                    put(val[i], depth + 1)
                else
                    local k = keys[i]
                    out[#out + 1] = M.json_string(tostring(k)) .. (multi and ": " or ":")
                    put(val[k], depth + 1)
                end
            end
            out[#out + 1] = (multi and ("\n" .. string.rep("  ", depth)) or "") .. close
        end
    end

    put(v, 0)
    return table.concat(out)
end

---@param label any
---@return boolean
function M.valid_label(label)
    return type(label) == "string" and #label > 0 and #label <= 64 and label:match("^[%w_.%-]+$") ~= nil
end

---Return the registering mod of an item/entity/lbm/abm definition.
---@param name string?
---@param def table
---@return string
function M.modname_of(name, def)
    if type(def.mod_origin) == "string" and def.mod_origin ~= "" then return def.mod_origin end
    return name and name:match("^:?([^:]+):") or "builtin"
end

---Apply the player-accessible rule (see top of file).
---@param name string
---@param def table
---@param unlocked table<string, boolean> craft outputs and unlock table items
---@return boolean
function M.is_accessible(name, def, unlocked)
    if M.strip_escapes(def.description):match("^%s*$") then return false end
    local hidden = def.groups and (tonumber(def.groups.not_in_creative_inventory) or 0) > 0
    return not hidden or unlocked[name] == true
end

---Return a sorted copy of a list of strings.
---@param list any
---@return string[]
function M.sorted_strings(list)
    local copy = {}
    if type(list) == "string" then list = { list } end
    for _, v in ipairs(type(list) == "table" and list or {}) do
        copy[#copy + 1] = tostring(v)
    end
    table.sort(copy)
    return copy
end

---Sort entries by name, then modname, keeping input order for ties.
---@param list table[]
---@return table[]
function M.sort_entries(list)
    for i, e in ipairs(list) do
        e._i = i
    end
    table.sort(list, function(a, b)
        if a.name ~= b.name then return a.name < b.name end
        if a.modname ~= b.modname then return a.modname < b.modname end
        return a._i < b._i
    end)
    for _, e in ipairs(list) do
        e._i = nil
    end
    return list
end

if not core then return M end

local ITEM_CATEGORY = { node = "nodes", craft = "craftitems", tool = "tools" }

---Itemstring of a craft entry (string or ItemStack).
---@param v any
---@return string
local function stack_string(v)
    if type(v) == "string" then return v end
    local ok, str = pcall(function()
        return ItemStack(v):to_string()
    end)
    return ok and str or ""
end

---Itemstrings of a craft output: a string, an ItemStack or a list of them.
---@param output any
---@return string[]
local function output_strings(output)
    local list = type(output) == "table" and getmetatable(output) == nil and output or { output }
    local out = {}
    for _, entry in ipairs(list) do
        local str = stack_string(entry)
        if str ~= "" then out[#out + 1] = str end
    end
    return out
end

---Item names that are core craft outputs.
---@return table<string, boolean>
local function collect_unlocked()
    local unlocked = {}
    for name in pairs(core.registered_items) do
        if name ~= "" and core.get_all_craft_recipes(name) then unlocked[name] = true end
    end
    return unlocked
end

---Return a copy of `v` with functions and metatables dropped.
---@param v any
---@return any
local function plain(v)
    if type(v) == "function" or type(v) == "userdata" then return nil end
    if type(v) ~= "table" then return v end
    local copy = {}
    for k, val in pairs(v) do
        copy[k] = plain(val)
    end
    return copy
end

-- Visual and node-shape fields per item (nil entries are skipped).
local VISUAL_FIELDS = {
    "drawtype",
    "tiles",
    "inventory_image",
    "wield_image",
    "mesh",
    "paramtype",
    "paramtype2",
    "overlay_tiles",
    "special_tiles",
    "node_box",
    "selection_box",
    "drop",
    "light_source",
}

---Sorted names of the functions a def holds itself; engine defaults are inherited,
---so they are not listed.
---@param def table
---@return string[]
local function callback_names(def)
    local names = {}
    for k, v in pairs(def) do
        if type(v) == "function" then names[#names + 1] = tostring(k) end
    end
    table.sort(names)
    return M.array(names)
end

local function same(a, b)
    if type(a) ~= "table" or type(b) ~= "table" then return a == b end
    for k, v in pairs(a) do
        if not same(v, b[k]) then return false end
    end
    for k in pairs(b) do
        if a[k] == nil then return false end
    end
    return true
end

local REGULAR_BOX = { type = "regular" }

---Drop engine-default values of the schema 3 fields (docs/migration/DUMPS.md).
---@param entry table
---@param is_node boolean
local function omit_defaults(entry, is_node)
    if entry.light_source == 0 then entry.light_source = nil end
    if is_node then
        -- The engine copies node_box into an unset selection_box of a nodebox.
        local fallback = entry.drawtype == "nodebox" and entry.node_box or REGULAR_BOX
        if same(entry.selection_box, fallback) then entry.selection_box = nil end
    end
    if same(entry.node_box, REGULAR_BOX) then entry.node_box = nil end
end

local function collect_items(unlocked)
    local result = { nodes = {}, craftitems = {}, tools = {}, other_items = {} }
    for name, def in pairs(core.registered_items) do
        local groups = {}
        for g, v in pairs(def.groups or {}) do
            groups[g] = v
        end
        local category = result[ITEM_CATEGORY[def.type] or "other_items"]
        local entry = {
            description = M.strip_escapes(def.description),
            groups = groups,
            modname = M.modname_of(name, def),
            player_accessible = M.is_accessible(name, def, unlocked),
            stack_max = def.stack_max,
        }
        for _, key in ipairs(VISUAL_FIELDS) do
            entry[key] = plain(def[key])
        end
        entry.callbacks = callback_names(def)
        omit_defaults(entry, def.type == "node")
        category[name] = entry
    end
    return result
end

-- initial_properties keys worth diffing between versions.
local ENTITY_PROPS = {
    "visual",
    "mesh",
    "textures",
    "visual_size",
    "collisionbox",
    "selectionbox",
    "static_save",
    "hp_max",
    "glow",
    "use_texture_alpha",
}

-- Engine defaults for the flags below when a def omits them.
local ENTITY_FLAGS = { physical = false, pointable = true, is_visible = true }

---Properties a def sets: legacy top-level fields, then initial_properties on top.
---@param def table
---@return table
local function entity_props(def)
    local props = {}
    for _, key in ipairs(ENTITY_PROPS) do
        props[key] = def[key]
    end
    for key in pairs(ENTITY_FLAGS) do
        props[key] = def[key]
    end
    for key, value in pairs(type(def.initial_properties) == "table" and def.initial_properties or {}) do
        props[key] = value
    end
    return props
end

---@param registry table?
---@param with_props boolean? add physical, pointable, is_visible, initial_properties
local function collect_entities(registry, with_props)
    local result = {}
    for name, def in pairs(registry or {}) do
        local entry = {
            callbacks = callback_names(def),
            modname = M.modname_of(name, def),
            visual = type(def.initial_properties) == "table" and def.initial_properties.visual or def.visual,
        }
        if with_props then
            local props = entity_props(def)
            local initial = {}
            for _, key in ipairs(ENTITY_PROPS) do
                initial[key] = plain(props[key])
            end
            for key, default in pairs(ENTITY_FLAGS) do
                local v = props[key]
                if v == nil then v = default end
                entry[key] = v and true or false
            end
            entry.initial_properties = initial
        end
        result[name] = entry
    end
    return result
end

local function collect_lbms()
    local list = {}
    for _, def in ipairs(core.registered_lbms) do
        list[#list + 1] = {
            name = def.name or "",
            modname = M.modname_of(nil, def),
            nodenames = M.array(M.sorted_strings(def.nodenames)),
            run_at_every_load = def.run_at_every_load and true or false,
        }
    end
    return M.array(M.sort_entries(list))
end

local function collect_abms()
    local list = {}
    for _, def in ipairs(core.registered_abms) do
        list[#list + 1] = {
            name = def.label or "",
            modname = M.modname_of(nil, def),
            nodenames = M.array(M.sorted_strings(def.nodenames)),
            neighbors = M.array(M.sorted_strings(def.neighbors)),
            interval = def.interval,
            chance = def.chance,
        }
    end
    return M.array(M.sort_entries(list))
end

---Craft summaries: type, input itemstrings in order, first output, and the number
---of outputs. Sorted so two dumps diff cleanly.
---@param crafts table[] `{ type, items, output }`
---@return table
function M.craft_summaries(crafts)
    local list = {}
    for _, craft in ipairs(crafts) do
        local items = {}
        local source = type(craft.items) == "string" and { craft.items } or craft.items
        for _, entry in ipairs(type(source) == "table" and source or {}) do
            items[#items + 1] = stack_string(entry)
        end
        local outputs = output_strings(craft.output)
        list[#list + 1] = {
            type = tostring(craft.type),
            items = M.array(items),
            output = outputs[1] or "",
            outputs = #outputs,
        }
    end
    table.sort(list, function(a, b)
        if a.type ~= b.type then return a.type < b.type end
        if a.output ~= b.output then return a.output < b.output end
        return table.concat(a.items, "\0") < table.concat(b.items, "\0")
    end)
    return M.array(list)
end

local ITEM_KEYS = { "nodes", "craftitems", "tools", "other_items" }

---Mark items as player accessible although hidden from creative (see top of file).
---@param dump table
---@param names table<string, boolean>
function M.unlock(dump, names)
    for _, key in ipairs(ITEM_KEYS) do
        for name, entry in pairs(dump[key]) do
            if names[name] and not entry.description:match("^%s*$") then entry.player_accessible = true end
        end
    end
end

-- Per dump, the signatures of the recipes already added to it.
local added = setmetatable({}, { __mode = "k" })

---Signature that ignores ingredient order, output counts and aliases.
---@param kind string
---@param items string[]
---@param outputs string[]
---@return string
local function recipe_key(kind, items, outputs)
    local function part(str, with_count)
        local name, count = str:match("^(%S*)%s*(%d*)")
        name = core.registered_aliases[name] or name
        return with_count and name .. " " .. (count == "" and "1" or count) or name
    end
    local ins, outs = {}, {}
    for _, str in ipairs(items) do
        if str ~= "" then ins[#ins + 1] = part(str, true) end
    end
    for _, str in ipairs(outputs) do
        outs[#outs + 1] = part(str)
    end
    table.sort(ins)
    table.sort(outs)
    local canonical = kind:gsub("^%a+:", ""):gsub("^shapeless$", "normal")
    return canonical .. "|" .. table.concat(ins, ",") .. "|" .. table.concat(outs, ",")
end

---Add recipes to the made_by / used_in lists of the dumped items, keeping them sorted.
---@param dump table
---@param recipes table[] `{ kind, items, output }`, itemstrings or ItemStacks
function M.add_recipes(dump, recipes)
    local made, used = {}, {}
    local known = added[dump] or {}
    added[dump] = known
    local function add(map, name, str)
        local list = map[name]
        if not list then
            list = {}
            map[name] = list
        end
        list[#list + 1] = str
    end
    for _, recipe in ipairs(recipes) do
        local items = {}
        local source = type(recipe.items) == "string" and { recipe.items } or recipe.items
        for _, entry in ipairs(type(source) == "table" and source or {}) do
            items[#items + 1] = stack_string(entry)
        end
        local outputs = output_strings(recipe.output)
        known[recipe_key(recipe.kind, items, outputs)] = true
        local str = recipe.kind .. ": " .. table.concat(items, " + ") .. " -> " .. table.concat(outputs, " + ")
        for _, out in ipairs(outputs) do
            add(made, ItemStack(out):get_name(), str)
        end
        local seen = {}
        for _, it in ipairs(items) do
            local n = ItemStack(it):get_name()
            if n ~= "" and not seen[n] then
                seen[n] = true
                add(used, n, str)
            end
        end
    end
    local function merge(entry, key, new)
        if not new then return end
        local list = entry[key] or M.array()
        for _, str in ipairs(new) do
            list[#list + 1] = str
        end
        table.sort(list)
        entry[key] = list
    end
    for _, key in ipairs(ITEM_KEYS) do
        for name, entry in pairs(dump[key]) do
            merge(entry, "made_by", made[name])
            merge(entry, "used_in", used[name])
        end
    end
end

---@return table[]
local function core_recipes()
    local out = {}
    for name in pairs(core.registered_items) do
        for _, craft in ipairs(name ~= "" and core.get_all_craft_recipes(name) or {}) do
            local items = {}
            for i = 1, (craft.width or 0) > 0 and 9 or #(craft.items or {}) do
                if craft.items and craft.items[i] then items[#items + 1] = craft.items[i] end
            end
            if next(items) then
                out[#out + 1] = { kind = "core:" .. tostring(craft.type), items = items, output = { name } }
            end
        end
    end
    return out
end

---Recipes that only the inventory mod's register_craft knows, as `ui:<type>`.
---Skips what `dump` already has: it imports core crafts and gets machine crafts.
---@param dump table
local function add_ui_recipes(dump)
    local ui = rawget(_G, "unified_inventory")
    local by_output = type(ui) == "table" and type(ui.crafts_for) == "table" and ui.crafts_for.recipe
    if type(by_output) ~= "table" then return end
    local known, visited, unique = added[dump] or {}, {}, {}
    local recipes, unlocked = {}, {}
    for _, list in pairs(by_output) do
        for _, craft in ipairs(list) do
            if not visited[craft] then
                visited[craft] = true
                local source = type(craft.items) == "string" and { craft.items } or craft.items
                local slots = {}
                for slot in pairs(type(source) == "table" and source or {}) do
                    slots[#slots + 1] = slot
                end
                table.sort(slots) -- shaped recipes have gaps
                local items = {}
                for _, slot in ipairs(slots) do
                    local str = stack_string(source[slot])
                    if str ~= "" then items[#items + 1] = str end
                end
                local outputs = output_strings(craft.output)
                local kind = "ui:" .. tostring(craft.type)
                if items[1] and outputs[1] and not known[recipe_key(kind, items, outputs)] then
                    local str = kind .. "|" .. table.concat(items, "+") .. "|" .. table.concat(outputs, "+")
                    if not unique[str] then
                        unique[str] = true
                        recipes[#recipes + 1] = { kind = kind, items = items, output = outputs }
                        for _, out in ipairs(outputs) do
                            unlocked[out:match("^%S+")] = true
                        end
                    end
                end
            end
        end
    end
    M.add_recipes(dump, recipes)
    M.unlock(dump, unlocked)
end

M.collect_entities = collect_entities
M.output_strings = output_strings

-- BEGIN migrate section: `dump.migrate` and `meta.baked`, read through the
-- public API of the migrate mod only. A ref without it gets { present = false }.

---Resolved migrate state (see migrate.report).
---@return table
local function collect_migrate()
    local api = rawget(_G, "migrate")
    if type(api) ~= "table" or type(api.report) ~= "function" then return { present = false } end
    local ok, report, status = pcall(function()
        return api.report(), api.status()
    end)
    if not ok then return { present = false, error = tostring(report) } end
    report.present = true
    report.counts = { entries = status.entries, errors = status.errors, warnings = status.warnings }
    for _, entry in ipairs(report.entries) do
        entry.from = M.array(entry.from)
    end
    for _, key in ipairs({ "entries", "gates", "findings", "skipped", "dropped" }) do
        report[key] = M.array(report[key])
    end
    return report
end

---`meta.baked`: { mod, game_version, source_hash } of the bake marker, or nil.
---@return table?
local function collect_baked()
    local api = rawget(_G, "migrate")
    if type(api) ~= "table" or type(api.baked) ~= "function" then return nil end
    local ok, info = pcall(api.baked)
    return ok and info or nil
end

local builtin = {
    dump_extra = function(dump)
        dump.meta.baked = collect_baked()
        dump.migrate = collect_migrate()
    end,
}
-- END migrate section

---Build the full dump table.
---@param label string
---@param commit string? meta.commit, if known
---@return table
function M.build(label, commit)
    local dump = collect_items(collect_unlocked())
    dump.entities = collect_entities(core.registered_entities, true)
    -- Separate registry of the pipeworks mod; a project adapter fills it.
    dump.pipeworks_entities = {}
    dump.aliases = table.copy(core.registered_aliases)
    dump.lbms = collect_lbms()
    dump.abms = collect_abms()
    dump.crafts = M.array()
    M.add_recipes(dump, core_recipes())
    local function fact(name)
        local ok, value = pcall(function() return adapter[name]() end)
        if ok then return value end
    end
    dump.meta = {
        label = label,
        commit = commit,
        game_version = fact("version"),
        is_version_dev = fact("is_dev") == true,
        engine = core.get_version().string,
        schema = 3, -- 2: visual fields, made_by/used_in. 3: see docs/migration/DUMPS.md
        mods = M.array(M.sorted_strings(core.get_modnames())),
    }
    local errors = {}
    local function run_extra(source)
        if not source.dump_extra then return end
        if not devkit then return source.dump_extra(dump, M) end
        local ok, err = pcall(source.dump_extra, dump, M)
        if not ok then errors[#errors + 1] = tostring(err) end
    end
    run_extra(adapter)
    run_extra({ dump_extra = add_ui_recipes }) -- after the adapter: it adds only what is new
    run_extra(builtin)
    for _, extra in ipairs(extras) do
        run_extra(extra)
    end
    if errors[1] then dump.meta.dump_extra_error = table.concat(errors, "; ") end
    return dump
end

---Sorted names of all player-accessible nodes.
---@return string[] names
---@return string? extra_error `dump_extra` failure (devkit builds only)
function M.accessible_nodes()
    local names = {}
    local dump = M.build("accessible")
    for name, entry in pairs(dump.nodes) do
        if entry.player_accessible then names[#names + 1] = name end
    end
    table.sort(names)
    return names, dump.meta.dump_extra_error
end

---@return string
local function default_label()
    local ok, version = pcall(function()
        local info = core.get_game_info()
        return Settings(info.path .. "/game.conf"):get("version")
    end)
    if ok and M.valid_label(version) then return version end
    return "dev"
end

---Write registry_<label>.json into the world folder.
---@param label string?
---@return boolean ok
---@return string message
function M.write(label)
    label = label ~= nil and label ~= "" and label or default_label()
    if not M.valid_label(label) then return false, "Invalid label, use letters, digits, '_', '.', '-' (max 64)." end

    local commit = (core.settings:get("devkit_dump_commit") or core.settings:get("migrate_dump_commit"))
    local dump = M.build(label, commit ~= "" and commit or nil)
    local path = core.get_worldpath() .. "/registry_" .. label .. ".json"
    if not core.safe_file_write(path, M.encode(dump) .. "\n") then return false, "Could not write " .. path end

    local counts = {}
    for _, key in ipairs({ "nodes", "craftitems", "tools", "other_items", "entities", "aliases" }) do
        counts[#counts + 1] = key .. "=" .. #sorted_keys(dump[key])
    end
    counts[#counts + 1] = "lbms=" .. #dump.lbms
    counts[#counts + 1] = "abms=" .. #dump.abms
    counts[#counts + 1] = "crafts=" .. #dump.crafts
    return true, "Wrote " .. path .. " (" .. table.concat(counts, ", ") .. ")"
end

return M
