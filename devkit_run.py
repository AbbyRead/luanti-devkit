#!/usr/bin/env python3
"""Run one headless suite on ANY git ref (branch, tag, commit): `devkit run`.

    devkit run [--game-repo DIR] [--timeout SEC] [--out DIR] [--keep-world DIR]
               [--from-world DIR] REF [SUITE] [ARGS...] [-- ARGS...]

REF is checked out as a throwaway `git worktree` (the working tree is never
touched, a dirty tree is fine). Uncommitted changes are not tested; a note says
so when REF is the checked-out commit. Submodules are filled from local clones, without
network access; a missing commit is exit 70. run.sh injects the devkit, dump module and
suites into a fresh world and runs the server under `timeout`. ARGS reach the
suite as `ctx.args` (list of words). SUITE defaults to `boot`. After REF, a word
that starts with `-` is never a suite name: it is a usage error unless it
follows `--`; the `--` itself is not passed. Results are copied to DIR (default
$TMPDIR/devkit_out/<game>, where <game> is the `name` in game.conf, else the
repo's folder name) as `<ref>.<suite>.{result.json,log.txt,console.txt,
run.txt,outcome.json}`; files the suite wrote in the world root (a registry
dump, fixture_manifest.json, ...) go to `<ref>.<suite>.files/`. A rerun first
deletes these outputs of the same REF and SUITE. A suite whose
`-- needs:` header is unmet fails before checkout (exit 64) and names the
command that supplies the input (`devkit suites --all` lists them).
--from-world DIR starts from a copy of a kept world
(see --keep-world) instead of a fresh one; DIR is never changed. Worktree and world are removed afterwards, also on
failure, timeout and Ctrl-C.

Exactly one outcome and exit code per run:
  0  ok            booted, suite passed
  1  unsupported   booted, a devkit helper or the suite failed (kind: devkit,
                   suite, checks)
  2  unbootable    the game itself did not start (kind: setup, hang, crash)
  3  missing_data  booted, injected dump/dependency data unusable
  4  missing_deps  unbootable: the ref has unsatisfied mod dependencies
  64 usage error (bad arguments, unknown REF or SUITE)
  70 error         the tool failed (checkout, runner, runner timeout, run.sh
                   could not launch the server, server could not bind its
                   port; kind: tool, bind); says nothing about the ref
  130 interrupted

outcome.json and the result line name the engine version (the binary's
--version), also for unbootable runs; it is "unknown" when no version was read.

When a failed run's log shows an error that a compat shim handles, a `hint:`
line and `compat_hint` in outcome.json name it. No shim is turned on for you.

Results are "verified headless": they do not show what a player sees.
"""

import argparse
import difflib
import contextlib
import filecmp
import fnmatch
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "headless"))
import devkit_profile  # noqa: E402
import devkit_compat  # noqa: E402
import devkit_submodules  # noqa: E402
import paths  # noqa: E402
import run_outcome  # noqa: E402

EXIT = {
    "ok": 0, "unsupported": 1, "unbootable": 2, "missing_data": 3, "missing_deps": 4,
    "usage": 64, "error": 70, "interrupted": 130,
}
DEFAULT_SUITE = "boot"
DEFAULT_TIMEOUT = 200
MIN_TIMEOUT = 10
MAX_TIMEOUT = 270  # checkout + boot + suite must stay under the 300 s bash limit
RUNNER_SLACK = 25
PROC = "/proc"
REF_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./~^@{}-]*$")
UNKNOWN_REF_HINT = "see `git tag` / `git branch -a`"


def default_out_dir(game_repo=None):
    """Return the default result folder of the game, $TMPDIR/devkit_out/<game>."""
    name = devkit_profile.safe_name(devkit_profile.game_name(paths.resolve_game_repo(game_repo)))
    if not name.strip("."):  # "." and ".." would leave devkit_out
        name = "_"
    return os.path.join(tempfile.gettempdir(), "devkit_out", name)


def unknown_ref_text(ref, takes_all=False):
    """Return the message for a ref that git cannot resolve; TAKES_ALL: the command has --all."""
    hint = "; for every ref, use --all" if takes_all and ref == "all" else ""
    return "unknown ref: %s (%s)%s" % (ref, UNKNOWN_REF_HINT, hint)
