-- Entity spawner facts for common third-party mods. Names a game does not
-- register are ignored.
return {
    excluded = {
        -- legacy stubs: on_activate only removes the object
        ["drawers:visual"] = "legacy stub",
        ["epidermis:colorpicker"] = "legacy stub",
        ["epidermis:paintable"] = "legacy stub",
        ["smartshop:item"] = "legacy stub",
        -- need a specific node at the position (remove themselves otherwise)
        ["signs_lib:text"] = "needs sign node",
        ["areasprotector:display_large"] = "needs protector node",
        ["areasprotector:display_small"] = "needs protector node",
        ["smartshop:single_sprite"] = "needs shop node and staticdata",
        ["smartshop:single_upright_sprite"] = "needs shop node and staticdata",
        ["smartshop:single_wielditem"] = "needs shop node and staticdata",
        ["smartshop:quad_upright_sprite"] = "needs shop node and staticdata",
        ["node_visuals:display"] = "needs parent node and staticdata",
        -- attached children of another object
        ["visible_wielditem:visible_wielditem"] = "attached to a player",
        ["pipeworks:tubed_item"] = "attached child of a pipeworks luaentity",
        ["pipeworks:color_entity"] = "attached child of a pipeworks luaentity",
    },
    samples = {
        ["stubes:item_visual"] = "tool",
        ["stubes:tube_placement_preview"] = "named_tool",
    },
}
