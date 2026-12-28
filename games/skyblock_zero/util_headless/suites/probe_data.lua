-- Skyblock Zero names for probe's replay phase.
return {
    -- Legacy node name -> the name HEAD turns it into instead of its alias.
    known_drift = {
        ["sbz_meteorites:meteorite_maker_on"] = "sbz_meteorites:meteorite_maker_off",
        -- The switching station turns off a controller that runs no code.
        ["sbz_logic:lua_controller_on"] = "sbz_luacontroller:luacontroller_off",
    },
    once_node = "sbz_resources:storinator",
    alias_node = "sbz_meteorites:neutronium",
    -- No chain_from: HEAD has no two-hop alias chain.
    -- sbz_base (first mod to load) registers names of mods that are gone;
    -- sbz_asteroids does the same for the old sbz_meteorites entities.
    colon = {
        by = "sbz_base",
        absent_mod = "epidermis",
        items = { "epidermis:pen", "epidermis:guide" },
        entities = {
            "epidermis:colorpicker",
            "epidermis:paintable",
            "sbz_meteorites:gravitational_attractor_entity",
        },
    },
}
