"""Test helper: write a migrate_project.json with the util/migration layout."""
import json
import os

GAME_LAYOUT = {
    "dumps": "util/migration/dumps",
    "reports": "util/migration/reports",
    "lbm_ledger": "util/migration/lbm_ledger.txt",
    "ignore": "util/migration/ignore.txt",
    "progress": "util/migration/PROGRESS.md",
    "mods_dir": "mods",
    "index_dir": "util/migration/index",
    "headless_worlds": "util/migration/headless/worlds",
    "headless_suites": "util/migration/headless/suites",
    "headless_adapter": "mods/game_migrate/migrate_adapter.lua",
    "headless_conf": "util/migration/headless/server.conf",
    "project_tests": "util/migration/tests",
    "tools": "mods/migrate/tools",
}


def write_config(root, layout=None):
    with open(os.path.join(root, "migrate_project.json"), "w") as f:
        json.dump(layout or GAME_LAYOUT, f)
