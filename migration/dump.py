"""Dump the registries of git refs into the project's dumps folder: `devkit migration dump`.

Each REF runs the headless `dump` suite in a throwaway checkout, so HEAD means
the last commit, not the working tree. The result goes to
<dumps>/registry_<label>.json, where <dumps> is the project's `dumps` folder and
<label> is REF with other characters than letters, digits, `_`, `.` and `-`
replaced by `_`. meta.commit holds the full commit hash and meta.tag the REF
when it names a tag. A failed REF leaves its old dump as it was; the other REFs
still run.

Exit codes: 130 interrupted, else 70 a tool error, else the first of 2
unbootable, 3 missing data, 4 missing deps, 1 suite failed, else 0. 64 usage
error, before any REF runs.
"""

import argparse
import os
import re
import shutil
import sys

import devkit_compat
import devkit_fixture
import devkit_run as dr
import paths

SUITE = "dump"
USAGE = "devkit migration dump [--game-repo DIR] [options] REF..."
# dump.lua accepts no longer label.
LABEL_MAX = 64


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise dr.UsageError(message)


def build_parser():
    ap = _Parser(prog="devkit migration dump", usage=USAGE, description=__doc__,
                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("refs", metavar="REF", nargs="*", help="branch, tag or commit; HEAD included")
    ap.add_argument("--timeout", type=int, default=dr.DEFAULT_TIMEOUT, metavar="SEC",
                    help="server limit per REF, %d..%d s (default %%(default)s)" % (dr.MIN_TIMEOUT, dr.MAX_TIMEOUT))
    ap.add_argument("--compat", metavar="NAMES", help="shims for old releases: %s (default $DEVKIT_COMPAT)"
                    % ", ".join(devkit_compat.available()))
    ap.add_argument("--out", metavar="DIR", help="run logs (default $TMPDIR/devkit_out)")
    ap.add_argument_group("game selection", paths.GAME_REPO_NOTE)
    return ap


def parse_args(argv):
    """Return the validated namespace; raise UsageError."""
    args = build_parser().parse_args(list(argv))
    if not args.refs:
        raise dr.UsageError("missing REF")
    for ref in args.refs:
        if not dr.REF_RE.match(ref):
            raise dr.UsageError("bad ref: %s" % ref)
    if args.compat is not None:
        try:
            args.compat = ",".join(devkit_compat.parse(args.compat))
        except ValueError as e:
            raise dr.UsageError(str(e))
    if not dr.MIN_TIMEOUT <= args.timeout <= dr.MAX_TIMEOUT:
        raise dr.UsageError("--timeout must be %d..%d" % (dr.MIN_TIMEOUT, dr.MAX_TIMEOUT))
    return args


def label_of(ref):
    return re.sub(r"[^A-Za-z0-9_.-]", "_", ref)[:LABEL_MAX]


def resolve(game_repo, refs, git_fn):
    """Return [(ref, label, tag, commit)]; raise UsageError before any run."""
    found, labels = [], {}
    for ref in dict.fromkeys(refs):
        label = label_of(ref)
        if label in labels:
            raise dr.UsageError("%s and %s would both write registry_%s.json" % (labels[label], ref, label))
        labels[label] = ref
        rc, out = git_fn(game_repo, "rev-parse", "--verify", "--quiet", ref + "^{commit}")
        if rc != 0:
            raise dr.UsageError(dr.unknown_ref_text(ref))
        commit = out.strip().splitlines()[-1]
        is_tag = git_fn(game_repo, "rev-parse", "--verify", "--quiet", "refs/tags/" + ref)[0] == 0
        found.append((ref, label, ref if is_tag else "", commit))
    return found


def suite_env(env, label, tag, commit):
    """ENV plus the dump suite's settings; they come last, so they win."""
    lines = [paths.getenv("HEADLESS_CONF", env),
             "devkit_dump_label = " + label,
             "devkit_dump_tag = " + tag,
             "devkit_dump_commit = " + commit]
    return dict(env, DEVKIT_HEADLESS_CONF="\n".join(line for line in lines if line))


def store(source, target):
    """Copy SOURCE to TARGET in one step, so an interrupt leaves no partial dump."""
    os.makedirs(os.path.dirname(target), exist_ok=True)
    partial = target + ".tmp"
    shutil.copyfile(source, partial)
    os.replace(partial, target)


def dump_ref(game_repo, item, out_dir, project, args, env, run_fn):
    """Dump one resolved ref; print its line and return the exit code."""
    ref, label, tag, commit = item
    res = run_fn(game_repo, ref, SUITE, timeout=args.timeout, out_dir=out_dir,
                 env=suite_env(env, label, tag, commit), project=project)
    stem = dr.safe_stem(ref, SUITE)
    name = "registry_%s.json" % label
    source = os.path.join(out_dir, stem + ".files", name)
    if res["outcome"] == "ok" and not os.path.isfile(source):
        res = dict(res, outcome="error", kind="tool", reason="the run left no " + name, exit=dr.EXIT["error"])
    if res["outcome"] == "ok":
        target = os.path.join(project.dumps, name)
        store(source, target)
        print("%s: wrote %s%s" % (ref, target, " (with compat: %s)" % res["compat"] if res.get("compat") else ""))
        return dr.EXIT["ok"]
    print(dr.format_line(ref, SUITE, res))
    if res.get("compat_hint"):
        print(devkit_compat.hint_text(res["compat_hint"], res.get("compat")))
    log = os.path.join(out_dir, stem + ".log.txt")
    if os.path.isfile(log):
        print("log: %s" % log)
    return res["exit"]


def main(argv, game_repo=None, run_fn=dr.run, git_fn=dr.git, env=None, project=None):
    """CLI entry; return the exit code."""
    env = dict(os.environ if env is None else env)
    restore = None
    try:
        args = parse_args(argv)
        if args.compat is not None:
            env[devkit_compat.ENV] = args.compat
        game_repo = os.path.abspath(paths.resolve_game_repo(game_repo))
        items = resolve(game_repo, args.refs, git_fn)
        project = project or paths.load(game_repo=game_repo)
        out_dir = os.path.abspath(args.out or dr.default_out_dir())
        restore = dr.install_handlers()
        dr.sweep_stale(game_repo, git_fn)
        codes = [dump_ref(game_repo, item, out_dir, project, args, env, run_fn) for item in items]
    except SystemExit as e:  # --help
        return e.code
    except dr.UsageError as e:
        print("devkit migration dump: %s\nusage: %s" % (e, USAGE), file=sys.stderr)
        return dr.EXIT["usage"]
    except KeyboardInterrupt:
        print("devkit migration dump: interrupted; temp worktree removed", file=sys.stderr)
        return dr.EXIT["interrupted"]
    finally:
        if restore:
            restore()
    return devkit_fixture.worst(codes)
