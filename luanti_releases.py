"""Luanti releases from a git checkout, and the engine current when a game tag was made.

Dates are committer timestamps of the peeled commits; days are UTC. Every answer
that the checkout cannot prove is unknown, with the reason. Stdlib only.
"""
import os
import re
import subprocess
import time

ENV = "DEVKIT_LUANTI"
DAY = 86400
DEFAULT_WINDOW = 30  # days on each side of a game commit
# Branches that may hold development commits; the newest tip wins.
MAINLINES = ("refs/remotes/origin/master", "refs/remotes/origin/main", "refs/heads/master",
             "refs/heads/main", "HEAD")
# Leave out -rc, -android, dev and other suffixed tags.
STABLE_RE = re.compile(r"^\d+(\.\d+)+$")
TAG_FORMAT = "%00".join(("%(refname:strip=2)", "%(objecttype)", "%(objectname)", "%(committerdate:unix)",
                         "%(*objecttype)", "%(*objectname)", "%(*committerdate:unix)"))


def _git(repo, *args):
    """Return git's stdout; raise OSError when it fails."""
    proc = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, errors="replace", check=False)
    if proc.returncode != 0:
        raise OSError("git %s failed in %s: %s" % (args[0], repo, proc.stderr.strip()))
    return proc.stdout


def day(timestamp):
    return time.strftime("%Y-%m-%d", time.gmtime(timestamp))


def tag_commits(repo):
    """Return {tag: (commit hash, committer timestamp)} for every tag that peels to a commit."""
    found = {}
    for line in _git(repo, "for-each-ref", "--format=" + TAG_FORMAT, "refs/tags").splitlines():
        tag, kind, name, when, peeled_kind, peeled, peeled_when = line.split("\0")
        if kind == "tag":
            kind, name, when = peeled_kind, peeled, peeled_when
        if kind == "tag":  # older git peels a tag of a tag only once
            name, when = _git(repo, "log", "-1", "--format=%H %ct", "refs/tags/%s^{commit}" % tag, "--").split()
            kind = "commit"
        if kind == "commit":
            found[tag] = (name, int(when))
    return found


def commit_times(repo, commits):
    """Return {commit: committer timestamp} for the COMMITS that REPO holds."""
    out = {}
    for commit in commits:
        try:
            out[commit] = int(_git(repo, "log", "-1", "--format=%ct", commit + "^{commit}", "--"))
        except (OSError, ValueError):
            continue
    return out


def check_checkout(path):
    """Raise OSError unless PATH is the top of a git checkout or a bare repo."""
    if not os.path.isdir(path):
        raise OSError("no such directory: %s" % path)
    bare = _git(path, "rev-parse", "--is-bare-repository").strip() == "true"
    top = _git(path, "rev-parse", "--absolute-git-dir" if bare else "--show-toplevel").strip()
    # Refuse a folder that only sits inside some other repo.
    if os.path.realpath(top) != os.path.realpath(path):
        raise OSError("not the top of a git checkout: %s" % path)


