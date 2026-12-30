-- Suite boot: the game started, counts of registered things, log problems.
-- The checks run once the server has been up for devkit_selftest_run_seconds
-- (default 2), so that late errors are seen.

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
local DEFAULT_RUN_SECONDS = 2

local function check(ctx)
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

    local ok = true
    for _, pass in pairs(checks) do
        ok = ok and pass
    end

    return ok,
        {
            checks = checks,
            counts = counts,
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

return function(ctx)
    local seconds = tonumber(core.settings:get("devkit_selftest_run_seconds")) or DEFAULT_RUN_SECONDS
    core.after(math.max(0, seconds - core.get_server_uptime()), function()
        local ran, ok, results = xpcall(check, debug.traceback, ctx)
        if not ran then
            ctx.fail(ok)
            return ctx.finish(false)
        end
        ctx.finish(ok, results)
    end)
    return "async"
end
