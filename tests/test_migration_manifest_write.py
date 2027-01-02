"""Writing modes of `devkit migration manifest`, on the migration test repos.

Run: python3 tests/test_migration_manifest_write.py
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
from migration import manifest_cmd  # noqa: E402

FIXTURES = os.path.join(DEVKIT, "migration", "tests")
GIT_ENV = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
LAMPS = "mods/tutorial_lamps/migrations.lua"
OLD, NEW = "tutorial_old:glow_lamp", "tutorial_lamps:glow_lamp"


class Base(unittest.TestCase):
    repo = None

    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        self.tmp = tmp
        self.game_repo = os.path.join(tmp, "game")
        shutil.copytree(os.path.join(FIXTURES, self.repo), self.game_repo)

    def path(self, rel):
        return os.path.join(self.game_repo, rel)

    def read(self, rel):
        with open(self.path(rel), encoding="utf-8") as f:
            return f.read()

    def files(self):
        out = {}
        for folder, dirs, names in os.walk(self.game_repo):
            dirs[:] = [d for d in dirs if d != ".git"]
            for name in names:
                with open(os.path.join(folder, name), "rb") as f:
                    out[os.path.relpath(os.path.join(folder, name), self.game_repo)] = f.read()
        return out

    def run_cmd(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = manifest_cmd.main(list(argv), game_repo=self.game_repo)
        return code, out.getvalue(), err.getvalue()

    def assert_unwritten(self, code, *argv):
        before = self.files()
        got, out, err = self.run_cmd(*argv)
        self.assertEqual(got, code, out + err)
        self.assertEqual(self.files(), before)
        return out, err


class AddTest(Base):
    repo = "tutorial_repo"

    def add(self, *words):
        return self.run_cmd("--dumps", self.path("dumps"), "--add", *words)

    def refused(self, code, *words):
        return self.assert_unwritten(code, "--dumps", self.path("dumps"), "--add", *words)

    def test_rename(self):
        out, _ = self.refused(0, "rename", OLD, NEW, "--dry-run")
        self.assertIn("preview only: nothing written", out)
        code, out, err = self.add("rename", OLD, NEW)
        self.assertEqual(code, 0, err)
        self.assertIn('swap = "%s"' % OLD, self.read(LAMPS))
        self.assertIn("Data only: see mods/migrate/docs/REFERENCE.md.", self.read(LAMPS))
        self.assertIn("devkit migration manifest --check: Findings:", out)
        _, err = self.refused(2, "rename", OLD, NEW)
        self.assertIn("devkit migration manifest --add: %s is already declared" % OLD, err)

    def test_rename_onto_craftitem_or_tool(self):
        path = self.path("dumps/registry_HEAD.json")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        entry = data["nodes"].pop(NEW)
        for section in ("craftitems", "tools"):
            data[section] = {NEW: entry}
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f)
            code, out, err = self.add("rename", OLD, NEW, "--dry-run")
            self.assertEqual(code, 0, section + err)
            self.assertIn('as = "item",', out)
            del data[section]

    def test_swap(self):
        gone = ("swap", OLD, "--gone", "cut", "--mod", "tutorial_lamps", "--decided", "2026-01-01")
        self.refused(0, *gone, "--dry-run")
        self.refused(2, "swap", OLD)
        self.assertEqual(self.add(*gone)[0], 0)
        self.assertIn('gone = "cut"', self.read(LAMPS))

    def test_draft_previews_unless_write(self):
        out, _ = self.refused(0, "draft", "--guesses")
        self.assertIn("preview only: nothing written", out)
        self.assertEqual(self.add("draft", "--guesses", "--write")[0], 0)
        self.assertTrue(os.path.exists(self.path(LAMPS)))

    def test_usage(self):
        for words in ([], ["nope"], ["rename", OLD], ["rename", OLD, NEW, "--dumps", "dumps"]):
            _, err = self.assert_unwritten(64, "--add", *words)
            self.assertIn("devkit migration manifest", err, words)
        self.assertEqual(self.run_cmd("--add", "rename", "--help")[0], 0)


class IndexTest(Base):
    repo = "manifest_repo"
    MD = "migration/index/MIGRATION_INDEX.md"

    def setUp(self):
        super().setUp()
        os.makedirs(self.path("migration/dumps"))
        for fixture, label in (("fixture_old.json", "1"), ("fixture_new.json", "HEAD")):
            with open(os.path.join(FIXTURES, fixture)) as f:
                data = json.load(f)
            data.setdefault("meta", {}).update(label=label, commit="0000000")
            with open(self.path("migration/dumps/registry_%s.json" % label), "w") as f:
                json.dump(data, f)
        for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "one"]):
            subprocess.run(["git", "-C", self.game_repo] + args, env=GIT_ENV, check=True)

    def test_index(self):
        out, _ = self.assert_unwritten(1, "--index", "--check")
        self.assertIn("run `devkit migration manifest --index`", out)
        code, out, err = self.run_cmd("--index")
        self.assertEqual(code, 0, err)
        self.assertIn("Wrote %s" % self.MD, out)
        text = self.read(self.MD)
        self.assertIn("Generated by `devkit migration manifest --index`", text)
        self.assertIn("`devkit migration manifest --why NAME`", text)
        self.assertIn("up to date", self.assert_unwritten(0, "--check", "--index")[0])

    def test_index_dir_is_the_project_key(self):
        with open(self.path("migrate_project.json"), "w") as f:
            json.dump({"index_dir": "elsewhere"}, f)
        self.assertEqual(self.run_cmd("--index")[0], 0)
        self.assertTrue(os.path.exists(self.path("elsewhere/MIGRATION_INDEX.json")))

    def test_history_header_names_the_dumps(self):
        self.assertIn("from `migration/dumps/`.", self.run_cmd("--history")[1])

    def test_ledger(self):
        _, err = self.assert_unwritten(2, "--ledger")
        self.assertIn("devkit migration manifest --ledger write", err)
        code, out, err = self.run_cmd("--ledger", "write")
        self.assertEqual(code, 0, err)
        self.assertIn("migration/lbm_ledger.txt written", out)
        self.assertIn("devkit migration manifest --ledger write", self.read("migration/lbm_ledger.txt"))
        self.assert_unwritten(0, "--ledger", "check")

    def test_scaffold(self):
        out, _ = self.assert_unwritten(0, "--scaffold")
        self.assertIn("Check it with `devkit migration manifest`.", out)
        target = os.path.join(self.tmp, "new.lua")
        self.assertEqual(self.run_cmd("--scaffold", "--out", target)[0], 0)
        code, _, err = self.run_cmd("--scaffold", "--out", target)
        self.assertEqual(code, 1)
        self.assertIn("--force", err)
        self.assertEqual(self.run_cmd("--scaffold", "--out", target, "--force")[0], 0)

    def test_import(self):
        out, err = self.assert_unwritten(0, "--import", "m")
        self.assertIn("DRAFT from `devkit migration manifest --import m`", out)
        self.assertIn("aliases", err)
        target = os.path.join(self.tmp, "m.lua")
        new = self.path("migration/dumps/registry_HEAD.json")
        self.assertEqual(self.run_cmd("--import", "m", "--new", new, "--out", target)[0], 0)
        with open(target) as f:
            self.assertEqual(f.read(), out)
        self.assertEqual(self.run_cmd("--import", "no_such_mod")[0], 1)

    def test_usage(self):
        for argv in (["--index", "--ledger"], ["--check", "--scaffold"], ["--check", "--status"],
                     ["--index", "--out", "x"], ["--ledger", "nope"], ["--scaffold", "--dumps", "d"]):
            self.assert_unwritten(64, *argv)


if __name__ == "__main__":
    unittest.main()
