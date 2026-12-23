"""devkit remove and devkit update.

Run: python3 tests/test_devkit_installs.py
"""

import contextlib
import io
import os
import shutil
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import devkit  # noqa: E402
import devkit_installs as di  # noqa: E402
import devkit_play as dp  # noqa: E402
import devkit_release as rel  # noqa: E402
import devkit_run as dr  # noqa: E402
import test_devkit_play as tp  # noqa: E402
import test_devkit_release as tr  # noqa: E402

SBZ = tr.SBZ


class Base(tp.Base):
    """A game repo under games/, and a separate user folder `self.user`."""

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

    def add(self, ref="v1"):
        self.assertEqual(self.call(dp.add, ref)[0], 0)
        return os.path.join(self.parent, "sbz_" + ref)

    def worktree(self, name, marker):
        """A worktree marked as `play` marks it for ref MARKER."""
        folder = os.path.join(self.parent, name)
        tp.sh(self.root, "worktree", "add", "--detach", folder, "v1")
        if marker:
            with open(os.path.join(dp.admin_dir(folder, dr.git), dp.MARKER), "w") as f:
                f.write(marker + "\n")
        return folder

    def remove(self, *refs, into=True):
        out, err = io.StringIO(), io.StringIO()
        rc = di.remove(self.root, self.into if into else None, refs, out=out, err=err)
        return rc, out.getvalue(), err.getvalue()

    def assert_refused(self, text, *kept, ref="v1"):
        rc, out, err = self.remove(ref)
        self.assertEqual((rc, out), (1, ""), err)
        self.assertIn("nothing removed", err)
        self.assertIn(text, err)
        for path in kept:
            self.assertTrue(os.path.lexists(path), path)


class WorktreeTest(Base):
    def test_removes_what_play_made_and_says_so(self):
        folder = self.add()
        rc, out, err = self.remove("v1", into=False)
        self.assertEqual((rc, err), (0, ""))
        self.assertIn("v1: removed %s\n" % folder, out)
        self.assertIn("release installs were not checked", out)
        self.assertFalse(os.path.exists(folder))
        self.assertFalse(dp.registered(self.root, folder, dr.git))
        self.add()

    def test_version_ref(self):
        tp.sh(self.root, "tag", "3")
        self.call(dp.add, "3")
        self.assertEqual(self.remove("3")[0], 0)
        self.assertFalse(os.path.exists(os.path.join(self.parent, "sbz_003")))

    def test_refuses_local_changes_and_keeps_the_release_install(self):
        folder, install = self.add(), self.installed("v1")
        with open(os.path.join(folder, "game.conf"), "a") as f:
            f.write("x\n")
        self.assert_refused("local changes", folder, *install)

    def test_refuses_untracked_files(self):
        folder = self.add()
        open(os.path.join(folder, "new.txt"), "w").close()
        self.assert_refused("local changes", folder)

    def test_status_overrides_config_that_hides_files(self):
        self.add()
        seen = []

        def git_fn(root, *argv):
            seen.append(argv)
            return dr.git(root, *argv)

        di.remove(self.root, self.into, ["v1"], git_fn, io.StringIO(), io.StringIO())
        status = [argv for argv in seen if argv[0] == "status"]
        self.assertIn("--untracked-files=normal", status[0])

    def test_refuses_locked_worktree(self):
        folder, install = self.add(), self.installed("v1")
        tp.sh(self.root, "worktree", "lock", folder)
        self.assert_refused("locked", folder, *install)

    def test_refuses_submodules(self):
        folder, install = self.add(), self.installed("v1")
        os.makedirs(os.path.join(dp.admin_dir(folder, dr.git), "modules"))
        self.assert_refused("has submodules", folder, *install)

    def test_finds_a_populated_gitlink(self):
        folder = self.add()
        sub = os.path.join(folder, "sub")
        os.makedirs(sub)
        tp.sh(sub, "init", "-q")
        tp.sh(sub, "commit", "-q", "--allow-empty", "-m", "s")
        tp.sh(folder, "add", "sub")
        self.assertTrue(di.has_submodules(folder, dp.admin_dir(folder, dr.git), dr.git))

    def test_refuses_worktree_it_did_not_make(self):
        folder = self.worktree("sbz_v1", None)
        self.assert_refused("not made by", folder)

    def test_refuses_plain_folder_and_keeps_the_release_install(self):
        os.makedirs(self.folder)
        install = self.installed("v1")
        self.assert_refused("not a worktree of this repo", self.folder, *install)

    def test_nothing_to_remove(self):
        rc, _, err = self.remove("v1")
        self.assertEqual(rc, 1)
        self.assertIn("nothing to remove", err)
        self.assertIn(self.folder, err)

    def test_git_failure_removes_nothing_else(self):
        folder, install = self.add(), self.installed("v1")

        def git_fn(root, *argv):
            return (128, "fatal: boom\n") if argv[:2] == ("worktree", "remove") else dr.git(root, *argv)

        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(di.remove(self.root, self.into, ["v1"], git_fn, out, err), 70)
        self.assertIn("boom", err.getvalue())
        self.assertTrue(all(os.path.isdir(p) for p in (folder,) + install))

    def test_removes_the_old_play_folder_and_marker(self):
        folder = self.worktree("sbz_play_v1", "v1")
        adm = dp.admin_dir(folder, dr.git)
        os.rename(os.path.join(adm, dp.MARKER), os.path.join(adm, "migrate_devkit_play"))
        self.assertEqual(self.remove("v1")[0], 0)
        self.assertFalse(os.path.exists(folder))

    def test_the_worktree_of_ref_play_x_does_not_block_x(self):
        other = self.worktree("sbz_play_v1", "play_v1")
        install = self.installed("v1")
        self.assertEqual(self.remove("v1")[0], 0)
        self.assertTrue(os.path.isdir(other))
        self.assertFalse(any(os.path.exists(p) for p in install))


