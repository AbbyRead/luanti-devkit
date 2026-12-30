"""`devkit engine`: fetch, check out and build a Luanti version by tag or commit hash.

    devkit engine [--repo URL]... [--offline] [--refresh] [--no-build]
                  [--rebuild] [--jobs N] [--cmake=ARG]... REF

REF is a tag (5.9.1) or a commit hash (7 to 40 hex digits, or 64); branches are
refused because they move. The one line on stdout is the server binary (with
--no-build, the source folder); everything else goes to stderr. So:

    LUANTI_BIN=$(devkit engine 5.9.1) devkit run HEAD

Repos, tried in order: each --repo, else the whitespace-separated
$DEVKIT_LUANTI_REPO, else the official Luanti repo. A repo is a URL or a path.

$LUANTI_ROOT does not change what is built or where. $LUANTI_BIN, set to the
printed path, wins over a server in $LUANTI_ROOT/bin.

Everything is cached in $DEVKIT_CACHE/engine (default ~/.cache/devkit/engine),
with one source folder and build per commit hash. A cached tag, commit or binary
is used without the network; --refresh asks the repos again where a tag points.
An interrupted build resumes on the next run.

Exit codes: 0 ok, 64 bad usage or unknown REF, 70 unreachable repo or failed
checkout or build, 130 interrupted.
"""

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import devkit_run as dr  # noqa: E402
import paths  # noqa: E402

EXIT = dr.EXIT
USAGE = "devkit engine [--game-repo DIR] [options] REF"
REPO_ENV = "DEVKIT_LUANTI_REPO"
DEFAULT_REPO = "https://github.com/luanti-org/luanti.git"
TAG_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./+-]*\Z")
HEX_RE = re.compile(r"^[0-9a-fA-F]{7,40}\Z|^[0-9a-fA-F]{64}\Z")
FULL_LENGTHS = (40, 64)
# Releases before 5.10 use the old name.
BINARIES = ("luantiserver", "minetestserver")
CMAKE_ARGS = ("-DRUN_IN_PLACE=TRUE", "-DBUILD_SERVER=TRUE", "-DBUILD_CLIENT=FALSE",
              "-DBUILD_UNITTESTS=FALSE", "-DCMAKE_BUILD_TYPE=Release")


class Unresolved(Exception):
    """REF names no commit that could be found."""


class EngineError(Exception):
    """A repo, checkout or build failed."""


def say(text):
    print("devkit engine: %s" % text, file=sys.stderr, flush=True)


def redact(text):
    """Hide credentials held in URLs."""
    return re.sub(r"(://)[^/@\s]+@", r"\1***@", text)


def git(*argv):
    """Return (status, stdout, stderr) of git ARGV; never prompt."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    p = subprocess.run(["git", *argv], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       universal_newlines=True, errors="replace", check=False)
    return p.returncode, p.stdout, p.stderr


def why(stderr):
    """The most telling line of a failed git command."""
    lines = [s.strip() for s in stderr.splitlines() if s.strip()]
    for line in lines:
        if line.startswith(("fatal:", "error:")):
            return redact(line)[:200]
    return redact(lines[-1])[:200] if lines else "git failed"


def repo_list(flags, env):
    """Return the repos to try; raise UsageError for one that git would read as an option."""
    repos = list(flags or []) or env.get(REPO_ENV, "").split() or [DEFAULT_REPO]
    out = []
    for url in repos:
        if not url or url.startswith("-"):
            raise dr.UsageError("bad repo: %r" % url)
        out.append(os.path.abspath(url) if os.path.isdir(url) else url)
    return out


@contextlib.contextmanager
def locked(path):
    """Serialize processes that share the cache."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            say("waiting for another devkit to finish")
            fcntl.flock(f, fcntl.LOCK_EX)
        yield


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_json(path, data):
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=True)
    os.replace(path + ".tmp", path)


