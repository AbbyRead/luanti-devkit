"""One checked step and the game it looks at, shared by `lint` and `check`."""

import glob
import os
import subprocess
import sys

import paths

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.append(HERE)  # the tools import each other as top-level modules

import dumplib  # noqa: E402

OK, FINDINGS, ERROR = 0, 1, 2


class Step:
    """The result of one step: exit CODE, table STATE and DETAIL, full output."""

    def __init__(self, code, detail="", out="", err="", state=None):
        self.code = code
        self.state = state or ("ok", "FINDINGS", "ERROR")[code]
        self.detail = detail
        self.out = out
        self.err = err


def skipped(why):
    return Step(OK, why, state="skipped")


class Game:
    """The project at GAME_REPO and its dumps, oldest first. Raise DumpError."""

    def __init__(self, game_repo, dumps=None):
        self.game_repo = game_repo
        self.proj = paths.load(game_repo=game_repo)
        # A relative DIR starts from the caller's folder; the tools run in GAME_REPO.
        self.dumps = os.path.abspath(dumps) if dumps else self.proj.dumps
        self.files = []
        # A leftover full/ folder is passed on too, so dumplib can refuse it.
        if any(glob.glob(os.path.join(glob.escape(self.dumps), sub, "registry_*.json")) for sub in (".", "full")):
            ordered, _ = dumplib.label_paths(dumplib.expand_inputs([self.dumps]), game_repo=game_repo)
            self.files = [path for _, path in ordered]

    def run(self, cmd, env=None, cwd=None):
        """Run CMD in CWD (default GAME_REPO); return (rc, stdout, stderr)."""
        env = dict(os.environ if env is None else env, **paths.game_repo_vars(self.game_repo))
        try:
            res = subprocess.run(cmd, cwd=cwd or self.game_repo, env=env, capture_output=True, text=True, errors="replace")
        except OSError as err:
            return 127, "", str(err)
        return res.returncode, res.stdout, res.stderr

    def tool(self, name, *args):
        """Run migration/NAME.py on this game."""
        return self.run([sys.executable, os.path.join(HERE, name + ".py")] + list(args))


def classify(rc, out, err):
    """0 clean, 1 findings, 2 the tool failed (some exit 1 on bad input, with no report)."""
    if rc < 0 or rc >= 2 or "Traceback (most recent call last)" in err or (rc and not out.strip()):
        return ERROR
    return rc


def line(text, prefix):
    return next((x for x in text.splitlines() if x.startswith(prefix)), "")


def judged(result, detail):
    """A Step from a tool's (rc, stdout, stderr); DETAIL(stdout) is its headline."""
    rc, out, err = result
    code = classify(rc, out, err)
    if code == ERROR:
        first = (err.strip() or out.strip() or "exit %d" % rc).splitlines()[0]
        return Step(code, first, out, err)
    return Step(code, detail(out), out, err)
