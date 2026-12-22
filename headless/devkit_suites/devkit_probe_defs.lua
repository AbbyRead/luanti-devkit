-- Registers the callback-counting node used by the devkit_probe suite.
-- Runs at load time, before the game's mods are done; engine API only.
local calls = { construct = 0, destruct = 0, after_place = 0 }
rawset(_G, "devkit_probe_calls", calls)

local ok, err = pcall(core.register_node, "migrate_selftest:devkit_cb", {
    description = "devkit probe node",
    tiles = { "blank.png" },
    groups = { dig_immediate = 3 },
    on_construct = function() calls.construct = calls.construct + 1 end,
    on_destruct = function() calls.destruct = calls.destruct + 1 end,
    after_place_node = function() calls.after_place = calls.after_place + 1 end,
})
if not ok then rawset(_G, "devkit_probe_defs_error", tostring(err)) end
