-- Live vs baked equivalence (T12). Run by test_bake_equiv.py under LuaJIT, no engine.
--
--   luajit bake_equiv.lua --migrate DIR --game-repo GAME_REPO --init FILE --mods a,b [options]
--
-- Registers the manifests under GAME_REPO live (real api.lua, register.lua, retire.lua) and
-- runs the generated init.lua, each against its own fake core. Then compares:
-- registered nodes, items and entities, registration order, log lines, recycle calls,
-- and what every legacy entity does on activation (including rate-limited failure
-- lines under a controlled clock). Stub conversions are not covered (T15).
-- With --items: also the registered LBMs, and what the join sweep and every container
-- LBM do to scripted inventories (stacks, splits, overflow, stamps, failures, logs).
--
-- Options: --where-from 0|1 (the game shows the status line itself, default 1)
--   --settings a,b   enabled settings        --dig-groups a,b   glue dig_groups
--   --replace n,m    baked only: migrate.is_replaced says yes; those names must stay out
--   --state 1        baked sees a `migrate` global; compare recycle_state with live
--   --items 1        compare item converters (--dump 1 prints the live scenario)   --container-group G  adapter container_group
--   --no-compare     run the baked side only (the `--replace` mode implies it)
-- Exit 0 when everything matches; differences are printed as FAIL lines.

-- luacheck: globals core migrate ItemStack RECYCLE table os
-- luacheck: ignore 212 (unused argument)

local args = {}
do
    local i = 1
    while arg[i] do
        local key = arg[i]
        if key == "--no-compare" then
            args["no-compare"] = true
            i = i + 1
        else
            args[key:gsub("^%-%-", "")] = arg[i + 1]
            i = i + 2
        end
    end
end

