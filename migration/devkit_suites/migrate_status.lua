-- Suite migrate_status: call the /migrate_status, /migrate_lookup and /migrate_dump
-- handlers in-engine. Needs a game with migrate; chat delivery to a player is not
-- covered.
-- needs: mod migrate

return function(ctx)
    local cmd = core.registered_chatcommands["migrate_status"]
    if not cmd then
        ctx.fail("chat command migrate_status is not registered")
        return false, {}
    end
    local ok, a, b = pcall(cmd.func, "singleplayer", "")
    local text = type(b) == "string" and b or ""
    local checks = {
        handler_ran = ok,
        returns_true = a == true,
        has_summary = text:find("^migrate: %d+ entries") ~= nil,
        has_kinds = text:find("\nkinds: ", 1, true) ~= nil,
        has_counters = text:find("\ncounters: ", 1, true) ~= nil,
    }
    local lookup = core.registered_chatcommands["migrate_lookup"]
    local lok, la, lb = false, nil, nil
    if lookup then lok, la, lb = pcall(lookup.func, "singleplayer", "migrate:nonexistent_probe") end
    checks.lookup_ran = lok and la == true
    checks.lookup_unknown = type(lb) == "string" and lb:find("unknown", 1, true) ~= nil
    local dump = core.registered_chatcommands["migrate_dump"]
    local dok, da, db = false, nil, nil
    if dump then dok, da, db = pcall(dump.func, "singleplayer", "cmdcheck") end
    local dump_path = ctx.worldpath .. "/registry_cmdcheck.json"
    local df = io.open(dump_path, "rb")
    if df then df:close() end
    checks.dump_privileged = dump ~= nil and dump.privs ~= nil and dump.privs.server == true
    checks.dump_ran = dok and da == true and type(db) == "string"
    checks.dump_written = df ~= nil
    local pass = true
    for _, v in pairs(checks) do
        pass = pass and v
    end
    return pass, { checks = checks, output = ok and text or tostring(a), dump_message = db }
end
