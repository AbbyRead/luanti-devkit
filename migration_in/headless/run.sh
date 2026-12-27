#!/usr/bin/env bash
# Run one headless suite on a game dir with the external devkit's runner.
#
#   run.sh [OPTIONS] GAME_DIR [PRISTINE_WORLD|-] [SUITE] [TIMEOUT]
#
# Options, environment and exit status are devkit's (see its headless/run.sh).
# This adds migrate's suites and dump sections, DEVKIT_ROOT (the project found
# from here) and LUANTI_BIN (bin/luantiserver above migrate), unless already set.
# devkit is found as for `migrate devkit`: see ../external_devkit.py.
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
exec "${PYTHON:-python3}" "$HERE/../external_devkit.py" "$@"