SUITE_RE = re.compile(r"^[A-Za-z0-9_]+$")
# run.sh output keys that name a file, with the suffix of its copy.
COPIED = (("result", ".result.json"), ("log", ".log.txt"), ("console", ".console.txt"))
WARNING_RE = re.compile(r"^run\.sh: (warning: .*)$", re.M)
RUN_PATH_RE = re.compile(r"^(%s): (.*)$" % "|".join(k for k, _ in COPIED))
# Per-run outputs: <ref>.<suite><suffix>; `.files/` is a dir.
OUT_SUFFIXES = (".result.json", ".log.txt", ".console.txt", ".run.txt", ".outcome.json", ".files")
DEVKIT_SUITES = os.path.join(HERE, "headless", "devkit_suites")
CONF_KEY = "devkit_selftest_args"
# World-root names that are not suite output: injected inputs, logs, map, and
# engine and mod state. Everything else a suite wrote there is copied to `.files/`.
SKIP_FILES = ("world.mt", "debug.txt", "dump.lua", "node_grid.lua", "adapter.lua", "adapter_base.lua",
              "dump_extra_*.lua", "fixture_names.json", "selftest_*.json", "*.sqlite", "*.sqlite-*",
              "env_meta.txt", "map_meta.txt", "force_loaded.txt", "ipban.txt",
              "luaentities", "playereffects.mt", "*_areastore", "*_data", "areas.dat", "homes",
              "mod_travelnet.data*")
NEEDS_RE = re.compile(r"^needs:\s*(world-file|setting|mod)\s+(\S+)\s*(?:;\s*run:\s*(.+?))?\s*$")
USAGE = ("devkit run [--game-repo DIR] [--timeout SEC] [--out DIR] [--keep-world DIR] [--from-world DIR] "
         "REF [SUITE] [ARGS...] [-- ARGS...]")
SUITES_USAGE = "devkit suites [--game-repo DIR] [--all]"
# Suites a project may carry that only make sense with a mod the game may lack.
# A suite can also declare `-- needs: mod NAME` in its header.
KEEP_WORLD_FILES = ("world.mt", "world_grid_summary.json", "world_grid_nodes.txt", "node_grid_positions.txt")


class UsageError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        prefix = "unrecognized arguments: "
        if message.startswith(prefix):
            message += self.option_hint(message[len(prefix):].split())
        raise UsageError(message)

    def option_hint(self, words):
        """Where to look after unknown options, with a likely spelling."""
        hint = ""
        for word in words:
            if word.startswith("-"):
                close = difflib.get_close_matches(word.partition("=")[0], self._option_string_actions, 1, 0.75)
                if close:
                    hint += "\ndid you mean %s?" % close[0]
        return hint + "\n`%s --help` lists the options." % self.prog


def build_parser():
    ap = _Parser(prog="devkit run", usage=USAGE, description=__doc__.split("\n")[0])
    ap.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, metavar="SEC", help="server limit, %d..%d s (default %%(default)s)" % (MIN_TIMEOUT, MAX_TIMEOUT))
    ap.add_argument("--out", metavar="DIR", help="result directory (default $TMPDIR/devkit_out/<game>)")
    ap.add_argument("--keep-world", metavar="DIR", help="copy the map files of the run to DIR/<ref>.<suite>/")
    ap.add_argument("--from-world", metavar="DIR", help="start from a copy of this kept world")
    ap.add_argument("--compat", metavar="NAMES", help="shims for old releases: %s (default $DEVKIT_COMPAT)" % ", ".join(devkit_compat.available()))
    ap.add_argument("ref", metavar="REF", nargs="?", help="branch, tag or commit")
    ap.add_argument("suite", metavar="SUITE", nargs="?", help="see `devkit suites --all` (default %s)" % DEFAULT_SUITE)
    ap.add_argument("args", metavar="ARGS", nargs=argparse.REMAINDER, help="words for the suite; put any starting with - after --")
    ap.add_argument_group("game selection", paths.GAME_REPO_NOTE)
    ap.add_argument_group("server", paths.SERVER_NOTE)
    return ap


