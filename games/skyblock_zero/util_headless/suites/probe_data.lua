-- Skyblock Zero names for probe's replay phase.
return {
    -- Legacy node name -> the name HEAD turns it into instead of its alias.
    known_drift = { ["sbz_meteorites:meteorite_maker_on"] = "sbz_meteorites:meteorite_maker_off" },
    once_node = "sbz_resources:storinator",
    alias_node = "sbz_meteorites:neutronium",
    -- Start of a two-hop alias chain (sbz_asteroids/init.lua).
    chain_from = "sbz_meteorites:meteorite_maker",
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
