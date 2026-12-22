-- Suite boot: the game started, counts of registered things, log problems.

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

return function(ctx)
    local errs, warns = {}, {}
    local n_err, n_warn = 0, 0
    local migrate_line
    for _, line in ipairs(ctx.read_log()) do
        if line:find("ERROR[", 1, true) then
            n_err = n_err + 1
            if #errs < LIST_CAP then errs[#errs + 1] = line end
        elseif line:find("WARNING[", 1, true) then
            n_warn = n_warn + 1
            if #warns < LIST_CAP then warns[#warns + 1] = line end
        end
        if line:find("[migrate] ", 1, true) and line:find(" entries (", 1, true) then
            migrate_line = line
        end
    end

    local mods = core.get_modnames()
    table.sort(mods)
    local has_migrate = core.get_modpath("migrate") ~= nil

    -- status: absent (old tags), ok, errors, or no_summary (mod present, no log line).
    local migrate = { status = "absent" }
    if has_migrate then
        migrate.status = "no_summary"
        if migrate_line then
            local pattern = "(%d+) entries .-, (%d+) skipped, (%d+) errors, (%d+) warnings"
            local entries, skipped, e, w = migrate_line:match(pattern)
            if e then
                migrate.entries = tonumber(entries)
                migrate.skipped = tonumber(skipped)
                migrate.errors = tonumber(e)
                migrate.warnings = tonumber(w)
                migrate.status = migrate.errors == 0 and "ok" or "errors"
            end
            migrate.line = migrate_line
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
    if has_migrate then checks.migrate_zero_errors = migrate.status == "ok" end

    local ok = true
    for _, pass in pairs(checks) do
        ok = ok and pass
    end

    return ok,
        {
            checks = checks,
            counts = counts,
            migrate = migrate,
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