def parse_args(argv):
    """Return the validated namespace; raise UsageError."""
    words = list(argv)
    # Split at `--` here: argparse drops or keeps it depending on its position.
    cut = words.index("--") if "--" in words else len(words)
    args = build_parser().parse_args(words[:cut])
    literal = words[cut + 1:]
    # `--` may also come before REF or SUITE.
    if args.ref is None and literal:
        args.ref = literal.pop(0)
    if args.suite is None and not args.args and literal and not literal[0].startswith("-"):
        args.suite = literal.pop(0)
    if not args.ref:
        raise UsageError("missing REF")
    # argparse reads words like `-1` as SUITE; other dash words land in ARGS.
    stray = list(args.args)
    if args.suite is not None and args.suite.startswith("-"):
        stray.insert(0, args.suite)
        args.suite = None
    after = "REF" if args.suite is None else "SUITE"
    for word in stray:
        if word.startswith("-"):
            raise UsageError("%s after %s: move the option before REF, or put it after `--` "
                             "if it is meant for the suite" % (word, after))
    if args.suite is None:
        args.suite = DEFAULT_SUITE
    if not REF_RE.match(args.ref):
        raise UsageError("bad ref: %s" % args.ref)
    if not SUITE_RE.match(args.suite):
        raise UsageError("bad suite name: %s" % args.suite)
    if args.compat is not None:
        try:
            args.compat = ",".join(devkit_compat.parse(args.compat))
        except ValueError as e:
            raise UsageError(str(e))
    if not MIN_TIMEOUT <= args.timeout <= MAX_TIMEOUT:
        raise UsageError("--timeout must be %d..%d" % (MIN_TIMEOUT, MAX_TIMEOUT))
    if args.from_world and not os.path.isfile(os.path.join(args.from_world, "world.mt")):
        raise UsageError("--from-world: no world.mt in %s" % args.from_world)
    args.args += literal
    for word in args.args:
        if "\n" in word or "\r" in word:
            raise UsageError("suite args must not contain newlines")
    return args


def suite_dirs(project, env=None):
    """Return {suite: dir} for every runnable suite; the project's win over generic ones.

    Dirs in $DEVKIT_SUITES_PATH come before the project's, so the project wins.
    The project's are devkit's games/ suites, then the game's.
    """
    env = os.environ if env is None else env
    # The first dir wins inside the runner, so list the path in reverse here.
    extra = [d for d in env.get("DEVKIT_SUITES_PATH", "").split(":") if d]
    found = {}
    for d in [os.path.join(HERE, "headless", "selftest", "suites"),
              DEVKIT_SUITES] + extra[::-1] + project.layers("headless_suites"):
        if not os.path.isdir(d):
            continue
        for name in os.listdir(d):
            if name.endswith(".lua") and not name.endswith(("_defs.lua", "_data.lua")):
                found[name[:-4]] = d
    return found


def suite_info(path):
    """Return {"summary", "needs"} from the leading comment block of a suite file.

    summary: first sentence of the first paragraph, "Suite NAME:" prefix dropped.
    needs: [(kind, arg, run)] from `-- needs: world-file FILE; run: CMD` and
    `-- needs: setting KEY; run: CMD` lines ({ref} in CMD is the run's ref).
    """
    lines = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for raw in f:
                if not raw.startswith("--"):
                    break
                lines.append(raw[2:].strip())
    except OSError:
        pass
    needs, para, closed = [], [], False
    for text in lines:
        m = NEEDS_RE.match(text)
        if m:
            needs.append((m.group(1), m.group(2), m.group(3) or ""))
        elif not text:
            closed = closed or bool(para)
        elif not closed:
            para.append(text)
    first = " ".join(para)
    first = re.sub(r"^Suite \S+( \([^)]*\))?:\s*", "", first)
    first = re.split(r"(?<=[.?])\s", first, maxsplit=1)[0].rstrip(".").strip()
    if len(first) > 90:
        first = first[:87].rstrip() + "..."
    name = os.path.basename(path)[:-len(".lua")]
    return {"summary": first, "needs": needs}


def game_mods(paths_in_game):
    """Return the mod names among slash-separated game paths (mods/**/NAME/init.lua)."""
    parts = (p.split("/") for p in paths_in_game)
    return {p[-2] for p in parts if len(p) >= 3 and p[0] == "mods" and p[-1] == "init.lua"}


def tree_mods(game_repo):
    """Mod names in the working tree of the game at GAME_REPO."""
    found = []
    for d, _, files in os.walk(os.path.join(game_repo, "mods"), followlinks=True):
        found += [os.path.relpath(os.path.join(d, f), game_repo).replace(os.sep, "/") for f in files if f == "init.lua"]
    return game_mods(found)


