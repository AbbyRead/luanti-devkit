return {
    schema = 2,
    migrations = {
        {
            swap = "i:old_gem", as = "item", convert = "fix_gem", since = 1, rev = 2,
            containers = "i:chest",
        },
        {
            swap = { "i:old_dust", "i:old_dust2" }, as = "item", convert = "to_dust", since = 2,
            guard = { meta_missing = "fixed" },
        },
        { swap = "i:old_lone", as = "item", convert = "fix2", since = 3 },
    },
}
