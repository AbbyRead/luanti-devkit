"""bake.py generator: golden output, refusals, staleness after edits (T11).

Run: python3 migration/tests/test_bake_gen.py
Regenerate goldens after an intended change: UPDATE_GOLDEN=1 python3 <this file>
"""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
GOLDEN = os.path.join(HERE, "golden")
sys.path.insert(0, TOOLS)
import bake  # noqa: E402
import frontdoor  # noqa: E402
import modsrc  # noqa: E402
import manifest  # noqa: E402

M = """return {
    schema = 2,
    migrations = {
        { since = 48, swap = "m:old_cable", to = "m:cable", as = "node", note = "n" },
        { since = 48, swap = { "m:a", "m:b" }, to = "m:c", as = "item" },
        { since = 49, swap = "m:c", to = "m:d", as = "item" },
        { since = 49, as = "node", swap = "m:rm", to = "m:d" },
        { since = 49, swap = "m:nope", gone = "never shipped", decided = "2026-12-18" },
    },
}
"""
G = """return {
    schema = 2,
    when_setting = "g_on",
    migrations = {
        { since = 50, swap = "g:x", to = "g:y", as = "node" },
    },
}
"""
INERT = """return {
    schema = 2,
    migrations = {
        { since = 48, swap = "m:old_cable", to = "m:cable", as = "node" },
        { since = 48, as = "item", swap = "m:ghost", convert = "fix" },
    },
}
"""


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


class Gen(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.game_repo = self._tmp.name
        self.put("m", M)
        self.put("g", G)
        self.dest = os.path.join(self.game_repo, "mods", "legacy_content")

    def put(self, mod, text):
        write(os.path.join(self.game_repo, "mods", mod, "migrations.lua"), text)

    def bake(self, **kw):
        return bake.bake(self.game_repo, self.dest, 50, **kw)

    def read(self, name):
        with open(os.path.join(self.dest, name), encoding="utf-8") as f:
            return f.read()

    def golden(self, files, sub):
        for name, text in files.items():
            path = os.path.join(GOLDEN, sub, name)
            if os.environ.get("UPDATE_GOLDEN"):
                write(path, text)
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), text, "%s/%s differs from golden (UPDATE_GOLDEN=1)" % (sub, name))


class Golden(Gen):
    def test_guarded(self):
        self.golden(self.bake(), "bake_aliases")

    def test_no_guard(self):
        files = self.bake(guard=False)
        self.golden(files, "bake_no_guard")
        code = [ln for ln in files["init.lua"].splitlines() if not ln.startswith("--")]
        self.assertFalse([ln for ln in code if "migrate" in ln or "skip" in ln or "rawget" in ln])
        self.assertNotIn("optional_depends", files["mod.conf"])

    def test_written_files_match_returned(self):
        files = self.bake()
        for name, text in files.items():
            self.assertEqual(self.read(name), text)

    def test_rebake_is_identical(self):
        a = self.bake()
        self.assertEqual(self.bake(), a)

    def test_marker_is_valid_and_fresh(self):
        self.bake()
        b = bake.read(self.game_repo)
        self.assertEqual(b.problems, [])
        self.assertEqual(bake.staleness(self.game_repo, b), [])
        self.assertEqual(b.marker["names"], ["g:x", "m:a", "m:b", "m:c", "m:old_cable", "m:rm"])
        self.assertEqual(b.marker["game_version"], 50)
        for fname in ("init.lua", bake.FILE):
            self.assertTrue(self.read(fname).startswith(bake.HEADER))

    def test_chain_flattens_and_gate_wraps(self):
        init = self.bake()["init.lua"]
        self.assertIn('core.register_alias("m:a", "m:d")', init)
        self.assertIn('core.register_alias("m:c", "m:d")', init)
        self.assertIn('if core.settings:get_bool("g_on", false) then', init)

    def test_replaces_baked_entries_are_left_out(self):
        self.put("m", M.replace('as = "node", note = "n"', 'as = "node", replaces_baked = true'))
        self.assertNotIn("m:old_cable", self.bake()["init.lua"])


REMOVED = """return {
    schema = 2,
    migrations = {
        { since = 49, swap = "m:rm_node", to = "m:keep", as = "node", removed = true, lossy = "feature cut" },
        { since = 49, swap = { "m:rm_a", "m:rm_b" }, to = "m:keep_item", as = "item", removed = true },
    },
}
"""


