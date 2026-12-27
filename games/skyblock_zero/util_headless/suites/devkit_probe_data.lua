-- Skyblock Zero data for the devkit_probe suite: the dump has to survive these.
return {
    degrade = {
        global = "sbz_api",
        variants = { nil_value = false, empty = {}, no_craft_list = { recipe = {} } },
    },
}
