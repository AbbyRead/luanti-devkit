"""devkit remove and devkit update.

Run: python3 tests/test_devkit_installs.py
"""

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import devkit  # noqa: E402
import devkit_installs as di  # noqa: E402
import devkit_release as rel  # noqa: E402
import test_devkit_release as tr  # noqa: E402

SBZ = tr.SBZ
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@x", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}


def sh(cwd, *argv):
    env = dict(os.environ, **GIT_ENV)
    subprocess.run(["git", "-C", cwd] + list(argv), check=True, env=env,
                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


class Repo(unittest.TestCase):
    """A game repo under games/, tagged v1."""

    def setUp(self):
        patch = mock.patch.dict(os.environ, GIT_ENV)
        patch.start()
        self.addCleanup(patch.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.parent = os.path.join(self.tmp.name, "games")
        self.game_repo = os.path.join(self.parent, "skyblock_zero")
        os.makedirs(self.game_repo)
        sh(self.game_repo, "init", "-q")
        with open(os.path.join(self.game_repo, "game.conf"), "w") as f:
            f.write("title = Skyblock: Zero\nname = skyblock_zero\n")
        sh(self.game_repo, "add", ".")
        sh(self.game_repo, "commit", "-q", "-m", "one")
        sh(self.game_repo, "tag", "v1")


for name in (rel.INTO_ENV, "LUANTI_ROOT", "LUANTI_USER_PATH", "MINETEST_USER_PATH"):
    os.environ.pop(name, None)  # the tests must not depend on the caller's setting


class Base(Repo):
    """A game repo, and a separate user folder `self.user`."""

    def setUp(self):
        super().setUp()
        self.user = os.path.join(self.tmp.name, "user")
        os.makedirs(self.user)
        self.use(self.user)

    def use(self, into):
        self.into = into

    def installed(self, ref):
        holder = tr.Temp()
        holder.tmp = self.into
        return holder.install(ref)

    def worktree(self, name):
        """A worktree of v1 in DIR/games, such as an old checkout the user kept."""
        folder = os.path.join(self.into, "games", name)
        sh(self.game_repo, "worktree", "add", "--detach", folder, "v1")
        return folder

    def remove(self, *refs):
        out, err = io.StringIO(), io.StringIO()
        rc = di.remove(self.game_repo, self.into, refs, out=out, err=err)
        return rc, out.getvalue(), err.getvalue()

    def assert_refused(self, text, *kept, ref="v1"):
        rc, out, err = self.remove(ref)
        self.assertEqual((rc, out), (1, ""), err)
        self.assertIn("nothing removed", err)
        self.assertIn(text, err)
        for path in kept:
            self.assertTrue(os.path.lexists(path), path)


class GameOnlyTest(Base):
    def release(self, *argv):
        out, err = io.StringIO(), io.StringIO()

        def no_server(*a, **k):
            self.fail("--game-only must not use a server")

        with mock.patch.object(rel, "find_server", no_server), \
                mock.patch.object(rel.dr, "exec_runner", no_server), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = devkit.main(["--game-repo", self.game_repo, "release", "--into", self.into,
                              "--game-only"] + list(argv))
        return rc, out.getvalue(), err.getvalue()

    def game(self, name="sbz_v1"):
        return os.path.join(self.into, "games", name)

    def conf(self, name="sbz_v1"):
        with open(os.path.join(self.game(name), "game.conf")) as f:
            return f.read()

    def test_installs_a_retitled_game_and_no_world(self):
        rc, out, err = self.release("v1")
        self.assertEqual((rc, err), (0, ""))
        self.assertIn("v1: OK installed %s\n" % self.game(), out)
        self.assertIn("name = sbz_v1\n", self.conf())
        self.assertIn("title = SBZ_v1\n", self.conf())
        self.assertFalse(os.path.lexists(os.path.join(self.game(), ".git")))
        self.assertEqual(os.listdir(self.into), ["games"])  # no worlds/, no staging

    def test_into_from_the_env_var(self):
        with mock.patch.dict(os.environ, {rel.INTO_ENV: self.into}), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(devkit.main(["--game-repo", self.game_repo, "release", "--game-only", "v1"]), 0)
        self.assertTrue(os.path.isdir(self.game()))

    def test_version_is_padded_and_drawn_on_the_icon(self):
        os.makedirs(os.path.join(self.game_repo, "menu"))
        open(os.path.join(self.game_repo, "menu", "icon.png"), "w").close()
        sh(self.game_repo, "add", "menu")
        sh(self.game_repo, "commit", "-q", "-m", "icon")
        sh(self.game_repo, "tag", "3")
        drawn = []
        with mock.patch.object(rel.devkit_icon, "find_magick", lambda: "magick"), \
                mock.patch.object(rel.devkit_icon, "stamp", lambda *a: drawn.append(a)):
            self.assertEqual(self.release("--min-digits", "2", "3")[0], 0)
        self.assertIn("title = SBZ_03\n", self.conf("sbz_03"))
        self.assertEqual([(a[0], a[2]) for a in drawn], [("magick", "3")])

    def test_all_installs_every_tag(self):
        sh(self.game_repo, "tag", "v2")
        self.assertEqual(self.release("--all")[0], 0)
        self.assertEqual(sorted(os.listdir(self.game(""))), ["sbz_v1", "sbz_v2"])

    def test_skips_what_exists(self):
        folder = self.worktree("sbz_v1")
        world = os.path.join(self.into, "worlds", "SBZ_v2")
        os.makedirs(world)
        sh(self.game_repo, "tag", "v2")
        rc, out, _ = self.release("v1", "v2")
        self.assertEqual(rc, 0)
        self.assertIn("v1: skipped, %s exists" % folder, out)
        self.assertIn("v2: skipped, %s exists" % world, out)
        self.assertTrue(os.path.isfile(os.path.join(folder, ".git")))
        self.assertEqual(os.listdir(self.game("")), ["sbz_v1"])

    def test_old_unpadded_worktree_is_left_to_the_user(self):
        sh(self.game_repo, "tag", "3")
        folder = self.worktree("sbz_3")
        with mock.patch.object(rel.devkit_icon, "find_magick", lambda: "magick"):
            _, out, _ = self.release("--min-digits", "2", "3")
        self.assertIn("move or delete it yourself", out)
        self.assertNotIn("devkit remove", out)
        self.assertTrue(os.path.isfile(os.path.join(folder, ".git")))
        self.assertFalse(os.path.exists(self.game("sbz_03")))

    def test_missing_submodules_install_nothing(self):
        with mock.patch.object(rel.devkit_submodules, "populate", lambda *a: ["mods/x"]):
            rc, out, _ = self.release("v1")
        self.assertEqual(rc, 1)
        self.assertIn("v1: FAIL", out)
        self.assertEqual(os.listdir(self.game("")), [])
        self.assertFalse(os.path.exists(os.path.join(self.into, rel.STAGING)))

    def test_each_world_option_is_a_usage_error(self):
        for option in (["--layout", "diagonal"], ["--center", "0,0,0"], ["--browser"], ["--freeze"],
                       ["--light"], ["--mapgen", "v7"], ["--compat", "reused_defs"],
                       ["--compat", ""], ["--timeout", "200"]):
            rc, out, err = self.release(*option + ["v1"])
            self.assertEqual((rc, out), (64, ""), option)
            self.assertIn("drop %s" % option[0], err)
        self.assertEqual(os.listdir(self.into), [])

    def test_compat_env_var_is_ignored(self):
        with mock.patch.dict(os.environ, {rel.devkit_compat.ENV: "no_such_shim"}):
            self.assertEqual(self.release("v1")[0], 0)

    def test_remove_cleans_up(self):
        self.release("v1")
        rc, out, err = self.remove("v1")
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(out, "v1: removed %s\n" % self.game())
        self.assertFalse(os.path.exists(self.game()))


class ReleaseTest(Base):
    def test_removes_install_and_staging_of_one_ref(self):
        install = self.installed("v1")
        other = self.installed("v2")
        stage = os.path.join(self.into, rel.STAGING, "v1")
        os.makedirs(stage)
        rc, out, err = self.remove("v1")
        self.assertEqual((rc, err), (0, ""))
        for path in (stage,) + install:
            self.assertIn("removed %s\n" % path, out)
            self.assertFalse(os.path.exists(path), path)
        self.assertTrue(all(os.path.isdir(p) for p in other))

    def test_nothing_to_remove(self):
        rc, _, err = self.remove("v1")
        self.assertEqual(rc, 1)
        self.assertIn("nothing to remove", err)
        self.assertIn(os.path.join(self.into, "games", "sbz_v1"), err)

    def test_never_removes_a_worktree(self):
        folder = self.worktree("sbz_v1")
        world = os.path.join(self.into, "worlds", "SBZ_v1")
        rel.install_mod(world)
        with open(os.path.join(world, "world.mt"), "w") as f:
            f.write(rel.world_mt("v1", SBZ))
        self.assert_refused("not made by `devkit release v1`", folder, world)

    def test_removes_a_half_left_over_and_both_spellings(self):
        game, world = self.installed("3")
        shutil.rmtree(game)
        padded = self.installed("003")
        self.assertEqual(self.remove("3")[0], 0)
        self.assertFalse(any(os.path.exists(p) for p in (world,) + padded))

    def test_refuses_all_when_one_part_is_foreign(self):
        game, world = self.installed("v1")
        shutil.rmtree(os.path.join(world, "worldmods"))
        self.assert_refused("not made by `devkit release v1`", game, world)

    def test_refuses_a_link(self):
        game, world = self.installed("v1")
        moved = os.path.join(self.tmp.name, "moved")
        os.rename(world, moved)
        os.symlink(moved, world)
        self.assert_refused("not made by", game, world, os.path.join(moved, "world.mt"))

    def test_refuses_a_linked_staging_folder(self):
        install = self.installed("v1")
        stage = os.path.join(self.into, rel.STAGING, "v1")
        os.makedirs(os.path.dirname(stage))
        os.symlink(self.parent, stage)
        self.assert_refused("a link", stage, *install)

    def test_one_refused_ref_does_not_stop_the_next(self):
        install = self.installed("v1")
        rc, out, err = self.remove("9", "v1")
        self.assertEqual(rc, 1)
        self.assertIn("9: FAIL nothing to remove", err)
        self.assertFalse(any(os.path.exists(p) for p in install))


class GameRepoInUserFolderTest(Base):
    """GAME_REPO in DIR/games/."""

    def setUp(self):
        super().setUp()
        self.use(self.tmp.name)  # self.parent is <tmp>/games

    def test_release_copy_is_removed_and_game_repo_kept(self):
        install = self.installed("v1")
        self.assertEqual(self.remove("v1")[0], 0)
        self.assertFalse(any(os.path.exists(p) for p in install))
        self.assertTrue(os.path.isfile(os.path.join(self.game_repo, "game.conf")))

class CliTest(Base):
    def main(self, *argv, env=None):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env or {}), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = devkit.main(["--game-repo", self.game_repo] + list(argv))
        return rc, out.getvalue(), err.getvalue()

    def test_remove_takes_into_from_flag_or_env(self):
        for argv, env in ((["remove", "--into", self.into, "v1"], None),
                          (["remove", "v1"], {rel.INTO_ENV: self.into})):
            install = self.installed("v1")
            self.assertEqual(self.main(*argv, env=env)[0], 0, argv)
            self.assertFalse(any(os.path.exists(p) for p in install))

    def test_luanti_root_names_the_folder_but_a_guess_never_does(self):
        install = self.installed("v1")
        # A folder found through Luanti's own variable is not explicit enough.
        rc, _, err = self.main("remove", "v1", env={"LUANTI_USER_PATH": self.into})
        self.assertEqual(rc, 64, err)
        self.assertTrue(all(os.path.exists(p) for p in install))
        self.assertEqual(self.main("remove", "v1", env={"LUANTI_ROOT": self.into})[0], 0)
        self.assertFalse(any(os.path.exists(p) for p in install))

    def test_update_keeps_other_files_and_refuses_foreign_worlds(self):
        _, world = self.installed("1")
        keep = os.path.join(world, "map.sqlite")
        with open(keep, "w") as f:
            f.write("map")
        stale = os.path.join(world, "worldmods", rel.MOD, "stale.lua")
        open(stale, "w").close()
        os.makedirs(os.path.join(self.into, "worlds", "SBZ_2"))
        rc, out, _ = self.main("update", env={rel.INTO_ENV: self.into})
        self.assertEqual((rc, out), (0, "1: updated\n"))
        self.assertFalse(os.path.exists(stale))
        rc, out, _ = self.main("update", "--into", self.into, "2")
        self.assertEqual(rc, 1)
        self.assertIn("2: FAIL no showcase world", out)
        with open(keep) as f:
            self.assertEqual(f.read(), "map")

    def test_update_finds_old_names(self):
        self.installed("3")
        self.assertEqual(di.update_names(self.into, ["3"], SBZ), ["3"])
        self.assertEqual(di.update_names(self.into, ["4"], SBZ), ["4"])

    def test_usage_errors(self):
        missing = os.path.join(self.into, "no")
        for argv in (["remove"], ["remove", "v1"], ["remove", "bad ref"], ["remove", "--into=", "v1"],
                     ["remove", "--into", missing, "v1"], ["update"], ["update", "--all"],
                     ["update", "--into", self.into]):
            rc, _, err = self.main(*argv)
            self.assertEqual(rc, 64, argv)
            self.assertIn("devkit " + argv[0], err)


if __name__ == "__main__":
    unittest.main()
