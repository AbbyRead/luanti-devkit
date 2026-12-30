"""T12: bake of inert stand-ins and entity stubs; golden output and live-vs-baked harness.

Regenerate goldens after an intended change: UPDATE_GOLDEN=1 python3 <this file>
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
GOLDEN = os.path.join(HERE, "golden", "bake_inert_stub")
sys.path.insert(0, TOOLS)
import modsrc  # noqa: E402
import bake  # noqa: E402
import paths  # noqa: E402

FIXTURE = os.path.join(HERE, "fixtures", "bake_retire_stub.lua")
GLUE = {"recycle": "RECYCLE($name, $outputs, $type)", "status_mod": "where_from", "status_field": "where_from"}


class T12(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.game_repo = self._tmp.name
        os.makedirs(os.path.join(self.game_repo, "mods", "r"))
        shutil.copy(FIXTURE, os.path.join(self.game_repo, "mods", "r", "migrations.lua"))
        self.dest = os.path.join(self.game_repo, "mods", "legacy_content")

    def bake(self, **kw):
        kw.setdefault("glue", GLUE)
        return bake.bake(self.game_repo, self.dest, 50, **kw)

    def test_golden(self):
        for name, text in self.bake().items():
            path = os.path.join(GOLDEN, name)
            if os.environ.get("UPDATE_GOLDEN"):
                os.makedirs(GOLDEN, exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), text, name)

    def test_marker_fresh_and_names(self):
        self.bake()
        self.assertEqual(bake.staleness(self.game_repo), [])
        self.assertIn("r:visual", bake.read(self.game_repo).marker["names"])

    def test_no_guard_has_no_migrate_reference(self):
        files = self.bake(guard=False)
        code = [ln for ln in files["init.lua"].splitlines() if not ln.startswith("--")]
        bad = [ln for ln in code if "skip" in ln or "rawget" in ln or re.search(r"(?<![\w\[])migrate\s*[.=]", ln)]
        self.assertEqual(bad, [])
        self.assertIn('"[migrate] retired', files["init.lua"])  # log tags stay
        self.assertIn('get_translator("migrate")', files["init.lua"])
        self.assertNotIn("optional_depends", files["mod.conf"])

    def test_recycle_needs_glue_template(self):
        with self.assertRaises(bake.BakeError) as cm:
            self.bake(glue={})
        self.assertIn("baked_glue.recycle", str(cm.exception))

    def test_partial_skips_unbakeable_recycle_entries(self):
        init = self.bake(glue={}, allow_partial=True)["init.lua"]
        self.assertNotIn('"r:ele"', init)
        self.assertIn('"r:bare"', init)

    def test_glue_validation(self):
        for bad in ({"nope": 1}, {"recycle": "f($x)"}, {"status_mod": "m"}, {"dig_groups": "cracky"}):
            with self.assertRaises(bake.BakeError):
                bake.check_glue(bad)

    def test_project_loads_baked_glue(self):
        with open(os.path.join(self.game_repo, "migrate_project.json"), "w") as f:
            f.write('{"baked_glue": {"recycle": "x($name)"}}')
        self.assertEqual(paths.load(game_repo=self.game_repo).baked_glue, {"recycle": "x($name)"})

    @modsrc.needs_mod
    def test_mirrors_match_retire_lua(self):
        with open(os.path.join(modsrc.PATH, "retire.lua"), encoding="utf-8") as f:
            src = f.read()
        def block(name):
            return re.findall(r'"([a-z0-9_]+)"', re.search(name + r" = \{(.*?)\n\}", src, re.S).group(1))

        self.assertEqual(list(bake.RETIRE_VISUAL_KEYS), block("local VISUAL_KEYS"))
        self.assertEqual(list(bake.RETIRE_DIG_GROUPS), block("local DEFAULT_DIG_GROUPS"))


@modsrc.needs_mod
@unittest.skipUnless(shutil.which("luajit"), "luajit not on PATH (. lua-toolchain env.sh)")
class Equivalence(T12):
    def run_harness(self, init, *extra):
        cmd = ["luajit", os.path.join(HERE, "lua", "bake_equiv.lua"), "--migrate", modsrc.PATH, "--game-repo", self.game_repo, "--init", init, "--mods", "r", *extra]
        res = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_guarded_equals_live(self):
        self.bake()
        self.run_harness(os.path.join(self.dest, "init.lua"))

    def test_no_guard_equals_live_without_status_mod(self):
        files = self.bake(guard=False, glue={"recycle": GLUE["recycle"]})
        init = os.path.join(self.game_repo, "nog.lua")
        with open(init, "w") as f:
            f.write(files["init.lua"])
        self.run_harness(init, "--where-from", "0")

    def test_recycle_state_equals_live(self):
        self.bake()
        self.run_harness(os.path.join(self.dest, "init.lua"), "--state", "1")

    def test_custom_dig_groups(self):
        files = self.bake(glue=dict(GLUE, dig_groups=["cracky", "junk"]))
        init = os.path.join(self.game_repo, "dig.lua")
        with open(init, "w") as f:
            f.write(files["init.lua"])
        self.run_harness(init, "--dig-groups", "cracky,junk")

    def test_replaced_names_stand_down(self):
        self.bake()
        self.run_harness(os.path.join(self.dest, "init.lua"), "--replace", "r:disk,r:e1")


if __name__ == "__main__":
    unittest.main()
