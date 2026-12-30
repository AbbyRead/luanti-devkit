"""Fill the submodules of a temp checkout from local clones.

`git worktree add` leaves each submodule as an empty directory. Export the
pinned commits instead of running `git submodule update`: that would fetch over
the network for every run.

Clones are looked up in the repo first, then in devkit's cache, which
`devkit fetch` fills. The cache keeps one bare repo per submodule URL, so GAME_REPO
is never written and any commit, tag or branch of any game can share it.
"""

import concurrent.futures
import hashlib
import os
import posixpath
import re
import shutil
import subprocess
import tempfile

import paths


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


def _gitmodules(repo, commit):
    """Return {path: (name, url)} from .gitmodules as of COMMIT."""
    rc, out = _git(repo, ["config", "--blob", commit + ":.gitmodules", "-z",
                          "--get-regexp", r"^submodule\..*\.(path|url)$"])
    found = {}
    for entry in out.split("\0") if rc == 0 else ():
        key, _, value = entry.partition("\n")
        name, _, field = key[len("submodule."):].rpartition(".")
        if value:
            found.setdefault(name, {})[field] = value
    return {v["path"]: (name, v.get("url", "")) for name, v in found.items() if "path" in v}


def resolve_url(base, url):
    """Return URL, resolving the ./ and ../ forms against the parent's URL BASE."""
    if not url.startswith(("./", "../")) or not base:
        return url
    head, sep, path = base.partition("://")
    if not sep:
        host, colon, path = base.partition(":")
        # scp form host:path; anything else is a local path.
        if colon and "/" not in host:
            return host + ":" + posixpath.normpath(posixpath.join(path, url))
        return posixpath.normpath(posixpath.join(base, url))
    host, _, path = path.partition("/")
    return "%s://%s/%s" % (head, host, posixpath.normpath(posixpath.join(path, url)).lstrip("/"))


def game_repo_url(game_repo):
    """The URL that GAME_REPO's relative submodule URLs are relative to."""
    rc, out = _git(game_repo, ["config", "--get", "remote.origin.url"])
    return out.strip() if rc == 0 and out.strip() else os.path.abspath(game_repo)


def store_path(url):
    """The cache's bare repo for URL."""
    stem = re.sub(r"[^A-Za-z0-9_.-]", "_", re.split(r"[/:]", url.rstrip("/"))[-1])
    stem = stem[:-4] if stem.endswith(".git") else stem
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
    return os.path.join(paths.cache_dir(), "submodules", "%s-%s.git" % (stem, digest))


def _has_commit(git_dir, sha):
    return _git(git_dir, ["--git-dir=" + git_dir, "cat-file", "-e", sha + "^{commit}"])[0] == 0


def _find_clone(repo, path, name, sha, url=""):
    """Return the git dir of a local or cached clone of submodule PATH holding SHA, or None."""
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
    if url:
        store = store_path(url)
        if os.path.isdir(store) and _has_commit(store, sha):
            return store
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


def _links(repo, rev, base):
    """Yield (path, sha, name, url) of the submodules of REV; BASE is REPO's URL."""
    links = gitlinks(repo, rev)
    modules = _gitmodules(repo, rev) if links else {}
    for path, sha in links:
        name, url = modules.get(path, (None, ""))
        yield path, sha, name, resolve_url(base, url)


def _nested(repo, path, git_dir):
    """Where to read a submodule's own submodules: its checkout, else its git dir."""
    checkout = os.path.join(repo, path)
    return checkout if os.path.exists(os.path.join(checkout, ".git")) else git_dir


def populate(game_repo, commit, game):
    """Fill GAME's submodules for COMMIT of the repo at GAME_REPO.

    Return the sorted paths that could not be filled; empty means complete.
    """
    missing = []
    # (source repo dir or git dir, its URL, commit, destination, path prefix)
    todo = [(game_repo, None, commit, game, "")]
    while todo:
        repo, base, rev, dest, prefix = todo.pop()
        base = game_repo_url(game_repo) if base is None else base
        for path, sha, name, url in _links(repo, rev, base):
            git_dir = _find_clone(repo, path, name, sha, url)
            target = os.path.join(dest, path)
            if not git_dir or not _export(git_dir, sha, target):
                missing.append(prefix + path)
                continue
            todo.append((_nested(repo, path, git_dir), url, sha, target, prefix + path + "/"))
    return sorted(missing)


def missing_text(game_repo, ref, missing):
    """The reason to report when populate() could not fill everything."""
    shown = ", ".join(missing[:5]) + (" (+%d more)" % (len(missing) - 5) if len(missing) > 5 else "")
    return ("%d submodule(s) not available locally: %s; run `devkit fetch --game-repo %s %s` (uses the network)"
            % (len(missing), shown, game_repo, ref))


