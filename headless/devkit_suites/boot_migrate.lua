-- Suite boot_migrate: boot, plus a finished migrate (0 errors) and the baked mod, if any.
-- Without the migrate mod or a baked mod, only the boot checks run.
-- results.not_checked names what was left out and why.

local function count(t)
    local n = 0
    for _ in pairs(t) do
        n = n + 1
    end
    return n
end

local function type_count(kind)
    local n = 0
    for _, def in pairs(core.registered_items) do
        if def.type == kind then n = n + 1 end
    end
    return n
end

local LIST_CAP = 100
local NAME_CAP = 5
local MARKER = "/migrate_baked.lua"
local MARKER_KEYS = { schema = 1, baked_by = 1, game_version = 1, source_hash = 1, names = 1, lbms = 1, converters = 1 }

local function read_file(path)
    local f = io.open(path, "rb")
    if not f then return nil end
    local text = f:read("*a")
    f:close()
    return text
end

local function name_list(list, pattern)
    if type(list) ~= "table" then return false end
    for _, name in ipairs(list) do
        if type(name) ~= "string" or not name:match(pattern) then return false end
    end
    return true
end

-- Keep in step with check_marker in migration/bake.py.
local function read_marker(path)
    local chunk, err = loadfile(path)
    if not chunk then return nil, tostring(err) end
    setfenv(chunk, {})
    local ran, m = pcall(chunk)
    if not ran or type(m) ~= "table" then return nil, "does not return a table" end
    for key in pairs(m) do
        if not MARKER_KEYS[key] then return nil, "unknown key " .. tostring(key) end
    end
    local version = m.game_version
    if m.schema ~= 1 then return nil, "schema is not 1" end
    if type(m.baked_by) ~= "string" or not m.baked_by:match("%S") then return nil, "no baked_by" end
    if type(version) ~= "number" or version < 1 or version % 1 ~= 0 then return nil, "bad game_version" end
    if type(m.source_hash) ~= "string" or not m.source_hash:match("^sha256:%x+$") then
        return nil, "bad source_hash"
    end
    if not name_list(m.names, "^[%w_]+:[%w_]+$") then return nil, "bad names" end
    if not name_list(m.lbms, "^migrate:[%w_]+$") then return nil, "bad lbms" end
    if type(m.converters) ~= "table" then return nil, "bad converters" end
    return m
end

-- Names the generated init.lua registers nothing for at this boot, as {name = why}.
local function unregistered_by_design(init)
    local why = {}
    local function note(text, reason)
        for name in text:gmatch('"([%w_]+:[%w_]+)"') do
            why[name] = reason
        end
    end
    for setting, body in init:gmatch('\nif core%.settings:get_bool%("([%w_]+)", false%) then\n(.-)\nend\n') do
        if not core.settings:get_bool(setting, false) then note(body, "gated off by setting " .. setting) end
    end
    local converts = "item converter, acts on stored items only"
    for list in init:gmatch("keep%((%b{})%)") do
        note(list, converts)
    end
    for entry in init:gmatch("add_item%((%b{})") do
        note(entry:match("names = (%b{})") or "", converts)
    end
    return why
end

local function registered_name(name)
    return rawget(core.registered_items, name) or core.registered_entities[name]
end

-- Follow an alias chain to a registered item.
local function alias_resolves(name)
    local seen = {}
    while core.registered_aliases[name] and not seen[name] do
        seen[name] = true
        name = core.registered_aliases[name]
    end
    return rawget(core.registered_items, name) ~= nil
end

