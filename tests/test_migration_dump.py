"""`devkit migration dump`, with the server run faked.

Run: python3 tests/test_migration_dump.py
"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import devkit  # noqa: E402
import devkit_run as dr  # noqa: E402
import migration  # noqa: E402
from migration import dump  # noqa: E402

GIT_ENV = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")


class DumpTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.game_repo = os.path.join(self.tmp, "game")
        self.out = os.path.join(self.tmp, "out")
        os.makedirs(os.path.join(self.game_repo, "mods"))
        self.git("init", "-q", "-b", "main")
        self.commit("one")
        self.git("tag", "1.0")
        self.commit("two")
        self.runs = []
        self.failing = {}

    def git(self, *args):
        return subprocess.run(["git", "-C", self.game_repo] + list(args), env=GIT_ENV, check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, text):
        with open(os.path.join(self.game_repo, "game.conf"), "w") as f:
            f.write("title = %s\n" % text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", text)

    def fake_run(self, game_repo, ref, suite, timeout, out_dir, env, project):
        """Stand in for devkit_run.run: write what the suite would leave."""
        self.runs.append({"ref": ref, "suite": suite, "timeout": timeout, "env": env})
        outcome = self.failing.get(ref, "ok")
        res = {"ref": ref, "suite": suite, "outcome": outcome, "kind": "", "reason": "broke" if outcome != "ok" else "",
               "engine": "5.x", "exit": dr.EXIT[outcome]}
        conf = dict(line.split(" = ", 1) for line in env["DEVKIT_HEADLESS_CONF"].splitlines())
        files = os.path.join(out_dir, dr.safe_stem(ref, suite) + ".files")
        os.makedirs(files, exist_ok=True)
        with open(os.path.join(files, "registry_%s.json" % conf["devkit_dump_label"]), "w") as f:
            json.dump(conf, f)
        return res

    def call(self, *words, env=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = dump.main(["--out", self.out] + list(words), game_repo=self.game_repo, run_fn=self.fake_run,
                           env={} if env is None else env)
        return rc, out.getvalue(), err.getvalue()

    def dumps(self, name=None):
        folder = os.path.join(self.game_repo, "migration", "dumps")
        if name is None:
            return sorted(os.listdir(folder)) if os.path.isdir(folder) else []
        with open(os.path.join(folder, name)) as f:
            return json.load(f)

    def test_writes_one_dump_per_ref_with_head(self):
        rc, out, err = self.call("1.0", "HEAD")
        self.assertEqual((rc, err), (0, ""), out)
        self.assertEqual(self.dumps(), ["registry_1.0.json", "registry_HEAD.json"])
        self.assertEqual([(r["ref"], r["suite"]) for r in self.runs], [("1.0", "dump"), ("HEAD", "dump")])
        old, head = self.dumps("registry_1.0.json"), self.dumps("registry_HEAD.json")
        self.assertEqual((old["devkit_dump_label"], old["devkit_dump_tag"]), ("1.0", "1.0"))
        self.assertEqual((head["devkit_dump_label"], head["devkit_dump_tag"]), ("HEAD", ""))
        self.assertEqual(old["devkit_dump_commit"], self.git("rev-parse", "1.0"))
        self.assertEqual(head["devkit_dump_commit"], self.git("rev-parse", "HEAD"))
        self.assertIn("HEAD: wrote ", out)

    def test_project_dumps_folder(self):
        with open(os.path.join(self.game_repo, "devkit_project.json"), "w") as f:
            json.dump({"dumps": "util/dumps"}, f)
        self.assertEqual(self.call("HEAD")[0], 0)
        self.assertEqual(os.listdir(os.path.join(self.game_repo, "util", "dumps")), ["registry_HEAD.json"])

    def test_branch_name_is_made_a_label(self):
        self.git("branch", "feat/x")
        self.assertEqual(self.call("feat/x")[0], 0)
        self.assertEqual(self.dumps(), ["registry_feat_x.json"])
        self.assertEqual(self.dumps("registry_feat_x.json")["devkit_dump_tag"], "")

    def test_caller_settings_are_kept_and_ours_win(self):
        self.call("HEAD", env={"MIGRATE_HEADLESS_CONF": "a = 1\ndevkit_dump_label = other"})
        lines = self.runs[0]["env"]["DEVKIT_HEADLESS_CONF"].splitlines()
        self.assertEqual(lines[:3], ["a = 1", "devkit_dump_label = other", "devkit_dump_label = HEAD"])

    def test_options_reach_the_run(self):
        self.call("--timeout", "30", "--compat", "reused_defs", "HEAD")
        self.assertEqual(self.runs[0]["timeout"], 30)
        self.assertEqual(self.runs[0]["env"]["DEVKIT_COMPAT"], "reused_defs")

    def test_failed_ref_keeps_its_old_dump_and_others_run(self):
        self.assertEqual(self.call("1.0")[0], 0)
        before = self.dumps("registry_1.0.json")
        self.failing["1.0"] = "unbootable"
        rc, out, _ = self.call("1.0", "HEAD")
        self.assertEqual(rc, dr.EXIT["unbootable"])
        self.assertIn("1.0 dump: unbootable - broke", out)
        self.assertEqual(self.dumps("registry_1.0.json"), before)
        self.assertEqual(self.dumps(), ["registry_1.0.json", "registry_HEAD.json"])

    def test_usage_errors_run_nothing(self):
        self.git("branch", "a_b")
        self.git("branch", "a/b")
        for words, text in (([], "missing REF"), (["HEAD", "nope"], "unknown ref: nope"),
                            (["bad ref"], "bad ref"), (["a/b", "a_b"], "would both write registry_a_b.json"),
                            (["--timeout", "1", "HEAD"], "--timeout must be"),
                            (["--compat", "nope", "HEAD"], "nope")):
            rc, out, err = self.call(*words)
            self.assertEqual((rc, out), (64, ""), words)
            self.assertIn(text, err, words)
        self.assertEqual((self.runs, self.dumps()), ([], []))


class GroupTest(unittest.TestCase):
    def call(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = devkit.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_devkit_lists_and_dispatches_the_group(self):
        self.assertIs(devkit.COMMANDS["migration"], migration.main)
        rc, out, _ = self.call(["migration", "--help"])
        self.assertEqual(rc, 0)
        self.assertIn("usage: devkit migration [--game-repo DIR] COMMAND", out)
        self.assertRegex(out, r"(?m)^  dump ")

    def test_missing_or_unknown_subcommand(self):
        for argv, text in ((["migration"], "missing COMMAND"), (["migration", "x"], "unknown command: x")):
            rc, out, err = self.call(argv)
            self.assertEqual((rc, out), (64, ""), argv)
            self.assertIn(text, err)


if __name__ == "__main__":
    unittest.main()
