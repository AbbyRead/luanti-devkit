"""`--game-repo DIR` anywhere before `--`, and $DEVKIT_GAME_REPO.

Run: python3 tests/test_devkit_game_repo.py
"""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import devkit  # noqa: E402
import paths  # noqa: E402


class GameRepoTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.game_repo = os.path.realpath(tmp.name)
        os.mkdir(os.path.join(self.game_repo, ".git"))
        self.seen = []

    def call(self, argv, env=None, name="run"):
        def command(words, game_repo):
            self.seen.append((words, game_repo, os.environ.get(paths.GAME_REPO_ENV), os.environ.get(paths.ENV)))
            return 0

        with mock.patch.dict(os.environ, env or {}), mock.patch.dict(devkit.COMMANDS, {name: command}), \
                contextlib.redirect_stderr(io.StringIO()) as self.err:
            # Drop the caller's own settings.
            for key in paths.GAME_REPO_ENVS + (paths.ENV,):
                if key not in (env or {}):
                    os.environ.pop(key, None)
            return devkit.main(argv)

    def test_flag_in_both_forms(self):
        for argv in (["--game-repo", self.game_repo, "run", "x"], ["--game-repo=" + self.game_repo, "run", "x"]):
            self.assertEqual(self.call(argv), 0)
            self.assertEqual(self.seen[-1], (["x"], self.game_repo, self.game_repo, None))

    def test_anywhere_for_every_command(self):
        for name in list(devkit.COMMANDS):
            for flag in (["--game-repo", self.game_repo], ["--game-repo=" + self.game_repo]):
                for argv in ([*flag, name, "a", "b"], [name, *flag, "a", "b"],
                             [name, "a", *flag, "b"], [name, "a", "b", *flag]):
                    self.assertEqual(self.call(argv, name=name), 0, argv)
                    self.assertEqual(self.seen[-1], (["a", "b"], self.game_repo, self.game_repo, None), argv)

    def test_words_after_double_dash_are_left_alone(self):
        tail = ["--", "--game-repo", "/x", "--game-repo=", "--game-repo"]
        self.assertEqual(self.call(["run", "a", "--game-repo", self.game_repo] + tail), 0)
        self.assertEqual(self.seen[-1][:2], (["a"] + tail, self.game_repo))

    def test_env(self):
        self.assertEqual(self.call(["run"], {paths.GAME_REPO_ENV: self.game_repo}), 0)
        self.assertEqual(self.seen[-1][1], self.game_repo)

    def test_flag_beats_env_and_drops_foreign_config(self):
        env = {paths.GAME_REPO_ENV: "/nonexistent", paths.ENV: "/elsewhere/devkit_project.json"}
        self.assertEqual(self.call(["--game-repo", self.game_repo, "run"], env), 0)
        self.assertEqual(self.seen[-1][1:], (self.game_repo, self.game_repo, None))

    def test_repeated_or_empty_is_a_usage_error(self):
        flag = ["--game-repo", self.game_repo]
        repeated = (flag + ["run"] + flag, ["run", "--game-repo=" + self.game_repo] + flag,
                    ["run", "--game-repo"] + flag,
                    ["run", "--game-repo", "--game-repo=" + self.game_repo])
        empty = (["run", "--game-repo"], ["run", "--game-repo="], ["run", "--game-repo", ""],
                 ["run", "--game-repo", "--", self.game_repo])
        for cases, text in ((repeated, "given more than once"), (empty, "needs a directory")):
            for argv in cases:
                self.assertEqual(self.call(argv), devkit.devkit_run.EXIT["usage"], argv)
                self.assertIn("devkit: --game-repo " + text + "\nusage: ", self.err.getvalue(), argv)
        self.assertEqual(self.seen, [])

    def test_scan_takes_game_repo_after_the_command(self):
        os.rmdir(os.path.join(self.game_repo, ".git"))
        for argv in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                                      "commit", "-q", "--allow-empty", "-m", "c"], ["tag", "v1"]):
            subprocess.run(["git", "-C", self.game_repo, "-c", "core.hooksPath=/dev/null"] + argv, check=True)
        out = os.path.join(self.game_repo, "out")
        with mock.patch.dict(os.environ), contextlib.redirect_stdout(io.StringIO()) as printed:
            for key in paths.GAME_REPO_ENVS:
                os.environ.pop(key, None)
            self.assertEqual(devkit.main(["scan", "--dry-run", "--out", out, "--game-repo", self.game_repo]), 0)
        self.assertEqual(printed.getvalue(), "grid v1\nreopen v1 (if grid ok)\n")

    def test_old_flag_and_variable_still_work(self):
        for argv, env in ((["--root", self.game_repo, "run"], {}),
                          (["run", "--root=" + self.game_repo], {}),
                          (["run"], {paths.LEGACY_GAME_REPO_ENV: self.game_repo})):
            self.assertEqual(self.call(argv, env), 0, argv)
            self.assertEqual(self.seen[-1][1:3], (self.game_repo, self.game_repo), argv)

    def test_new_variable_beats_old(self):
        env = {paths.GAME_REPO_ENV: self.game_repo, paths.LEGACY_GAME_REPO_ENV: "/nonexistent"}
        self.assertEqual(self.call(["run"], env), 0)
        self.assertEqual(self.seen[-1][1], self.game_repo)

    def test_child_processes_get_both_variables(self):
        with devkit.pinned_game_repo(self.game_repo):
            self.assertEqual([os.environ[name] for name in paths.GAME_REPO_ENVS], [self.game_repo] * 2)

    def test_old_and_new_flag_together_is_a_repeat(self):
        argv = ["--root", self.game_repo, "run", "--game-repo", self.game_repo]
        self.assertEqual(self.call(argv), devkit.devkit_run.EXIT["usage"])
        self.assertIn("given more than once", self.err.getvalue())

    def test_old_get_key_still_prints_the_game_repo(self):
        for key in ("game_repo", "root"):
            out = subprocess.run([sys.executable, paths.__file__, "--get", key, "--root", self.game_repo],
                                 capture_output=True, text=True, check=True).stdout
            self.assertEqual(out.strip(), self.game_repo, key)

    def test_bad_game_repo(self):
        for argv in (["--game-repo"], ["--game-repo=", "run"], ["--game-repo", os.path.join(self.game_repo, "no"), "run"]):
            self.assertEqual(self.call(argv), devkit.devkit_run.EXIT["usage"], argv)
        self.assertEqual(self.seen, [])


if __name__ == "__main__":
    unittest.main()
