"""devkit must not depend on the migrate toolset.

Its name may appear in docs, specs, migration/ and the marked sections of
dump.lua and suite load;
elsewhere only the compatibility names remain.
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUN_SH = os.path.join(ROOT, "headless", "run.sh")

# Old names devkit still accepts. Anything else naming migrate is a regression.
COMPAT = re.compile(
    r"\"MIGRATE_\" \+ name|MIGRATE_(\*|PROJECT|HEADLESS_PORT|HEADLESS_CONF|FIXTURE_MAX_KB|FIXTURE_NAMES|<name>)"
    r"|migrate_(project\.json|devkit_lib|selftest|dump|load|fixture)"
    r"|migrate_\(selftest\|dump\|load\|fixture\)|\(devkit\|migrate\)_selftest"
    r'|"migrate_" \.\. rest|to migrate_\*')

# Places that serve the mod by design.
ALLOWED_DIRS = ("tests/", "spec/", "migration/", "headless/spec/", "games/skyblock_zero/spec/")
# The migration suites sit with the other built-in suites.
ALLOWED_FILES = tuple("headless/devkit_suites/%s.lua" % name for name in (
    "boot_migrate", "boot_ported", "boot_ported_defs", "dump_defs",
    "migrate_status", "probe", "probe_defs", "retire_textures"))
# Game-side migration driver, kept with that game's suites.
ALLOWED_FILES += ("games/skyblock_zero/util_headless/placement.py",)
SECTION = re.compile(r"^-- BEGIN migrate section.*?^-- END migrate section$", re.M | re.S)

# Answers the probes run.sh makes, then saves what the server would have seen.
FAKE_SERVER = """#!/bin/sh
case $1 in --version|--help) exit 0 ;; esac
while [ $# -gt 0 ]; do
    case $1 in --config) conf=$2 ;; --world) world=$2 ;; esac
    shift
done
cp "$conf" "$SEEN/server.conf"
cp -a "$world" "$SEEN/world"
"""


class NamesTest(unittest.TestCase):
    def test_only_compatibility_names_remain(self):
        listed = subprocess.run(["git", "-C", ROOT, "ls-files"], capture_output=True, text=True)
        if listed.returncode != 0:
            self.skipTest("not a git checkout")
        bad = []
        for name in listed.stdout.splitlines():
            if name.startswith(ALLOWED_DIRS) or name in ALLOWED_FILES or name.endswith(".md"):
                continue
            if "migrate" in name:
                bad.append(name)
            with open(os.path.join(ROOT, name), encoding="utf-8", errors="replace") as f:
                text = f.read()
                if name in ("dump.lua", "headless/selftest/suites/load.lua"):
                    # Blank the section but keep the line numbers.
                    text = SECTION.sub(lambda m: "\n" * m.group().count("\n"), text)
                for number, line in enumerate(text.splitlines(), 1):
                    if re.search("migrate", COMPAT.sub("", line), re.IGNORECASE):
                        bad.append("%s:%d: %s" % (name, number, line.strip()))
        self.assertEqual(bad, [])


@unittest.skipUnless(shutil.which("bash") and shutil.which("timeout"), "needs bash and timeout")
class RunShCompatTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.write("game/game.conf", "title = t\n")
        os.makedirs(os.path.join(self.tmp, "game", "mods"))
        os.makedirs(os.path.join(self.tmp, "seen"))
        os.chmod(self.write("server", FAKE_SERVER), 0o755)

    def write(self, name, text):
        path = os.path.join(self.tmp, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        return path

    def read(self, name):
        with open(os.path.join(self.tmp, "seen", name)) as f:
            return f.read()

    def run_sh(self, *args, **env):
        base = {k: v for k, v in os.environ.items() if not k.startswith(("DEVKIT_", "MIGRATE_"))}
        base.update(LUANTI_BIN=os.path.join(self.tmp, "server"), SEEN=os.path.join(self.tmp, "seen"),
                    TMPDIR=self.tmp, **env)
        return subprocess.run(["bash", RUN_SH, "--bare"] + list(args), env=base,
                              capture_output=True, text=True, timeout=60)

    def test_old_names_from_old_callers(self):
        world = os.path.dirname(self.write("old/world.mt", "gameid = x\nload_mod_migrate_selftest = true\n"))
        self.write("old/worldmods/migrate_selftest/init.lua", "")
        res = self.run_sh(os.path.join(self.tmp, "game"), world,
                          MIGRATE_HEADLESS_PORT="30999", MIGRATE_HEADLESS_CONF="migrate_load_phase = extras")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("devkit_load_phase = extras", self.read("server.conf"))
        self.assertNotIn("migrate", self.read("world/world.mt"))
        self.assertEqual(os.listdir(os.path.join(self.tmp, "seen", "world", "worldmods")), ["devkit_selftest"])

    def test_suite_defs_depends_reaches_mod_conf(self):
        self.write("suites/fx.lua", "")
        self.write("suites/fx_defs.lua", "-- depends: alpha, beta\n")
        res = self.run_sh("--suites-dir", os.path.join(self.tmp, "suites"),
                          os.path.join(self.tmp, "game"), "-", "fx")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("\noptional_depends = alpha, beta\n", self.read("world/worldmods/devkit_selftest/mod.conf"))

    def test_dump_extras_are_copied_in_order(self):
        one = self.write("x y/one.lua", "return 1\n")
        two = self.write("two.lua", "return 2\n")
        res = self.run_sh(os.path.join(self.tmp, "game"), DEVKIT_DUMP_EXTRA=one + "::" + two)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual((self.read("world/dump_extra_1.lua"), self.read("world/dump_extra_2.lua")),
                         ("return 1\n", "return 2\n"))
        self.assertIn("devkit_dump_extra_count = 2", self.read("server.conf"))

    def test_missing_dump_extra_stops_before_launch(self):
        res = self.run_sh(os.path.join(self.tmp, "game"), DEVKIT_DUMP_EXTRA="/nowhere.lua")
        self.assertEqual(res.returncode, 2)
        self.assertIn("dump extra not found: /nowhere.lua", res.stderr)
        self.assertEqual(os.listdir(os.path.join(self.tmp, "seen")), [])

    def test_suites_path_supplies_suite_defs_and_conf(self):
        self.write("tool suites/ts.lua", "return function() return true end\n")
        self.write("tool suites/ts_defs.lua", "-- depends: alpha\n-- conf: tool_flag = true\n")
        path = os.path.join(self.tmp, "tool suites")
        res = self.run_sh(os.path.join(self.tmp, "game"), "-", "ts", DEVKIT_SUITES_PATH=path,
                          DEVKIT_HEADLESS_CONF="tool_flag = false")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("return function", self.read("world/suites_path_1/ts.lua"))
        self.assertIn("\noptional_depends = alpha\n", self.read("world/worldmods/devkit_selftest/mod.conf"))
        conf = self.read("server.conf")
        self.assertIn("devkit_selftest_path_count = 2", conf)  # plus the built-in dir
        self.assertLess(conf.index("tool_flag = true"), conf.index("tool_flag = false"))

    def test_missing_suites_path_dir_stops_before_launch(self):
        res = self.run_sh(os.path.join(self.tmp, "game"), DEVKIT_SUITES_PATH="/nowhere")
        self.assertEqual(res.returncode, 2)
        self.assertIn("suites path dir not found: /nowhere", res.stderr)


if __name__ == "__main__":
    unittest.main()
