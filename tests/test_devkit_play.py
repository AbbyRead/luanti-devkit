"""Run: python3 tests/test_devkit_play.py"""

import contextlib
import io
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
import devkit_play as dp  # noqa: E402
import devkit_profile  # noqa: E402
import devkit_run as dr  # noqa: E402
import migrate  # noqa: E402

GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@x", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}


def sh(cwd, *argv):
    env = dict(os.environ, **GIT_ENV)
    subprocess.run(["git", "-C", cwd] + list(argv), check=True, env=env,
                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


class Base(unittest.TestCase):
    parent_name = "games"

    def setUp(self):
        for k, v in GIT_ENV.items():
            old = os.environ.get(k)
            os.environ[k] = v
            self.addCleanup(lambda k=k, old=old: os.environ.pop(k, None) if old is None else os.environ.__setitem__(k, old))
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.parent = os.path.join(self.tmp.name, self.parent_name)
        self.root = os.path.join(self.parent, "skyblock_zero")
        os.makedirs(self.root)
        sh(self.root, "init", "-q")
        with open(os.path.join(self.root, "game.conf"), "w") as f:
            f.write("title = Skyblock: Zero\nname = skyblock_zero\n")
        sh(self.root, "add", ".")
        sh(self.root, "commit", "-q", "-m", "one")
        sh(self.root, "tag", "v1")
        self.folder = os.path.join(self.parent, "sbz_v1")

    def call(self, fn, *a):
        out, err = io.StringIO(), io.StringIO()
        rc = fn(self.root, *a, out=out, err=err)
        return rc, out.getvalue(), err.getvalue()


class AddTest(Base):
    def test_adds_detached_worktree_and_prints_how_to_open(self):
        rc, out, err = self.call(dp.add, "v1")
        self.assertEqual((rc, err), (0, ""))
        self.assertTrue(os.path.isfile(os.path.join(self.folder, "game.conf")))
        self.assertIn(self.folder, out)
        self.assertIn("Restart Luanti", out)
        self.assertIn("--remove v1", out)
        head = subprocess.run(["git", "-C", self.folder, "symbolic-ref", "-q", "HEAD"],
                              stdout=subprocess.PIPE).returncode
        self.assertNotEqual(head, 0, "HEAD must be detached")

    def test_refuses_existing_folder(self):
        os.makedirs(self.folder)
        rc, out, err = self.call(dp.add, "v1")
        self.assertEqual(rc, 64)
        self.assertIn("already exists", err)
        self.assertEqual(os.listdir(self.folder), [])

    def test_unknown_ref_changes_nothing(self):
        rc, out, err = self.call(dp.add, "nope")
        self.assertEqual(rc, 64)
        self.assertIn("unknown ref: nope (see `git tag` / `git branch -a`)", err)
        self.assertFalse(os.path.exists(os.path.join(self.parent, "sbz_nope")))

    def test_version_is_padded_and_old_folder_blocks(self):
        sh(self.root, "tag", "3")
        old = os.path.join(self.parent, "sbz_3")
        os.makedirs(old)
        rc, _, err = self.call(dp.add, "3")
        self.assertEqual(rc, 64)
        self.assertIn(old, err)
        self.assertFalse(os.path.exists(os.path.join(self.parent, "sbz_003")))
        os.rmdir(old)
        self.assertEqual(self.call(dp.add, "3")[0], 0)
        self.assertTrue(os.path.isdir(os.path.join(self.parent, "sbz_003")))
        self.assertEqual(self.call(dp.remove, "3")[0], 0)

    def test_ref_is_sanitized_in_the_folder_name(self):
        profile = devkit_profile.load(self.root)
        self.assertEqual(dp.folder_name("origin/feat~1", profile), "sbz_origin_feat_1")
        sh(self.root, "branch", "feat/x")
        rc, _, _ = self.call(dp.add, "feat/x")
        self.assertEqual(rc, 0)
        self.assertTrue(os.path.isdir(os.path.join(self.parent, "sbz_feat_x")))

    def test_no_warning_under_games(self):
        _, _, err = self.call(dp.add, "v1")
        self.assertNotIn("not 'games'", err)

    def test_git_failure_is_a_tool_error(self):
        def bad(root, *argv):
            if argv[0] == "rev-parse":
                return 0, "abc\n"
            return 128, "fatal: boom\n"
        rc, _, err = self.call(dp.add, "v1", bad)
        self.assertEqual(rc, 70)
        self.assertIn("boom", err)


class OddParentTest(Base):
    parent_name = "elsewhere"

    def test_warns_but_still_adds(self):
        rc, out, err = self.call(dp.add, "v1")
        self.assertEqual(rc, 0)
        self.assertIn("not 'games'", err)
        self.assertTrue(os.path.isdir(self.folder))


class RemoveTest(Base):
    def test_removes_what_add_made(self):
        self.call(dp.add, "v1")
        rc, out, err = self.call(dp.remove, "v1")
        self.assertEqual((rc, err), (0, ""))
        self.assertFalse(os.path.exists(self.folder))
        listing = subprocess.run(["git", "-C", self.root, "worktree", "list"], stdout=subprocess.PIPE,
                                 universal_newlines=True).stdout
        self.assertNotIn("sbz_v1", listing)

    def test_refuses_local_changes(self):
        self.call(dp.add, "v1")
        with open(os.path.join(self.folder, "game.conf"), "a") as f:
            f.write("x\n")
        rc, _, err = self.call(dp.remove, "v1")
        self.assertEqual(rc, 64)
        self.assertIn("local changes", err)
        self.assertTrue(os.path.isdir(self.folder))

    def test_refuses_untracked_files(self):
        self.call(dp.add, "v1")
        open(os.path.join(self.folder, "new.txt"), "w").close()
        rc, _, err = self.call(dp.remove, "v1")
        self.assertEqual(rc, 64)
        self.assertTrue(os.path.isdir(self.folder))

    def test_refuses_worktree_it_did_not_make(self):
        sh(self.root, "worktree", "add", "--detach", self.folder, "v1")
        rc, _, err = self.call(dp.remove, "v1")
        self.assertEqual(rc, 64)
        self.assertIn("not made by", err)
        self.assertTrue(os.path.isdir(self.folder))

    def test_refuses_plain_folder(self):
        os.makedirs(self.folder)
        rc, _, err = self.call(dp.remove, "v1")
        self.assertEqual(rc, 64)
        self.assertIn("not a worktree of this repo", err)
        self.assertTrue(os.path.isdir(self.folder))

    def test_refuses_missing_folder(self):
        rc, _, err = self.call(dp.remove, "v1")
        self.assertEqual(rc, 64)
        self.assertIn("no such folder", err)

    def test_clean_checkout_survives_add_after_remove(self):
        self.call(dp.add, "v1")
        self.call(dp.remove, "v1")
        rc, _, _ = self.call(dp.add, "v1")
        self.assertEqual(rc, 0)


    def legacy(self, name, ref):
        """A worktree as the old `play` made it."""
        folder = os.path.join(self.parent, name)
        sh(self.root, "worktree", "add", "--detach", folder, "v1")
        with open(os.path.join(dp.admin_dir(folder, dr.git), dp.MARKER), "w") as f:
            f.write(ref + "\n")
        return folder

    def test_removes_the_old_play_folder_name(self):
        folder = self.legacy("sbz_play_v1", "v1")
        rc, _, err = self.call(dp.remove, "v1")
        self.assertEqual((rc, err), (0, ""))
        self.assertFalse(os.path.exists(folder))

    def test_keeps_the_worktree_of_a_ref_named_like_the_old_folder(self):
        folder = self.legacy("sbz_play_v1", "play_v1")
        rc, _, _ = self.call(dp.remove, "v1")
        self.assertEqual(rc, 64)
        self.assertTrue(os.path.isdir(folder))

    def test_names_the_command_for_a_release_copy(self):
        os.makedirs(self.folder)
        with open(os.path.join(self.folder, "game.conf"), "w") as f:
            f.write("name = sbz_v1\ntitle = SBZ_v1\n")
        rc, _, err = self.call(dp.remove, "v1")
        self.assertEqual(rc, 64)
        self.assertIn("devkit release --into %s --remove v1" % self.tmp.name, err)
        self.assertTrue(os.path.isdir(self.folder))


class ProfileTest(unittest.TestCase):
    def load(self, conf):
        with tempfile.TemporaryDirectory() as root:
            with open(os.path.join(root, "game.conf"), "w") as f:
                f.write(conf)
            return devkit_profile.load(root)

    def test_builtin_and_derived_names(self):
        sbz = self.load("name = skyblock_zero\n")
        self.assertEqual((sbz.prefix, sbz.world_prefix), ("sbz_", "SBZ_"))
        other = self.load("name = other\ntitle = Other Game\n")
        self.assertEqual((other.prefix, other.world_prefix, other.title), ("other_", "other_", "Other Game"))
        self.assertEqual(other.skip_files, ())


class CliTest(Base):
    def run_main(self, *argv):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            rc = dp.main(list(argv), root=self.root)
        return rc, err.getvalue()

    def test_usage_errors(self):
        for argv in ([], ["--remove"], ["bad ref"], ["--bogus", "v1"], ["-x"]):
            rc, err = self.run_main(*argv)
            self.assertEqual(rc, 64, argv)
            self.assertIn("usage: devkit play", err)

    def test_front_door_dispatches_play(self):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc = migrate.main(["--root", self.root, "devkit", "play", "v1"])
            self.assertEqual(rc, 0)
            self.assertTrue(os.path.isdir(self.folder))
            rc = migrate.main(["--root", self.root, "devkit", "play", "--remove", "v1"])
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(self.folder))


