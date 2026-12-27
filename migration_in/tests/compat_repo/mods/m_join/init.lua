local function migrate(inv)
    for listname, list in pairs(inv:get_lists()) do
        for i, stack in ipairs(list) do
            if stack:get_name() == "m:old_item" then
                stack:set_name("m:new_item")
                inv:set_stack(listname, i, stack)
            end
        end
    end
end

core.register_on_joinplayer(function(player)
    migrate(player:get_inventory())
end)

-- Hands out compensation every time.
local function compensate(player)
    local inv = player:get_inventory()
    for _, stack in ipairs(inv:get_list("main")) do
        if stack:get_name() == "m:broken" then
            inv:remove_item("main", stack)
            inv:add_item("main", "m:coin 5")
        end
    end
    inv:set_stack("main", 1, ItemStack("m:coin"))
end
core.register_on_joinplayer(compensate)

core.register_on_joinplayer(function(player)
    local meta = player:get_meta()
    local legacy_key = "old_quest"
    if meta:get_string(legacy_key) == "true" then
        meta:set_string("quest", "true")
        meta:set_string(legacy_key, "")
    end
end)

-- Detached inventory callbacks mention get_stack but sweep nothing.
core.register_on_joinplayer(function(player)
    core.create_detached_inventory("m:" .. player:get_player_name(), {
        allow_put = function(inv, listname, index, stack, p)
            inv:set_stack(listname, index, stack)
            return 0
        end,
    })
end)

core.register_on_joinplayer(function(player)
    player:set_physics_override({ speed = 1 })
end)
