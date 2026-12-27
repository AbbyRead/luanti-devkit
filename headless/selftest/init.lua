-- devkit_selftest: headless suite runner. Lives in <world>/worldmods (copied by
-- headless/run.sh), so it works inside old tags unchanged.

local modpath = core.get_modpath("devkit_selftest")
local worldpath = core.get_worldpath()
local settings = core.settings

-- Compat: mirror devkit_* settings to migrate_* for outside suites that read the old names.
local MIRRORED = { selftest = true, dump = true, load = true, fixture = true }
for _, key in ipairs(settings:get_names()) do
    local rest = key:match("^devkit_(.+)$")
    if rest and MIRRORED[rest:match("^%a+")] then settings:set("migrate_" .. rest, settings:get(key)) end
end

local suite_name = settings:get("devkit_selftest_suite") or "boot"
local timeout = tonumber(settings:get("devkit_selftest_timeout")) or 120
local settle_steps = tonumber(settings:get("devkit_selftest_steps")) or 5
local radius = tonumber(settings:get("devkit_selftest_emerge")) or 32
local label = settings:get("devkit_selftest_label")

-- Suites come from ./suites, then from the extra dir run.sh copied into the world
-- (devkit_selftest_suites_dir). A suite may ship <name>_defs.lua beside it: it
-- registers content, so it runs now, at load time ("-- depends:" orders it, see run.sh).
local suites_dirs = { modpath .. "/suites" }
local extra_dir = settings:get("devkit_selftest_suites_dir")
if extra_dir and extra_dir ~= "" then suites_dirs[#suites_dirs + 1] = extra_dir end
-- Then the DEVKIT_SUITES_PATH dirs (world copies suites_path_N, see run.sh).
for n = 1, tonumber(settings:get("devkit_selftest_path_count")) or 0 do
    suites_dirs[#suites_dirs + 1] = worldpath .. "/suites_path_" .. n
end

---@param name string
---@param suffix string
---@return string?
local function find_file(name, suffix)
    for _, dir in ipairs(suites_dirs) do
        local path = dir .. "/" .. name .. suffix
        local f = io.open(path, "rb")
        if f then
            f:close()
            return path
        end
    end
end

-- Project data for a suite: <name>_data.lua from the suite dirs returns a table.
local function data(name)
    local file = find_file(name, "_data.lua")
    if not file then return {} end
    local res = dofile(file)
    assert(type(res) == "table", name .. "_data.lua must return a table")
    return res
end

if suite_name:match("^[%w_]+$") then
    local defs = find_file(suite_name, "_defs.lua")
    -- The chunk gets data() as `...`.
    if defs then assert(loadfile(defs))(data) end
end

local errors = {}
local finished = false
local mods_loaded = false
local started_at = os.time()

-- Optional game adapter (devkit_dump_adapter, a world copy), for dumps and
-- the version facts of the result file. devkit_dump_adapter_base, when set, is
-- devkit's games/ adapter: the game's keys win over it.
---@param setting string
---@return table?
local function read_adapter(setting)
    local path = settings:get(setting)
    if not path or path == "" then return nil end
    local chunk, err = loadfile(path)
    local ok, res = false, err
    if chunk then ok, res = pcall(chunk) end
    if ok and type(res) == "table" then return res end
    core.log("error", "[devkit_selftest] cannot load adapter " .. path .. ": " .. tostring(res))
end

local adapter_cache
local function load_adapter()
    if adapter_cache == nil then
        local base = read_adapter("devkit_dump_adapter_base")
        local own = read_adapter("devkit_dump_adapter")
        if base and own then
            local merged = {}
            for key, value in pairs(base) do merged[key] = value end
            for key, value in pairs(own) do merged[key] = value end
            own = merged
        end
        adapter_cache = own or base or false
    end
    return adapter_cache or nil
end

---@param name string adapter function name
local function adapter_fact(name)
    local adapter = load_adapter()
    local fn = adapter and adapter[name]
    if not fn then return nil end
    local ok, value = pcall(fn)
    if ok then return value end
end

-- Extra dump sections (world copies dump_extra_N.lua, see run.sh). A file that
-- does not load fails the dump through dump_extra_error.
local function load_extras()
    local list = {}
    for i = 1, tonumber(settings:get("devkit_dump_extra_count")) or 0 do
        local path = worldpath .. "/dump_extra_" .. i .. ".lua"
        local chunk, err = loadfile(path)
        local ok, res = false, err
        if chunk then ok, res = pcall(chunk) end
        if not (ok and type(res) == "table" and type(res.dump_extra) == "function") then
            local why = "cannot load dump extra " .. i .. ": " .. tostring(ok and "no dump_extra function" or res)
            res = { dump_extra = function() error(why, 0) end }
        end
        list[#list + 1] = res
    end
    return list
end

---Load the registry dump module (world copy at devkit_dump_lib) with the adapter.
---@return table? lib
---@return string? err
local function dump_lib()
    local chunk, err = loadfile(settings:get("devkit_dump_lib") or "")
    if not chunk then return nil, "cannot load dump.lua: " .. tostring(err) end
    return chunk({ adapter = load_adapter() or {}, extras = load_extras(), devkit = true })
end

---Load the node_grid module (world copy at devkit_lib). Never raises.
---@param opts table? passed to node_grid.lua (e.g. accessible_nodes)
---@return table grid module, or { ok = false, reason = string }
local function devkit(opts)
    local path = settings:get("devkit_lib") or ""
    if path == "" then
        return { ok = false, reason = "devkit_lib is not set" }
    end
    -- Mod security raises on blocked paths instead of returning nil, err.
    local loaded, chunk, err = pcall(loadfile, path)
    if not loaded then err, chunk = chunk, nil end
    if not chunk then
        return { ok = false, reason = "cannot load node_grid.lua: " .. tostring(err) }
    end
    local ran, grid = pcall(chunk, opts or {})
    if not ran or type(grid) ~= "table" then
        return { ok = false, reason = "node_grid.lua failed: " .. tostring(grid) }
    end
    return grid
end

-- Words of `devkit_selftest_args` (from `devkit run REF [SUITE] [ARGS] [-- ARGS]`).
local suite_args = {}
for word in (settings:get("devkit_selftest_args") or ""):gmatch("%S+") do
    suite_args[#suite_args + 1] = word
end

local function finish(ok, results)
    if finished then return end
    finished = true
    local info = core.get_game_info and core.get_game_info() or {}
    local out = {
        suite = suite_name,
        label = label,
        ok = ok == true and #errors == 0,
        results = results or {},
        errors = errors,
        engine = core.get_version().string,
        game_version = adapter_fact("version"),
        game_dev = adapter_fact("is_dev"),
        game_id = info.id,
        game_path = info.path,
        seconds = os.time() - started_at,
    }
    local path = worldpath .. "/selftest_" .. suite_name .. ".json"
    if not core.safe_file_write(path, core.write_json(out, true)) then
        core.log("error", "[devkit_selftest] could not write " .. path)
    end
    core.log("action", "[devkit_selftest] " .. suite_name .. (out.ok and " ok" or " FAILED"))
    core.request_shutdown("devkit_selftest finished", false, 0)
end

local function read_log()
    local f = io.open(worldpath .. "/debug.txt", "r")
    if not f then return {} end
    local lines = {}
    for line in f:lines() do
        lines[#lines + 1] = line
    end
    f:close()
    return lines
end

local function run_suite()
    if not suite_name:match("^[%w_]+$") then
        errors[#errors + 1] = "bad suite name: " .. suite_name
        return finish(false)
    end
    local path = find_file(suite_name, ".lua")
    if not path then
        errors[#errors + 1] = "no such suite: " .. suite_name
        return finish(false)
    end
    local loaded, suite = pcall(dofile, path)
    if not loaded or type(suite) ~= "function" then
        errors[#errors + 1] = "cannot load suite: " .. tostring(suite)
        return finish(false)
    end
    local ctx = {
        data = data,
        suite = suite_name,
        worldpath = worldpath,
        mods_loaded = mods_loaded,
        read_log = read_log,
        dump_lib = dump_lib,
        devkit = devkit,
        args = suite_args,
        adapter = load_adapter,
        finish = finish,
        fail = function(msg) errors[#errors + 1] = tostring(msg) end,
    }
    local ran, ok, results = xpcall(suite, debug.traceback, ctx)
    if not ran then
        errors[#errors + 1] = tostring(ok)
        return finish(false)
    end
    -- An async suite returns "async" and calls ctx.finish(ok, results) itself.
    if ok == "async" then return end
    finish(ok, results)
end

local function emerge_then(done)
    if radius <= 0 then return done() end
    local r = radius
    local ok, err = pcall(core.emerge_area, vector.new(-r, -r, -r), vector.new(r, r, r), function(_, _, remaining)
        if remaining == 0 then done() end
    end)
    if not ok then
        errors[#errors + 1] = "emerge failed: " .. tostring(err)
        finish(false)
    end
end

core.register_on_mods_loaded(function()
    mods_loaded = true
end)

local steps = 0
local started = false
core.register_globalstep(function()
    if started or not mods_loaded then return end
    steps = steps + 1
    if steps < settle_steps then return end
    started = true
    emerge_then(run_suite)
end)

-- Fires only while the server keeps stepping; run.sh's timeout covers hard hangs.
core.after(timeout, function()
    if finished then return end
    errors[#errors + 1] = "timeout"
    finish(false)
end)
