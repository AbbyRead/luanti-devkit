-- Fixture for test_manifest.py: names match fixture_old.json / fixture_new.json.
return {
    schema = 2,
    migrations = {
        {
            since = 48, -- trailing comment
            swap = { "m:lost", "m:lost_too" },
            to = "m:target",
            as = "node",
            lossy = "shape is lost",
        },
        { swap = "m:gone", as = "entity", since = 48, discard = [[rebuilt
elsewhere]] },
        { swap = "m:old_ent", to = "m:new_ent", as = "entity", since = 48, convert = "fix_ent" },
        { kind = "adopt", since = 48, outcome = "lbm", names = "m:fix_exact", impl = "m/init.lua" },
    },
}