def missing_mods(path, mods):
    """Return the mods the suite at PATH needs that are not in MODS."""
    return [arg for kind, arg, _ in suite_info(path)["needs"] if kind == "mod" and arg not in mods]


def need_text(need):
    kind, arg, _ = need
    if kind == "mod":
        return "mod %s in the game" % arg
    if kind == "world-file":
        return "%s in --from-world DIR" % arg
    return "setting %s (DEVKIT_HEADLESS_CONF)" % arg


def check_needs(suite, path, ref, from_world, env):
    """Raise UsageError when the suite's declared inputs are missing."""
    conf = paths.getenv("HEADLESS_CONF", env or {})
    keys = {ln.split("=", 1)[0].strip() for ln in conf.splitlines() if "=" in ln}
    for need in suite_info(path)["needs"]:
        kind, arg, run_cmd = need
        if kind == "mod":  # checked against the ref, see run()
            continue
        if kind == "world-file":
            if from_world and os.path.isfile(os.path.join(from_world, arg)):
                continue
            why = "no %s in %s" % (arg, from_world) if from_world else "no --from-world given"
        else:
            if arg in keys:
                continue
            why = "%s is not set" % arg
        msg = "suite %s needs %s (%s)" % (suite, need_text(need), why)
        if run_cmd:
            msg += "\nsupply it: " + run_cmd.replace("{ref}", ref)
        raise UsageError(msg)


def suites_main(argv, game_repo=None, project=None):
    """`devkit suites`: print each suite, its header line and its needs.

    Without --all, skip suites that read a world file another command writes
    (`-- needs: world-file`) and suites whose mod GAME_REPO lacks.
    """
    if list(argv) in (["-h"], ["--help"]):
        print("usage: %s\n\nList suites, their one-line headers and needed inputs.\n\n"
              "options:\n"
              "  -h, --help  show this help and exit\n"
              "  --all       also list suites that need a prepared world or a missing mod\n\n"
              "game selection:\n%s" % (SUITES_USAGE, textwrap.fill(
                  paths.GAME_REPO_NOTE, 78, initial_indent="  ", subsequent_indent="  ", break_on_hyphens=False)))
        return 0
    if list(argv) not in ([], ["--all"]):
        print("usage: " + SUITES_USAGE, file=sys.stderr)
        return EXIT["usage"]
    show_all = bool(argv)
    project = project or paths.load(game_repo=paths.resolve_game_repo(game_repo))
    found = suite_dirs(project)
    mods = tree_mods(project.game_repo)
    for name in sorted(found):
        path = os.path.join(found[name], name + ".lua")
        info = suite_info(path)
        if not show_all and (missing_mods(path, mods)
                             or any(need[0] == "world-file" for need in info["needs"])):
            continue
        print("%-18s %s" % (name, info["summary"] or "-"))
        for need in info["needs"]:
            print("%-18s   needs: %s" % ("", need_text(need)))
    return 0


def collect_world_files(info, out_dir, stem, from_world=None, game_files=()):
    """Copy the files a suite wrote in the world root to <out_dir>/<stem>.files/.

    Skips SKIP_FILES, GAME_FILES (from the game's profile) and (with from_world) unchanged files
    of the starting world. Returns the sorted names; makes no dir when empty.
    """
    run_dir = info.get("run dir", "")
    world = os.path.join(run_dir, "world") if run_dir else ""
    if not os.path.isdir(world):
        return []
    names = []
    for name in sorted(os.listdir(world)):
        src = os.path.join(world, name)
        if not os.path.isfile(src) or any(fnmatch.fnmatch(name, pat) for pat in SKIP_FILES + tuple(game_files)):
            continue
        old = os.path.join(from_world, name) if from_world else ""
        if old and os.path.isfile(old) and filecmp.cmp(old, src, shallow=False):
            continue
        names.append(name)
    if not names:
        return []
    dest = os.path.join(out_dir, stem + ".files")
    shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(dest)
    for name in names:
        shutil.copyfile(os.path.join(world, name), os.path.join(dest, name))
    return names


def checkout_path(base):
    """The temp checkout in BASE. Under games/, because mods may test their own
    path for /games/<name>/mods/ and Luanti resolves the run's game symlink."""
    return os.path.join(base, "games", "game")


