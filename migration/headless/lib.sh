# Sourced by the drivers; needs $TOOLS and $PY.
RUN_SH=$TOOLS/../headless/run.sh
# DEVKIT_GAME_REPO, DEVKIT_ROOT and LUANTI_BIN for run.sh; the caller's values win.
eval "$("$PY" "$TOOLS/runner.py" --env)"

# run_suite CONF RUN_SH_ARGS...: CONF wins over the caller's DEVKIT_HEADLESS_CONF.
run_suite() {
    local conf=$1
    shift
    DEVKIT_HEADLESS_CONF=${DEVKIT_HEADLESS_CONF:-}$'\n'$conf bash "$RUN_SH" "$@"
}
