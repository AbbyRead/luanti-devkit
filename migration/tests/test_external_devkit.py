"""Run: python3 mods/migrate/tools/tests/test_external_devkit.py"""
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

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import external_devkit as ed  # noqa: E402
import migrate  # noqa: E402
import paths  # noqa: E402

# Reports what it was run with and which `paths` module it got.
FAKE = """import json, os, sys
import paths
if os.environ.get("FAKE_SHOW_HOOKS"):
    print(json.dumps({k: os.environ.get(k) for k in ("DEVKIT_DUMP_EXTRA", "DEVKIT_SUITES_PATH")}))
    sys.exit(0)
print(json.dumps({"argv": sys.argv[1:], "paths": paths.WHO}))
sys.exit(int(os.environ.get("FAKE_EXIT", "0")))
"""
CLEARED = ("MIGRATE_DEVKIT", "MIGRATE_PROJECT", "DEVKIT_ROOT", "DEVKIT_PROJECT", "FAKE_EXIT", "PYTHONPATH",
           "DEVKIT_DUMP_EXTRA", "DEVKIT_SUITES_PATH")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.game = self.dir("games", "g")
        os.makedirs(os.path.join(self.game, "mods"))
        os.makedirs(os.path.join(self.game, ".git"))
        patches = (mock.patch.dict(os.environ), mock.patch.object(ed, "CHECKOUT", self.dir("co", "migrate")))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        for key in CLEARED:
            os.environ.pop(key, None)

    def dir(self, *parts):
        d = os.path.join(self.tmp, *parts)
        os.makedirs(d, exist_ok=True)
        return d

    def fake(self, *parts):
        d = self.dir(*parts)
        for name, text in (("devkit.py", FAKE), ("paths.py", "WHO = 'devkit'\n")):
            with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                f.write(text)
        return d

    def runner(self, devkit, *names):
        """Give DEVKIT a headless/run.sh that mentions NAMES."""
        os.makedirs(os.path.join(devkit, "headless"), exist_ok=True)
        with open(os.path.join(devkit, "headless", "run.sh"), "w", encoding="utf-8") as f:
            f.write("".join("# %s\n" % n for n in names))

    def config(self, **data):
        with open(os.path.join(self.game, "migrate_project.json"), "w", encoding="utf-8") as f:
            json.dump(data, f)

    def locate(self):
        return ed.locate(paths.load(root=self.game))


