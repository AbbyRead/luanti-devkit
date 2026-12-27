"""report_freshness.py: stale, missing and unverifiable stamps, exit policy.

Run: python3 mods/migrate/tools/tests/test_report_freshness.py
"""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import layout  # noqa: E402
import report_freshness as rf  # noqa: E402

ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
FAKE = "0123456789abcdef0123456789abcdef01234567"


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, env=ENV, capture_output=True, text=True, check=True).stdout.strip()


class FreshnessTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = os.path.realpath(self._tmp.name)
        layout.write_config(self.repo)
        self.reports = os.path.join(self.repo, "util", "migration", "reports")
        os.makedirs(self.reports)
        git(self.repo, "init", "-q")
        self.commit("base")

    def commit(self, msg, path=None):
        if path:
            with open(os.path.join(self.repo, path), "a") as f:
                f.write(msg + "\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", msg)
        return git(self.repo, "rev-parse", "HEAD")

    def md(self, name, stamp):
        body = "# T\n\n%s\n\nbody\n" % stamp if stamp else "# T\n\nbody\n"
        with open(os.path.join(self.reports, name), "w") as f:
            f.write(body)

    def js(self, name, data):
        with open(os.path.join(self.reports, name), "w") as f:
            json.dump(data, f)

    def states(self, **kw):
        res = rf.scan(self.repo, exact=kw.get("exact", False))
        return {e["name"]: e["state"] for e in res["entries"]}, res

    def main(self, *args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = rf.main(["--repo", self.repo, *args])
        return rc, buf.getvalue()

    def test_current_report_passes(self):
        h = git(self.repo, "rev-parse", "HEAD")
        self.md("a.md", "Repo HEAD: `%s`" % h)
        self.js("a.json", {"repo_head": h})
        st, _ = self.states()
        self.assertEqual(st, {"a.md": "current", "a.json": "current"})
        rc, out = self.main("--strict")
        self.assertEqual(rc, 0)
        self.assertNotIn("Regenerate", out)

    def test_stale_after_code_commit(self):
        old = git(self.repo, "rev-parse", "HEAD")
        self.md("a.md", "Repo HEAD: `%s`" % old)
        self.js("a.json", {"repo_head": old})
        self.commit("code change", "code.lua")
        st, res = self.states()
        self.assertEqual(st, {"a.md": "stale", "a.json": "stale"})
        self.assertIn("1 commit(s) behind", res["entries"][0]["detail"])
        rc, out = self.main()
        self.assertEqual(rc, 1)
        self.assertIn("STALE", out)
        self.assertIn("Regenerate", out)
        self.assertIn("nothing was changed", out)
        self.assertEqual(self.main("--warn-only")[0], 0)

    def test_report_only_commit_is_tolerated_unless_exact(self):
        old = git(self.repo, "rev-parse", "HEAD")
        self.md("a.md", "Repo HEAD: `%s`" % old)
        self.commit("reports", "util/migration/reports/a.md")
        st, res = self.states()
        self.assertEqual(st["a.md"], "current")
        self.assertIn("report-only", res["entries"][0]["detail"])
        st, _ = self.states(exact=True)
        self.assertEqual(st["a.md"], "stale")
        self.assertEqual(self.main("--exact")[0], 1)
        self.commit("mixed", "other.txt")
        self.assertEqual(self.states()[0]["a.md"], "stale")

    def test_worlds_index_beside_reports_is_checked(self):
        old = git(self.repo, "rev-parse", "HEAD")
        idx = os.path.join(self.repo, "util", "migration", "worlds_index.md")
        with open(idx, "w") as f:
            f.write("# W\n\nRepo HEAD: `%s`\n" % old)
        self.assertEqual(self.states()[0], {"worlds_index.md": "current"})
        self.commit("only the index", "util/migration/worlds_index.md")
        self.assertEqual(self.states()[0]["worlds_index.md"], "current")
        self.commit("code change", "code.lua")
        self.assertEqual(self.states()[0]["worlds_index.md"], "stale")
        self.assertEqual(self.main()[0], 1)

    def test_unknown_hash_is_stale(self):
        self.md("a.md", "Repo HEAD: `%s`" % FAKE)
        st, res = self.states()
        self.assertEqual(st["a.md"], "stale")
        self.assertIn("not a commit of this repo", res["entries"][0]["detail"])

    def test_missing_stamp_warns_and_strict_fails(self):
        self.md("a.md", None)
        self.js("a.json", {"other": 1})
        st, _ = self.states()
        self.assertEqual(st, {"a.md": "missing", "a.json": "missing"})
        rc, out = self.main()
        self.assertEqual(rc, 0)
        self.assertIn("NO STAMP", out)
        self.assertNotIn("STALE", out.split("\n")[0].replace("0 stale", ""))
        self.assertEqual(self.main("--strict")[0], 1)

    def test_unavailable_and_malformed_are_unverifiable(self):
        self.md("a.md", "Repo HEAD: unavailable")
        self.md("b.md", "Repo HEAD: `abc`")
        self.js("a.json", {"repo_head": None})
        self.js("b.json", {"repo_head": 5})
        st, _ = self.states()
        self.assertEqual(set(st.values()), {"unverifiable"})
        self.assertEqual(self.main()[0], 0)
        self.assertEqual(self.main("--strict")[0], 1)

    def test_missing_differs_from_mismatch_in_output(self):
        self.md("a.md", None)
        self.md("b.md", "Repo HEAD: `%s`" % FAKE)
        _, out = self.main()
        self.assertIn("NO STAMP: cannot tell which revision these came from (1)", out)
        self.assertIn("STALE: recorded revision differs", out)

    def test_hand_written_reports_are_skipped(self):
        self.md("audit_2026-12-08.md", None)
        self.md("dump_crosscheck.md", None)
        st, res = self.states()
        self.assertEqual(st, {})
        self.assertEqual(len(res["skipped"]), 2)

    def snapshot(self):
        snap = {}
        for n in os.listdir(self.reports):
            with open(os.path.join(self.reports, n)) as f:
                snap[n] = f.read()
        return snap

    def test_check_never_modifies_reports(self):
        self.md("a.md", None)
        self.md("b.md", "Repo HEAD: `%s`" % FAKE)
        self.js("c.json", {"repo_head": FAKE})
        before = self.snapshot()
        self.main("--strict")
        after = self.snapshot()
        self.assertEqual(before, after)

    def test_unknown_head_exits_2_or_warns(self):
        with tempfile.TemporaryDirectory() as d:
            rc, out = self.main_at(d)
            self.assertEqual(rc, 2)
            self.assertIn("cannot determine", out)
            self.assertEqual(self.main_at(d, "--warn-only")[0], 0)

    def main_at(self, repo, *args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = rf.main(["--repo", repo, *args])
        return rc, buf.getvalue()

    def test_regeneration_order_and_engine_flag(self):
        for n in ("revival_candidates.md", "dead_names.md", "history_dumps.md"):
            self.md(n, None)
        _, out = self.main()
        i = [out.index(k) for k in ("dump_history.py", "dead_names.py", "revival_candidates.py")]
        self.assertEqual(i, sorted(i))
        self.assertIn("[needs the headless engine]", out)


if __name__ == "__main__":
    unittest.main()
