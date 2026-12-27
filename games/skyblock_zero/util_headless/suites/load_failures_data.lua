-- Skyblock Zero old-name entities for the failure-path load phase.
-- expect: removed | kept | converted | any
return {
    { name = "sbz_meteorites:meteorite", data = "", expect = "removed" },
    { name = "sbz_meteorites:meteorite", data = "garbage", expect = "kept" },
    { name = "sbz_meteorites:meteorite", data = "matter_blob", expect = "converted" },
    { name = "sbz_meteorites:emerging_meteorite", data = "", expect = "removed" },
    { name = "sbz_meteorites:emerging_meteorite", data = "garbage", expect = "removed" },
    { name = "drawers:visual", data = "", expect = "removed" },
    { name = "drawers:visual", data = "garbage", expect = "removed" },
    { name = "sbz_meteorites:gravitational_attractor_entity", data = "", expect = "removed" },
    { name = "sbz_meteorites:gravitational_attractor_entity", data = "garbage", expect = "removed" },
    { name = "smartshop:item", data = "", expect = "removed" },
    { name = "smartshop:item", data = "garbage", expect = "removed" },
    -- Live pipeworks entity at HEAD: informational, its own legacy code runs.
    { name = "pipeworks:tubed_item", data = "", expect = "any" },
    { name = "pipeworks:tubed_item", data = "toremove", expect = "removed" },
}