class RemoveEntries(Gen):
    def setUp(self):
        super().setUp()
        self.put("m", REMOVED)
        self.put("g", G)

    def test_remove_bakes_as_plain_aliases(self):
        init = self.bake()["init.lua"]
        for old, new in (("m:rm_node", "m:keep"), ("m:rm_a", "m:keep_item"), ("m:rm_b", "m:keep_item")):
            self.assertIn('core.register_alias("%s", "%s")' % (old, new), init)

    def test_remove_names_are_in_marker_and_fresh(self):
        self.bake()
        b = bake.read(self.game_repo)
        self.assertEqual(b.problems, [])
        for n in ("m:rm_node", "m:rm_a", "m:rm_b"):
            self.assertIn(n, b.marker["names"])
        self.assertEqual(bake.staleness(self.game_repo, b), [])

    def test_removed_flag_changes_source_hash(self):
        self.bake()
        self.put("m", REMOVED.replace(", removed = true, lossy", ", lossy"))
        why = bake.staleness(self.game_repo)
        self.assertTrue(any("source_hash differs" in w for w in why), why)


class Refusals(Gen):
    def test_check_fails_after_manifest_edit_until_rebake(self):
        self.bake()
        self.assertEqual(bake.staleness(self.game_repo), [])
        self.put("m", M.replace('to = "m:cable"', 'to = "m:cable2"'))
        why = bake.staleness(self.game_repo)
        self.assertTrue(any("source_hash differs" in w for w in why), why)
        self.bake()
        self.assertEqual(bake.staleness(self.game_repo), [])

    def test_note_edit_keeps_bake_fresh(self):
        self.bake()
        self.put("m", M.replace('note = "n"', 'note = "other"'))
        self.assertEqual(bake.staleness(self.game_repo), [])

    def test_unbakeable_entries_refuse_unless_partial(self):
        self.put("m", INERT)
        with self.assertRaises(bake.BakeError) as cm:
            self.bake()
        self.assertIn("m: 1 ", str(cm.exception))
        self.assertIn("--allow-partial", str(cm.exception))
        self.assertIn("m:old_cable", self.bake(allow_partial=True)["init.lua"])
        self.assertNotIn("m:ghost", self.read("init.lua"))

    def test_manifest_errors_refuse(self):
        self.put("m", M.replace("since = 49, swap", "swap"))
        with self.assertRaises(bake.BakeError) as cm:
            self.bake()
        self.assertIn("cannot bake", str(cm.exception))

    def test_chain_across_gate_refused(self):
        self.put("g", G.replace('swap = "g:x", to = "g:y"', 'swap = "m:d", to = "m:final"').replace('as = "node"', 'as = "item"'))
        with self.assertRaises(bake.BakeError) as cm:
            self.bake()
        self.assertIn("crosses the gate", str(cm.exception))

    def test_conflicting_duplicate_refused_identical_deduped(self):
        self.put("g", G.replace('swap = "g:x", to = "g:y"', 'swap = "m:old_cable", to = "m:other"'))
        with self.assertRaises(bake.BakeError) as cm:
            self.bake()
        self.assertIn("also declared", str(cm.exception))
        self.put("g", G.replace('swap = "g:x", to = "g:y"', 'swap = "m:old_cable", to = "m:cable"'))
        self.assertEqual(self.bake()["init.lua"].count('"m:old_cable"'), 2)  # skip + register, once

    def test_hand_written_init_is_not_overwritten(self):
        write(os.path.join(self.dest, "init.lua"), "-- mine\n")
        with self.assertRaises(bake.BakeError):
            self.bake()
        self.assertEqual(self.read("init.lua"), "-- mine\n")
        self.bake(dry_run=True)

    def test_nothing_to_bake(self):
        self.put("m", 'return { schema = 2, migrations = {} }\n')
        self.put("g", 'return { schema = 2, migrations = {} }\n')
        with self.assertRaises(bake.BakeError):
            self.bake()

    def test_dry_run_writes_nothing(self):
        self.bake(dry_run=True)
        self.assertFalse(os.path.exists(self.dest))


class Cli(Gen):
    def setUp(self):
        super().setUp()
        modsrc.install_api(self.game_repo)
        subprocess.run(["git", "init", "-q", self.game_repo], check=True)

    def run_cli(self, *args):
        return subprocess.run(frontdoor.command("--game-repo", self.game_repo, *args), capture_output=True, text=True)

    def test_bake_command_and_stale_check_line(self):
        res = self.run_cli("bake", "--game-version", "50")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("6 names", res.stdout)
        self.assertEqual(bake.staleness(self.game_repo), [])
        self.put("m", M.replace('to = "m:cable"', 'to = "m:cable2"'))
        self.assertTrue(bake.staleness(self.game_repo))

    def test_needs_game_version(self):
        res = self.run_cli("bake")
        self.assertEqual(res.returncode, 2)
        self.assertIn("--game-version", res.stderr)

    def test_version_file(self):
        write(os.path.join(self.game_repo, "migration", "game_version.lua"), "return { version = 51, is_version_dev = true }\n")
        self.assertEqual(bake.read_game_version(os.path.join(self.game_repo, "migration", "game_version.lua")), 51)

    def test_refusal_exit_code(self):
        self.put("m", INERT)
        res = self.run_cli("bake", "--game-version", "50")
        self.assertEqual(res.returncode, 1)
        self.assertIn("not bakeable yet", res.stderr)


if __name__ == "__main__":
    unittest.main()
