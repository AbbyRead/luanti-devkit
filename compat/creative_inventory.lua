-- Ignore add_to_creative_inventory(), removed from the engine. Creative
-- inventories list registered items without it.
if not core.add_to_creative_inventory then
    function core.add_to_creative_inventory()
    end
end