class LocateTest(Base):
    def test_order(self):
        beside_game = self.fake("games", "devkit")
        self.assertEqual(self.locate(), beside_game)
        beside_checkout = self.fake("co", "devkit")
        self.assertEqual(self.locate(), beside_checkout)
        configured = self.fake("far", "configured")
        self.config(devkit_dir="../../far/configured")
        self.assertEqual(self.locate(), configured)
        os.environ["MIGRATE_DEVKIT"] = from_env = self.fake("far", "env")
        self.assertEqual(self.locate(), from_env)

    def test_config_expands_home(self):
        os.environ["HOME"] = self.tmp
        d = self.fake("dk")
        self.config(devkit_dir="~/dk")
        self.assertEqual(self.locate(), d)

    def test_wrong_setting_does_not_fall_through(self):
        self.fake("co", "devkit")
        self.config(devkit_dir="nowhere")
        with self.assertRaisesRegex(ed.NotFound, "devkit_dir.*nowhere"):
            self.locate()
        os.environ["MIGRATE_DEVKIT"] = self.dir("empty")
        with self.assertRaisesRegex(ed.NotFound, r"\$MIGRATE_DEVKIT.*empty"):
            self.locate()

    def test_absent_message_is_actionable(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(migrate.main(["--root", self.game, "devkit", "run", "HEAD"]), 2)
        for text in ("devkit not found", "MIGRATE_DEVKIT", "devkit_dir", os.path.join(self.tmp, "co", "devkit")):
            self.assertIn(text, err.getvalue())

    def test_bad_type(self):
        self.config(devkit_dir=3)
        with self.assertRaisesRegex(ValueError, "devkit_dir must be a string"):
            paths.load(root=self.game)


class CliTest(Base):
    def cli(self, *argv, cwd=None, **env):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **env)
        p = subprocess.run([sys.executable, os.path.join(TOOLS, "migrate.py")] + list(argv),
                           cwd=cwd or self.game, env=env, capture_output=True, text=True, timeout=60)
        out = json.loads(p.stdout) if p.stdout.startswith("{") else None
        return p.returncode, out, p.stderr

    def setUp(self):
        super().setUp()
        self.devkit = self.fake("far", "devkit")
        os.environ["MIGRATE_DEVKIT"] = self.devkit

    def test_words_pass_through_and_devkit_gets_its_own_paths(self):
        # PYTHONPATH offers migrate's modules; devkit's must still win.
        rc, out, err = self.cli("devkit", "remove", "--into", "d", "v1", PYTHONPATH=TOOLS)
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(out, {"argv": ["--root", self.game, "remove", "--into", "d", "v1"], "paths": "devkit"})

    def test_options_reach_devkit(self):
        for words in (["--help"], ["update", "--into", "d"], ["run", "v1", "x", "--", "--root", "y"]):
            rc, out, _ = self.cli("--root", self.game, "devkit", *words)
            self.assertEqual((rc, out["argv"]), (0, ["--root", self.game] + words))

    def test_inner_root_is_not_doubled(self):
        rc, out, _ = self.cli("devkit", "run", "--root=" + self.game, "v1")
        self.assertEqual(out["argv"], ["run", "--root=" + self.game, "v1"])

    def test_devkit_root_env_is_left_to_devkit(self):
        _, out, _ = self.cli("devkit", "suites", DEVKIT_ROOT=self.game)
        self.assertEqual(out["argv"], ["suites"])

    def test_exit_code(self):
        self.assertEqual(self.cli("devkit", "run", FAKE_EXIT="7")[0], 7)
        with contextlib.redirect_stdout(io.StringIO()):
            os.environ["FAKE_EXIT"] = "5"
            self.assertEqual(migrate.main(["--root", self.game, "devkit", "run"]), 5)

    def test_warns_about_folders_devkit_would_skip(self):
        self.runner(self.devkit, "DEVKIT_DUMP_EXTRA", "DEVKIT_SUITES_PATH")
        os.makedirs(os.path.join(self.game, "migration", "headless", "suites"))
        self.assertIn('set "headless_suites"', self.cli("devkit", "suites")[2])
        self.assertEqual(self.cli("devkit", "suites", "--help")[2], "")
        self.config(headless_suites="migration/headless/suites")
        self.assertEqual(self.cli("devkit", "suites")[2], "")

    def test_no_folder_warning_for_a_devkit_with_the_same_defaults(self):
        self.runner(self.devkit, "DEVKIT_DUMP_EXTRA", "DEVKIT_SUITES_PATH")
        os.makedirs(os.path.join(self.game, "migration", "headless", "suites"))
        with open(os.path.join(self.devkit, "paths.py"), "a", encoding="utf-8") as f:
            f.write("HEADLESS_BASES = ()\n")
        self.assertEqual(self.cli("devkit", "suites")[2], "")

    def test_warns_when_devkit_lacks_hooks(self):
        for words in (["run", "v1"], ["suites"]):
            err = self.cli("devkit", *words)[2]
            self.assertIn("DEVKIT_DUMP_EXTRA and DEVKIT_SUITES_PATH", err)
        self.assertEqual(self.cli("devkit", "remove", "v1")[2], "")
        self.runner(self.devkit, "DEVKIT_DUMP_EXTRA")
        err = self.cli("devkit", "run", "v1")[2]
        self.assertIn("DEVKIT_SUITES_PATH", err)
        self.assertNotIn("DEVKIT_DUMP_EXTRA", err)
        self.runner(self.devkit, "DEVKIT_DUMP_EXTRA", "DEVKIT_SUITES_PATH")
        self.assertEqual(self.cli("devkit", "run", "v1")[2], "")

    def test_devkit_gets_our_hooks_after_the_callers(self):
        mine = {"DEVKIT_DUMP_EXTRA": os.path.join(os.path.dirname(TOOLS), "dump_migrate.lua"),
                "DEVKIT_SUITES_PATH": os.path.join(TOOLS, "devkit_suites")}
        self.assertTrue(os.path.isfile(mine["DEVKIT_DUMP_EXTRA"]))
        self.assertTrue(os.path.isdir(mine["DEVKIT_SUITES_PATH"]))
        out = self.cli("devkit", "run", "v1", FAKE_SHOW_HOOKS="1")[1]
        self.assertEqual(out, mine)
        theirs = {k: "/x/other" for k in mine}
        out = self.cli("devkit", "run", "v1", FAKE_SHOW_HOOKS="1", **theirs)[1]
        self.assertEqual(out, {k: "/x/other:" + v for k, v in mine.items()})
        # Already listed: not repeated.
        out = self.cli("devkit", "run", "v1", FAKE_SHOW_HOOKS="1", **mine)[1]
        self.assertEqual(out, mine)

    def test_core_help_needs_no_devkit(self):
        os.environ["MIGRATE_DEVKIT"] = self.dir("empty")
        rc, _, err = self.cli("--help")
        self.assertEqual((rc, err), (0, ""))


