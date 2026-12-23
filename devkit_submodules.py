"""Fill the submodules of a temp checkout from the repo's local clones.

`git worktree add` leaves each submodule as an empty directory. Export the
pinned commits instead of running `git submodule update`: that would fetch over
the network for every run.
"""

import os
import subprocess
import tempfile


def _git(cwd, argv, env=None):
    """Return (status, stdout) of git -C CWD ARGV; stderr is dropped."""
    # A bare module git dir: its core.worktree may name a removed folder.
    if os.path.isfile(os.path.join(cwd, "HEAD")) and os.path.isdir(os.path.join(cwd, "objects")):
        argv = ["--git-dir=.", "--work-tree=."] + argv
    p = subprocess.run(["git", "-C", cwd] + argv, env=env, stdout=subprocess.PIPE,
                       stderr=subprocess.DEVNULL, universal_newlines=True)
    return p.returncode, p.stdout


def gitlinks(repo, commit):
    """Return [(path, sha)] of the submodules recorded in COMMIT."""
    rc, out = _git(repo, ["ls-tree", "-r", "-z", "--full-tree", commit])
    found = []
    for entry in out.split("\0") if rc == 0 else ():
        meta, _, path = entry.partition("\t")
        words = meta.split()
        if words and words[0] == "160000":
            found.append((path, words[2]))
    return found


def _names(repo, commit):
    """Return {path: name} from .gitmodules as of COMMIT."""
    rc, out = _git(repo, ["config", "--blob", commit + ":.gitmodules", "-z",
                          "--get-regexp", r"^submodule\..*\.path$"])
    names = {}
    for entry in out.split("\0") if rc == 0 else ():
        key, _, path = entry.partition("\n")
        if path:
            names[path] = key[len("submodule."):-len(".path")]
    return names


def _find_clone(repo, path, name, sha):
    """Return the git dir of a local clone of submodule PATH holding SHA, or None."""
    candidates = []
    # Without its own .git, git -C would answer for the parent repo.
    if os.path.exists(os.path.join(repo, path, ".git")):
        candidates.append((os.path.join(repo, path), "--git-dir"))
    # Covers submodules that are deinitialized or gone from the current checkout.
    rc, out = _git(repo, ["rev-parse", "--git-common-dir"])
    if rc == 0 and name:
        modules = os.path.join(os.path.abspath(os.path.join(repo, out.strip())), "modules", name)
        if os.path.isdir(modules):
            candidates.append((repo, modules))
    for cwd, git_dir in candidates:
        if git_dir == "--git-dir":
            rc, out = _git(cwd, ["rev-parse", "--git-dir"])
            if rc != 0:
                continue
            git_dir = os.path.abspath(os.path.join(cwd, out.strip()))
        base = ["--git-dir=" + git_dir, "--work-tree=" + git_dir]
        if _git(repo, base + ["cat-file", "-e", sha + "^{commit}"])[0] == 0:
            return git_dir
    return None


def _export(git_dir, sha, dest):
    """Write the tree of SHA into DEST without touching the clone's index."""
    os.makedirs(dest, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=os.path.join(tmp, "index"))
        # core.worktree of a deinitialized module may point nowhere; override it.
        base = ["--git-dir=" + git_dir, "--work-tree=" + dest]
        for argv in (["read-tree", sha], ["checkout-index", "-a", "-f"]):
            if _git(dest, base + argv, env)[0] != 0:
                return False
    return True


def populate(root, commit, game):
    """Fill GAME's submodules for COMMIT of the repo at ROOT.

    Return the sorted paths that could not be filled; empty means complete.
    """
    missing = []
    # (source repo dir or git dir, commit, destination, path prefix)
    todo = [(root, commit, game, "")]
    while todo:
        repo, rev, dest, prefix = todo.pop()
        names = None
        for path, sha in gitlinks(repo, rev):
            names = _names(repo, rev) if names is None else names
            git_dir = _find_clone(repo, path, names.get(path), sha)
            target = os.path.join(dest, path)
            if not git_dir or not _export(git_dir, sha, target):
                missing.append(prefix + path)
                continue
            # Nested submodules: prefer the checked-out clone, else its git dir.
            checkout = os.path.join(repo, path)
            nested = checkout if os.path.exists(os.path.join(checkout, ".git")) else git_dir
            todo.append((nested, sha, target, prefix + path + "/"))
    return sorted(missing)
