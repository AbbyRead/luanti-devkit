return {
    schema = 2,
    migrations = {
        { swap = "demo:lantern", to = "demo:lamp", as = "node", since = 1 },
        { swap = "demo:ruby", to = "demo:gem", as = "item", since = 1 },
        { swap = "demo:ball", to = "demo:orb", as = "entity", since = 1 },
        { swap = "demo:relic", as = "item", inert = { inventory_image = "blank.png" }, since = 1 },
        -- No adapter, so no container group: only `containers` are swept.
        {
            swap = "demo:gem", as = "item", convert = "keep", since = 1,
            containers = "demo:stone",
        },
    },
}