class Releases:
    """Stable releases of one checkout; `problem` says why none can be used."""

    def __init__(self, path=None):
        """Read PATH (None: no checkout given); raise OSError when it is not a repo."""
        self.path = os.path.abspath(path) if path else None
        self.items = []  # (timestamp, tag, commit), oldest first
        self.problem = None
        self._mainline = None  # (tip timestamp, ref), found on first use
        if not self.path:
            self.problem = "no Luanti checkout given (--luanti DIR or $%s)" % ENV
            return
        check_checkout(self.path)
        if _git(self.path, "rev-parse", "--is-shallow-repository").strip() == "true":
            self.problem = "the Luanti checkout is shallow; run `git fetch --unshallow --tags`"
            return
        self.items = sorted((when, tag, commit) for tag, (commit, when) in tag_commits(self.path).items()
                            if STABLE_RE.match(tag))
        if not self.items:
            self.problem = "the Luanti checkout has no release tags; run `git fetch --tags`"

    def newest(self):
        """Return "TAG (DAY)" of the newest release, or None."""
        return "%s (%s)" % (self.items[-1][1], day(self.items[-1][0])) if self.items else None

    def match(self, timestamp):
        """Return (releases, reason) for a commit made at TIMESTAMP.

        `releases` holds the latest release on or before it, plus the earlier
        ones of that same day; it is empty when unknown, and `reason` says why.
        """
        if self.problem:
            return [], self.problem
        # A later release may be missing from the checkout.
        if timestamp > self.items[-1][0]:
            return [], "newer than the newest release tag, %s" % self.newest()
        before = [r for r in self.items if r[0] <= timestamp]
        if not before:
            return [], "older than the oldest release tag"
        last = day(before[-1][0])
        return [{"tag": tag, "commit": commit, "timestamp": when, "date": day(when)}
                for when, tag, commit in before if day(when) == last], None


    def mainline(self):
        """Return (tip timestamp, ref) of the newest branch in MAINLINES."""
        if self._mainline is None:
            tips = []
            for ref in MAINLINES:
                try:
                    tips.append((int(_git(self.path, "log", "-1", "--format=%ct", ref, "--")), ref))
                except (OSError, ValueError):
                    continue
            self._mainline = max(tips, key=lambda t: t[0], default=(0, None))
        return self._mainline

    def snapshot(self, timestamp):
        """Return (commit, timestamp) of the last mainline commit at or before TIMESTAMP, or None."""
        tip, ref = self.mainline()
        # A stale branch cannot tell what was current later than its tip.
        if not ref or timestamp > tip:
            return None
        found = _git(self.path, "log", "-1", "--first-parent", "--until=@%d" % timestamp,
                     "--format=%H %ct", ref, "--").split()
        return (found[0], int(found[1])) if found else None

    def candidates(self, timestamp, window):
        """Return the engines within WINDOW days of TIMESTAMP, oldest first.

        Releases have a `tag`. The development commit current at TIMESTAMP has
        tag None; it is left out when a release already names it. `offset_days`
        counts UTC days after (negative: before) TIMESTAMP.
        """
        if self.problem:
            return []
        near = [(when, tag, commit) for when, tag, commit in self.items if abs(when - timestamp) <= window * DAY]
        dev = self.snapshot(timestamp)
        if dev and timestamp - dev[1] <= window * DAY and dev[0] not in {c for _, _, c in self.items}:
            near.append((dev[1], None, dev[0]))
        return [{"tag": tag, "commit": commit, "timestamp": when, "date": day(when),
                 "offset_days": when // DAY - timestamp // DAY}
                for when, tag, commit in sorted(near, key=lambda n: (n[0], n[1] or ""))]


def preference(releases, timestamp, window):
    """Return the engines to try for TIMESTAMP, best first.

    The exact-or-prior releases lead, newest first, even outside the window.
    The other candidates follow, nearest first; on a tie the earlier one wins.
    """
    prior = releases.match(timestamp)[0][::-1]
    near = sorted(releases.candidates(timestamp, window),
                  key=lambda c: (abs(c["timestamp"] - timestamp), c["timestamp"] > timestamp))
    out, seen = [], set()
    for item in prior + near:
        if item["commit"] not in seen:
            seen.add(item["commit"])
            out.append(item)
    return out


def engine_name(item):
    """Short text for a candidate: its tag, or `dev HASH`."""
    return item["tag"] or "dev %s" % item["commit"][:10]


def candidates_cell(items, limit=6):
    """Return the table text of candidates() entries: the LIMIT nearest, in time order."""
    if not items:
        return "none"
    nearest = sorted(items, key=lambda c: abs(c["offset_days"]))[:limit]
    text = ", ".join("%s%s (%+dd)" % (c["tag"] + " " if c["tag"] else "dev ", c["commit"][:10], c["offset_days"])
                     for c in items if c in nearest)
    return text + (" (+%d more)" % (len(items) - limit) if len(items) > limit else "")


def at_release(game_repo, refs, releases):
    """Return {ref: info} for REFS of the game repo GAME_REPO.

    info: commit, date (both None unless REF is a tag), releases, reason.
    """
    try:
        tags, failure = tag_commits(game_repo), None
    except OSError as e:
        tags, failure = {}, str(e)
    out = {}
    for ref in refs:
        commit, when = tags.get(ref, (None, None))
        if when is None:
            found, reason = [], failure or "not a tag"
        else:
            found, reason = releases.match(when)
        out[ref] = {"commit": commit, "date": None if when is None else day(when), "releases": found, "reason": reason}
    return out


def cell(info):
    """Return the table text of an at_release() entry."""
    if not info or not info["releases"]:
        return "unknown"
    return "%s (%s)" % (", ".join(r["tag"] for r in info["releases"]), info["releases"][0]["date"])
