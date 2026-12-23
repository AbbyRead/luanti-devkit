#!/usr/bin/env python3
"""Build and verify a legacy-world fixture on any git ref: `devkit fixture`.

    devkit fixture [--root DIR] [--timeout SEC] [--out DIR] [--save] REF

--timeout SEC limits the whole of fixture.sh (10..270, default 250).

Runs headless/fixture.sh on REF in a throwaway worktree (cleanup shared with
`devkit run`). The name list is `fixture_names/<REF>.json` next to the project's
worlds dir; when it is missing, it is made in a temp dir from a fresh `dump`
run of REF plus the committed HEAD dump (so only as current as that file).

The kept world goes to DIR/fixtures/<REF> (default DIR $TMPDIR/devkit_out;
fixture.sh drops worlds above $DEVKIT_FIXTURE_MAX_KB). Nothing is written into
the repo unless --save: then a generated name list goes to fixture_names/ and
the world to the project's worlds dir. A made name list is always copied to
DIR/<REF>.fixture.names.json, the fixture.sh output to DIR/<REF>.fixture.txt.

Exit codes as `devkit run`: 0 ok, 1 a fixture suite failed, 2 setup failed or
unbootable, 3 missing data (no HEAD dump, or no usable names file), 4 missing
deps, 64 usage, 70 tool error (also: server binary unusable, port taken), 130.
fixture.sh reports the last two as its own exits 3 and 70.
"""

import argparse
import contextlib
import glob
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import devkit_run as dr  # noqa: E402
import fixture_names  # noqa: E402
import paths  # noqa: E402

EXIT = dr.EXIT
# Above the shared default: fixture.sh runs two 120 s server steps in this one limit.
DEFAULT_TIMEOUT = 250
DUMP_TIMEOUT = 60
USAGE = "devkit fixture [--root DIR] [--timeout SEC] [--out DIR] [--save] REF"
FIXTURE_SH = os.path.join(HERE, "headless", "fixture.sh")


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise dr.UsageError(message)


def parse_args(argv):
    ap = _Parser(prog="devkit fixture", usage=USAGE, description=__doc__.split("\n")[0])
    ap.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, metavar="SEC", help="fixture.sh limit, %d..%d s (default %%(default)s)" % (dr.MIN_TIMEOUT, dr.MAX_TIMEOUT))
    ap.add_argument("--out", metavar="DIR", help="result directory (default $TMPDIR/devkit_out)")
    ap.add_argument("--save", action="store_true", help="keep the world and made name list in the project")
    ap.add_argument("ref", metavar="REF", nargs="?", help="branch, tag or commit")
    ap.add_argument_group("game selection", paths.ROOT_NOTE)
    args = ap.parse_args(list(argv))
    if not args.ref:
        raise dr.UsageError("missing REF")
    if not dr.REF_RE.match(args.ref):
        raise dr.UsageError("bad ref: %s" % args.ref)
    if not dr.MIN_TIMEOUT <= args.timeout <= dr.MAX_TIMEOUT:
        raise dr.UsageError("--timeout must be %d..%d" % (dr.MIN_TIMEOUT, dr.MAX_TIMEOUT))
    return args


def tag_of(ref):
    """File-safe tag for REF: names file, world dir and fixture.sh TAG."""
    return re.sub(r"[^A-Za-z0-9_.-]", "_", ref)


def make_names(root, ref, tag, project, work, run_fn, **kw):
    """Make <work>/names/<tag>.json from a fresh dump of REF; return (path, failed_result)."""
    def dump(of, sub):
        out = os.path.join(work, sub)
        res = run_fn(root, of, "dump", (), DUMP_TIMEOUT, out, project=project, **kw)
        if res["outcome"] != "ok":
            return None, dict(res, reason="dump of %s: %s" % (of, res["reason"]))
        found = glob.glob(os.path.join(out, dr.safe_stem(of, "dump") + ".files", "registry_*.json"))
        if len(found) != 1:
            return None, {"outcome": "error", "reason": "dump run left %d registry files, need 1" % len(found)}
        return found[0], None

    found, bad = dump(ref, "dump_out")
    if bad:
        return None, bad
    head = os.path.join(project.dumps, "registry_HEAD.json")
    if not os.path.isfile(head):  # no committed dump: make one for this run
        head, bad = dump("HEAD", "head_out")
        if bad:
            return None, bad
    dumps = os.path.join(work, "dumps")
    os.makedirs(dumps)
    shutil.copyfile(found, os.path.join(dumps, "registry_%s.json" % tag))
    names_dir = os.path.join(work, "names")
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            fixture_names.main([tag, "--dumps", dumps, "--head", head, "--root", root, "--out-dir", names_dir])
    except SystemExit as e:
        return None, {"outcome": "error", "reason": "fixture_names failed (exit %s)" % e.code}
    return os.path.join(names_dir, tag + ".json"), None