def drop_worktree(game_repo, base, game, git_fn=None):
    """Remove the temp worktree GAME, its base dir and stale worktree records."""
    git_fn = git_fn or git
    # Twice --force: a killed `worktree add` leaves the entry locked.
    git_fn(game_repo, "worktree", "remove", "--force", "--force", game)
    shutil.rmtree(base, ignore_errors=True)
    git_fn(game_repo, "worktree", "prune")


OWNER_FILE = "owner.pid"
STOP_SIGNALS = tuple(getattr(signal, n) for n in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, n))


def mark_owner(base):
    """Record this process as the user of temp dir BASE, for sweep_stale."""
    with open(os.path.join(base, OWNER_FILE), "w") as f:
        f.write("%d\n" % os.getpid())


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def sweep_stale(game_repo, git_fn=None):
    """Remove temp worktrees whose run died without cleaning up (SIGKILL, power
    loss). Only dirs with a dead owner are touched; return the removed paths."""
    git_fn = git_fn or git
    rc, out = git_fn(game_repo, "worktree", "list", "--porcelain")
    removed = []
    if rc:
        return removed
    for line in out.splitlines():
        game = line[len("worktree "):] if line.startswith("worktree ") else ""
        base = os.path.dirname(game)
        if os.path.basename(base) == "games":  # older runs used <base>/game
            base = os.path.dirname(base)
        if os.path.basename(game) != "game" or not os.path.basename(base).startswith("devkit_run."):
            continue
        try:
            with open(os.path.join(base, OWNER_FILE)) as f:
                pid = int(f.read())
        except (OSError, ValueError):
            continue
        if pid > 0 and not _alive(pid):
            drop_worktree(game_repo, base, game, git_fn)
            removed.append(game)
    return removed


def safe_stem(ref, suite):
    return re.sub(r"[^A-Za-z0-9_.-]", "_", ref) + "." + suite


def clear_outputs(out_dir, stem):
    """Delete an earlier run's outputs; match exact names, as refs may hold dots."""
    for suffix in OUT_SUFFIXES:
        path = os.path.join(out_dir, stem + suffix)
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path)
        elif os.path.lexists(path):
            os.remove(path)


def git(game_repo, *argv):
    """Return (status, output) of git -C GAME_REPO ARGV."""
    p = subprocess.run(["git", "-C", game_repo] + list(argv), stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, universal_newlines=True)
    return p.returncode, p.stdout


def has_uncommitted(game_repo, commit, git_fn=git):
    """True if COMMIT is checked out in GAME_REPO and the tree has changes."""
    rc, out = git_fn(game_repo, "rev-parse", "--verify", "--quiet", "HEAD")
    if rc or out.strip() != commit:
        return False
    # Do not refresh the index; count untracked files whatever the config says.
    rc, out = git_fn(game_repo, "--no-optional-locks", "status", "--porcelain", "--untracked-files=normal")
    return rc == 0 and any(not ln.startswith("warning:") for ln in out.splitlines())


def proc_parents():
    """Yield (pid, ppid) from /proc, else from `ps` (macOS)."""
    try:
        names = os.listdir(PROC)
    except OSError:
        try:
            out = subprocess.check_output(["ps", "-A", "-o", "pid=,ppid="], universal_newlines=True)
        except (OSError, subprocess.CalledProcessError):
            return
        for line in out.splitlines():
            words = line.split()
            if len(words) == 2 and all(w.isdigit() for w in words):
                yield int(words[0]), int(words[1])
        return
    for name in names:
        if not name.isdigit():
            continue
        try:
            with open(os.path.join(PROC, name, "stat"), encoding="utf-8") as f:
                yield int(name), int(f.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            continue


def descendants(pid):
    """Return PID and every live descendant; `timeout` puts the server in its own group."""
    kids = {}
    for child, parent in proc_parents():
        kids.setdefault(parent, []).append(child)
    found, todo = [], [pid]
    while todo:
        cur = todo.pop()
        found.append(cur)
        todo.extend(kids.get(cur, []))
    return found


@contextlib.contextmanager
def deferred_signals():
    """Hold the stop signals until the block ends; children started inside inherit the block."""
    old = signal.pthread_sigmask(signal.SIG_BLOCK, STOP_SIGNALS)
    try:
        yield
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, old)  # a held signal is delivered here


