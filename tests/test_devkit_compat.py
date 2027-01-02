"""Run: python3 tests/test_devkit_compat.py"""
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

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import devkit_compat  # noqa: E402
import devkit_fixture  # noqa: E402
import devkit_release  # noqa: E402
import devkit_run as dr  # noqa: E402
import test_devkit_fixture as tf  # noqa: E402
import test_devkit_run as tr  # noqa: E402

REUSED = "Item definition table was reused between registrations"
ERROR_LOG = "x: ERROR[Main]: ModError: a.lua:\nx: ERROR[Main]: a.lua:1: %s. This is broken: a:b\n" % REUSED
WARNING_LOG = "x: WARNING[Main]: %s: a:b\n" % REUSED


class Compat(unittest.TestCase):
    def test_install_and_remove(self):
        with tempfile.TemporaryDirectory() as world:
            devkit_compat.install(world, devkit_compat.parse(" reused_defs ,"))
            mod = os.path.join(world, "worldmods", "devkit_compat")
            with open(os.path.join(mod, "init.lua")) as f:
                self.assertIn("function core.register_item", f.read())
            devkit_compat.install(world, [])
            self.assertFalse(os.path.exists(mod))

    def test_unknown_name_is_a_usage_error(self):
        with self.assertRaises(ValueError):
            devkit_compat.parse("nope")
        with self.assertRaises(dr.UsageError):
            dr.parse_args(["--compat", "nope", "HEAD"])

    def test_the_result_line_says_so(self):
        res = {"outcome": "ok", "kind": "", "reason": "", "compat": "reused_defs"}
        self.assertIn("(with compat: reused_defs)", dr.format_line("1", "boot", res))


# As much of builtin's register_item as the shim meets.
ENGINE_STUB = """
core = {registered_items = {}, registered_nodes = {}, registered_craftitems = {},
        registered_tools = {}, nodedef_default = {}, log = function() end}
function table.copy(t)
    local out = {}
    for k, v in pairs(t) do
        out[k] = type(v) == "table" and table.copy(v) or v
    end
    return out
end
function core.register_item(name, def)
    local mt = getmetatable(def)
    assert(not (mt and mt.__index == core.nodedef_default), "reused")
    def.name = name
    setmetatable(def, {__index = core.nodedef_default, __newindex = function() end})
    core.registered_items[name], core.registered_nodes[name] = def, def
end
"""

REUSE = """
local def = {type = "node", mesh = "one", groups = {a = 1}}
core.register_item("m:a", def)
def.mesh, def.groups.a = "two", 2
core.register_item("m:b", def)
def.mesh, def.groups.a = "three", 3
core.register_item("m:c", def)
def.mesh = "late"
for _, name in ipairs({"m:a", "m:b", "m:c"}) do
    local got = core.registered_items[name]
    assert(got == core.registered_nodes[name])
    print(got.name, got.mesh, got.groups.a)
end
"""


@unittest.skipIf(not shutil.which("luajit"), "luajit is not installed")
class ReusedDefs(unittest.TestCase):
    def test_each_registration_keeps_what_it_had_then(self):
        with open(os.path.join(devkit_compat.DIR, "reused_defs.lua")) as f:
            shim = f.read()
        with tempfile.NamedTemporaryFile("w", suffix=".lua") as script:
            script.write(ENGINE_STUB + shim + REUSE)
            script.flush()
            out = subprocess.run(["luajit", script.name], capture_output=True, text=True, check=True).stdout
        self.assertEqual(out.split("\n")[:3], ["m:a\tone\t1", "m:b\ttwo\t2", "m:c\tthree\t3"])