def changed(game_repo, commit, game):
    """Return the filled submodule paths of GAME that no longer match COMMIT's pins."""
    found = []
    todo = [(game_repo, None, commit, game, "")]
    while todo:
        repo, base, rev, dest, prefix = todo.pop()
        base = game_repo_url(game_repo) if base is None else base
        for path, sha, name, url in _links(repo, rev, base):
            target = os.path.join(dest, path)
            if not os.path.isdir(target) or not os.listdir(target):
                continue
            git_dir = _find_clone(repo, path, name, sha, url)
            # A real checkout is git's own business; without a clone we cannot tell.
            if os.path.exists(os.path.join(target, ".git")) or not git_dir:
                found.append(prefix + path)
                continue
            if _differs(git_dir, sha, target):
                found.append(prefix + path)
            todo.append((_nested(repo, path, git_dir), url, sha, target, prefix + path + "/"))
    return sorted(found)


def _differs(git_dir, sha, folder):
    """True when FOLDER has edited, deleted or extra files compared with SHA."""
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=os.path.join(tmp, "index"))
        base = ["--git-dir=" + git_dir, "--work-tree=" + folder]
        if _git(folder, base + ["read-tree", sha], env)[0] != 0:
            return True
        rc, out = _git(folder, base + ["status", "--porcelain", "--untracked-files=normal",
                                       "--ignore-submodules=all"], env)
    # Column 2 compares the folder with the index; column 1 is HEAD noise here.
    return rc != 0 or any(line[1:2] != " " for line in out.splitlines())


def _fetch_into(url, shas):
    """Make the cache hold SHAS of URL; return (fetched count, error text)."""
    store = store_path(url)
    if not os.path.isdir(store):
        os.makedirs(os.path.dirname(store), exist_ok=True)
        tmp = tempfile.mkdtemp(prefix=".new.", dir=os.path.dirname(store))
        subprocess.run(["git", "init", "-q", "--bare", tmp], check=True)
        try:
            os.rename(tmp, store)
        except OSError:  # another process made it first
            shutil.rmtree(tmp, ignore_errors=True)
    wanted = [s for s in shas if not _has_commit(store, s)]
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    errors = []

    def fetch(*refspecs):
        p = subprocess.run(["git", "--git-dir=" + store, "fetch", "-q", "--no-tags", url] + list(refspecs),
                           env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        if p.returncode != 0:
            errors.append((p.stderr.strip().splitlines() or ["git fetch failed"])[-1][:200])

    if wanted:
        fetch("+refs/heads/*:refs/heads/*", "+refs/tags/*:refs/tags/*")
        # A pin may sit on no branch or tag any more (force-push, rebase).
        for sha in [s for s in wanted if not _has_commit(store, s)]:
            fetch(sha)
    for sha in shas:  # keep pins safe from gc
        if _has_commit(store, sha):
            _git(store, ["--git-dir=" + store, "update-ref", "refs/devkit/" + sha, sha])
    left = [s for s in wanted if not _has_commit(store, s)]
    return len(wanted) - len(left), (errors or ["commit not found at the URL"])[-1] if left else ""


def fetch(game_repo, commits, jobs=8, report=print):
    """Cache every submodule commit that COMMITS of GAME_REPO need and GAME_REPO lacks.

    Return (needed, local, fetched, failures); failures are "url sha: why" lines.
    Nested submodules are found level by level.
    """
    base = game_repo_url(game_repo)
    level = [(game_repo, base, c) for c in commits]
    seen, walked, local, fetched, failures = set(), set(), 0, 0, []
    while level:
        wanted, links = {}, []
        for repo, parent_url, rev in level:
            for path, sha, name, url in _links(repo, rev, parent_url):
                key = (url or path, sha)
                links.append((repo, path, name, sha, url))
                if key in seen:
                    continue
                seen.add(key)
                git_dir = _find_clone(repo, path, name, sha, url)
                if git_dir:
                    local += 1
                elif url:
                    wanted.setdefault(url, []).append(sha)
                else:
                    failures.append("%s %s: no URL in .gitmodules" % (path, sha[:10]))
        if wanted:
            report("fetching %d commit(s) from %d repo(s)..." % (sum(map(len, wanted.values())), len(wanted)))
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
            done = {pool.submit(_fetch_into, url, shas): (url, shas) for url, shas in wanted.items()}
            for job in concurrent.futures.as_completed(done):
                url, shas = done[job]
                count, why = job.result()
                fetched += count
                if why:
                    failures.extend("%s %s: %s" % (url, s[:10], why) for s in shas
                                    if not _has_commit(store_path(url), s))
        level = []
        for repo, path, name, sha, url in links:
            if (url or path, sha) in walked:
                continue
            walked.add((url or path, sha))
            git_dir = _find_clone(repo, path, name, sha, url)
            if git_dir:
                level.append((_nested(repo, path, git_dir), url, sha))
    return len(seen), local, fetched, sorted(failures)