def kill_tree(pid):
    """SIGKILL PID and all its descendants, whatever their process group."""
    for victim in descendants(pid):
        try:
            os.kill(victim, signal.SIGKILL)
        except OSError:
            pass


def exec_runner(cmd, env, cwd, timeout, out_path):
    """Run CMD with output to OUT_PATH; kill the whole process tree on timeout or interrupt."""
    with open(out_path, "w", encoding="utf-8") as out:
        p = subprocess.Popen(cmd, env=env, cwd=cwd, stdin=subprocess.DEVNULL, stdout=out,
                             stderr=subprocess.STDOUT, start_new_session=True)
        try:
            return p.wait(timeout=timeout)
        except BaseException:
            with deferred_signals():
                kill_tree(p.pid)
                p.wait()
            raise


def final_outcome(row):
    """Map a run_outcome row to (outcome, kind)."""
    outcome, kind = row["outcome"], row["kind"]
    if outcome == "unsupported" and kind == "missing_data":
        return "missing_data", kind
    if outcome == "unbootable" and kind == "missing_deps":
        return "missing_deps", kind
    if outcome == "error":  # run_outcome: tool or bind failure, exit 70
        return "error", kind
    return outcome, kind


def format_line(ref, suite, res):
    kind = " [%s]" % res["kind"] if res["kind"] and res["kind"] != res["outcome"] else ""
    passed = "suite passed"
    if res.get("nothing_checked"):
        passed = "nothing checked"
    elif res.get("not_checked"):
        passed = "suite passed, but not everything was checked"
    line = "%s %s: %s%s - %s" % (ref, suite, res["outcome"], kind, res["reason"] or passed)
    line += run_outcome.engine_note(res.get("engine"))
    if res.get("compat"):
        line += " (with compat: %s)" % res["compat"]
    if res["outcome"] in ("ok", "unsupported", "missing_data"):
        line += " (verified headless)"
    return line


def collect(info, out_dir, stem):
    """Copy the files of one run that outlive the temp dir; return the list of names."""
    copied = []
    for key, suffix in COPIED:
        src = info.get(key, "")
        if src and os.path.isfile(src):
            shutil.copyfile(src, os.path.join(out_dir, stem + suffix))
            copied.append(stem + suffix)
    return copied


def write_run_txt(src, out_dir, stem, copied):
    """Copy run.sh output, pointing its file lines at the copies; drop uncopied ones."""
    names = {key: stem + suffix for key, suffix in COPIED}
    lines = []
    for line in run_outcome.read_text(src).splitlines():
        m = RUN_PATH_RE.match(line)
        if m:
            key, value = m.groups()
            if names[key] in copied:
                line = "%s: %s" % (key, os.path.join(out_dir, names[key]))
            elif value.startswith("MISSING"):
                line = "%s: MISSING" % key
            else:
                continue
        lines.append(line)
    with open(os.path.join(out_dir, stem + ".run.txt"), "w", encoding="utf-8") as f:
        f.write("".join(ln + "\n" for ln in lines))


def keep_world_files(info, keep_dir, stem):
    """Copy the data files of the run's world to keep_dir/stem; return the dir or empty."""
    run_dir = info.get("run dir", "")
    world = os.path.join(run_dir, "world") if run_dir else ""
    if not os.path.isdir(world):
        return ""
    dest = os.path.join(os.path.abspath(keep_dir), stem)
    os.makedirs(dest, exist_ok=True)
    for name in os.listdir(world):
        if name in KEEP_WORLD_FILES or name.startswith("map.sqlite"):
            shutil.copyfile(os.path.join(world, name), os.path.join(dest, name))
    return dest