class InterruptTest(Base):
    """Real SIGINT while adding, with SIGINT inherited as ignored (`cmd &`)."""

    def interrupted_main(self, after_add=None):
        def git_fn(root, *argv):
            res = dr.git(root, *argv)
            if argv[:2] == ("worktree", "add"):
                if after_add:
                    after_add()
                os.kill(os.getpid(), signal.SIGINT)
                time.sleep(2)  # the handler raises before this ends
            return res

        err = io.StringIO()
        old = signal.signal(signal.SIGINT, signal.SIG_IGN)
        try:
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                rc = dp.main(["v1"], root=self.root, git_fn=git_fn)
            self.assertEqual(signal.getsignal(signal.SIGINT), signal.SIG_IGN)
        finally:
            signal.signal(signal.SIGINT, old)
        return rc, err.getvalue()

    def assert_gone_and_retry_works(self, rc, err):
        self.assertEqual(rc, dr.EXIT["interrupted"])
        self.assertIn("not added", err)
        self.assertFalse(os.path.lexists(self.folder))
        self.assertFalse(dp.registered(self.root, self.folder, dr.git))
        self.assertEqual(self.call(dp.add, "v1")[0], 0)

    def test_removes_the_unmarked_worktree(self):
        self.assert_gone_and_retry_works(*self.interrupted_main())

    def test_removes_a_locked_partial_worktree(self):
        def half_made():
            sh(self.root, "worktree", "lock", self.folder)
            os.remove(os.path.join(self.folder, "game.conf"))

        self.assert_gone_and_retry_works(*self.interrupted_main(half_made))


if __name__ == "__main__":
    unittest.main()