class Store:
    """One bare repo holding every fetched commit, shared by all repos and mirrors.

    Fetches are shallow where the server allows it.
    """

    def __init__(self, base):
        self.path = os.path.join(base, "store.git")
        self.records = os.path.join(base, "tags.json")  # {url: {tag: commit}}

    def git(self, *argv):
        return git("--git-dir=" + self.path, *argv)

    def init(self):
        if os.path.isfile(os.path.join(self.path, "HEAD")):
            return
        rc, _, err = git("init", "-q", "--bare", self.path)
        if rc != 0:
            raise EngineError("cannot make %s: %s" % (self.path, why(err)))

    def has(self, commit):
        return self.git("cat-file", "-e", commit + "^{commit}")[0] == 0

    def commit_of(self, name):
        rc, out, _ = self.git("rev-parse", "--verify", "--quiet", name + "^{commit}")
        return out.strip() if rc == 0 else None

    def matching(self, prefix):
        """Return the cached commits whose hash starts with PREFIX."""
        rc, out, _ = self.git("rev-parse", "--disambiguate=" + prefix.lower())
        return [o for o in out.split() if self.git("cat-file", "-t", o)[1].strip() == "commit"] if rc == 0 else []

    def pin(self, commit):
        """Keep COMMIT safe from gc."""
        rc, _, err = self.git("update-ref", "refs/devkit/" + commit, commit)
        if rc != 0:
            raise EngineError("cannot keep %s: %s" % (commit, why(err)))

    def fetch_one(self, url, want):
        """Shallow-fetch one ref or hash; return "" or why it failed."""
        rc, _, err = self.git("fetch", "-q", "--no-tags", "--depth=1", url, want)
        return "" if rc == 0 else why(err)

    def fetch_all(self, url):
        """Fetch the whole history of every branch and tag; return "" or why it failed."""
        say("fetching all branches and tags from %s (may take a while)" % redact(url))
        space = "refs/remotes/" + hashlib.sha256(url.encode()).hexdigest()[:12]
        argv = ["fetch", "-q", "--no-tags", "--update-shallow"]
        # Without this, history behind an earlier shallow fetch stays cut off.
        if self.git("rev-parse", "--is-shallow-repository")[1].strip() == "true":
            argv.append("--unshallow")
        rc, _, err = self.git(*argv, url, "+refs/heads/*:%s/heads/*" % space, "+refs/tags/*:%s/tags/*" % space)
        return "" if rc == 0 else why(err)


def ls_tag(url, tag):
    """Return (commit or tag object, error): where TAG points at URL; (None, "") when absent."""
    ref = "refs/tags/" + tag
    rc, out, err = git("ls-remote", url, ref, ref + "^{}")
    if rc != 0:
        return None, why(err)
    found = dict(reversed(line.split("\t", 1)) for line in out.splitlines() if "\t" in line)
    # The ^{} line is the commit of an annotated tag.
    return found.get(ref + "^{}") or found.get(ref), ""


def resolve_hash(store, commit, repos, offline):
    """Return the full COMMIT once it is in the store."""
    if store.has(commit):
        return commit
    if offline:
        raise Unresolved("commit %s is not cached; run without --offline" % commit)
    reasons, unreachable = [], False
    for url in repos:
        say("fetching commit %s from %s" % (commit[:12], redact(url)))
        store.fetch_one(url, commit)
        if store.has(commit):
            return commit
        # Old or strict servers refuse a bare hash.
        failed = store.fetch_all(url)
        if store.has(commit):
            return commit
        unreachable = unreachable or bool(failed)
        reasons.append("%s: %s" % (redact(url), failed or "no branch or tag holds it"))
    message = "cannot resolve commit %s\n  %s" % (commit, "\n  ".join(reasons))
    raise (EngineError if unreachable else Unresolved)(message)


def one_match(store, prefix):
    found = store.matching(prefix)
    if len(found) > 1:
        raise Unresolved("commit hash %s is ambiguous: %s" % (prefix, ", ".join(c[:12] for c in sorted(found))))
    return found[0] if found else None


def fetch_tag(store, url, tag, target):
    """Put the commit of TAG (at TARGET on URL) in the store; return it or raise."""
    failed = store.fetch_one(url, "refs/tags/" + tag)
    commit = store.commit_of(target)
    if not commit:
        failed = store.fetch_all(url)
        commit = store.commit_of(target)
    if not commit:
        raise EngineError("cannot fetch tag %s from %s: %s" % (tag, redact(url), failed or "not a commit"))
    return commit


