-- Harness-only retired items for suite legacy_tips. Registered at load time,
-- and only when no manifest produced a retired item in this run.
local legacy = rawget(_G, "migrate") and migrate.retirement
if not legacy then return end

for _, def in pairs(core.registered_items) do
    if def.groups and def.groups.legacy then return end
end

local visual = { tiles = { "blank.png" }, inventory_image = "blank.png" }
legacy.retire_node("sbz_tipprobe:node_list", {
    description = "Probe Node",
    visual = visual,
    on_recycle = { "default:stone" },
    marker = "synthetic",
})
legacy.retire_item("sbz_tipprobe:item_plain", {
    description = "Probe Item",
    visual = visual,
    marker = "synthetic",
})
