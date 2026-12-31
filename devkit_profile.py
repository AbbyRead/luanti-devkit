"""Built-in devkit defaults, chosen by the `name` in the repo's game.conf.

A game without a built-in entry gets names derived from its own name. `release`
installs a ref as <prefix><name>. A version ref is named by its number (v3 ->
sbz_3), zero-padded on request; `devkit remove` finds any padding.
"""

import collections
import os
import re

import paths
import releases

# prefix: game folder; world_prefix: release world folder and title;
# title: the game's title in the menu; skip_files: game state that is not suite output.
# tag_format: how this game writes release tags, such as "release-{version}".
Profile = collections.namedtuple("Profile", "name prefix world_prefix title skip_files tag_format",
                                 defaults=("",))

BUILTIN = {
    "skyblock_zero": Profile("skyblock_zero", "sbz_", "SBZ_", "Skyblock: Zero", ("sbz_ui_home.home",)),
}


conf_value = paths.conf_value


def safe_name(text):
    return re.sub(r"[^A-Za-z0-9_.-]", "_", text)


# game.conf key that `release` writes into its copy: the source game's name.
SOURCE_KEY = "devkit_game"


def game_name(game_repo, conf=None):
    """The game's name: `name` in game.conf, else the repo's folder name.

    For a release copy this is the source game's name, so that releasing the
    copy does not add a second suffix.
    """
    if conf is None:
        conf = _read_conf(game_repo)
    name = conf_value(conf, "name")
    source = conf_value(conf, SOURCE_KEY)
    if source and name:
        builtin = BUILTIN.get(source)
        # A copy renamed by hand is its own game.
        if name.startswith(builtin.prefix if builtin else safe_name(source) + "_"):
            return source
    return name or os.path.basename(os.path.abspath(game_repo))


def _read_conf(game_repo):
    try:
        with open(os.path.join(game_repo, "game.conf"), encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def parse(ref, profile=None, semver=False):
    """releases.parse() for an install, or None.

    A bare v1 is often just a name, so without a tag format a "v" needs a dotted number.
    """
    tag_format, game = (profile.tag_format, profile.name) if profile else ("", "")
    if not tag_format and re.match(r"v[0-9]+\Z", ref):
        return None
    return releases.parse(ref, tag_format, game, semver)


def _spell(numbers, widths, semver):
    """Join NUMBERS, padded to WIDTHS; SEMVER fills in missing parts with 0."""
    numbers = [int(n) for n in numbers]
    if semver:
        numbers += [0] * (3 - len(numbers))
    return ".".join(str(n).zfill(widths[i] if i < len(widths) else 0) for i, n in enumerate(numbers))


def version_of(ref, profile=None, semver=False):
    """Return the unpadded version REF names (3, 2.1), or None."""
    found = parse(ref, profile, semver)
    return _spell(found[0], (), False) if found else None


def scan_parts(tags, profile=None, semver=False):
    """(largest number, its tag) for each version part found in TAGS."""
    largest = []
    for tag in tags:
        found = parse(tag, profile, semver)
        if not found:
            continue
        for i, number in enumerate(found[0]):
            if i == len(largest):
                largest.append((int(number), tag))
            elif int(number) > largest[i][0]:
                largest[i] = int(number), tag
    return largest


def pad_widths(tags, profile=None, semver=False, minimums=()):
    """Width per part: the digits of the largest number TAGS have there.

    MINIMUMS raises single parts (0: keep the scanned width).
    """
    widths = [len(str(number)) for number, _ in scan_parts(tags, profile, semver)]
    if semver and widths:
        widths += [1] * (3 - len(widths))  # a filled-in 0
    widths += [0] * (len(minimums) - len(widths))
    for i, minimum in enumerate(minimums):
        widths[i] = max(widths[i], minimum)
    return tuple(widths)


def install_name(ref, profile=None, widths=(), semver=False):
    """Folder suffix for REF: its version number, else the ref made safe."""
    found = parse(ref, profile, semver)
    return _spell(found[0], widths, semver) + found[1] if found else safe_name(ref)


SUFFIX_RE = re.compile(r"^([0-9]+(?:\.[0-9]+)*)(-.+)?\Z")


def _suffix_key(suffix):
    found = SUFFIX_RE.match(suffix)
    if not found:
        return None
    return tuple(int(n) for n in found.group(1).split(".")), found.group(2) or ""


def matching_names(ref, suffixes, profile=None, tags=()):
    """Those of SUFFIXES that REF was installed under, with any padding.

    A semver-filled spelling (1.1 as 1.1.0) counts unless one of TAGS is
    exactly that version. REF's own text always counts.
    """
    own = safe_name(ref)
    found = parse(ref, profile, semver=True)
    if not found:
        return [s for s in suffixes if s == own]
    exact = tuple(int(n) for n in found[0]), found[1]
    filled = exact[0] + (0,) * (3 - len(exact[0])), exact[1]
    others = [parse(t, profile, semver=True) for t in tags if t != ref]
    if any(o and (tuple(int(n) for n in o[0]), o[1]) == filled for o in others):
        filled = exact
    return sorted(s for s in suffixes if s == own or _suffix_key(s) in (exact, filled))


def load(game_repo):
    """Profile of the game at GAME_REPO."""
    conf = _read_conf(game_repo)
    name = game_name(game_repo, conf)
    if name in BUILTIN:
        profile = BUILTIN[name]
    else:
        prefix = safe_name(name) + "_"
        profile = Profile(name, prefix, prefix, conf_value(conf, "title") or name, ())
    tag_format = paths.load(game_repo=game_repo).tag_format or profile.tag_format
    if tag_format:
        releases.format_regex(tag_format)  # fail early on a bad one
    return profile._replace(tag_format=tag_format)
