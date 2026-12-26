"""Opt-in shims that let old releases run on a newer engine.

Each compat/<name>.lua patches the engine API from a worldmod, so the game's
files stay as they are. Pick them with `--compat` or $DEVKIT_COMPAT (comma
separated). A pass with a shim says the release runs with it, not without.

A shim names the errors it handles in `-- match: TEXT` lines of its leading
comment block. A failed run whose log shows TEXT suggests the shim. A line
`-- older-engine: VERSION` there names the newest engine that accepts what the
shim handles, and the hint suggests it too.
"""

import os
import re
import shutil
import sys

ENV = "DEVKIT_COMPAT"
DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "compat")
MOD = "devkit_compat"
MATCH_RE = re.compile(r"^--\s*match:\s*(.*\S)")
OLDER_RE = re.compile(r"^--\s*older-engine:\s*(\d+(?:\.\d+)+)\s*$")


def available():
    return sorted(n[:-4] for n in os.listdir(DIR) if n.endswith(".lua"))


def parse(text):
    """Return the shim names in TEXT; raise ValueError for an unknown one."""
    names = sorted({n.strip() for n in (text or "").split(",") if n.strip()})
    unknown = [n for n in names if n not in available()]
    if unknown:
        raise ValueError("unknown compat shim: %s (have: %s)" % (", ".join(unknown), ", ".join(available())))
    return names


def _header(name, regex):
    """Return the values REGEX finds in the leading comment block of shim NAME."""
    found = []
    with open(os.path.join(DIR, name + ".lua"), encoding="utf-8") as f:
        for line in f:
            if not line.startswith("--"):
                break
            m = regex.match(line)
            if m:
                found.append(m.group(1))
    return found


def match_texts(name):
    """Return the error texts that shim NAME declares."""
    return _header(name, MATCH_RE)


def older_engine(names):
    """Return the engine version that accepts what all shims NAMES handle, or ""."""
    versions = [_header(name, OLDER_RE)[:1] for name in names]
    if not versions or not all(versions):
        return ""
    return min((v[0] for v in versions), key=lambda v: [int(n) for n in v.split(".")])


def engine_prefix(version):
    """The words to put before a devkit command to run it on engine VERSION."""
    return "LUANTI_BIN=$(devkit engine %s)" % version


def _names(text):
    return {n.strip() for n in (text or "").split(",") if n.strip()}


def suggest(log, enabled=""):
    """Return the shims, comma separated, that handle an error in LOG and are not ENABLED.

    Warning lines do not count: some engines only warn where others fail.
    """
    lines = [ln for ln in log.splitlines() if "WARNING[" not in ln]
    return ",".join(
        name for name in available()
        if name not in _names(enabled)
        and any(text in ln for text in match_texts(name) for ln in lines))


def hint_text(hint, enabled="", how="retry with --compat "):
    """Return the hint line; the value to use keeps the ENABLED shims."""
    names = ",".join(sorted(_names(hint) | _names(enabled)))
    line = "hint: a compat shim handles an error in the log; %s%s" % (how, names)
    version = older_engine(sorted(_names(hint)))
    return line + (", or rerun with " + engine_prefix(version) if version else "")


def install(world, names):
    """Put the worldmod for NAMES into WORLD; with no names, remove it."""
    mod = os.path.join(world, "worldmods", MOD)
    shutil.rmtree(mod, ignore_errors=True)
    if not names:
        return
    os.makedirs(mod)
    with open(os.path.join(mod, "mod.conf"), "w") as f:
        f.write("name = %s\n" % MOD)
    with open(os.path.join(mod, "init.lua"), "w") as f:
        for name in names:
            with open(os.path.join(DIR, name + ".lua")) as shim:
                f.write("do -- %s\n%send\n" % (name, shim.read()))


def main(argv):
    """devkit_compat.py WORLD: install $DEVKIT_COMPAT; used by headless/run.sh."""
    try:
        install(argv[0], parse(os.environ.get(ENV)))
    except (OSError, ValueError) as e:
        sys.stderr.write("%s\n" % e)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
