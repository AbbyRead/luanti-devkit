"""Release tags of a game: every git tag that parses as a version, oldest first.
Also the REF rules shared by the migration tools and `devkit fixture`.

The set is open: no lists or bounds. Tags that are not versions are returned
separately so callers can report them, never drop them silently.
"""
import hashlib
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
COMMIT_PREFIX = "commit:"
# A commit hash, with optional ~N, ^N or ^{type} steps.
HASH_RE = re.compile(r"^(?P<hash>[0-9a-fA-F]{4,64})(?P<steps>(?:[~^][0-9]*|\^\{\w*\})*)\Z")
# What a REF that is not a tag may look like.
REF_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./~^@{}-]*\Z")
# The longest label dump.lua accepts.
LABEL_MAX = 64


class RefError(ValueError):
    pass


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


def _safe(text):
    return re.sub(r"[^A-Za-z0-9_.-]", "_", text)


def file_label(tag):
    """A file-safe name for TAG: TAG itself when it is safe, else with a hash of TAG added.

    The hash keeps a/b, a_b and a+b apart. A tag named HEAD gets one too.
    """
    safe = _safe(tag)
    if safe == tag and len(tag) <= LABEL_MAX and tag.upper() != "HEAD":
        return tag
    digest = hashlib.sha1(tag.encode("utf-8", "surrogateescape")).hexdigest()[:8]
    return "%s-%s" % (safe[:LABEL_MAX - len(digest) - 1], digest)


def _is_tag(git, name):
    # show-ref takes exact names only; rev-parse would accept refs/tags/v1~1.
    return name.upper() != "HEAD" and git("show-ref", "--verify", "--quiet", "refs/tags/" + name)[0] == 0


def _commit(git, rev):
    rc, out = git("rev-parse", "--verify", "--quiet", rev + "^{commit}")
    return out.strip().splitlines()[-1] if rc == 0 and out.strip() else None


def _resolve_hash(git, ref):
    found = HASH_RE.match(ref[len(COMMIT_PREFIX):])
    if not found:
        raise RefError("bad ref: %s (%s takes a hash of 4 or more hex digits)" % (ref, COMMIT_PREFIX))
    # Look up objects only, so that a tag or branch named like the hash cannot win.
    rc, out = git("rev-parse", "--disambiguate=" + found.group("hash"))
    commits = [o for o in out.split() if git("cat-file", "-t", o)[1].strip() == "commit"] if rc == 0 else []
    if len(commits) > 1:
        raise RefError("ambiguous commit hash: %s (%s)" % (ref, ", ".join(c[:12] for c in sorted(commits))))
    commit = _commit(git, commits[0] + found.group("steps")) if commits else None
    if not commit:
        raise RefError("unknown commit: %s" % ref)
    return commit


def resolve_ref(ref, git):
    """Return (what to give git, tag or "", commit, file label) for a REF a user typed.

    REF is a tag or branch as git knows it, an expression such as HEAD~1, or
    commit:HASH. A bare hash is refused. GIT(*args) returns (status, output).
    Raise RefError.
    """
    if ref.startswith(COMMIT_PREFIX):
        commit = _resolve_hash(git, ref)
        typed = ref[len(COMMIT_PREFIX):]
        label = _safe(typed)[:LABEL_MAX]
        if _is_tag(git, typed):
            label = _safe("commit_" + typed)[:LABEL_MAX]
        return commit, "", commit, label
    name = ref[len("refs/tags/"):] if ref.startswith("refs/tags/") else ref
    tag = name if _is_tag(git, name) else ""
    if not tag and not REF_RE.match(ref):
        raise RefError("bad ref: %s" % ref)
    commit = _commit(git, ref)
    if not commit:
        raise RefError("unknown ref: %s (see `git tag` / `git branch -a`)" % ref)
    bare = HASH_RE.match(ref)
    if not tag and bare and not git("rev-parse", "--symbolic-full-name", bare.group("hash"))[1].strip():
        raise RefError("%s is a commit hash; write %s%s" % (ref, COMMIT_PREFIX, ref))
    return ref, tag, commit, file_label(tag) if tag else _safe(ref)[:LABEL_MAX]


def scheme(game_repo):
    """(tag_format, game name) that parse() takes for the game at GAME_REPO."""
    if not game_repo:
        return "", ""
    import devkit_profile  # here, as devkit_profile imports this module

    profile = devkit_profile.load(game_repo)
    return profile.tag_format, profile.name


def release_tags(game_repo):
    """split() of GAME_REPO's git tags; raise OSError when git cannot list them."""
    proc = subprocess.run(["git", "-C", game_repo, "tag"], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise OSError("git tag failed in %s: %s" % (game_repo, proc.stderr.strip()))
    return split(proc.stdout.split(), *scheme(game_repo))


def warn_text(unparsed):
    """The line to print for tags that are not versions ("" when none)."""
    return "not version tags (ignored): %s" % ", ".join(unparsed) if unparsed else ""