local function some(names)
    local shown = table.concat(names, ", ", 1, math.min(#names, NAME_CAP))
    if #names > NAME_CAP then shown = shown .. " (+" .. (#names - NAME_CAP) .. " more)" end
    return shown
end

-- Check that the baked mod at `dir` registered what its marker lists.
local function check_baked(dir, checks, not_checked)
    local marker, err = read_marker(dir .. MARKER)
    checks.baked_marker_valid = marker ~= nil
    if not marker then
        core.log("warning", "[boot_migrate] bad bake marker: " .. err)
        not_checked[#not_checked + 1] = "baked_names, baked_lbms: the bake marker is unusable"
        return { error = err }
    end

    local api = rawget(_G, "migrate")
    local by_design = unregistered_by_design(read_file(dir .. "/init.lua") or "")
    local checked, aliases, missing, dangling, unchecked = 0, 0, {}, {}, {}
    for _, name in ipairs(marker.names) do
        local alias = core.registered_aliases[name]
        if alias or registered_name(name) then
            checked = checked + 1
            if alias then
                aliases = aliases + 1
                if not alias_resolves(name) then dangling[#dangling + 1] = name end
            end
        else
            local reason = by_design[name]
            if api and api.is_replaced and api.is_replaced(name) then reason = "replaced by a live entry" end
            if reason then
                unchecked[reason] = unchecked[reason] or {}
                table.insert(unchecked[reason], name)
            else
                checked = checked + 1
                missing[#missing + 1] = name
            end
        end
    end

    local registered = {}
    for _, lbm in ipairs(core.registered_lbms) do
        registered[lbm.name:gsub("^:", "")] = true
    end
    local missing_lbms = {}
    for _, name in ipairs(marker.lbms) do
        if not registered[name] then missing_lbms[#missing_lbms + 1] = name end
    end

    -- A check with nothing to look at is left out, never passed.
    if checked > 0 then checks.baked_names_registered = #missing == 0 end
    if aliases > 0 then checks.baked_aliases_resolve = #dangling == 0 end
    if #marker.lbms > 0 then checks.baked_lbms_registered = #missing_lbms == 0 end

    for what, list in pairs({
        ["name not registered"] = missing,
        ["alias target not registered"] = dangling,
        ["LBM not registered"] = missing_lbms,
    }) do
        for i = 1, math.min(#list, LIST_CAP) do
            core.log("warning", "[boot_migrate] " .. what .. ": " .. list[i])
        end
    end

    local reasons = {}
    for reason in pairs(unchecked) do
        reasons[#reasons + 1] = reason
    end
    table.sort(reasons)
    for _, reason in ipairs(reasons) do
        local list = unchecked[reason]
        not_checked[#not_checked + 1] = "baked names " .. some(list) .. ": " .. reason
    end

    return {
        names = #marker.names,
        names_checked = checked,
        lbms = #marker.lbms,
        missing = missing,
        dangling = dangling,
        missing_lbms = missing_lbms,
    }
end

return function(ctx)
    local errs, warns = {}, {}
    local n_err, n_warn = 0, 0
    for _, line in ipairs(ctx.read_log()) do
        if line:find("ERROR[", 1, true) then
            n_err = n_err + 1
            if #errs < LIST_CAP then errs[#errs + 1] = line end
        elseif line:find("WARNING[", 1, true) then
            n_warn = n_warn + 1
            if #warns < LIST_CAP then warns[#warns + 1] = line end
        end
    end

    local mods = core.get_modnames()
    table.sort(mods)
    local has_migrate = core.get_modpath("migrate") ~= nil

    -- status: absent (old tags), ok, errors, or no_summary (mod present, not finished).
    local migrate = { status = "absent" }
    if has_migrate then
        migrate.status = "no_summary"
        local api = rawget(_G, "migrate")
        local st = api and api.status and api.status()
        if st and not st.loading then
            migrate.entries = st.entries
            migrate.skipped = st.skipped
            migrate.errors = st.errors
            migrate.warnings = st.warnings
            migrate.status = st.errors == 0 and "ok" or "errors"
            migrate.line = st.summary
        end
    end

    local counts = {
        mods = #mods,
        items = count(core.registered_items),
        nodes = count(core.registered_nodes),
        craftitems = type_count("craft"),
        tools = type_count("tool"),
        entities = count(core.registered_entities),
        aliases = count(core.registered_aliases),
        lbms = #core.registered_lbms,
        abms = #core.registered_abms,
    }

    local checks = {
        mods_loaded = ctx.mods_loaded and #mods > 0,
        has_nodes = counts.nodes > 0,
        no_log_errors = n_err == 0,
    }
    local not_checked = {}
    if has_migrate then
        checks.migrate_zero_errors = migrate.status == "ok"
    else
        not_checked[#not_checked + 1] = "migrate_zero_errors: no migrate mod in the game, so no migrate ran"
    end

    local baked_dirs = {}
    for _, name in ipairs(mods) do
        local dir = core.get_modpath(name)
        if read_file(dir .. MARKER) then baked_dirs[#baked_dirs + 1] = { mod = name, dir = dir } end
    end
    local baked
    if #baked_dirs > 0 then
        checks.baked_one_mod = #baked_dirs == 1
        baked = check_baked(baked_dirs[1].dir, checks, not_checked)
        baked.mod = baked_dirs[1].mod
        if not has_migrate then
            not_checked[#not_checked + 1] = "old-world conversion: a fresh world holds no legacy content"
        end
    elseif not has_migrate then
        not_checked[#not_checked + 1] = "baked checks: no baked mod in the game"
    end

    local ok = true
    for _, pass in pairs(checks) do
        ok = ok and pass
    end

    return ok,
        {
            checks = checks,
            counts = counts,
            migrate = migrate,
            baked = baked,
            not_checked = #not_checked > 0 and not_checked or nil,
            log = {
                error_count = n_err,
                warning_count = n_warn,
                errors = errs,
                warnings = warns,
                capped_at = LIST_CAP,
            },
            mods = mods,
        }
end