class Suggest(unittest.TestCase):
    def test_match_and_no_match(self):
        self.assertEqual(devkit_compat.suggest(ERROR_LOG), "reused_defs")
        self.assertEqual(devkit_compat.suggest("x: ERROR[Main]: something else\n"), "")
        self.assertEqual(devkit_compat.suggest(""), "")

    def test_shim_already_on(self):
        self.assertEqual(devkit_compat.suggest(ERROR_LOG, " reused_defs "), "")

    def test_warning_lines_do_not_count(self):
        self.assertEqual(devkit_compat.suggest(WARNING_LOG), "")

    def test_a_second_shim_needs_only_its_file(self):
        with tempfile.TemporaryDirectory() as shims:
            shutil.copy(os.path.join(devkit_compat.DIR, "reused_defs.lua"), shims)
            with open(os.path.join(shims, "fake.lua"), "w") as f:
                f.write("-- A fake.\n-- match: Fake one\n-- match: Fake two\nlocal x\n-- match: Body\n")
            with mock.patch.object(devkit_compat, "DIR", shims):
                self.assertEqual(devkit_compat.suggest("Fake two"), "fake")
                self.assertEqual(devkit_compat.suggest("Body"), "")
                self.assertEqual(devkit_compat.suggest("Fake one\n" + ERROR_LOG), "fake,reused_defs")
                hint = devkit_compat.suggest("Fake one\n" + ERROR_LOG, "reused_defs")
                self.assertEqual(hint, "fake")
                self.assertTrue(devkit_compat.hint_text(hint, "reused_defs").endswith("--compat fake,reused_defs"))


class OlderEngine(unittest.TestCase):
    ENGINE = "LUANTI_BIN=$(devkit engine %s)"

    def shims(self, **headers):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, head in headers.items():
            with open(os.path.join(tmp.name, name + ".lua"), "w") as f:
                f.write("%s\nlocal x\n-- older-engine: 1.0.0\n" % head)
        patch = mock.patch.object(devkit_compat, "DIR", tmp.name)
        patch.start()
        self.addCleanup(patch.stop)

    def test_reused_defs_names_one_on_the_same_line(self):
        for how in ("retry with --compat ", "set DEVKIT_COMPAT="):
            hint = devkit_compat.hint_text("reused_defs", how=how)
            self.assertIn(how + "reused_defs", hint)
            self.assertIn(self.ENGINE % "5.17.0", hint)
            self.assertNotIn("\n", hint)

    def test_only_the_leading_comment_block_counts(self):
        self.shims(a="-- A.")
        self.assertEqual(devkit_compat.older_engine(["a"]), "")
        self.assertNotIn("devkit engine", devkit_compat.hint_text("a"))

    def test_several_shims_take_the_oldest(self):
        self.shims(a="-- older-engine: 5.17.0", b="-- older-engine: 5.9.1", c="-- C.")
        self.assertEqual(devkit_compat.older_engine(["a", "b"]), "5.9.1")
        # One shim without the line: no engine is known to handle its error.
        self.assertEqual(devkit_compat.older_engine(["a", "c"]), "")

    def test_an_enabled_shim_does_not_count(self):
        self.shims(a="-- older-engine: 5.17.0", c="-- C.")
        self.assertIn(self.ENGINE % "5.17.0", devkit_compat.hint_text("a", "c"))
        self.assertNotIn("devkit engine", devkit_compat.hint_text("c", "a"))


