"""Run: python3 tests/test_luanti_releases.py"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "headless"))
import devkit_engine  # noqa: E402
import luanti_releases as lr  # noqa: E402
import world_scan as ws  # noqa: E402

DAY = 86400
T0 = 1700006400  # 00:00 UTC


def git(repo, *args, when=None):
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    if when is not None:
        env["GIT_COMMITTER_DATE"] = "%d +0000" % when
    return subprocess.run(["git", "-C", repo, *args], env=env, check=True, capture_output=True, text=True).stdout


def make_repo(path, tags):
    """Make a repo with one commit per (tag, time, annotated)."""
    os.makedirs(path)
    git(path, "init", "-q")
    for tag, when, annotated in tags:
        git(path, "commit", "-q", "--allow-empty", "-m", tag, when=when)
        # Tag late: the tagger date must not count.
        git(path, "tag", *(["-a", "-m", tag] if annotated else []), tag, when=when + 99 * DAY)
    return path


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.engine = make_repo(os.path.join(self.tmp, "luanti"), [
            ("5.0.0", T0, True), ("5.1.0-rc1", T0 + DAY, False), ("5.1.0", T0 + 10 * DAY, False),
            ("5.1.1", T0 + 10 * DAY + 60, True), ("5.2.0", T0 + 20 * DAY, True)])


class MatchTest(Base):
    def tags(self, when):
        found, reason = lr.Releases(self.engine).match(when)
        return [r["tag"] for r in found], reason

    def test_peeled_commits_and_stable_tags(self):
        items = lr.Releases(self.engine).items
        self.assertEqual([(t, w) for w, t, _ in items],
                         [("5.0.0", T0), ("5.1.0", T0 + 10 * DAY), ("5.1.1", T0 + 10 * DAY + 60),
                          ("5.2.0", T0 + 20 * DAY)])
        self.assertEqual(items[0][2], git(self.engine, "rev-parse", "5.0.0^{commit}").strip())

    def test_tag_of_a_tag(self):
        git(self.engine, "tag", "-a", "-m", "x", "5.3.0", "5.2.0")
        self.assertEqual(lr.tag_commits(self.engine)["5.3.0"], lr.tag_commits(self.engine)["5.2.0"])

    def test_match(self):
        self.assertEqual(self.tags(T0), (["5.0.0"], None))
        self.assertEqual(self.tags(T0 + 5 * DAY)[0], ["5.0.0"])
        self.assertEqual(self.tags(T0 + 10 * DAY)[0], ["5.1.0"])
        self.assertEqual(self.tags(T0 + 15 * DAY)[0], ["5.1.0", "5.1.1"])
        self.assertEqual(self.tags(T0 + 20 * DAY)[0], ["5.2.0"])

    def test_unknown(self):
        self.assertIn("older than", self.tags(T0 - 1)[1])
        self.assertEqual(self.tags(T0 + 20 * DAY + 1)[0], [])
        self.assertIn("newer than", self.tags(T0 + 20 * DAY + 1)[1])

    def test_shallow(self):
        clone = os.path.join(self.tmp, "shallow")
        git(self.tmp, "clone", "-q", "--depth", "1", "file://" + self.engine, clone)
        self.assertIn("shallow", lr.Releases(clone).problem)

    def test_no_release_tags(self):
        clone = os.path.join(self.tmp, "bare_of_tags")
        git(self.tmp, "clone", "-q", "--no-tags", self.engine, clone)
        self.assertIn("no release tags", lr.Releases(clone).problem)

    def test_not_a_checkout(self):
        inside = os.path.join(self.engine, "sub")
        os.mkdir(inside)
        for path in (inside, os.path.join(self.tmp, "none"), self.tmp):
            with self.assertRaises(OSError):
                lr.Releases(path)


class IndexTest(Base):
    def setUp(self):
        super().setUp()
        self.game = make_repo(os.path.join(self.tmp, "game"), [("1", T0 + 15 * DAY, True),
                                                             ("2", T0 + 30 * DAY, False)])
        self.out = os.path.join(self.tmp, "out")
        os.makedirs(os.path.join(self.out, "records"))
        for tag in ("1", "2", "HEAD"):
            with open(ws.record_path(self.out, tag), "w", encoding="utf-8") as f:
                json.dump(ws.build_record(tag, {"outcome": "unbootable"}), f)

    def index(self, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            code = ws.main(["index", "--out", self.out, *args], game_repo=self.game)
        return code, buf.getvalue()

    def test_markdown(self):
        code, text = self.index("--luanti", self.engine)
        self.assertEqual(code, 0)
        rows = [ln for ln in text.split("## Tags\n")[1].split("\n## ")[0].split("\n") if ln.startswith("|")]
        self.assertEqual({ln.count("|") for ln in rows}, {18})
        cells = {c[1]: c[-3] for c in ([x.strip() for x in ln.split("|")] for ln in rows)}
        self.assertEqual(cells["1"], "5.1.0, 5.1.1 (%s)" % lr.day(T0 + 10 * DAY))
        self.assertEqual((cells["2"], cells["HEAD (not a tag)"]), ("unknown", "unknown"))

    def test_json(self):
        code, text = self.index("--luanti", self.engine, "--json")
        self.assertEqual(code, 0)
        rows = {r["tag"]: r for r in json.loads(text)["records"]}
        self.assertEqual([r["tag"] for r in rows["1"]["engine_at_release"]], ["5.1.0", "5.1.1"])
        self.assertEqual(rows["1"]["tag_date"], lr.day(T0 + 15 * DAY))
        self.assertIn("newer than", rows["2"]["engine_at_release_unknown"])
        self.assertEqual(rows["HEAD"]["engine_at_release_unknown"], "not a tag")

    def test_bad_checkout_is_a_usage_error(self):
        self.assertEqual(self.index("--luanti", self.tmp)[0], 64)


class WindowTest(Base):
    def setUp(self):
        super().setUp()
        # A development commit after the last release.
        git(self.engine, "commit", "-q", "--allow-empty", "-m", "dev", when=T0 + 25 * DAY)
        self.dev = git(self.engine, "rev-parse", "HEAD").strip()

    def near(self, when, window):
        return [(c["tag"], c["offset_days"]) for c in lr.Releases(self.engine).candidates(when, window)]

    def test_window_holds_earlier_and_later_releases(self):
        self.assertEqual(self.near(T0 + 15 * DAY, 5),
                         [("5.1.0", -5), ("5.1.1", -5), ("5.2.0", 5)])
        self.assertEqual(self.near(T0 + 15 * DAY, 4), [])

    def test_dev_commit(self):
        # On a release commit the release names it, so no `dev` entry.
        self.assertEqual(self.near(T0 + 20 * DAY, 0), [("5.2.0", 0)])
        self.assertEqual(self.near(T0 + 25 * DAY, 1), [(None, 0)])
        # Past the branch tip nothing can be said about development.
        self.assertEqual(self.near(T0 + 26 * DAY, 2), [])

    def test_preference(self):
        found = lr.preference(lr.Releases(self.engine), T0 + 15 * DAY, 5)
        self.assertEqual([c["tag"] for c in found], ["5.1.1", "5.1.0", "5.2.0"])
        # The exact-or-prior release stays first outside the window.
        found = lr.preference(lr.Releases(self.engine), T0 + 18 * DAY, 2)
        self.assertEqual([c["tag"] for c in found], ["5.1.1", "5.1.0", "5.2.0"])


class MatchEngineTest(Base):
    def setUp(self):
        super().setUp()
        self.game = make_repo(os.path.join(self.tmp, "game"), [("1", T0 + 15 * DAY, True),
                                                             ("2", T0 + 200 * DAY, False)])
        self.out = os.path.join(self.tmp, "out")
        self.cache = os.path.join(self.tmp, "cache")
        patch = mock.patch.dict(os.environ, {"DEVKIT_CACHE": self.cache})
        patch.start()
        self.addCleanup(patch.stop)
        os.environ.pop("LUANTI_BIN", None)

    def fake_build(self, tag):
        commit = git(self.engine, "rev-parse", tag + "^{commit}").strip()
        folder = os.path.join(self.cache, "engine", "builds", commit)
        binary = os.path.join(folder, "src", "bin", "luantiserver")
        os.makedirs(os.path.dirname(binary))
        with open(binary, "w") as f:
            f.write("#!/bin/sh\necho Luanti %s\n" % tag)
        os.chmod(binary, 0o755)
        devkit_engine.write_json(os.path.join(folder, "engine.json"), {"binary": "luantiserver"})
        return binary

    def scan(self, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            argv = list(args)
            at = 1 if argv[:1] == ["index"] else 0
            code = ws.main(argv[:at] + ["--out", self.out] + argv[at:], game_repo=self.game)
        return code, buf.getvalue()

    def test_no_build_prints_the_command(self):
        code, text = self.scan("--match-engine", "--luanti", self.engine, "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("skip 1: no built engine; to build 5.1.1: devkit engine 5.1.1", text)
        self.assertNotIn("grid", text)

    def test_dry_run_takes_the_best_built_engine(self):
        self.fake_build("5.1.0")
        text = self.scan("--match-engine", "--luanti", self.engine, "--dry-run", "1")[1]
        self.assertIn("grid 1 [engine 5.1.0]", text)
        self.fake_build("5.1.1")
        text = self.scan("--match-engine", "--luanti", self.engine, "--dry-run", "1")[1]
        self.assertIn("grid 1 [engine 5.1.1]", text)

    def test_runs_on_the_match_and_keeps_baseline_apart(self):
        binary = self.fake_build("5.1.0")
        seen = []

        def child(cmd, *args, **kwargs):
            seen.append(os.environ.get("LUANTI_BIN"))
            base, tag = cmd[cmd.index("--out") + 1], "1"
            suite = ws.SUITE if ws.SUITE in cmd else ws.REOPEN_SUITE
            os.makedirs(base, exist_ok=True)
            with open(os.path.join(base, "%s.%s.outcome.json" % (tag, suite)), "w") as f:
                json.dump({"outcome": "unbootable", "engine": "5.1.0"}, f)

        with mock.patch.object(ws, "run_child", child):
            code, _ = self.scan("--match-engine", "--luanti", self.engine, "1")
        self.assertEqual((code, seen), (0, [binary]))
        self.assertNotIn("LUANTI_BIN", os.environ)
        self.assertEqual(ws.load_records(self.out), {})
        index = self.scan("index", "--luanti", self.engine, "--window", "5")[1]
        self.assertIn("(no baseline record): 1.", index)
        matched = ws.load_records(os.path.join(self.out, ws.MATCH_DIR))
        self.assertEqual(matched["1"]["matched"]["tag"], "5.1.0")
        # A better build makes the record stale.
        self.fake_build("5.1.1")
        text = self.scan("--match-engine", "--luanti", self.engine, "--dry-run", "1")[1]
        self.assertIn("grid 1 [engine 5.1.1]", text)

    def test_usage_errors(self):
        self.assertEqual(self.scan("--match-engine", "--luanti", self.tmp)[0], 64)
        with mock.patch.dict(os.environ, {lr.ENV: ""}):
            self.assertEqual(self.scan("--match-engine")[0], 64)
        self.assertEqual(self.scan("--window", "3", "--dry-run")[0], 64)

    def test_index_columns(self):
        os.makedirs(os.path.join(self.out, "records"))
        commit = git(self.game, "rev-parse", "1^{commit}").strip()
        with open(ws.record_path(self.out, "1"), "w") as f:
            json.dump(ws.build_record("1", {"outcome": "unbootable", "commit": commit}), f)
        code, text = self.scan("index", "--luanti", self.engine, "--window", "5")
        self.assertEqual(code, 0)
        rows = [ln for ln in text.split("## Tags\n")[1].split("\n## ")[0].split("\n") if ln.startswith("|")]
        self.assertEqual({ln.count("|") for ln in rows}, {20})
        self.assertIn("5.2.0 %s (+5d)" % git(self.engine, "rev-parse", "5.2.0^{commit}")[:10], rows[-1])
        data = json.loads(self.scan("index", "--luanti", self.engine, "--window", "5", "--json")[1])
        self.assertEqual([c["tag"] for c in data["records"][0]["engine_candidates"]], ["5.1.0", "5.1.1", "5.2.0"])
        self.assertNotIn("engine candidates", self.scan("index", "--luanti", self.engine)[1])


if __name__ == "__main__":
    unittest.main()
