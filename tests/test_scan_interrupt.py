"""Real signals against `devkit scan`, with a fake server binary.

Run: python3 tests/test_scan_interrupt.py
"""

import contextlib
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
sys.path.insert(0, os.path.join(TOOLS, "headless"))
import devkit_run as dr  # noqa: E402
import world_scan as ws  # noqa: E402

WAIT = 30
# Answers run.sh's --version/--help probes, then logs its pid and hangs.
FAKE_SERVER = """#!/bin/sh
case "$1" in --version|--help) exit 0 ;; esac
echo $$ >>"$FAKE_PIDS"
exec sleep 100
"""


def write(path, text, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    if mode:
        os.chmod(path, mode)


def lines(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().split()
    except OSError:
        return []


def alive(pid):
    try:
        with open("/proc/%s/stat" % pid, encoding="utf-8") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except FileNotFoundError:
        if os.path.isdir("/proc"):
            return False
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


class ScanSignalTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.repo = os.path.join(self.tmp, "repo")
        self.out = os.path.join(self.tmp, "out")
        self.work = os.path.join(self.tmp, "work")
        self.pids = os.path.join(self.tmp, "pids")
        os.makedirs(self.work)
        write(os.path.join(self.repo, "game.conf"), "title = t\n")
        write(os.path.join(self.repo, "mods", "m", "init.lua"), "\n")
        for suite in (ws.SUITE, ws.REOPEN_SUITE):
            write(os.path.join(self.repo, "util_headless", "suites", suite + ".lua"), "-- fake\n")
        fake = os.path.join(self.tmp, "luantiserver")
        write(fake, FAKE_SERVER, 0o755)
        self.env = dict(os.environ, LUANTI_BIN=fake, FAKE_PIDS=self.pids, TMPDIR=self.work,
                        PYTHON=sys.executable, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        for key in ("DEVKIT_GAME_REPO", "DEVKIT_ROOT", "DEVKIT_PROJECT", "DEVKIT_HEADLESS_CONF", "DEVKIT_HEADLESS_PORT"):
            self.env.pop(key, None)
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c")
        self.git("tag", "v1")
        self.addCleanup(self.kill_servers)

    def git(self, *argv):
        return subprocess.run(["git"] + list(argv), cwd=self.repo, env=self.env, check=True,
                              capture_output=True, text=True).stdout

    def kill_servers(self):
        for pid in lines(self.pids):
            if alive(pid):
                os.kill(int(pid), signal.SIGKILL)

    def start(self, sigint):
        p = subprocess.Popen(
            [sys.executable, os.path.join(TOOLS, "devkit.py"), "scan", "--out", self.out,
             "v1", "HEAD"], cwd=self.repo, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, start_new_session=True, preexec_fn=lambda: signal.signal(signal.SIGINT, sigint))
        self.addCleanup(self.reap, p)
        return p

    def reap(self, p):
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
        p.communicate()

    def wait_for(self, path, p):
        end = time.monotonic() + WAIT
        while not lines(path):
            self.assertIsNone(p.poll(), "scan stopped early")
            self.assertLess(time.monotonic(), end, "nothing wrote " + path)
            time.sleep(0.05)

    def assert_interrupted(self, p, mode="grid"):
        out, err = p.communicate(timeout=WAIT)
        self.assertEqual(p.returncode, 130, err)
        # A grid pass with nothing to do reports before the reopen pass starts.
        self.assertEqual(out, "" if mode == "grid" else "grid: done 0, tool errors 0, left 0\n")
        self.assertIn("interrupted; %s: done 0, tool errors 0, left 2" % mode, err)
        self.assertNotIn("Traceback", err)
        for pid in lines(self.pids):
            self.assertFalse(alive(pid), "server %s leaked" % pid)
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)
        self.assertEqual([n for n in os.listdir(self.work) if n.startswith("devkit_run.")], [])
        self.assertEqual(os.listdir(os.path.join(self.out, ws.RECORD_DIRS[mode])),
                         [] if mode == "grid" else ["keep"])

    def check(self, sig, group, sigint=signal.SIG_DFL, times=1):
        p = self.start(sigint)
        self.wait_for(self.pids, p)
        for _ in range(times):
            (os.killpg if group else os.kill)(p.pid, sig)
            time.sleep(0.05)
        self.assert_interrupted(p)
        self.assertEqual(len(lines(self.pids)), 1, "a further ref was started")
        self.assertFalse(os.path.exists(os.path.join(self.out, ws.RECORD_DIRS["reopen"])), "reopen pass started")
        with open(os.path.join(self.out, "HEAD.world_grid.outcome.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["outcome"], "interrupted")

    def test_sigint_to_group(self):
        self.check(signal.SIGINT, True)

    def test_sigint_to_scan_only(self):
        self.check(signal.SIGINT, False)

    def test_sigterm_to_scan_only(self):
        self.check(signal.SIGTERM, False)

    def test_sigterm_to_group(self):
        self.check(signal.SIGTERM, True)

    def test_inherited_ignored_sigint_to_group(self):
        self.check(signal.SIGINT, True, signal.SIG_IGN)

    def test_inherited_ignored_sigint_to_scan_only(self):
        self.check(signal.SIGINT, False, signal.SIG_IGN)

    def test_repeated_sigint(self):
        self.check(signal.SIGINT, True, times=5)

    def test_interrupt_during_checkout(self):
        # A git that stalls inside `worktree add`, leaving the entry locked as a killed add does.
        mark = os.path.join(self.tmp, "adding")
        real = shutil.which("git")
        write(os.path.join(self.tmp, "bin", "git"), """#!/bin/sh
if [ "$3 $4" = "worktree add" ]; then
    "%s" "$@" && "%s" -C "$2" worktree lock "$7" && echo x >"%s"
    exec sleep 20
fi
exec "%s" "$@"
""" % (real, real, mark, real), 0o755)
        self.env["PATH"] = os.path.join(self.tmp, "bin") + os.pathsep + self.env["PATH"]
        p = self.start(signal.SIG_DFL)
        self.wait_for(mark, p)
        os.killpg(p.pid, signal.SIGINT)
        self.assert_interrupted(p)
        self.assertEqual(lines(self.pids), [])

    def test_interrupt_during_ref_check(self):
        # The group signal also kills scan's `git rev-parse`: not a bad ref.
        mark = os.path.join(self.tmp, "checking")
        real = shutil.which("git")
        write(os.path.join(self.tmp, "bin", "git"), """#!/bin/sh
if [ "$3 $4" = "rev-parse --verify" ]; then
    echo x >"%s"
    exec sleep 20
fi
exec "%s" "$@"
""" % (mark, real), 0o755)
        self.env["PATH"] = os.path.join(self.tmp, "bin") + os.pathsep + self.env["PATH"]
        p = self.start(signal.SIG_DFL)
        self.wait_for(mark, p)
        os.killpg(p.pid, signal.SIGINT)
        os.remove(os.path.join(self.tmp, "bin", "git"))  # assert_interrupted runs git
        self.assert_interrupted(p)
        self.assertEqual(lines(self.pids), [])

    def test_reopen(self):
        for tag in ("v1", "HEAD"):
            write(ws.record_path(self.out, tag), json.dumps({"tag": tag, "outcome": "ok", "run_id": "1",
                                                        "rules": ws.run_outcome.RULES, "settle": ws.DEFAULT_SETTLE, "scope": "accessible"}))
            write(os.path.join(self.out, "worlds", tag + "." + ws.SUITE, "world.mt"), "gameid = x\n")
        write(os.path.join(self.out, ws.RECORD_DIRS["reopen"], "keep"), "")
        p = self.start(signal.SIG_DFL)
        self.wait_for(self.pids, p)
        os.killpg(p.pid, signal.SIGINT)
        self.assert_interrupted(p, "reopen")
        self.assertEqual(len(lines(self.pids)), 1, "a further ref was started")


class RunChildTest(unittest.TestCase):
    def test_limit_sends_sigterm_so_the_child_cleans_up(self):
        with tempfile.TemporaryDirectory() as d:
            mark = os.path.join(d, "cleaned")
            cmd = ["sh", "-c", "trap 'echo x >%s; exit 0' TERM; while :; do sleep 0.1; done" % mark]
            with self.assertRaises(subprocess.TimeoutExpired):
                ws.run_child(cmd, d, 1)
            self.assertEqual(lines(mark), ["x"])

    def test_hung_cleanup_is_killed(self):
        with tempfile.TemporaryDirectory() as d:
            cmd = ["sh", "-c", "trap '' TERM; exec sleep 60"]
            started = time.monotonic()
            ws.run_child(cmd, d, 60, stop=lambda: time.monotonic() - started > 0.5, grace=0.5)
            self.assertLess(time.monotonic() - started, 10)


class CleanupTest(unittest.TestCase):
    def test_signal_during_removal_is_held_until_prune(self):
        calls = []

        def git(game_repo, *argv):
            calls.append(argv[1])
            if argv[1] == "remove":
                os.kill(os.getpid(), signal.SIGINT)

        restore = dr.install_handlers()
        try:
            with self.assertRaises(KeyboardInterrupt):
                with dr.deferred_signals():
                    dr.drop_worktree(".", "/nonexistent", "/nonexistent/game", git)
        finally:
            restore()
        self.assertEqual(calls, ["remove", "prune"])

    def test_locked_worktree_is_dropped(self):
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()):
            repo, base = os.path.join(d, "repo"), os.path.join(d, "base")
            os.makedirs(repo)
            os.makedirs(base)
            game = os.path.join(base, "game")
            for argv in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c",
                                          "--allow-empty"], ["worktree", "add", "-q", "--detach", game],
                         ["worktree", "lock", game]):
                self.assertEqual(dr.git(repo, *argv)[0], 0, argv)
            dr.drop_worktree(repo, base, game)
            self.assertEqual(len(dr.git(repo, "worktree", "list")[1].splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
