for _, name in ipairs({ "stone", "lamp" }) do
    core.register_node("demo:" .. name, { description = name, tiles = { "blank.png" }, groups = { cracky = 3 } })
end
core.register_craftitem("demo:gem", { description = "gem", inventory_image = "blank.png" })
-- Hand-written alias: shows up as unmanaged.
core.register_alias("demo:pebble", "demo:stone")
core.register_entity("demo:orb", { initial_properties = { visual = "sprite", textures = { "blank.png" } } })