def run(game_repo, ref, suite, extra=(), timeout=DEFAULT_TIMEOUT, out_dir=None,
        git_fn=git, exec_fn=exec_runner, env=None, project=None, keep_world=None, from_world=None):
    """Run SUITE on REF; return a result dict with outcome, kind, reason, exit."""
    game_repo = os.path.abspath(game_repo)
    project = project or paths.load(game_repo=game_repo)
    suites = suite_dirs(project, env)
    if suite not in suites:
        raise UsageError("unknown suite: %s (have: %s)" % (suite, ", ".join(sorted(suites))))
    check_needs(suite, os.path.join(suites[suite], suite + ".lua"), ref, from_world,
                os.environ if env is None else env)
    rc, out = git_fn(game_repo, "rev-parse", "--verify", "--quiet", ref + "^{commit}")
    if rc != 0:
        raise UsageError(unknown_ref_text(ref))
    commit = out.strip().splitlines()[-1] if out.strip() else ""
    path = os.path.join(suites[suite], suite + ".lua")
    if any(need[0] == "mod" for need in suite_info(path)["needs"]):
        rc, out = git_fn(game_repo, "ls-tree", "-r", "--name-only", commit or ref)
        missing = missing_mods(path, game_mods(out.splitlines() if rc == 0 else ()))
        if missing:
            raise UsageError("suite %s needs mod %s, which %s does not have" % (suite, ", ".join(missing), ref))

    out_dir = os.path.abspath(out_dir or default_out_dir(game_repo))
    os.makedirs(out_dir, exist_ok=True)
    stem = safe_stem(ref, suite)
    clear_outputs(out_dir, stem)  # before any failure path, so nothing stale survives
    base = tempfile.mkdtemp(prefix="devkit_run.")
    mark_owner(base)
    game = checkout_path(base)
    added = False
    res = {"ref": ref, "suite": suite, "commit": commit, "outcome": "error", "kind": "",
           "reason": "", "engine": "unknown", "files": [], "world_files": [],
           "uncommitted": has_uncommitted(game_repo, commit, git_fn)}
    run_txt = os.path.join(base, "run.txt")

    def read_engine():
        """The engine line run.sh wrote, also when the run did not finish."""
        info = run_outcome.parse_run_output(run_outcome.read_text(run_txt))
        res["engine"] = run_outcome.engine_of(info)

    try:
        added = True  # remove and prune below cope with a half-made worktree
        rc, out = git_fn(game_repo, "worktree", "add", "--detach", "--force", game, ref)
        if rc != 0:
            res["reason"] = "cannot check out %s: %s" % (ref, (out.strip().splitlines() or ["?"])[-1][:160])
            return res
        missing = devkit_submodules.populate(game_repo, commit, game)
        if missing:
            res["reason"] = devkit_submodules.missing_text(game_repo, ref, missing)
            return res

        # run.sh reads one suites dir: merge the generic devkit one in when needed.
        cmd = [os.path.join(HERE, "headless", "run.sh")]
        if suites[suite] == DEVKIT_SUITES:
            merged = os.path.join(base, "suites")
            os.makedirs(merged)
            for d in project.layers("headless_suites"):
                if os.path.isdir(d):
                    shutil.copytree(d, merged, dirs_exist_ok=True)
            shutil.copytree(DEVKIT_SUITES, merged, dirs_exist_ok=True)
            # devkit_probe loads the devkit beside itself.
            shutil.copyfile(os.path.join(HERE, "node_grid.lua"), os.path.join(merged, "node_grid.lua"))
            cmd += ["--suites-dir", merged]
        cmd += [game, os.path.abspath(from_world) if from_world else "-", suite, str(timeout)]

        run_env = dict(os.environ if env is None else env)
        run_env["TMPDIR"] = base  # run.sh leaves its world here; one rmtree removes it
        # run.sh starts in GAME_REPO, so resolve a relative path against the caller's folder.
        if paths.explicit_luanti_root(run_env):
            run_env[paths.LUANTI_ENV] = paths.explicit_luanti_root(run_env)
        if run_env.get(devkit_compat.ENV):
            res["compat"] = run_env[devkit_compat.ENV]
        conf = [c for c in [paths.getenv("HEADLESS_CONF", run_env)] if c]
        if extra:
            conf.append("%s = %s" % (CONF_KEY, " ".join(extra)))
        if conf:
            run_env["DEVKIT_HEADLESS_CONF"] = "\n".join(conf)
        try:
            exec_fn(cmd, run_env, game_repo, timeout + RUNNER_SLACK, run_txt)
        except subprocess.TimeoutExpired:
            read_engine()
            res["reason"] = "runner exceeded %d s" % (timeout + RUNNER_SLACK)
            return res
        text = run_outcome.read_text(run_txt)
        warnings = WARNING_RE.findall(text)
        if warnings:
            res["warnings"] = warnings
        row = run_outcome.classify_run(text)
        res["outcome"], res["kind"] = final_outcome(row)
        res["reason"] = row["reason"]
        res["label"] = row["label"]
        res["engine"] = row["engine"]
        for key in ("not_checked", "nothing_checked"):
            if key in row:
                res[key] = row[key]
        info = run_outcome.parse_run_output(text)
        if res["outcome"] not in ("ok", "error"):
            full = "\n".join(run_outcome.read_text(info.get(k, "")) for k in ("log", "console"))
            hint = devkit_compat.suggest(full, res.get("compat"))
            if hint:
                res["compat_hint"] = hint
        res["files"] = collect(info, out_dir, stem)
        res["world_files"] = collect_world_files(info, out_dir, stem, from_world,
                                                 devkit_profile.load(game_repo).skip_files)
        if keep_world:
            res["world"] = keep_world_files(info, keep_world, stem)
        if os.path.isfile(run_txt):
            write_run_txt(run_txt, out_dir, stem, res["files"])
            res["files"].append(stem + ".run.txt")
        return res
    except KeyboardInterrupt:
        res["outcome"], res["reason"] = "interrupted", "Ctrl-C or SIGTERM"
        read_engine()
        raise
    finally:
        with deferred_signals():  # a second signal must not cut cleanup short
            if added:
                drop_worktree(game_repo, base, game, git_fn)
            else:
                shutil.rmtree(base, ignore_errors=True)
            res["exit"] = EXIT[res["outcome"]]
            try:
                with open(os.path.join(out_dir, stem + ".outcome.json"), "w", encoding="utf-8") as f:
                    json.dump(run_outcome.outcome_doc(res), f, indent=1, sort_keys=True)
            except OSError:
                pass