class ReleaseTest(Base):
    def test_removes_worktree_install_and_staging_of_one_ref(self):
        folder, install = self.add(), self.installed("v1")
        other = self.installed("v2")
        stage = os.path.join(self.into, rel.STAGING, "v1")
        os.makedirs(stage)
        rc, out, err = self.remove("v1")
        self.assertEqual((rc, err), (0, ""))
        for path in (folder, stage) + install:
            self.assertIn("removed %s\n" % path, out)
            self.assertFalse(os.path.exists(path), path)
        self.assertTrue(all(os.path.isdir(p) for p in other))
        self.assertNotIn("not checked", out)

    def test_removes_a_half_left_over_and_both_spellings(self):
        game, world = self.installed("3")
        shutil.rmtree(game)
        padded = self.installed("003")
        self.assertEqual(self.remove("3")[0], 0)
        self.assertFalse(any(os.path.exists(p) for p in (world,) + padded))

    def test_refuses_all_when_one_part_is_foreign(self):
        folder, (game, world) = self.add(), self.installed("v1")
        shutil.rmtree(os.path.join(world, "worldmods"))
        self.assert_refused("not made by `devkit release v1`", folder, game, world)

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

    def test_without_into_leaves_installs_alone(self):
        folder, install = self.add(), self.installed("v1")
        self.assertEqual(self.remove("v1", into=False)[0], 0)
        self.assertFalse(os.path.exists(folder))
        self.assertTrue(all(os.path.isdir(p) for p in install))


class RootInUserFolderTest(Base):
    """ROOT in DIR/games/: `play` and `release` share the game path."""

    def setUp(self):
        super().setUp()
        self.use(self.tmp.name)  # self.parent is <tmp>/games

    def test_worktree_and_release_world_are_removed_once(self):
        folder = self.add()
        world = os.path.join(self.into, "worlds", "SBZ_v1")
        rel.install_mod(world)
        with open(os.path.join(world, "world.mt"), "w") as f:
            f.write(rel.world_mt("v1", SBZ))
        rc, out, err = self.remove("v1")
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(out.count("removed %s\n" % folder), 1)
        self.assertFalse(os.path.exists(world))

    def test_release_copy_is_removed_with_into(self):
        install = self.installed("v1")
        self.assertEqual(self.remove("v1")[0], 0)
        self.assertFalse(any(os.path.exists(p) for p in install))

    def test_release_copy_without_into_names_the_command(self):
        install = self.installed("v1")
        rc, _, err = self.remove("v1", into=False)
        self.assertEqual(rc, 1)
        self.assertIn("devkit remove --into %s v1" % self.tmp.name, err)
        self.assertTrue(all(os.path.isdir(p) for p in install))

    def test_the_release_of_ref_play_x_does_not_block_x(self):
        other = self.installed("play_v1")
        install = self.installed("v1")
        self.assertEqual(self.remove("v1")[0], 0)
        self.assertTrue(all(os.path.isdir(p) for p in other))
        self.assertFalse(any(os.path.exists(p) for p in install))


class CliTest(Base):
    def main(self, *argv, env=None):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env or {}), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = devkit.main(["--root", self.root] + list(argv))
        return rc, out.getvalue(), err.getvalue()

    def test_remove_takes_into_from_flag_or_env(self):
        for argv, env in ((["remove", "--into", self.into, "v1"], None),
                          (["remove", "v1"], {rel.INTO_ENV: self.into})):
            install = self.installed("v1")
            self.assertEqual(self.main(*argv, env=env)[0], 0, argv)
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
        self.assertEqual(di.update_names(self.into, ["4"], SBZ), ["004"])

    def test_usage_errors(self):
        missing = os.path.join(self.into, "no")
        for argv in (["remove"], ["remove", "bad ref"], ["remove", "--into=", "v1"],
                     ["remove", "--into", missing, "v1"], ["update"], ["update", "--all"],
                     ["update", "--into", self.into]):
            rc, _, err = self.main(*argv)
            self.assertEqual(rc, 64, argv)
            self.assertIn("devkit " + argv[0], err)


if __name__ == "__main__":
    unittest.main()