def resolve(store, ref, repos, offline=False, refresh=False):
    """Return the commit hash that REF names, fetching what the store lacks."""
    name = ref[len("refs/tags/"):] if ref.startswith("refs/tags/") else ref
    is_hash = name == ref and bool(HEX_RE.match(ref))
    if not TAG_RE.match(name) or ".." in name:
        raise dr.UsageError("bad ref: %s" % ref)
    records = read_json(store.records)

    def cached_tag():
        for url in repos:
            commit = records.get(url, {}).get(name)
            if commit and store.has(commit):
                return commit
        return None

    if is_hash and len(ref) in FULL_LENGTHS:
        commit = resolve_hash(store, ref.lower(), repos, offline)
        store.pin(commit)
        return commit
    if not refresh or offline:
        commit = cached_tag()
        if commit:
            return commit
    if is_hash:
        commit = one_match(store, ref)
        if commit:
            store.pin(commit)
            return commit
    if offline:
        raise Unresolved("%s is not cached; run without --offline" % ref)

    reasons, unreachable = [], []
    for url in repos:
        target, failed = ls_tag(url, name)
        if failed:
            unreachable.append(url)
            reasons.append("%s: %s" % (redact(url), failed))
            continue
        if not target:
            reasons.append("%s: no tag %s" % (redact(url), name))
            # Forget a tag that the repo dropped.
            if records.get(url, {}).pop(name, None):
                write_json(store.records, records)
            continue
        commit = fetch_tag(store, url, name, target)
        store.pin(commit)
        records.setdefault(url, {})[name] = commit
        write_json(store.records, records)
        return commit

    commit = cached_tag()
    if commit and unreachable:
        say("cannot reach %s; using the cached tag %s" % (", ".join(map(redact, unreachable)), name))
        return commit
    # An abbreviated hash cannot be asked for, so search the whole history.
    if is_hash:
        for url in repos:
            failed = store.fetch_all(url)
            if failed:
                unreachable.append(url)
                reasons.append("%s: %s" % (redact(url), failed))
            commit = one_match(store, ref)
            if commit:
                store.pin(commit)
                return commit
    what = "tag or commit" if is_hash else "tag"
    message = "cannot resolve %s %s\n  %s" % (what, ref, "\n  ".join(reasons))
    if not is_hash:
        message += "\n  REF must be a tag or a commit hash of at least 7 digits (branches move)"
    raise (EngineError if unreachable else Unresolved)(message)


def checkout(store, folder, commit):
    """Return FOLDER/src, a worktree of the store at COMMIT; reuse a complete one."""
    src = os.path.join(folder, "src")
    marker = os.path.join(folder, "checked_out")
    if os.path.isfile(marker) and git("-C", src, "rev-parse", "HEAD")[1].strip() == commit:
        return src
    # A half-made or moved checkout cannot be trusted.
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    store.git("worktree", "prune")
    say("checking out %s" % commit[:12])
    rc, _, err = store.git("worktree", "add", "--force", "-q", "--detach", src, commit)
    if rc != 0:
        raise EngineError("cannot check out %s: %s" % (commit, why(err)))
    with open(marker, "w") as f:
        f.write(commit + "\n")
    return src