class RunnerTest(Base):
    """headless/run.sh, the shim to devkit's runner."""

    SHIM = os.path.join(paths.TOOLS, "headless", "run.sh")

    def shim(self, *words, **env):
        return subprocess.run(["bash", self.SHIM, *words], cwd=self.game, env=dict(os.environ, **env),
                              capture_output=True, text=True)

    def devkit(self):
        d = self.fake("games", "devkit")
        self.runner(d, "DEVKIT_DUMP_EXTRA", "DEVKIT_SUITES_PATH")
        with open(os.path.join(d, "headless", "run.sh"), "a", encoding="utf-8") as f:
            f.write('echo "$DEVKIT_ROOT"; echo "$LUANTI_BIN"; echo "$DEVKIT_DUMP_EXTRA"\n'
                    'echo "$DEVKIT_SUITES_PATH"; echo "$*"; exit 3\n')
        return d

    def test_passes_root_binary_hooks_words_and_status(self):
        env = {"MIGRATE_DEVKIT": self.devkit(), "LUANTI_BIN": "/x/luantiserver"}
        r = self.shim("--bare", "g", "-", "boot_migrate", **env)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(r.stdout.splitlines(), [
            self.game, "/x/luantiserver", ed.DUMP_EXTRA, ed.SUITES, "--bare g - boot_migrate"])

    def test_missing_devkit_is_a_tool_error(self):
        r = self.shim(MIGRATE_DEVKIT=self.dir("nothing"))
        self.assertEqual(r.returncode, 2)
        self.assertIn("run.sh: tool error:", r.stderr)

    def test_env_keeps_callers_values_and_merges_conf(self):
        env = ed.runner_env({"DEVKIT_ROOT": "/a", "LUANTI_BIN": "/b", "DEVKIT_HEADLESS_CONF": "x = 1",
                             "MIGRATE_HEADLESS_CONF": "y = 2"}, "/other")
        self.assertEqual((env["DEVKIT_ROOT"], env["LUANTI_BIN"]), ("/a", "/b"))
        self.assertEqual(env["DEVKIT_HEADLESS_CONF"], "x = 1\ny = 2")


class SplitTest(unittest.TestCase):
    def test_split(self):
        for argv, head in ((["devkit", "-h"], 1), (["--root", "devkit", "devkit", "x"], 3),
                           (["--ro", "r", "devkit"], 3), (["--root=r", "devkit", "--root", "s"], 2)):
            self.assertEqual(migrate.split_devkit(argv), (argv[:head], argv[head:]), argv)
        self.assertEqual(migrate.split_devkit(["why", "devkit"]), (["why", "devkit"], []))


if __name__ == "__main__":
    unittest.main()
