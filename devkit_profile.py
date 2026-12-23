"""Built-in devkit defaults, chosen by the `name` in the repo's game.conf.

A game without a built-in entry gets names derived from its own name. `play` and
`release` both install a ref as <prefix><name>, with versions zero-padded so Luanti
sorts them (3 -> sbz_003), so `devkit remove` finds either.
"""

import collections
import os
import re

# prefix: game folder; world_prefix: release world folder and title;
# title: the game's title in the menu; skip_files: game state that is not suite output.
Profile = collections.namedtuple("Profile", "name prefix world_prefix title skip_files")

BUILTIN = {
    "skyblock_zero": Profile("skyblock_zero", "sbz_", "SBZ_", "Skyblock: Zero", ("sbz_ui_home.home",)),
}


def conf_value(text, key):
    """Return the value of `key = value` in conf TEXT, or an empty string."""
    found = re.search(r"^[ \t]*%s[ \t]*=[ \t]*(.*?)[ \t]*$" % re.escape(key), text, re.M)
    return found.group(1) if found else ""


def safe_name(text):
    return re.sub(r"[^A-Za-z0-9_.-]", "_", text)


# 1-3 digit major: longer digit runs are taken as commit hashes.
VERSION_RE = re.compile(r"^([0-9]{1,3})((?:\.[0-9]+)*)\Z")


def version_of(ref):
    """Return the unpadded version REF names (3, 45.1), or None."""
    found = VERSION_RE.match(ref)
    return "%d%s" % (int(found.group(1)), found.group(2)) if found else None


def install_name(ref):
    """Folder suffix for REF: a version gets a three-digit major (003, 045.1)."""
    found = VERSION_RE.match(ref)
    return "%03d%s" % (int(found.group(1)), found.group(2)) if found else safe_name(ref)


def install_names(ref):
    """Suffixes REF may be installed under: the current one, then the old unpadded one."""
    name = install_name(ref)
    old = version_of(ref) or name
    return [name] if old == name else [name, old]


def load(root):
    """Profile of the game at ROOT."""
    try:
        with open(os.path.join(root, "game.conf"), encoding="utf-8", errors="replace") as f:
            conf = f.read()
    except OSError:
        conf = ""
    name = conf_value(conf, "name") or os.path.basename(os.path.abspath(root))
    if name in BUILTIN:
        return BUILTIN[name]
    prefix = safe_name(name) + "_"
    return Profile(name, prefix, prefix, conf_value(conf, "title") or name, ())
