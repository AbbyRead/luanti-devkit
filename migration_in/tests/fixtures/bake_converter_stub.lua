return {
    schema = 2,
    migrations = {
        { swap = "c:old_ent", to = "c:new_ent", entity = true, since = 1, convert = "fix_data", drop_empty = true },
        { swap = "c:plain", to = "c:new_ent", entity = true, since = 1 },
    },
}
