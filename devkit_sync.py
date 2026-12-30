"""`devkit sync`: bring GAME_REPO's submodules to the commits GAME_REPO records.

Unlike `devkit run`, this changes the checkout and may use the network.
"""

import os
import subprocess
import sys
import textwrap

import paths

USAGE = "devkit sync [--game-repo DIR]"
EXIT_DIRTY = 1
EXIT_USAGE = 64
EXIT_ERROR = 70
STATUS = ["status", "--porcelain", "-z", "--untracked-files=all", "--no-renames"]


class GitError(Exception):
    pass


def _git(cwd, *argv):
    p = subprocess.run(["git", "-C", cwd] + list(argv), stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, universal_newlines=True)
    if p.returncode != 0:
        raise GitError("git %s failed in %s: %s" % (argv[0], cwd, p.stderr.strip()))
    return p.stdout


def _records(cwd, *argv):
    return [r for r in _git(cwd, *argv).split("\0") if r]


def submodules(repo, prefix=""):
    """Yield (path from GAME_REPO, directory) of each gitlink, parents first."""
    seen = set()
    for record in _records(repo, "ls-files", "-s", "-z"):
        meta, _, path = record.partition("\t")
        if not meta.startswith("160000 ") or path in seen:
            continue
        seen.add(path)
        full = os.path.join(repo, path)
        yield prefix + path, full
        if os.path.exists(os.path.join(full, ".git")):
            yield from submodules(full, prefix + path + "/")


def _from_modules(path, modules):
    """Return True if PATH is checked out from one of the MODULES git dirs."""
    link = os.path.join(path, ".git")
    if not os.path.isfile(link):
        return False
    with open(link, errors="replace") as f:
        target = f.read().partition("gitdir:")[2].strip()
    return os.path.realpath(os.path.join(path, target)).startswith(modules + os.sep)


def _clean_leftover(path, modules):
    return _from_modules(path, modules) and not _records(path, *STATUS)


def dirty(game_repo, modules):
    """Return [(submodule path, [status lines])] of local changes."""
    found = []
    for name, path in submodules(game_repo):
        if not os.path.exists(os.path.join(path, ".git")):
            # `submodule update` can overwrite files here when it reconnects a clone.
            if os.path.isdir(path) and os.listdir(path):
                found.append((name, ["files in a folder that is not checked out"]))
            continue
        # Nested submodules are checked on their own; only staged gitlinks count here.
        lines = [line for line in _records(path, *STATUS, "--ignore-submodules=all")
                 # A removed nested submodule stays behind as an untracked folder.
                 if not (line.startswith("?? ")
                         and _clean_leftover(os.path.join(path, line[3:]), modules))]
        listed = {line[3:] for line in lines}
        lines += ["staged " + p for p in _records(
            path, "diff", "--cached", "--name-only", "-z", "--ignore-submodules=none")
            if p not in listed]
        if lines:
            found.append((name, lines))
    return found


def leftovers(game_repo, modules):
    """Return the folders that are still checked out but no longer submodules."""
    active = {path for _, path in submodules(game_repo)}
    found = []
    for path, dirs, _ in os.walk(game_repo):
        dirs[:] = sorted(d for d in dirs if d != ".git")
        # Git unsets core.worktree on removal, so go by the folder's .git file.
        if path != game_repo and path not in active and _from_modules(path, modules):
            found.append(os.path.relpath(path, game_repo))
            dirs[:] = []
    return found


def main(argv, game_repo):
    if argv in (["-h"], ["--help"]):
        print("usage: %s\n\n%s\n\noptions:\n  -h, --help  show this help and exit\n\ngame selection:\n%s"
              % (USAGE, __doc__.strip(), textwrap.fill(
                  paths.GAME_REPO_NOTE, 78, initial_indent="  ", subsequent_indent="  ", break_on_hyphens=False)))
        return 0
    if argv:
        print("usage: " + USAGE, file=sys.stderr)
        return EXIT_USAGE
    game_repo = os.path.realpath(game_repo)
    if not os.path.exists(os.path.join(game_repo, ".git")):
        print("devkit: GAME_REPO is not a git repo: %s" % game_repo, file=sys.stderr)
        return EXIT_USAGE
    print("devkit sync: %s" % game_repo, flush=True)
    try:
        git_dir = os.path.join(game_repo, _git(game_repo, "rev-parse", "--git-dir").strip())
        modules = os.path.join(os.path.realpath(git_dir), "modules")
        changed = dirty(game_repo, modules)
        if changed:
            print("devkit sync: submodules have local changes; nothing was changed:",
                  file=sys.stderr)
            for name, lines in changed:
                print("  %s" % name, file=sys.stderr)
                for line in lines:
                    print("    %s" % line, file=sys.stderr)
            return EXIT_DIRTY
        for argv in (["sync", "--recursive"], ["update", "--init", "--recursive"]):
            # Let git's progress, prompts and errors reach the terminal.
            if subprocess.run(["git", "-C", game_repo, "submodule"] + argv).returncode != 0:
                print("devkit sync: git submodule %s failed" % argv[0], file=sys.stderr)
                return EXIT_ERROR
        for path in leftovers(game_repo, modules):
            print("devkit sync: leftover folder, not a submodule here (kept): %s" % path)
    except (GitError, OSError) as e:
        print("devkit sync: %s" % e, file=sys.stderr)
        return EXIT_ERROR
    print("devkit sync: done")
    return 0