class RunHint(tr.Base):
    def main(self, ex, env=None):
        out = io.StringIO()
        environ = dict(os.environ, **(env or {}))
        if not env:
            environ.pop(devkit_compat.ENV, None)
        with mock.patch.dict(os.environ, environ, clear=True), contextlib.redirect_stdout(out):
            dr.main(["--out", self.out, "v1"], game_repo=self.game_repo, project=self.project,
                    git_fn=tr.FakeGit(), exec_fn=ex)
        with open(os.path.join(self.out, "v1.boot.outcome.json")) as f:
            return out.getvalue(), json.load(f)

    def test_failed_run_gets_the_hint(self):
        out, doc = self.main(tr.FakeExec(log=ERROR_LOG, status="1"))
        self.assertEqual(doc["outcome"], "unbootable")
        self.assertEqual(doc["compat_hint"], "reused_defs")
        self.assertIn("retry with --compat reused_defs, or rerun with LUANTI_BIN=$(devkit engine 5.17.0)\n", out)
        self.assertNotIn("compat", doc)

    def test_match_beyond_the_reason(self):
        log = "x: ERROR[Main]: ModError: first\n" + "x: ACTION[Main]: filler\n" * 500 + ERROR_LOG
        self.assertEqual(self.main(tr.FakeExec(log=log, status="1"))[1]["compat_hint"], "reused_defs")

    def test_no_match(self):
        out, doc = self.main(tr.FakeExec(log="x: ERROR[Main]: other\n", status="1"))
        self.assertNotIn("compat_hint", doc)
        self.assertNotIn("hint:", out)

    def test_shim_already_on(self):
        out, doc = self.main(tr.FakeExec(log=ERROR_LOG, status="1"), {devkit_compat.ENV: "reused_defs"})
        self.assertNotIn("compat_hint", doc)
        self.assertNotIn("hint:", out)

    def test_passing_run_with_the_warning(self):
        out, doc = self.main(tr.FakeExec(result={"ok": True}, log=WARNING_LOG + ERROR_LOG))
        self.assertEqual(doc["outcome"], "ok")
        self.assertNotIn("compat_hint", doc)
        self.assertNotIn("hint:", out)


class ReleaseHint(unittest.TestCase):
    def build(self, log, report=None):
        def fake_exec(cmd, env, cwd, timeout, out):
            with open(cmd[cmd.index("--logfile") + 1], "w") as f:
                f.write(log)
            if report:
                with open(os.path.join(cmd[cmd.index("--world") + 1], "showcase_report.txt"), "w") as f:
                    f.write(report)

        def fake_export(game_repo, ref, dest, profile, **_):
            return "singlenode"

        with tempfile.TemporaryDirectory() as into, \
                mock.patch.object(devkit_release, "export_game", fake_export), \
                mock.patch.dict(os.environ, {devkit_compat.ENV: ""}):
            for sub in ("games", "worlds"):
                os.makedirs(os.path.join(into, sub))
            return devkit_release.build(into, "v1", into, "srv", [], "0,0,0", 10, exec_fn=fake_exec)

    def test_failed_builds(self):
        for report in (None, "FAIL broken"):
            result = self.build(ERROR_LOG, report)
            self.assertTrue(result.startswith("FAIL"), result)
            self.assertIn("\n  hint: ", result)

    def test_ok_build_and_other_errors(self):
        self.assertNotIn("hint:", self.build(ERROR_LOG, "OK built"))
        self.assertNotIn("hint:", self.build("x: ERROR[Main]: other\n"))


class FixtureHint(tf.Base):
    def exec_with_log(self, status, name):
        inner = tf.FakeFixtureExec(status=status)

        def run(cmd, env, cwd, timeout, out_path):
            world = os.path.join(env["TMPDIR"], "devkit_headless.x", "world")
            os.makedirs(world, exist_ok=True)
            with open(os.path.join(env["TMPDIR"], "devkit_headless.x", name), "w") as f:
                f.write(ERROR_LOG)
            return inner(cmd, env, cwd, timeout, out_path)
        return run

    def test_server_logs_are_searched_and_the_hint_is_cached(self):
        for name in ("console.txt", os.path.join("world", "debug.txt")):
            res = self.go(self.exec_with_log(1, name), rebuild=True, env={})
            self.assertEqual(res["compat_hint"], "reused_defs", name)
        self.assertIn("set DEVKIT_COMPAT=reused_defs", devkit_fixture.report_line(res))
        self.assertEqual(self.go(tf.FakeFixtureExec(), env={})["compat_hint"], "reused_defs")

    def test_passing_fixture(self):
        res = self.go(self.exec_with_log(0, "console.txt"), env={})
        self.assertNotIn("compat_hint", res)

    def test_failed_dump_passes_its_hint_on(self):
        def run_fn(*a, **kw):
            return {"outcome": "unbootable", "reason": "boom", "compat_hint": "reused_defs"}
        res = self.go(tf.FakeFixtureExec(), run_fn=run_fn, env={})
        self.assertEqual(res["compat_hint"], "reused_defs")


if __name__ == "__main__":
    unittest.main()
