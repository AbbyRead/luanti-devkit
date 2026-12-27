-- Baked-style compat: only core.register_* calls, no migrate dependency.
core.register_node("migrate_probe_baked:new_node", {
    description = "new_node",
    tiles = { "blank.png" },
    groups = { oddly_breakable_by_hand = 1 },
})
core.register_craftitem("migrate_probe_baked:new_item", { description = "new_item", inventory_image = "blank.png" })
core.register_alias("migrate_probe_baked:old_node", "migrate_probe_baked:new_node")
core.register_alias("migrate_probe_baked:old_item", "migrate_probe_baked:new_item")

-- Stub that removes itself, as a baked entity rename would.
core.register_entity("migrate_probe_baked:old_entity", {
    initial_properties = { visual = "sprite", textures = { "blank.png" } },
    on_activate = function(self)
        self.object:remove()
    end,
})

core.register_lbm({
    name = "migrate_probe_baked:convert_v1",
    nodenames = { "migrate_probe_baked:old_node" },
    run_at_every_load = false,
    action = function(pos)
        core.set_node(pos, { name = "migrate_probe_baked:new_node" })
    end,
})
