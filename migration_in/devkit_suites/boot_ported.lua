-- Suite boot_ported: boot with the ported manifests on.
-- Same checks as boot_migrate, plus: the setting is on, the ported manifests were not
-- gated off, live entries registered, and migrate reports exactly 0 errors.
-- A baked mod makes live manifests skip by design (0 entries): the entry check
-- is then not exercised (results.baked_present), never a false pass.
-- needs: mod migrate

local here = debug.getinfo(1, "S").source:match("^@(.*)/[^/]*$")
local boot = dofile(here .. "/boot_migrate.lua")

return function(ctx)
    local ok, results = boot(ctx)

    local api = rawget(_G, "migrate")
    local gated = false
    for _, gate in ipairs(api and api.report().gates or {}) do
        gated = gated or not gate.on
    end

    local info = api and api.baked()
    local baked = info and info.mod
    results.baked_present = baked or false

    local checks = results.checks
    checks.ported_setting_on = core.settings:get_bool("migrate_ported_manifests", false)
    checks.ported_manifests_loaded = not gated
    if core.get_modpath("migrate") and not baked then
        checks.ported_entries_live = (results.migrate.entries or 0) > 0
    end
    checks.migrate_errors_are_zero = results.migrate.status == "ok" and results.migrate.errors == 0

    for _, pass in pairs(checks) do
        ok = ok and pass
    end
    return ok, results
end
