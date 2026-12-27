-- Suite migrate_status: call the /migrate_status and /migrate_lookup handlers
-- in-engine. Needs a game with migrate; chat delivery to a player is not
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
    local pass = true
    for _, v in pairs(checks) do
        pass = pass and v
    end
    return pass, { checks = checks, output = ok and text or tostring(a) }
end
