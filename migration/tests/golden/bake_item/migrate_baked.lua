-- BAKED by migrate bake. Do not edit; regenerate with `devkit migration manifest --bake`.
return {
    schema = 1,
    baked_by = "migrate bake 1",
    game_version = 50,
    source_hash = "sha256:f97d1f8de42187335fae0ba3c89e2f4de481b5d0e80084b8dc36f2bfb797a534",
    names = { "i:old_dust", "i:old_dust2", "i:old_gem", "i:old_lone" },
    lbms = {
        "migrate:i_fix2_v1",
        "migrate:i_fix_gem_v2",
        "migrate:i_to_dust_v1",
    },
    converters = {
        ["i/fix2"] = "sha256:2b7001195ce46a8352ab8d7b6f8221820086aa8b797dccc46fd1c63b29d1b941",
        ["i/fix_gem"] = "sha256:2b7001195ce46a8352ab8d7b6f8221820086aa8b797dccc46fd1c63b29d1b941",
        ["i/to_dust"] = "sha256:9081ccf8f0c56e11f8f933c52512d86c5d1a572ac39a291e930d3ad82c9b7940",
    },
}
