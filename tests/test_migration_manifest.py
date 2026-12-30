"""`devkit migration manifest`, on the manifest test repo; dumps are faked.

Run: python3 tests/test_migration_manifest.py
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

HERE = os.path.dirname(os.path.abspath(__file__))
DEVKIT = os.path.dirname(HERE)
sys.path.insert(0, DEVKIT)
import migration  # noqa: E402
from migration import dump  # noqa: E402
import releases  # noqa: E402
from migration import manifest_cmd  # noqa: E402

FIXTURES = os.path.join(DEVKIT, "migration", "tests")
GIT_ENV = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")


class ManifestTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        self.game_repo = os.path.join(tmp, "game")
        shutil.copytree(os.path.join(FIXTURES, "manifest_repo"), self.game_repo)
        self.dumps = os.path.join(self.game_repo, "migration", "dumps")
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "one")
        self.git("tag", "1")
        self.dumped = []
        self.targets = {}

    def git(self, *args):
        return subprocess.run(["git", "-C", self.game_repo] + list(args), env=GIT_ENV, check=True,
                              capture_output=True, text=True).stdout.strip()

    def put_dump(self, fixture, label, commit="0000000", folder=None):
        with open(os.path.join(FIXTURES, fixture)) as f:
            data = json.load(f)
        data.setdefault("meta", {}).update(label=label, commit=commit)
        folder = folder or self.dumps
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "registry_%s.json" % label)
        with open(path, "w") as f:
            json.dump(data, f)
        return path

    def both_dumps(self):
        return self.put_dump("fixture_old.json", "1"), self.put_dump("fixture_new.json", "HEAD")

    def fake_dump(self, refs, game_repo=None, project=None):
        self.dumped.append(refs)
        for ref in refs:
            fixture = "fixture_old.json" if ref == "1" else "fixture_new.json"
            label = releases.file_label(ref) if ref != "HEAD" else ref
            self.targets[ref] = self.put_dump(fixture, label, self.git("rev-parse", ref + "^{commit}"),
                                              project.dumps)
        print("dump noise")
        return 0

    def run_cmd(self, *argv, **kw):
        out, err = io.StringIO(), io.StringIO()
        kw.setdefault("dump_fn", self.fake_dump)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = manifest_cmd.main(list(argv), game_repo=self.game_repo, **kw)
        return code, out.getvalue(), err.getvalue()

    def test_registered(self):
        self.assertIn("manifest", migration.COMMANDS)

    def test_check_is_the_default(self):
        code, out, _ = self.run_cmd("--check")
        self.assertEqual(code, 0)
        self.assertIn("# Manifest lint", out)
        self.assertEqual(self.run_cmd()[:2], (code, out))

    def test_check_options_reach_the_lint(self):
        old, new = self.both_dumps()
        code, out, _ = self.run_cmd("--check", "--version", "1", "--old", old, "--new", new)
        self.assertEqual(code, 1)
        self.assertIn("## Errors", out)

    def test_status(self):
        self.both_dumps()
        code, out, _ = self.run_cmd("--status")
        self.assertEqual(code, 0)
        self.assertIn("2 snapshots (1 .. HEAD)", out)
        self.assertIn("devkit migration dump HEAD", out)

    def test_todo(self):
        self.both_dumps()
        code, out, _ = self.run_cmd("--todo")
        self.assertEqual(code, 0)
        self.assertIn("m:dangling", out)
        self.assertIn("devkit migration manifest --why NAME", out)

    def test_why(self):
        self.both_dumps()
        code, out, _ = self.run_cmd("--why", "m:lost")
        self.assertEqual(code, 0)
        self.assertIn("m:lost", out)
        self.assertEqual(self.run_cmd("--why", "m:no_such_name")[0], 1)
        self.assertEqual(self.run_cmd("--why", "bad")[0], 2)

    def test_history(self):
        self.both_dumps()
        code, out, _ = self.run_cmd("--history")
        self.assertEqual(code, 1)
        self.assertIn("devkit migration manifest --history", out)
        self.assertIn("Repo HEAD: `%s`" % self.git("rev-parse", "HEAD"), out)
        self.assertNotIn("## Registered in HEAD (", out)
        self.assertIn("## Registered in HEAD (", self.run_cmd("--history", "--all")[1])

    def test_dumps_option(self):
        self.both_dumps()
        moved = self.game_repo + "_dumps"
        shutil.move(self.dumps, moved)
        self.assertEqual(self.run_cmd("--status", "--dumps", moved)[0], 0)

    def test_no_dumps_names_the_command(self):
        for argv in (["--status"], ["--todo"], ["--why", "m:lost"], ["--history"]):
            code, out, err = self.run_cmd(*argv)
            self.assertEqual((code, out), (2, ""), argv)
            self.assertIn("devkit migration dump HEAD", err, argv)
        self.put_dump("fixture_old.json", "1")
        code, _, err = self.run_cmd("--todo")
        self.assertEqual(code, 2)
        self.assertIn("devkit migration dump HEAD", err)

    def test_diff_files(self):
        old, new = self.both_dumps()
        code, out, _ = self.run_cmd("--diff", old, new)
        self.assertEqual(code, 1)
        self.assertIn("# Registry diff: 1 -> HEAD", out)
        self.assertIn("# Registry diff: HEAD -> 1", self.run_cmd("--diff", new, old)[1])
        self.assertEqual(self.dumped, [])

    def test_diff_refs_dump_only_what_is_not_current(self):
        code, out, err = self.run_cmd("--diff", "1", "HEAD")
        self.assertEqual(self.dumped, [["1", "HEAD"]])
        self.assertIn("# Registry diff: 1 -> HEAD", out)
        self.assertNotIn("dump noise", out)
        self.assertIn("dump noise", err)
        self.run_cmd("--diff", "1", "HEAD")
        self.assertEqual(len(self.dumped), 1)
        self.git("commit", "-q", "--allow-empty", "-m", "two")
        self.run_cmd("--diff", "1", "HEAD")
        self.assertEqual(self.dumped[1:], [["HEAD"]])

    def test_diff_keeps_other_refs_out_of_the_dumps(self):
        self.git("tag", "keep/backup")
        for ref in ("main", "keep/backup"):
            code, out, _ = self.run_cmd("--diff", "1", ref)
            self.assertIn("# Registry diff: 1 -> %s" % ref.replace("/", "_"), out)
            self.assertEqual(os.listdir(self.dumps), ["registry_1.json"])
            self.assertFalse(os.path.exists(self.targets[ref]))

    def test_diff_reuses_a_saved_dump_of_another_ref(self):
        self.put_dump("fixture_old.json", "1", self.git("rev-parse", "1"))
        self.put_dump("fixture_new.json", "main", self.git("rev-parse", "main"))
        self.run_cmd("--diff", "1", "main")
        self.assertEqual(self.dumped, [])

    def test_diff_failures(self):
        self.assertEqual(self.run_cmd("--diff", "1", "HEAD", dump_fn=lambda refs, **kw: 2)[:2], (2, ""))
        code, _, err = self.run_cmd("--diff", "gone.json", "HEAD")
        self.assertEqual(code, 64)
        self.assertIn("devkit migration dump REF", err)
        self.assertEqual(self.run_cmd("--diff", "nope", "HEAD")[0], 64)
        self.assertEqual(self.dumped, [])

    def test_usage(self):
        for argv in (["--status", "--todo"], ["--status", "--all"], ["--diff", "1"], ["--nope"]):
            self.assertEqual(self.run_cmd(*argv)[0], 64, argv)
        code, out, _ = self.run_cmd("--help")
        self.assertEqual(code, 0)
        self.assertIn("--diff OLD NEW", out)


if __name__ == "__main__":
    unittest.main()