def _term(signum, frame):
    raise KeyboardInterrupt


def install_handlers(handler=None):
    """Route the stop signals to HANDLER (default _term); return a callable that restores the old ones."""
    # `cmd &` leaves SIGINT ignored, so Python never raises KeyboardInterrupt itself.
    # A closed terminal sends SIGHUP; leave it ignored under nohup.
    hup = getattr(signal, "SIGHUP", None)
    old = {sig: signal.signal(sig, handler or _term) for sig in STOP_SIGNALS
           if not (sig == hup and signal.getsignal(sig) == signal.SIG_IGN)}

    def restore():
        for sig, handler in old.items():
            signal.signal(sig, handler)
    return restore


def main(argv, game_repo=None, **kw):
    """CLI entry; return the exit code."""
    try:
        args = parse_args(argv)
    except SystemExit as e:  # --help
        return e.code
    except UsageError as e:
        print("devkit run: %s\nusage: %s" % (e, USAGE), file=sys.stderr)
        return EXIT["usage"]
    game_repo = paths.resolve_game_repo(game_repo)
    if args.compat is not None:
        os.environ[devkit_compat.ENV] = args.compat
    restore = install_handlers()
    try:
        sweep_stale(game_repo)
        res = run(game_repo, args.ref, args.suite, args.args, args.timeout, args.out,
                  keep_world=args.keep_world, from_world=args.from_world, **kw)
    except UsageError as e:
        print("devkit run: %s" % e, file=sys.stderr)
        return EXIT["usage"]
    except KeyboardInterrupt:
        print("devkit run: interrupted; temp worktree removed", file=sys.stderr)
        return EXIT["interrupted"]
    finally:
        restore()
    print(format_line(args.ref, args.suite, res))
    if res.get("uncommitted"):
        print("note: uncommitted changes were not tested")
    for warning in res.get("warnings", ()):
        print(warning)
    for item in res.get("not_checked") or []:
        print("not checked: %s" % item)
    if res.get("compat_hint"):
        print(devkit_compat.hint_text(res["compat_hint"], res.get("compat")))
    out_dir = os.path.abspath(args.out or default_out_dir(game_repo))
    log = safe_stem(args.ref, args.suite) + ".log.txt"
    if res["outcome"] != "ok" and log in res["files"]:
        print("log: %s" % os.path.join(out_dir, log))
    if res["files"]:
        print("results copied to %s" % out_dir)
    if res["world_files"]:
        print("world files (%s) copied to %s" % (", ".join(res["world_files"]),
                                                  os.path.join(out_dir, safe_stem(args.ref, args.suite) + ".files")))
    return res["exit"]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
