"""`devkit migration lint` and `check` on a temp git game without the migrate mod.

Run: python3 tests/test_migration_lint_check.py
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
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
DEVKIT = os.path.dirname(HERE)
sys.path.insert(0, DEVKIT)
from migration import check_cmd, verify  # noqa: E402
import paths  # noqa: E402

ENTRY = os.path.join(DEVKIT, "devkit.py")
DROPPED = ("DEVKIT_GAME_REPO", "DEVKIT_PROJECT", "MIGRATE_SRC", "MIGRATE_PROJECT", "PYTHONPATH", "BUSTED")
ENV = {k: v for k, v in os.environ.items() if k not in DROPPED}
ENV.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", PYTHONDONTWRITEBYTECODE="1",
           GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
NODE = {"description": "X", "groups": {}, "modname": "stuff", "player_accessible": True}


def write(game_repo, rel, text):
    path = os.path.join(game_repo, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def write_dump(folder, label, nodes=("stuff:a",), aliases=None):
    data = {"meta": {"label": label, "commit": "0000000", "game_version": 1},
            "nodes": {name: NODE for name in nodes}, "aliases": aliases or {}, "lbms": [], "abms": []}
    data.update({key: {} for key in ("craftitems", "tools", "entities", "other_items")})
    write(folder, "registry_%s.json" % label, json.dumps(data))


class GameTest(unittest.TestCase):
    """A game that passes every step; each test breaks what it needs."""

    @classmethod
    def setUpClass(cls):
        cls.base = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.base)
        game = os.path.join(cls.base, "game")
        write(game, "game.conf", "name = game\n")
        write(game, "mods/stuff/mod.conf", "name = stuff\n")
        write(game, "mods/stuff/init.lua", 'core.register_node("stuff:a", {})\n')
        os.makedirs(os.path.join(game, "migration"))
        write_dump(os.path.join(game, "migration", "dumps"), "HEAD")
        subprocess.run(["git", "init", "-q", "-b", "main", game], env=ENV, check=True)
        for words in (["--ledger", "write"], ["--index"]):
            subprocess.run([sys.executable, ENTRY, "--game-repo", game, "migration", "manifest"] + words,
                           env=ENV, check=True, capture_output=True)
        for words in (["add", "-A"], ["commit", "-q", "-m", "one"]):
            subprocess.run(["git", "-C", game] + words, env=ENV, check=True)

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.game_repo = os.path.join(self.tmp, "game")
        shutil.copytree(os.path.join(self.base, "game"), self.game_repo)
        self.dumps = os.path.join(self.game_repo, "migration", "dumps")
        # TMPDIR keeps the lint report folders out of the real one.
        self.env = dict(ENV, TMPDIR=self.tmp)

    def devkit(self, *words, cwd=None, game_repo=True):
        head = ["--game-repo", self.game_repo] if game_repo else []
        res = subprocess.run([sys.executable, ENTRY] + head + ["migration"] + list(words),
                             cwd=cwd or self.tmp, env=self.env, capture_output=True, text=True)
        self.assertNotIn("Traceback", res.stderr)
        return res.returncode, res.stdout, res.stderr

    def lint(self, *words, **kw):
        return self.devkit("lint", *words, **kw)

    def check(self, *words, **kw):
        return self.devkit("check", *words, **kw)

    def states(self, out):
        """{step or lint: state} from a table."""
        rows = [line.split() for line in out.splitlines() if line and not line.startswith(" ")]
        check = {r[1]: r[2] for r in rows if r[0].startswith("[")}
        return check or {r[0]: r[1] for r in rows if len(r) > 1 and not r[0].endswith(":")}

    # ways to break the game

    def add_leftover(self):
        write(self.game_repo, "migration/names.txt", "stuff:old\n")
        write(self.game_repo, "mods/stuff/use.lua", 'local x = "stuff:old"\n')

    def drop_ledger(self):
        os.remove(os.path.join(self.game_repo, "migration", "lbm_ledger.txt"))

    def add_converter_warning(self):
        write(self.game_repo, "mods/stuff/inline.lua", 'migrate.convert_items("paint", { convert = paint })\n')

    def corrupt_dump(self):
        write(self.dumps, "registry_HEAD.json", "{")


class LintTest(GameTest):
    def test_clean_is_0(self):
        code, out, _ = self.lint()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.states(out), {"aliases": "ok", "leftovers": "skipped", "converters": "ok",
                                            "compat": "ok", "reports": "skipped"})

    def test_findings_are_1_and_every_lint_runs(self):
        self.add_leftover()
        code, out, _ = self.lint()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.states(out)["leftovers"], "FINDINGS")
        self.assertIn("compat", self.states(out))
        code, out, _ = self.lint("leftovers")
        self.assertEqual(code, 1)
        self.assertIn("mods/stuff/use.lua", out)

    def test_a_lint_that_cannot_run_is_2(self):
        write(self.dumps, "registry_HEAD.json", '{"meta": {"label": "HEAD"}, "aliases": 5}')
        code, out, _ = self.lint("compat")
        self.assertEqual(code, 2, out)
        self.corrupt_dump()
        code, _, err = self.lint()
        self.assertEqual(code, 2)
        self.assertIn("registry_HEAD.json", err)

    def test_usage_errors_are_64(self):
        for words in (["nothing"], ["--nothing"], ["--dumps"]):
            code, out, err = self.lint(*words)
            self.assertEqual((code, out), (64, ""), words)
            self.assertIn("usage:", err)

    def test_strict_counts_warnings_and_unstamped_reports(self):
        self.add_converter_warning()
        write(self.game_repo, "migration/reports/load.md", "no stamp\n")
        for name in ("converters", "reports"):
            self.assertEqual(self.lint(name)[0], 0, name)
            self.assertEqual(self.lint("--strict", name)[0], 1, name)

    def test_leftovers_skips_a_dumps_folder_given_relative(self):
        write_dump(os.path.join(self.game_repo, "snapshots"), "HEAD", aliases={"stuff:old": "stuff:a"})
        code, out, _ = self.lint("--dumps", os.path.join("game", "snapshots"), "leftovers")
        self.assertEqual(code, 0, out)
        self.assertIn("Names checked: 1", out)
        # The same file outside the dumps folder is a reference.
        shutil.copy(os.path.join(self.game_repo, "snapshots", "registry_HEAD.json"),
                    os.path.join(self.game_repo, "mods", "stuff", "copy.json"))
        code, out, _ = self.lint("--dumps", os.path.join("game", "snapshots"), "leftovers")
        self.assertEqual(code, 1, out)
        self.assertIn("mods/stuff/copy.json", out)
        self.assertNotIn("snapshots/", out)

    def test_leftovers_skips_dumps_when_the_game_repo_is_a_symlink(self):
        write_dump(os.path.join(self.game_repo, "snapshots"), "HEAD", aliases={"stuff:old": "stuff:a"})
        link = os.path.join(self.tmp, "link")
        os.symlink(self.game_repo, link)
        self.game_repo = link
        code, out, _ = self.lint("--dumps", os.path.join("game", "snapshots"), "leftovers")
        self.assertEqual(code, 0, out)
        self.assertIn("Names checked: 1", out)

    def test_leftovers_skips_the_baked_mod(self):
        write(self.game_repo, "migration/names.txt", "stuff:old\n")
        for folder in ("legacy_content", "elsewhere"):
            mod = os.path.join(self.game_repo, "mods", folder)
            write(mod, "data.lua", 'local x = "stuff:old"\n')
            code, out, _ = self.lint("leftovers")
            self.assertEqual(code, 1, "%s without a marker: %s" % (folder, out))
            write(mod, "migrate_baked.lua", "-- BAKED by migrate bake\n")
            code, out, _ = self.lint("leftovers")
            self.assertEqual(code, 0, "%s with a marker: %s" % (folder, out))
            shutil.rmtree(mod)


    def put_dump_parts(self, **parts):
        path = os.path.join(self.dumps, "registry_HEAD.json")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        data.update(parts)
        write(self.dumps, "registry_HEAD.json", json.dumps(data))

    def test_compat_ignores_the_engine_entities(self):
        self.put_dump_parts(entities={"__builtin:item": {"callbacks": ["on_step"], "modname": "*builtin*"}})
        code, out, _ = self.lint("compat")
        self.assertEqual(code, 0, out)

    def test_compat_expects_no_live_entries_from_a_baked_game(self):
        write(self.game_repo, "mods/stuff/migrations.lua", """return { schema = 2, migrations = {
            { swap = "stuff:old", to = "stuff:a", as = "node", since = 1 },
            { swap = "stuff:junk", gone = "test", decided = "2026-01-01", since = 1 },
        } }\n""")
        section = {"present": True, "entries": [], "dropped": [], "alias_owner": {"stuff:old": "baked"}}
        self.put_dump_parts(aliases={"stuff:old": "stuff:a"}, migrate=section)
        code, out, _ = self.lint("compat")
        self.assertEqual(code, 1, out)
        for flag in ("ALIAS-OWNER-UNKNOWN-ENTRY", "MIGRATE-ENTRY-MISSING", "MIGRATE-DROPPED-MISMATCH"):
            self.assertIn(flag, out)
        section["baked"] = {"mod": "legacy_content"}
        self.put_dump_parts(migrate=section)
        code, out, _ = self.lint("compat")
        self.assertEqual(code, 0, out)
        self.assertIn("not compared (baked mod", out)


class CheckTest(GameTest):
    def reruns(self, out):
        return [line.split("rerun: ", 1)[1] for line in out.splitlines() if line.startswith("  rerun: ")]

    def rerun(self, line, cwd):
        env = dict(self.env, PATH=DEVKIT + os.pathsep + self.env["PATH"])
        return subprocess.run(line, shell=True, cwd=cwd, env=env, capture_output=True, text=True)

    def test_clean_is_0(self):
        code, out, _ = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn("[13/13]", out)
        self.assertIn("Result: 0 with findings, 0 failed to run", out)

    def test_first_failure_stops(self):
        self.drop_ledger()
        self.add_leftover()
        code, out, _ = self.check()
        self.assertEqual(code, 2, out)
        self.assertIn("Stopped at step 2 (lbm_ledger)", out)
        self.assertNotIn("leftovers", out)

    def test_first_finding_stops_with_1(self):
        self.add_leftover()
        code, out, _ = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("Stopped at step 11 (leftovers)", out)
        self.assertNotIn("converters", out)

    def test_keep_going_runs_all_and_returns_the_worst(self):
        self.add_leftover()
        code, out, _ = self.check("--keep-going")
        self.assertEqual(code, 1, out)
        self.assertEqual(self.states(out)["compat"], "ok")
        self.drop_ledger()
        code, out, _ = self.check("--keep-going")
        self.assertEqual(code, 2, out)
        self.assertIn("Result: 1 with findings, 1 failed to run", out)

    def test_coverage_excerpt_names_only_what_fails(self):
        write_dump(self.dumps, "1", nodes=("stuff:a", "stuff:back"))
        write_dump(self.dumps, "2", nodes=("stuff:a", "stuff:gone"))
        write_dump(self.dumps, "3", nodes=("stuff:a", "stuff:back"))
        write_dump(self.dumps, "HEAD", nodes=("stuff:a", "stuff:back"))
        code, out, _ = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("UNCOVERED against the newest dump: 1", out)
        self.assertIn("`stuff:gone` (node) 2 -> 3", out)
        self.assertNotIn("stuff:back", out)

    def test_game_specs_get_this_devkit(self):
        seen = os.path.join(self.tmp, "seen")
        write(self.game_repo, "mods/stuff/spec/x_spec.lua", "")
        fake = os.path.join(self.tmp, "busted")
        write(self.tmp, "busted", '#!/bin/sh\nprintf %%s "$DEVKIT" > "%s"\necho "1 success"\n' % seen)
        os.chmod(fake, 0o755)
        self.env.update(BUSTED=fake, DEVKIT="elsewhere")
        self.check("--keep-going")
        with open(seen) as f:
            self.assertEqual(f.read(), DEVKIT)

    def test_missing_dumps_are_2(self):
        shutil.rmtree(self.dumps)
        code, out, _ = self.check("--keep-going")
        self.assertEqual(code, 2, out)
        self.assertEqual(self.states(out)["history_coverage"], "ERROR")

    def test_usage_errors_are_64(self):
        for words in (["extra"], ["--nothing"], ["--dumps"]):
            code, out, err = self.check(*words)
            self.assertEqual((code, out), (64, ""), words)
            self.assertIn("usage:", err)

    def test_strict_fails_what_is_otherwise_only_reported(self):
        self.add_converter_warning()
        write(self.game_repo, "migration/reports/old.md", "Repo HEAD: `%s`\n" % ("1" * 40))
        write_dump(self.dumps, "1", nodes=("stuff:a", "stuff:gone"))
        code, out, _ = self.check("--keep-going")
        states = self.states(out)
        self.assertEqual((states["report_stamps"], states["converters"], states["history_coverage"]),
                         ("warn", "warn", "info"), out)
        code, out, _ = self.check("--strict", "--keep-going")
        self.assertEqual(code, 1, out)
        lines = self.reruns(out)
        for step in ("report_stamps", "converters", "history_coverage"):
            self.assertEqual(self.states(out)[step], "FINDINGS", step)
        for word in ("lint reports", "lint --strict converters", "manifest --history"):
            line = next(x for x in lines if x.endswith(word))
            self.assertEqual(self.rerun(line, self.tmp).returncode, 1, line)

    def test_strict_leaves_unstamped_reports_alone(self):
        write(self.game_repo, "migration/reports/load.md", "no stamp\n")
        code, out, _ = self.check("--strict")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.states(out)["report_stamps"], "warn")

    def test_missing_busted_is_2(self):
        write(self.game_repo, "mods/stuff/spec/a_spec.lua", "")
        self.env["BUSTED"] = os.path.join(self.tmp, "no-busted")
        code, out, _ = self.check()
        self.assertEqual(code, 2, out)
        self.assertIn("not found (install it or pass --no-lua)", out)
        self.assertEqual(self.check("--no-lua")[0], 0)

    def test_specs_of_devkits_game_folder_run_as_their_own_step(self):
        games = os.path.join(self.tmp, "games")
        write(games, "game/spec/a_spec.lua", "")
        fake = os.path.join(self.tmp, "busted")
        write(self.tmp, "busted", '#!/bin/sh\necho "$PWD $1 $MIGRATE_SRC" > "$TMPDIR/seen"\necho "1 success"\n')
        os.chmod(fake, 0o755)
        out = io.StringIO()
        with mock.patch.object(paths, "GAMES", games), contextlib.redirect_stdout(out), \
                mock.patch.dict(os.environ, dict(self.env, BUSTED=fake), clear=True):
            code = check_cmd.main([], game_repo=self.game_repo)
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn("[9/14] devkit_specs", out.getvalue())
        with open(os.path.join(self.tmp, "seen"), encoding="utf-8") as f:
            cwd, word, mod = f.read().split()
        self.assertEqual(os.path.realpath(cwd), os.path.realpath(os.path.join(games, "game")))
        self.assertEqual((word, mod), ("spec", os.path.join(self.game_repo, "mods", "migrate")))

    def test_engine_passes_the_exit_code_on(self):
        for server, want in ((0, 0), (1, 1), (2, 2), (3, 2), (64, 2)):
            out = io.StringIO()
            with mock.patch.object(verify, "main", return_value=server) as fake, \
                    mock.patch.dict(os.environ, self.env, clear=True), contextlib.redirect_stdout(out):
                code = check_cmd.main(["--engine"], game_repo=self.game_repo)
            self.assertEqual(code, want, out.getvalue())
            fake.assert_called_once_with(["boot", "--ported"], game_repo=self.game_repo)
            self.assertIn("[14/14] boot_ported", out.getvalue())

    def test_rerun_lines_repeat_game_repo_and_dumps(self):
        # Two dumps with a name gone between them, kept outside the project's folder.
        snapshots = os.path.join(self.game_repo, "snapshots")
        write_dump(snapshots, "1", nodes=("stuff:a", "stuff:gone"))
        write_dump(snapshots, "HEAD")
        self.drop_ledger()
        write(self.game_repo, "mods/stuff/use.lua", 'local x = "stuff:gone"\n')
        code, out, _ = self.check("--dumps", os.path.join("game", "snapshots"), "--keep-going")
        self.assertEqual(code, 2, out)
        lines = self.reruns(out)
        self.assertEqual(len(lines), 4, out)  # ledger, coverage, index, leftovers
        # Run each from another folder: same verdict, so the words were enough.
        other = tempfile.mkdtemp(dir=self.tmp)
        got = []
        for line in lines:
            self.assertIn("--game-repo " + self.game_repo, line)
            res = self.rerun(line, other)
            got.append(res.returncode)
            self.assertNotEqual(res.returncode, 64, line + res.stderr)
        self.assertEqual(got, [2, 1, 1, 1], lines)
        for line in (lines[2], lines[3]):
            # A relative folder comes back with symlinks resolved.
            self.assertIn("--dumps " + os.path.realpath(snapshots), line)

    def test_rerun_of_the_manifest_step_keeps_the_dumps(self):
        write(self.game_repo, "mods/stuff/migrations.lua",
              'return { { kind = "rename", from = "stuff:old", to = "stuff:missing", since = 1 } }\n')
        code, out, _ = self.check()
        self.assertEqual(code, 1, out)
        line = self.reruns(out)[0]
        self.assertIn("--new " + os.path.join(self.dumps, "registry_HEAD.json"), line)
        self.assertEqual(self.rerun(line, self.tmp).returncode, 1, line)

    def test_rerun_of_coverage_sees_every_dump(self):
        # Gone before the last pair of dumps: comparing only that pair would pass.
        write_dump(self.dumps, "1", nodes=("stuff:a", "stuff:gone"))
        write_dump(self.dumps, "2")
        code, out, _ = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("Stopped at step 3 (registry_coverage)", out)
        res = self.rerun(self.reruns(out)[0], self.tmp)
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("stuff:gone", res.stdout)

    def test_rerun_omits_game_repo_inside_the_game(self):
        self.drop_ledger()
        _, out, _ = self.check(cwd=self.game_repo, game_repo=False)
        self.assertEqual(self.reruns(out), ["devkit migration manifest --ledger check"])

    def test_rerun_of_tests_and_specs_goes_to_the_game_repo(self):
        write(self.game_repo, "migration/tests/test_bad.py",
              "import unittest\n\nimport dumplib  # devkit's\n\n\nclass T(unittest.TestCase):\n"
              "    def test_x(self):\n        self.fail('ran with %s' % dumplib.__name__)\n")
        code, out, _ = self.check()
        self.assertEqual(code, 1, out)
        line = self.reruns(out)[0]
        self.assertTrue(line.startswith("cd %s && " % self.game_repo), line)
        res = self.rerun(line, self.tmp)
        self.assertEqual(res.returncode, 1, line)
        self.assertIn("ran with dumplib", res.stderr)


class HelpTest(GameTest):
    def test_help_lists_the_whole_surface(self):
        code, out, _ = self.devkit("help", game_repo=False)
        self.assertEqual(code, 0)
        words = """dump REF manifest --check --status --todo --why --history --diff --add rename swap draft
            --index --bake --dry-run --baked-check --ledger check write --scaffold --import MOD
            lint aliases leftovers converters compat reports check --strict --engine --keep-going
            verify boot load probe textures minimal""".split()
        for word in words:
            self.assertIn(word, out)
        for command in ("dump", "manifest", "lint", "check", "verify"):
            self.assertEqual(self.devkit("help", command, game_repo=False)[0], 0, command)


if __name__ == "__main__":
    unittest.main()
