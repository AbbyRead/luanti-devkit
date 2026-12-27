-- Suite boot_migrate: boot, plus a finished migrate with 0 errors.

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
