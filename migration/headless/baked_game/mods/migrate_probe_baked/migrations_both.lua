-- Declares a name the baked init.lua already aliases (copied to migrations.lua by probe.sh).
return {
    schema = 2,
    migrations = {
        { swap = "migrate_probe_baked:old_node", to = "migrate_probe_baked:new_node", as = "node", since = 1 },
    },
}