def version_of(binary):
    """Return the first --version line of BINARY, or None when it does not run."""
    try:
        p = subprocess.run([binary, "--version"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines = p.stdout.decode("utf-8", "replace").splitlines()
    return lines[0].strip() if p.returncode == 0 and lines else None


def built_binary(folder):
    """Return the binary of a finished build that still runs, or None."""
    name = read_json(os.path.join(folder, "engine.json")).get("binary")
    if not name:
        return None
    binary = os.path.join(folder, "src", "bin", name)
    return binary if version_of(binary) else None


def cached_binary(commit, env=None):
    """Return the server already built for COMMIT, or None; never fetch or build.

    A plain build wins over one with extra cmake arguments.
    """
    builds = os.path.join(paths.cache_dir(env=env), "engine", "builds")
    try:
        names = os.listdir(builds)
    except OSError:
        return None
    for name in sorted(n for n in names if n == commit or n.startswith(commit + "-")):
        binary = built_binary(os.path.join(builds, name))
        if binary:
            return binary
    return None


def tail(path, count=15):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return "".join(f.readlines()[-count:]).rstrip()
    except OSError:
        return ""


def build(folder, commit, cmake_args, jobs):
    """Build the server in FOLDER/src; return the binary."""
    cmake = shutil.which("cmake")
    if not cmake:
        raise EngineError("cmake not found; install Luanti's build dependencies")
    src, out = os.path.join(folder, "src"), os.path.join(folder, "build")
    log = os.path.join(folder, "build.log")
    stamp = os.path.join(folder, "engine.json")
    with contextlib.suppress(OSError):
        os.remove(stamp)
    steps = (("configure", [cmake, "-S", src, "-B", out, *CMAKE_ARGS, *cmake_args]),
             ("build", [cmake, "--build", out, "--parallel", str(jobs)]))
    say("building %s, log: %s" % (commit[:12], log))
    with open(log, "w", encoding="utf-8") as f:
        for step, cmd in steps:
            f.write("$ %s\n" % " ".join(cmd))
            f.flush()
            if subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, check=False).returncode != 0:
                # A cache from a failed configure would hide a fixed dependency.
                if step == "configure":
                    with contextlib.suppress(OSError):
                        os.remove(os.path.join(out, "CMakeCache.txt"))
                raise EngineError("cmake %s of %s failed, see %s\n%s" % (step, commit[:12], log, tail(log)))
    for name in BINARIES:
        binary = os.path.join(src, "bin", name)
        version = version_of(binary)
        if version:
            write_json(stamp, {"commit": commit, "binary": name, "version": version, "cmake": list(cmake_args)})
            shutil.rmtree(out, ignore_errors=True)
            say("built %s" % version)
            return binary
    raise EngineError("the build made no server that runs, see %s" % log)


def build_key(commit, cmake_args):
    """The cache folder of a build: the commit hash, plus a suffix for extra cmake args."""
    if not cmake_args:
        return commit
    return "%s-%s" % (commit, hashlib.sha256(json.dumps(list(cmake_args)).encode()).hexdigest()[:8])


def build_parser():
    ap = dr._Parser(prog="devkit engine", usage=USAGE, description=__doc__.strip(),
                    formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ref", metavar="REF", help="tag or commit hash")
    ap.add_argument("--repo", action="append", metavar="URL",
                    help="repo or mirror, repeatable (default $%s)" % REPO_ENV)
    ap.add_argument("--offline", action="store_true", help="use the cache only")
    ap.add_argument("--refresh", action="store_true", help="ask the repos where a cached tag points")
    ap.add_argument("--no-build", action="store_true", help="check out only; print the source folder")
    ap.add_argument("--rebuild", action="store_true", help="build again from a fresh checkout")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 1, metavar="N", help="compile jobs")
    ap.add_argument("--cmake", action="append", default=[], metavar="ARG",
                    help="extra cmake argument, as --cmake=-DNAME=VALUE (repeatable)")
    ap.add_argument_group("game selection", paths.GAME_REPO_NOTE + " This command does not read the game.")
    return ap


def run(args, env):
    repos = repo_list(args.repo, env)
    base = os.path.join(paths.cache_dir(env=env), "engine")
    store = Store(base)
    with locked(os.path.join(base, "store.lock")):
        store.init()
        commit = resolve(store, args.ref, repos, args.offline, args.refresh)
    say("%s is %s" % (args.ref, commit))
    key = build_key(commit, args.cmake)
    folder = os.path.join(base, "builds", key)
    with locked(os.path.join(base, "locks", key)):
        if args.rebuild:
            shutil.rmtree(folder, ignore_errors=True)
        binary = built_binary(folder)
        if binary:
            say("reusing the built server")
        with locked(os.path.join(base, "store.lock")):
            src = checkout(store, folder, commit) if not binary else os.path.join(folder, "src")
        if args.no_build:
            return src
        return binary or build(folder, commit, args.cmake, max(1, args.jobs))


def main(argv, game_repo=None, env=None):
    """CLI entry; return the exit code."""
    env = os.environ if env is None else env
    try:
        args = build_parser().parse_args(list(argv))
        print(run(args, env))
        return EXIT["ok"]
    except SystemExit as e:  # --help
        return e.code
    except dr.UsageError as e:
        print("devkit engine: %s\nusage: %s" % (e, USAGE), file=sys.stderr)
        return EXIT["usage"]
    except Unresolved as e:
        say(e)
        return EXIT["usage"]
    except (EngineError, OSError) as e:
        say(e)
        return EXIT["error"]
    except KeyboardInterrupt:
        say("interrupted; run again to resume")
        return EXIT["interrupted"]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
