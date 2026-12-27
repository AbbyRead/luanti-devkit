return {
    schema = 2,
    when_setting = "g_ported",
    migrations = {
        { as = "node", since = 48, swap = "m:dangling", to = "m:target" },
    },
}
