-- Loaded before suite `dump`. Opt-in (migrate_selftest_lenient_migrate = true):
-- log the strict-mode abort of migrate.finish() instead of dying, so a dump can
-- show the findings. finish() raises after it stored and logged them.
-- depends: migrate

local migrate = rawget(_G, "migrate")
-- devkit's runner renames migrate_selftest_* settings to devkit_selftest_*.
local lenient = core.settings:get_bool("devkit_selftest_lenient_migrate",
    core.settings:get_bool("migrate_selftest_lenient_migrate", false))
if lenient and type(migrate) == "table" and type(migrate.finish) == "function" then
    local finish = migrate.finish
    migrate.finish = function(...)
        local ok, err = pcall(finish, ...)
        if not ok then
            core.log("warning", "[migrate] finish aborted (ignored): " .. tostring(err):sub(1, 200))
        end
        return {}
    end
end
