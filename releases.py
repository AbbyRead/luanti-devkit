"""Release tags of a game: every git tag that parses as a version, oldest first.

The set is open: no lists or bounds. Tags that are not versions are returned
separately so callers can report them, never drop them silently.
"""
import re
import subprocess

# A dotless run of 4+ digits is taken as a commit hash.
NUMBER = r"(?:\d{1,3}|\d+(?=\.))(?:\.\d+)*"
PLAIN_RE = re.compile(r"^v?(?P<version>%s)\Z" % NUMBER)
PRERELEASE = r"(?P<pre>-[0-9A-Za-z][0-9A-Za-z.-]*)?"
SEMVER_RE = re.compile(r"^v?(?P<version>%s)%s\Z" % (NUMBER, PRERELEASE))
# A dated or numbered dev snapshot (0.4.dev-20120326), read as a pre-release with --semver.
DEV_RE = re.compile(r"^v?(?P<version>%s)\.(?P<pre>dev(?:[-.][0-9A-Za-z.-]+)?)\Z" % NUMBER)
FIELD = "{version}"


def format_regex(tag_format, semver=False):
    """Compile TAG_FORMAT: literal text, one {version}, `*` for any text."""
    if tag_format.count(FIELD) != 1:
        raise ValueError("tag format needs exactly one %s: %s" % (FIELD, tag_format))
    before, after = (re.escape(p).replace(r"\*", ".*?") for p in tag_format.split(FIELD))
    version = r"(?P<version>\d+(?:\.\d+)*)" + (PRERELEASE if semver else "")
    return re.compile("^%s%s%s\\Z" % (before, version, after))


def parse(tag, tag_format="", game="", semver=False):
    """Return (number strings, pre-release text) of TAG, or None.

    TAG_FORMAT is tried first. Plain tags (1.2, v1.2) always count, and so do
    ones led by GAME (asuna-1.2, asuna_v1.2).
    """
    found = format_regex(tag_format, semver).match(tag) if tag_format else None
    if not found:
        if game:
            tag = re.sub(r"^%s[-_ ]" % re.escape(game), "", tag, flags=re.I)
        found = (SEMVER_RE if semver else PLAIN_RE).match(tag)
    dev = DEV_RE.match(tag) if semver and not found else None
    if dev:
        return dev.group("version").split("."), "-" + dev.group("pre")
    if not found:
        return None
    return found.group("version").split("."), found.groupdict().get("pre") or ""


def version_key(tag, tag_format="", game=""):
    """Numeric sort key (2 < v2.1 < 10); only for tags that parse() accepts."""
    return tuple(int(p) for p in parse(tag, tag_format, game)[0])


def split(tags, tag_format="", game=""):
    """Return (version tags in order, other tags sorted)."""
    good = sorted((t for t in tags if parse(t, tag_format, game)),
                  key=lambda t: version_key(t, tag_format, game))
    return good, sorted(set(tags) - set(good))


def release_tags(game_repo):
    """split() of GAME_REPO's git tags; raise OSError when git cannot list them."""
    proc = subprocess.run(["git", "-C", game_repo, "tag"], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise OSError("git tag failed in %s: %s" % (game_repo, proc.stderr.strip()))
    import devkit_profile  # here, as devkit_profile imports this module

    profile = devkit_profile.load(game_repo)
    return split(proc.stdout.split(), profile.tag_format, profile.name)


def warn_text(unparsed):
    """The line to print for tags that are not versions ("" when none)."""
    return "not version tags (ignored): %s" % ", ".join(unparsed) if unparsed else ""
