#!/usr/bin/env python3
"""Repo revision stamp shared by the report generators.

Markdown reports get one line under the title:

    Repo HEAD: `<40 hex digits>`

JSON reports get the same value under the key `repo_head` (null when unknown).
When git or its metadata is unavailable the line reads `Repo HEAD: unavailable`.
No timestamps and no dirty-tree flag: the stamp depends only on the HEAD commit.

Python 3 stdlib only.
"""

import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import paths  # noqa: E402

DEFAULT_REPO = paths.resolve_game_repo()
HASH_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
UNAVAILABLE = "unavailable"


def _git(repo, *args):
    res = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, errors="replace")
    return res.stdout.strip() if res.returncode == 0 else None


run_git = _git


def read_md(text):
    """Parse the stamp of markdown `text`: (state, value).

    state is "hash" (value = hash), "unavailable", "missing" (no stamp line in
    the first 20 lines) or "malformed" (value = the raw text).
    """
    for ln in text.split("\n")[:20]:
        if not ln.startswith("Repo HEAD:"):
            continue
        raw = ln[len("Repo HEAD:") :].strip()
        if raw == UNAVAILABLE:
            return "unavailable", None
        m = re.match(r"^`([^`]*)`$", raw)
        if m and HASH_RE.match(m.group(1)):
            return "hash", m.group(1)
        return "malformed", raw
    return "missing", None


def read_json(data):
    """Parse the `repo_head` field of a decoded JSON report: (state, value)."""
    if not isinstance(data, dict) or "repo_head" not in data:
        return "missing", None
    val = data["repo_head"]
    if val is None:
        return "unavailable", None
    if isinstance(val, str) and HASH_RE.match(val):
        return "hash", val
    return "malformed", val


def head(repo=None):
    """Return the full HEAD hash of the git repo rooted at `repo`, or None."""
    repo = os.path.realpath(repo or DEFAULT_REPO)
    try:
        top = _git(repo, "rev-parse", "--show-toplevel")
        # Ignore an enclosing repo: the stamp must describe `repo` itself.
        if not top or os.path.realpath(top) != repo:
            return None
        h = _git(repo, "rev-parse", "--verify", "HEAD^{commit}")
    except OSError:
        return None
    return h if h and HASH_RE.match(h) else None


def line(repo=None):
    h = head(repo)
    return "Repo HEAD: `%s`" % h if h else "Repo HEAD: " + UNAVAILABLE


def stamp_md(text, repo=None):
    """Insert the stamp line after the first `# ` title line of markdown `text`."""
    lines = text.split("\n")
    for i, ln in enumerate(lines):
        if ln.startswith("# "):
            nxt = lines[i + 1 : i + 2]
            lines[i + 1 : i + 1] = ["", line(repo)] if nxt == [""] else ["", line(repo), ""]
            return "\n".join(lines)
    return line(repo) + "\n\n" + text
