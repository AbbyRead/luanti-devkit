# Skyblock Zero Data

Project files for one game. devkit never loads them on its own.

To use them, copy `headless/` into the game's `util_headless/`, or point the
`headless_suites` and `headless_conf` keys of `devkit_project.json` at it.

- `headless/suites/fixture_data.lua`: storage node, entity setup and known
  drifts for `fixture_build` and `fixture_verify`.
- `headless/suites/load_data.lua`: watched entities, seed nodes and custom
  recipes for `load`.
- `headless/suites/census_data.lua`, `devkit_probe_data.lua`: groups to report
  and the game global the probe degrades.
- `headless/suites/`: the `crusher`, `habitat` and `visual` suites.
- `headless/server.conf`: settings every headless run of this game needs.
