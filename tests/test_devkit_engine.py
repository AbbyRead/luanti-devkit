"""`devkit engine` against local repos and a fake cmake.

Run: python3 tests/test_devkit_engine.py
"""
import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import devkit_engine as de  # noqa: E402
from test_devkit_submodules import git, repo  # noqa: E402

# Writes a "server" that reports the source's VERSION; fails when the source has BROKEN.
FAKE_CMAKE = """#!/bin/sh
if [ "$1" = --build ]; then
    src=$(cat "$2/src")
    echo build >>"$CALLS"
    [ ! -f "$src/BROKEN" ] || { echo "boom: compile error"; exit 1; }
    mkdir -p "$src/bin"
    printf '#!/bin/sh\\necho "Luanti %s (Linux)"\\n' "$(cat "$src/VERSION")" >"$src/bin/luantiserver"
    chmod +x "$src/bin/luantiserver"
else
    mkdir -p "$4"
    echo "$2" >"$4/src"
fi
"""


class Engine(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.up = repo(os.path.join(self.tmp, "up"), {"VERSION": "1.0.0"})
        self.old = git(self.up, "rev-parse", "HEAD")
        git(self.up, "tag", "-a", "-m", "one", "1.0.0")
        self.mid = self.commit("VERSION", "1.0.5")
        self.new = self.commit("VERSION", "2.0.0")
        git(self.up, "tag", "2.0.0")
        # file:// makes git honor --depth, as a network server does.
        self.url = "file://" + self.up
        cmake = os.path.join(self.tmp, "bin", "cmake")
        os.makedirs(os.path.dirname(cmake))
        with open(cmake, "w") as f:
            f.write(FAKE_CMAKE)
        os.chmod(cmake, 0o755)
        self.calls = os.path.join(self.tmp, "calls")
        env = mock.patch.dict(os.environ, {
            "DEVKIT_CACHE": os.path.join(self.tmp, "cache"), "CALLS": self.calls,
            "PATH": os.path.dirname(cmake) + os.pathsep + os.environ["PATH"], de.REPO_ENV: self.url})
        env.start()
        self.addCleanup(env.stop)

    def commit(self, name, text):
        with open(os.path.join(self.up, name), "w") as f:
            f.write(text)
        git(self.up, "add", name)
        git(self.up, "commit", "-qm", name)
        return git(self.up, "rev-parse", "HEAD")

    def engine(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = de.main(list(argv))
        return rc, out.getvalue().strip(), err.getvalue()

    def ok(self, *argv):
        rc, out, err = self.engine(*argv)
        self.assertEqual(rc, 0, err)
        return out

    def builds(self):
        if not os.path.exists(self.calls):
            return 0
        with open(self.calls) as f:
            return len(f.readlines())

    def head(self, src):
        return git(src, "rev-parse", "HEAD")

    def refuse_hashes(self):
        """Act like a server that only hands out advertised refs."""
        patch = mock.patch.dict(os.environ, GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="protocol.version",
                                GIT_CONFIG_VALUE_0="0")
        patch.start()
        self.addCleanup(patch.stop)

    def store(self, *argv):
        return git(os.path.join(self.tmp, "cache", "engine", "store.git"), *argv)

    def test_tags_build_once_and_need_no_network_after(self):
        binary = self.ok("1.0.0")
        self.assertIn(os.path.join("builds", self.old, "src", "bin"), binary)
        self.assertEqual(self.store("rev-parse", "--is-shallow-repository"), "true")
        shutil.rmtree(self.up)
        # By tag, full hash, short hash and refs/tags/ name: one build serves all.
        for ref in ("1.0.0", self.old, self.old[:10], "refs/tags/1.0.0"):
            self.assertEqual(self.ok(ref), binary)
        self.assertEqual(self.builds(), 1)

    def test_commits_get_separate_folders(self):
        a, b = self.ok("--no-build", self.old), self.ok("--no-build", self.new)
        self.assertNotEqual(a, b)
        self.assertEqual((self.head(a), self.head(b)), (self.old, self.new))
        self.assertEqual(self.builds(), 0)

    def test_bare_hash_fetch_stays_shallow(self):
        self.assertEqual(self.head(self.ok("--no-build", self.mid)), self.mid)
        self.assertEqual(self.store("rev-parse", "--is-shallow-repository"), "true")

    def test_refused_hash_falls_back_to_all_history(self):
        self.refuse_hashes()
        self.ok("--no-build", "2.0.0")  # leaves the store shallow above mid
        rc, out, err = self.engine("--no-build", self.mid)
        self.assertEqual(rc, 0, err)
        self.assertIn("fetching all branches and tags", err)
        self.assertEqual(self.head(out), self.mid)

    def test_short_hash_behind_shallow_tag(self):
        self.ok("--no-build", "2.0.0")
        self.assertEqual(self.head(self.ok("--no-build", self.mid[:8])), self.mid)

    def test_mirrors_are_tried_in_order(self):
        missing = "file://" + os.path.join(self.tmp, "gone")
        self.ok("--no-build", "--repo", missing, "--repo", self.url, "1.0.0")

    def test_unresolved(self):
        for ref, text in (("9.9.9", "no tag 9.9.9"), ("master", "branches move"),
                          ("deadbeef" * 5, "cannot resolve commit"), ("deadbeef", "cannot resolve tag or commit")):
            rc, out, err = self.engine(ref)
            self.assertEqual((rc, out), (64, ""), err)
            self.assertIn(text, err)

    def test_unreachable_repo(self):
        url = "file://" + os.path.join(self.tmp, "gone")
        for ref in ("1.0.0", "deadbeef" * 5, "deadbeef"):
            rc, out, err = self.engine("--repo", url, ref)
            self.assertEqual((rc, out), (70, ""), err)
            self.assertIn(url, err)

    def test_offline(self):
        for ref in ("1.0.0", self.old, self.old[:8]):
            rc, _, err = self.engine("--offline", ref)
            self.assertEqual(rc, 64)
            self.assertIn("without --offline", err)

    def test_refresh_follows_a_moved_tag(self):
        first = self.ok("--no-build", "2.0.0")
        git(self.up, "tag", "-f", "2.0.0", self.mid)
        self.assertEqual(self.ok("--no-build", "2.0.0"), first)
        self.assertEqual(self.head(self.ok("--no-build", "--refresh", "2.0.0")), self.mid)
        shutil.rmtree(self.up)
        rc, out, err = self.engine("--no-build", "--refresh", "2.0.0")
        self.assertEqual(rc, 0, err)
        self.assertIn("using the cached tag", err)

    def test_failed_build_is_not_reused(self):
        broken = self.commit("BROKEN", "x")
        for count in (1, 2):
            rc, out, err = self.engine(broken)
            self.assertEqual((rc, out), (70, ""))
            self.assertIn("boom: compile error", err)
            self.assertEqual(self.builds(), count)

    def test_rebuild_and_cmake_args(self):
        plain = self.ok("1.0.0")
        custom = self.ok("--cmake=-DX=1", "1.0.0")
        self.assertNotEqual(plain, custom)
        self.assertEqual(self.ok("--rebuild", "1.0.0"), plain)
        self.assertEqual(self.builds(), 3)

    def test_half_made_checkout_is_redone(self):
        src = self.ok("--no-build", "1.0.0")
        os.remove(os.path.join(src, "VERSION"))
        os.remove(os.path.join(os.path.dirname(src), "checked_out"))
        self.assertTrue(os.path.isfile(os.path.join(self.ok("--no-build", "1.0.0"), "VERSION")))

    def test_bad_arguments(self):
        for argv in (["--repo=-x", "1.0.0"], ["a..b"], ["1.0.0:x"], []):
            self.assertEqual(self.engine(*argv)[0], 64, argv)

    def test_credentials_are_hidden(self):
        self.assertEqual(de.redact("https://u:secret@host/r"), "https://***@host/r")


if __name__ == "__main__":
    unittest.main()
