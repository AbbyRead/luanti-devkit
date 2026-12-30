"""Run: python3 tests/test_ref_handling.py"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
sys.path.insert(0, os.path.join(TOOLS, "migration"))
sys.path.insert(0, os.path.join(TOOLS, "migration", "headless"))
import devkit_run as dr  # noqa: E402
import dumplib  # noqa: E402
import history_names  # noqa: E402
import releases  # noqa: E402
import worlds  # noqa: E402

GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)


class RepoTest(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.repo)
        self.git("init", "-q", "-b", "main")

    def git(self, *args):
        return subprocess.run(["git", "-C", self.repo] + list(args), env=GIT_ENV, check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, text, *tags):
        self.git("commit", "-q", "--allow-empty", "-m", text)
        for tag in tags:
            self.git("tag", tag)
        return self.git("rev-parse", "HEAD")

    def resolve(self, ref):
        return releases.resolve_ref(ref, lambda *a: dr.git(self.repo, *a))


class ResolveTest(RepoTest):
    def test_every_tag_style_stays_bare(self):
        tags = ["1.0", "v1", "v1.1", "release/2", "beta+3", "nightly", "1234567"]
        commit = self.commit("one", *tags)
        for tag in tags:
            self.assertEqual(self.resolve(tag)[:3], (tag, tag, commit), tag)
        self.assertEqual(self.resolve("refs/tags/v1")[1], "v1")

    def test_commit_needs_the_prefix(self):
        commit = self.commit("one", "v1")
        self.commit("two")
        for typed in (commit, commit[:10]):
            self.assertEqual(self.resolve("commit:" + typed), (commit, "", commit, typed))
            with self.assertRaisesRegex(releases.RefError, "write commit:" + typed):
                self.resolve(typed)
        with self.assertRaisesRegex(releases.RefError, "write commit:"):
            self.resolve(commit[:10] + "~0")
        self.assertEqual(self.resolve("commit:%s~1" % self.git("rev-parse", "HEAD"))[2], commit)
        self.assertEqual(self.resolve("HEAD~1")[2:], (commit, "HEAD_1"))
        self.assertEqual(self.resolve("main")[1], "")

    def test_a_tag_named_like_a_hash(self):
        first = self.commit("one")
        second = self.commit("two", first[:8])
        self.assertEqual(self.resolve(first[:8])[2], second)
        self.assertEqual(self.resolve("commit:" + first[:8])[2:], (first, "commit_" + first[:8]))

    def test_bad_refs(self):
        self.commit("one", "v1")
        for ref, text in (("nope", "unknown ref"), ("bad ref", "bad ref"), ("tag:v1", "bad ref"),
                          ("commit:v1", "bad ref"), ("commit:ab", "bad ref"), ("commit:0000dead", "unknown commit")):
            with self.assertRaisesRegex(releases.RefError, text, msg=ref):
                self.resolve(ref)
        # rev-parse would read refs/tags/v1~0 as a commit; it is not a tag name.
        self.assertEqual(self.resolve("v1~0")[1], "")

    def test_file_labels_are_safe_and_distinct(self):
        names = ["release/2", "release_2", "release+2", "HEAD", "x" * 80, "x" * 81]
        labels = [releases.file_label(n) for n in names]
        self.assertEqual(len(set(labels)), len(names))
        self.assertEqual(labels[1], "release_2")
        for label in labels:
            self.assertRegex(label, r"^[A-Za-z0-9_.-]{1,64}\Z")
            self.assertNotEqual(label.upper(), "HEAD")
        self.assertEqual(releases.file_label(labels[0]), labels[0])

    def test_worlds_labels(self):
        self.assertEqual(worlds.world_label("release/2"), releases.file_label("release/2"))
        self.assertEqual([worlds.world_label(r) for r in ("HEAD", "v1", "commit:abcd")], ["HEAD", "v1", "abcd"])


class OrderTest(RepoTest):
    def order(self, *entries):
        return [entries[i][0] for i in dumplib.order_snapshots([(n, n, c) for n, c in entries], self.repo)]

    def test_no_number_follows_ancestry(self):
        start = self.commit("start")
        one = self.commit("one", "v1")
        mid = self.commit("mid", "nightly")
        self.git("checkout", "-q", "-b", "side")
        side = self.commit("side")
        self.git("checkout", "-q", "main")
        two = self.commit("two", "v2")
        head = self.commit("head")
        got = self.order(("HEAD", head), ("side", side), ("v2", two), ("nightly", mid), ("early", start), ("v1", one))
        self.assertEqual(got, ["early", "v1", "nightly", "side", "v2", "HEAD"])

    def test_only_unnumbered_dumps(self):
        a, b, c = self.commit("a"), self.commit("b"), self.commit("c")
        self.assertEqual(self.order(("HEAD", c), ("zz", a), ("aa", b)), ["zz", "aa", "HEAD"])

    def test_unrelated_or_missing_commit_is_an_error(self):
        one = self.commit("one", "v1")
        self.git("checkout", "-q", "--orphan", "other")
        lone = self.commit("lone")
        for commit, text in ((lone, "neither before nor after"), ("0" * 40, "not in the game repo")):
            with self.assertRaisesRegex(dumplib.DumpError, text):
                self.order(("v1", one), ("odd", commit), ("HEAD", one))

    def put(self, folder, label, commit, nodes, aliases=None, tag=""):
        with open(os.path.join(folder, "registry_%s.json" % label), "w") as f:
            json.dump({"meta": {"label": label, "commit": commit, "tag": tag},
                       "nodes": {n: {} for n in nodes}, "aliases": aliases or {}}, f)

    def test_v_tags_and_tag_format_sort_before_head(self):
        with open(os.path.join(self.repo, "devkit_project.json"), "w") as f:
            json.dump({"tag_format": "rel/{version}"}, f)
        folder = os.path.join(self.repo, "dumps")
        os.makedirs(folder)
        one = self.commit("one", "v1")
        two = self.commit("two", "rel/2")
        head = self.commit("head")
        self.put(folder, "HEAD", head, ["m:new"])
        self.put(folder, releases.file_label("rel/2"), two, ["m:old"], tag="rel/2")
        self.put(folder, "v1", one, ["m:old"], tag="v1")
        with contextlib.redirect_stderr(io.StringIO()):
            snaps = history_names.load_snapshots(folder, self.repo)
        self.assertEqual([s.label for s in snaps], ["v1", "rel/2", "HEAD"])
        self.assertEqual([s.version for s in snaps], [(1,), (2,), None])


if __name__ == "__main__":
    unittest.main()