local function list(s)
    local out = {}
    for item in (s or ""):gmatch("[^,]+") do
        out[#out + 1] = item
    end
    return out
end

local function set(s)
    local out = {}
    for _, v in ipairs(list(s)) do
        out[v] = true
    end
    return out
end

local migrate_dir = assert(args.migrate, "--migrate")
local game_repo = assert(args["game-repo"], "--game-repo")
local init_path = assert(args.init, "--init")
local mods = list(args.mods)
local settings = set(args.settings)
local where_from = args["where-from"] ~= "0"
local dig_groups = args["dig-groups"] and list(args["dig-groups"]) or nil
local replaced = set(args.replace)

-- Controlled clock for live (`now`) and baked (os.time) alike.
local clock = 0
os.time = function() return clock end

function table.copy(t)
    if type(t) ~= "table" then return t end
    local r = {}
    for k, v in pairs(t) do r[k] = table.copy(v) end
    return r
end

-- Fake ItemStack: name, count, wear, meta; enough for sweep.lua and retire.lua.
local STACK_MAX = { ["i:dust"] = 50 }
local stack_mt = {}
stack_mt.__index = stack_mt
local function new_stack(name, count, wear, meta)
    return setmetatable({ name = name, count = count, wear = wear or 0, meta = meta or {} }, stack_mt)
end
local function item_stack(s)
    if type(s) == "table" then return new_stack(s.name, s.count, s.wear, table.copy(s.meta)) end
    local name = s:match("^%S+")
    if not name then return new_stack("", 0) end
    return new_stack(name, tonumber(s:match("%s(%d+)")) or 1)
end
function stack_mt:get_name() return self.name end
function stack_mt:get_count() return self.count end
function stack_mt:set_count(n) self.count = n end
function stack_mt:set_name(n) self.name = n end
function stack_mt:is_empty() return self.count == 0 or self.name == "" end
function stack_mt:get_stack_max() return STACK_MAX[self.name] or 99 end
function stack_mt:to_string()
    if self:is_empty() then return "" end
    return self.name .. (self.count ~= 1 and (" " .. self.count) or "") .. (self.wear ~= 0 and (" " .. self.wear) or "")
end
function stack_mt:get_meta()
    local st = self
    return {
        contains = function(_, k) return st.meta[k] ~= nil end,
        set_string = function(_, k, v) st.meta[k] = v end,
    }
end

---Fake engine. `trace` collects every call a back end makes.
local function new_core()
    local c = {
        registered_items = {}, registered_nodes = {}, registered_entities = {}, registered_aliases = {},
        trace = {}, logs = {}, loaded = {}, recycles = {}, added = {},
    }
    local function reg(kind, store)
        return function(name, def)
            name = name:gsub("^:", "")
            c.trace[#c.trace + 1] = kind .. " " .. name
            c.registered_items[name] = store == "items" and def or c.registered_items[name]
            if store == "nodes" then c.registered_nodes[name], c.registered_items[name] = def, def end
            if store == "entities" then c.registered_entities[name] = def end
        end
    end
    c.register_node = reg("node", "nodes")
    c.register_craftitem = reg("craftitem", "items")
    c.register_entity = reg("entity", "entities")
    function c.register_alias(a, b) c.trace[#c.trace + 1] = "alias " .. a .. " " .. b end
    function c.register_on_mods_loaded(f) c.loaded[#c.loaded + 1] = f end
    function c.get_modpath(m)
        if m == "legacy_content" then return (init_path:gsub("/[^/]*$", "")) end
        return (m ~= "where_from" or where_from) and ("/mods/" .. m) or nil
    end
    function c.get_current_modname() return "legacy_content" end
    function c.get_translator()
        return function(s, a) return "T[" .. (a and s:gsub("@1", (a:gsub("%%", "%%%%"))) or s) .. "]" end
    end
    function c.colorize(col, text) return "<" .. col .. ">" .. text .. "</>" end
    function c.log(level, msg) c.logs[#c.logs + 1] = level .. ": " .. msg end
    c.settings = { get_bool = function(_, name, default) return settings[name] or default or false end }
    -- Known items so `check_outputs` warns for the rest.
    c.registered_items["r:plain"] = {}
    c.registered_items["r:a"] = {}
    c.lbms, c.joins, c.dropped, c.node_meta = {}, {}, {}, {}
    function c.register_lbm(def) c.lbms[#c.lbms + 1] = def end
    function c.register_on_joinplayer(f) c.joins[#c.joins + 1] = f end
    function c.get_meta(pos) return c.node_meta[pos.x .. "," .. pos.y .. "," .. pos.z] end
    function c.add_item(pos, stack)
        c.dropped[#c.dropped + 1] = stack:to_string() .. " @" .. pos.x .. "," .. pos.y .. "," .. pos.z
        return {}
    end
    function c.serialize(t)
        local keys = {}
        for k in pairs(t) do keys[#keys + 1] = k end
        table.sort(keys)
        local parts = {}
        for _, k in ipairs(keys) do parts[#parts + 1] = ("[%q]=%s"):format(k, tostring(t[k])) end
        return "return {" .. table.concat(parts, ",") .. "}"
    end
    function c.deserialize(text)
        local f = loadstring(text)
        return f and f()
    end
    function c.add_entity(pos, name, data)
        return c.add_entity_hook(pos, name, data)
    end
    return c
end

local failures, checks = 0, 0
local function fail(msg)
    failures = failures + 1
    print("FAIL: " .. msg)
end

local function diff(a, b, path)
    if type(a) ~= type(b) then return path .. ": " .. type(a) .. " vs " .. type(b) end
    if type(a) ~= "table" then
        if a ~= b then return path .. ": " .. tostring(a) .. " vs " .. tostring(b) end
        return nil
    end
    for k, v in pairs(a) do
        local d = diff(v, b[k], path .. "." .. tostring(k))
        if d then return d end
    end
    for k in pairs(b) do
        if a[k] == nil then return path .. "." .. tostring(k) .. ": missing on the left" end
    end
end

local function same(what, live, baked)
    checks = checks + 1
    local d = diff(live, baked, what)
    if d then fail("live vs baked, " .. d) end
end

-- Compare only what a definition stores as data; functions are checked by behavior.
local function data_of(def)
    local out = {}
    for k, v in pairs(def) do
        if type(v) ~= "function" then out[k] = v end
    end
    return out
end

-- Fake object: records calls, scripted by `sc`.
local function new_object(sc, rec)
    local obj = {}
    function obj:remove() rec[#rec + 1] = "remove" end
    function obj:get_pos() return sc.pos end
    function obj:get_rotation() return sc.rotation end
    function obj:get_velocity() return sc.velocity end
    return obj
end

local SCENARIOS = {
    { name = "normal", data = "abc", dtime = 0, pos = { x = 1, y = 2, z = 3 }, rotation = { x = 0, y = 1, z = 0 }, velocity = { x = 1, y = 0, z = 0 }, add = "ok" },
    { name = "empty", data = "", dtime = 0, pos = { x = 1, y = 2, z = 3 }, add = "ok" },
    { name = "unloaded", data = "abc", dtime = 1e9, pos = { x = 1, y = 2, z = 3 }, add = "ok" },
    { name = "nodata", data = nil, dtime = nil, pos = { x = 1, y = 2, z = 3 }, add = "ok" },
    { name = "nopos", data = "abc", dtime = 0, pos = nil, add = "ok" },
    { name = "fail t0", data = "abc", dtime = 0, pos = { x = 0, y = 0, z = 0 }, add = "nil", at = 0 },
    { name = "fail t10", data = "abc", dtime = 0, pos = { x = 0, y = 0, z = 0 }, add = "nil", at = 10 },
    { name = "fail t31", data = "abc", dtime = 0, pos = { x = 0, y = 0, z = 0 }, add = "nil", at = 31 },
    { name = "throw", data = "abc", dtime = 0, pos = { x = 0, y = 0, z = 0 }, add = "throw", at = 40 },
    { name = "no luaentity", data = "abc", dtime = 0, pos = { x = 0, y = 0, z = 0 }, add = "bare", at = 80 },
}

---Run every scenario against every registered legacy entity; return trace lines.
local function simulate(c)
    local names = {}
    for name in pairs(c.registered_entities) do names[#names + 1] = name end
    table.sort(names)
    local out = {}
    for _, name in ipairs(names) do
        local def = c.registered_entities[name]
        for _, sc in ipairs(SCENARIOS) do
            local rec = {}
            clock = sc.at or 0
            c.add_entity_hook = function(pos, to, data)
                rec[#rec + 1] = "add_entity " .. tostring(to) .. " " .. tostring(data) .. " @" .. tostring(pos.x)
                if sc.add == "throw" then error("boom") end
                if sc.add == "nil" then return nil end
                return {
                    get_luaentity = function() return sc.add == "ok" and {} or nil end,
                    set_rotation = function() rec[#rec + 1] = "set_rotation" end,
                    set_velocity = function() rec[#rec + 1] = "set_velocity" end,
                }
            end
            local self = { object = new_object(sc, rec) }
            local n = #c.logs
            def.on_activate(self, sc.data, sc.dtime)
            for i = n + 1, #c.logs do rec[#rec + 1] = "log " .. c.logs[i] end
            rec[#rec + 1] = "staticdata=" .. tostring(def.get_staticdata(self))
            out[#out + 1] = name .. " / " .. sc.name .. ": " .. table.concat(rec, " | ")
        end
    end
    clock = 0
    return out
end

-- Fake inventory over lists of stacks (arrays; empty slots are empty stacks).
local function new_inv(spec)
    local inv = { lists = {} }
    for list, items in pairs(spec) do
        inv.lists[list] = {}
        for i, str in ipairs(items) do inv.lists[list][i] = item_stack(str) end
    end
    function inv:get_lists()
        local out = {}
        for list, stacks in pairs(self.lists) do
            out[list] = {}
            for i, st in ipairs(stacks) do out[list][i] = item_stack(st) end
        end
        return out
    end
    function inv:get_size(list) return self.lists[list] and #self.lists[list] or 0 end
    function inv:set_stack(list, i, st) self.lists[list][i] = item_stack(st); return true end
    function inv:add_item(list, st)
        local rest = item_stack(st)
        for _, slot in ipairs(self.lists[list] or {}) do
            local max = rest:get_stack_max()
            if slot:is_empty() then
                local put = math.min(rest:get_count(), max)
                slot.name, slot.count, slot.wear, slot.meta = rest.name, put, rest.wear, table.copy(rest.meta)
                rest:set_count(rest:get_count() - put)
            elseif slot.name == rest.name and slot.count < max then
                local put = math.min(rest:get_count(), max - slot.count)
                slot.count = slot.count + put
                rest:set_count(rest:get_count() - put)
            end
            if rest:get_count() == 0 then break end
        end
        return rest
    end
    return inv
end

local function dump_inv(inv)
    local names = {}
    for list in pairs(inv.lists) do names[#names + 1] = list end
    table.sort(names)
    local out = {}
    for _, list in ipairs(names) do
        local cells = {}
        for i, st in ipairs(inv.lists[list]) do
            local keys = {}
            for k, v in pairs(st.meta) do keys[#keys + 1] = k .. "=" .. v end
            table.sort(keys)
            cells[i] = st:to_string() .. (#keys > 0 and ("{" .. table.concat(keys, ",") .. "}") or "")
        end
        out[#out + 1] = list .. "=[" .. table.concat(cells, "|") .. "]"
    end
    return table.concat(out, " ")
end

local function new_player(name, spec)
    local inv, meta = new_inv(spec), {}
    return {
        inv = inv, meta = meta,
        get_player_name = function() return name end,
        get_pos = function() return { x = 7, y = 8, z = 9 } end,
        get_inventory = function() return inv end,
        get_meta = function()
            return {
                get_string = function(_, k) return meta[k] or "" end,
                set_string = function(_, k, v) meta[k] = v end,
            }
        end,
    }
end

local PLAYERS = {
    { "alice", { main = { "i:old_gem 3", "i:old_dust 120", "", "", "i:other 5", "" } } },
    { "bob", { main = { "i:old_dust 120", "i:x 1", "i:x 1" } } },
    { "carol", { main = { "i:old_dust 7", "i:old_gem 1", "" }, craft = { "i:old_dust2 10", "" } } },
    { "dave", { main = { "i:other 1" } } },
}

---What joins and container LBMs do to scripted inventories; text lines to compare.
local function simulate_items(c)
    local out = {}
    local function note(line) out[#out + 1] = line end
    local function logs_since(n)
        -- The baked converter file has a header: ignore "file.lua:LINE:" in error text.
        for i = n + 1, #c.logs do note("  log " .. c.logs[i]:gsub("%S+%.lua:%d+: ", "")) end
    end
    local lbms = {}
    for _, def in ipairs(c.lbms) do lbms[#lbms + 1] = def end
    table.sort(lbms, function(a, b) return a.name < b.name end)
    for _, def in ipairs(lbms) do
        note(("lbm %s | %s | %s | every_load=%s"):format(def.name, def.label, table.concat(def.nodenames, ","), tostring(def.run_at_every_load)))
    end
    for _, p in ipairs(PLAYERS) do
        local player = new_player(p[1], p[2])
        for round = 1, 2 do
            clock = clock + 1
            local n = #c.logs
            c.join(player)
            note(("join %s #%d: %s stamp=%s"):format(p[1], round, dump_inv(player.inv), tostring(player.meta["migrate:done"])))
            logs_since(n)
        end
    end
    for _, def in ipairs(lbms) do
        local pos = { x = 1, y = 2, z = 3 }
        local inv = new_inv({ main = { "i:old_gem 2", "i:old_dust 60", "i:old_dust 7", "" }, extra = { "i:old_dust2 5" } })
        c.node_meta["1,2,3"] = { get_inventory = function() return inv end }
        local n = #c.logs
        def.action(pos, { name = "i:chest" }, 0)
        note("node " .. def.name .. ": " .. dump_inv(inv))
        logs_since(n)
    end
    clock = clock + 31
    local n = #c.logs
    c.join(new_player("erin", { main = { "i:old_gem 1", "" } }))
    note("late join")
    logs_since(n)
    for _, line in ipairs(c.dropped) do note("dropped " .. line) end
    return out
end

---Snapshot of a finished run.
local function snapshot(c)
    for _, f in ipairs(c.loaded) do f() end
    local snap = { order = c.trace, logs = {}, defs = {}, recycles = c.recycles }
    for _, l in ipairs(c.logs) do snap.logs[#snap.logs + 1] = l end
    for name, def in pairs(c.registered_items) do
        if def.groups and def.groups.legacy then snap.defs[name] = def end
    end
    snap.entities = {}
    for name, def in pairs(c.registered_entities) do snap.entities[name] = data_of(def) end
    snap.sim = simulate(c)
    if args.items then
        snap.items = simulate_items(c)
        snap.lbm_defs = c.lbms
    end
    return snap
end

local function record_recycle(c)
    return function(name, outputs, rtype, hook)
        c.recycles[#c.recycles + 1] = { name = name, outputs = outputs, type = rtype, hook = hook }
    end
end

local function run_live()
    local c = new_core()
    _G.core = c
    local rec = record_recycle(c)
    local adapter = {
        show_status = where_from and function(def, status) def.where_from = status; return true end or nil,
        register_recycle = function(name, spec) rec(name, spec.outputs, spec.type, spec.hook) end,
        dig_groups = dig_groups,
    }
    local function load(name) return dofile(migrate_dir .. "/" .. name .. ".lua") end
    local retire = load("retire")({ core = c, adapter = adapter, ItemStack = item_stack, log = c.log })
    local registry = { items = c.registered_items, nodes = c.registered_nodes, entities = c.registered_entities, aliases = c.registered_aliases, lbm_names = {} }
    local api = load("api")({
        core = c, retire = retire, load = load, version = 50, is_dev = false, strict = false,
        log = c.log, now = function() return clock end, ItemStack = item_stack,
        setting = function(name) return settings[name] or false end,
        modnames = function() return mods end,
        modpath = function(m) return game_repo .. "/mods/" .. m end,
        current_mod = function() return nil end,
        read_file = function(path)
            local f = io.open(path, "rb")
            if not f then return nil end
            local text = f:read("*a")
            f:close()
            return text
        end,
        load_code = function(mod)
            local chunk = loadfile(game_repo .. "/mods/" .. mod .. "/migrations_code.lua")
            return chunk and chunk() or nil
        end,
        container_group = args["container-group"],
        registry = function() return registry end,
        registered = function() return registry end,
    })
    api.start()
    c.join = function(player) api.sweep_player(player) end
    local snap = snapshot(c)
    snap.state = retire.recycle_state
    return snap, c
end

local function run_baked()
    local c = new_core()
    _G.core, _G.ItemStack = c, item_stack
    local rec = record_recycle(c)
    _G.RECYCLE = function(name, outputs, rtype) rec(name, outputs, rtype, nil) end
    local state = {}
    local with_migrate = next(replaced) ~= nil or args.state ~= nil
    if with_migrate then
        _G.migrate = {
            is_replaced = function(name) return replaced[name] == true end,
            retirement = { recycle_state = state },
        }
    end
    -- A baked mod without `migrate` must never touch the global.
    if not with_migrate then
        setmetatable(_G, { __index = function(_, k) if k == "migrate" then error("baked code touched `migrate`", 2) end end })
    end
    local chunk = assert(loadfile(init_path))
    chunk()
    setmetatable(_G, nil)
    c.join = function(player)
        for _, f in ipairs(c.joins) do f(player) end
    end
    local snap = snapshot(c)
    snap.state = state
    return snap, c
end

local baked = run_baked()
if next(replaced) then
    for name in pairs(replaced) do
        checks = checks + 1
        if baked.defs[name] or baked.entities[name] then fail("replaced name still registered: " .. name) end
    end
    checks = checks + 1
    if args.items then
        -- A replaced entry stands down completely: no LBM, and its stacks stay as they were.
        for _, def in ipairs(baked.lbm_defs) do
            if def.name:find("gem_wear", 1, true) then fail("LBM of a replaced entry registered: " .. def.name) end
        end
        local sweeps = 0
        for _, line in ipairs(baked.items) do
            if line:find("i:gem", 1, true) then fail("a replaced name was converted: " .. line) end
            sweeps = sweeps + 1
        end
        if sweeps < 12 then fail("item scenario did not run") end
    elseif not next(baked.defs) and not next(baked.entities) then fail("replace mode registered nothing else") end
    for _, r in ipairs(baked.recycles) do
        if replaced[r.name] then fail("recycle registered for replaced name " .. r.name) end
    end
    for name in pairs(replaced) do
        if baked.state[name] then fail("recycle state recorded for replaced name " .. name) end
    end
else
    local live = run_live()
    if args["no-compare"] then
        print(("ran baked only: %d definitions, %d entities"):format(0, 0))
    else
        same("order", live.order, baked.order)
        same("logs", live.logs, baked.logs)
        same("definitions", live.defs, baked.defs)
        same("entities", live.entities, baked.entities)
        same("recycles", live.recycles, baked.recycles)
        if args.state then
            checks = checks + 1
            if not next(live.state) then fail("no live recycle state; the comparison proves nothing") end
            same("recycle state", live.state, baked.state)
        end
        same("activation", live.sim, baked.sim)
        if args.items then
            same("items", live.items, baked.items)
            if args.dump then print(table.concat(live.items, "\n")) end
            checks = checks + 1
            if #live.items < 12 then fail("item scenario did not run; the comparison proves nothing") end
        end
        checks = checks + 1
        local n_defs = 0
        for _ in pairs(live.defs) do n_defs = n_defs + 1 end
        if n_defs == 0 and #live.sim == 0 and not args.items then fail("fixture registered nothing; the comparison proves nothing") end
    end
end

print(("%s: %d comparisons, %d failures"):format(failures == 0 and "ok" or "FAILED", checks, failures))
os.exit(failures == 0 and 0 or 1)