def run(root, ref, timeout=DEFAULT_TIMEOUT, out_dir=None, save=False, git_fn=dr.git,
        exec_fn=dr.exec_runner, env=None, project=None, run_fn=dr.run):
    """Build and verify the fixture of REF; return a result dict (outcome, reason, exit, ...)."""
    root = os.path.abspath(root)
    project = project or paths.load(root=root)
    rc, _ = git_fn(root, "rev-parse", "--verify", "--quiet", ref + "^{commit}")
    if rc != 0:
        raise dr.UsageError(dr.unknown_ref_text(ref))
    out_dir = os.path.abspath(out_dir or dr.default_out_dir())
    os.makedirs(out_dir, exist_ok=True)
    tag = tag_of(ref)
    stem = tag + ".fixture"
    names_dir = os.path.join(os.path.dirname(project.headless_worlds), "fixture_names")
    names = os.path.join(names_dir, tag + ".json")
    res = {"ref": ref, "outcome": "error", "reason": "", "names": "", "generated": False,
           "world": "", "exit": EXIT["error"]}
    work = tempfile.mkdtemp(prefix="devkit_fixture.")
    base = game = ""
    added = False
    try:
        if not os.path.isfile(names):
            names, bad = make_names(root, ref, tag, project, work, run_fn, git_fn=git_fn,
                                    exec_fn=exec_fn, env=env)
            if bad:
                res.update(outcome=bad["outcome"], reason=bad["reason"])
                return res
            res["generated"] = True
            shutil.copyfile(names, os.path.join(out_dir, stem + ".names.json"))
        res["names"] = names

        base = tempfile.mkdtemp(prefix="devkit_run.")
        dr.mark_owner(base)
        game = os.path.join(base, "game")
        added = True
        rc, out = git_fn(root, "worktree", "add", "--detach", "--force", game, ref)
        if rc != 0:
            res["reason"] = "cannot check out %s: %s" % (ref, (out.strip().splitlines() or ["?"])[-1][:160])
            return res
        worlds = os.path.join(out_dir, "fixtures")
        cmd = [FIXTURE_SH, tag, game] + ([] if save else [worlds])
        run_env = dict(os.environ if env is None else env)
        run_env["TMPDIR"] = base
        run_env["DEVKIT_FIXTURE_NAMES"] = names
        txt = os.path.join(out_dir, stem + ".txt")
        try:
            code = exec_fn(cmd, run_env, root, timeout, txt)
        except subprocess.TimeoutExpired:
            res["reason"] = "fixture.sh exceeded %d s" % timeout
            return res
        text = dr.run_outcome.read_text(txt)
        m = re.search(r"^kept: (.+)$", text, re.M)
        res["world"] = m.group(1).strip() if m else ""
        res["output"] = txt
        if code == 0:
            res.update(outcome="ok", reason="built and verified")
        elif code == 1:
            res.update(outcome="unsupported", reason="a fixture suite failed (see %s)" % txt)
        elif code == EXIT["missing_data"]:
            res.update(outcome="missing_data", reason=_last_line(text))
        elif code == EXIT["error"]:
            res.update(outcome="error", reason=_last_line(text))
        else:
            res.update(outcome="unbootable", reason="setup failed: %s" % _last_line(text))
        if save and res["generated"] and code == 0:
            os.makedirs(names_dir, exist_ok=True)
            shutil.copyfile(names, os.path.join(names_dir, tag + ".json"))
            res["saved_names"] = os.path.join(names_dir, tag + ".json")
        return res
    finally:
        with dr.deferred_signals():  # a second signal must not cut cleanup short
            if added:
                dr.drop_worktree(root, base, game, git_fn)
            elif base:
                shutil.rmtree(base, ignore_errors=True)
            shutil.rmtree(work, ignore_errors=True)
        res["exit"] = EXIT.get(res["outcome"], EXIT["error"])


def _last_line(text):
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return (lines[-1] if lines else "no output")[:160]


def main(argv, root=None, **kw):
    """CLI entry; return the exit code."""
    try:
        args = parse_args(argv)
    except SystemExit as e:  # --help
        return e.code
    except dr.UsageError as e:
        print("devkit fixture: %s\nusage: %s" % (e, USAGE), file=sys.stderr)
        return EXIT["usage"]
    root = paths.resolve_root(root)
    restore = dr.install_handlers()
    try:
        dr.sweep_stale(root)
        res = run(root, args.ref, args.timeout, args.out, args.save, **kw)
    except dr.UsageError as e:
        print("devkit fixture: %s" % e, file=sys.stderr)
        return EXIT["usage"]
    except KeyboardInterrupt:
        print("devkit fixture: interrupted; temp worktree removed", file=sys.stderr)
        return EXIT["interrupted"]
    finally:
        restore()
    print("%s fixture: %s - %s%s" % (args.ref, res["outcome"], res["reason"],
                                      " (verified headless)" if res["outcome"] in ("ok", "unsupported", "missing_data") else ""))
    if res.get("generated"):
        print("names made from a fresh dump of %s%s" % (
            args.ref, "; saved to %s" % res["saved_names"] if res.get("saved_names") else " (not saved; use --save)"))
    if res.get("world"):
        print("world kept: %s" % res["world"])
    if res.get("output"):
        print("fixture.sh output: %s" % res["output"])
    return res["exit"]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
