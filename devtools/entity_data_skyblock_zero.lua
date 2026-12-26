-- Entity spawner facts for Skyblock Zero.
return {
    excluded = {
        ["sbz_meteorites:emerging_meteorite"] = "legacy stub",
        ["sbz_meteorites:meteorite"] = "legacy stub",
        ["sbz_meteorites:gravitational_attractor_entity"] = "legacy stub",
        ["sbz_power:manual_crafter_visual"] = "legacy stub",
        ["sbz_asteroids:gravitational_attractor_entity"] = "needs attractor/repulsor node",
        ["sbz_power:turret_entity"] = "needs turret node",
        ["sbz_asteroids:emerging_asteroid"] = "needs staticdata (type, origin)",
        ["sbz_multiblocks:node_ghost"] = "needs staticdata (item_name)",
        ["sbz_multiblocks:nametag_workaround"] = "attached only",
    },
    samples = {
        ["sbz_resources:bomb_stick_entity"] = "projectile",
        ["sbz_resources:warp_crystal_entity"] = "projectile",
        ["sbz_resources:shock_crystal_entity"] = "projectile",
        ["sbz_planets:snowball_entity"] = "projectile",
        ["sbz_resources:bomb_entity"] = "owner",
        ["sbz_resources:fission_bomb_entity"] = "owner",
    },
}
