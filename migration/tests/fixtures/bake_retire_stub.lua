return {
    schema = 2,
    migrations = {
        {
            swap = "r:ele",
            as = "node",
            since = 1,
            description = "Ele Fab",
            inert = {
                light_source = 14,
                sunlight_propagates = true,
                tiles = { "top.png", "top.png", { name = "side.png", animation = { type = "vertical_frames", aspect_w = 16, aspect_h = 16, length = 1 } } },
            },
            groups = { cracky = 2, junk = 1 },
            recycle = { { from_recipe = { items = { "r:a 4", "r:b 2", "r:a" }, output_count = 2 } }, "r:plain 3" },
            recycle_type = "grinding",
        },
        { swap = "r:disk", as = "item", since = 1, inert = { inventory_image = "disk.png" }, recycle = { "r:dust 2" } },
        { swap = "r:bare", as = "item", since = 1, inert = true },
        { swap = "r:ti", as = "item", since = 1, inert = { tiles = { "t.png" } } },
        { swap = "r:visual", entity = true, since = 1, discard = "drawn elsewhere now" },
        { swap = { "r:e1", "r:e2" }, to = "r:enew", entity = true, since = 1 },
        { swap = "r:e3", to = "r:enew", entity = true, since = 1 },
    },
}
