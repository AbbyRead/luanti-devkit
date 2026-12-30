"""T15b: bake of item converters (join sweep and container LBMs), marker lbms, ledger and same-rev warnings.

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
GOLDEN = os.path.join(HERE, "golden", "bake_item")
FIX = os.path.join(HERE, "fixtures")
sys.path.insert(0, TOOLS)
import modsrc  # noqa: E402
import bake  # noqa: E402
import converter_lint  # noqa: E402
import manifest  # noqa: E402

GLUE = {"container_group": "grp"}


class Base:
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.game_repo = self._tmp.name
        modsrc.install(self.game_repo)
        self.mod = os.path.join(self.game_repo, "mods", "i")
        os.makedirs(self.mod)
        shutil.copy(os.path.join(FIX, "bake_item_manifest.lua"), os.path.join(self.mod, "migrations.lua"))
        shutil.copy(os.path.join(FIX, "bake_item_code.lua"), os.path.join(self.mod, "migrations_code.lua"))
        self.dest = os.path.join(self.game_repo, "mods", "legacy_content")
        self.ledger = os.path.join(self.game_repo, "ledger.txt")

    def bake(self, **kw):
        kw.setdefault("glue", GLUE)
        return bake.bake(self.game_repo, self.dest, 50, **kw)

    def edit(self, name, fn):
        path = os.path.join(self.mod, name)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        with open(path, "w", encoding="utf-8") as f:
            f.write(fn(text))

    def write_ledger(self, *lines):
        with open(self.ledger, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

    @modsrc.needs_mod
    def test_golden(self):
        files = self.bake()
        for name, text in files.items():
            if name == "sweep.lua":
                continue  # a copy of migrate's sweep.lua, checked below
            path = os.path.join(GOLDEN, name)
            if os.environ.get("UPDATE_GOLDEN"):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), text, name)

    @modsrc.needs_mod
    def test_sweep_is_a_verbatim_copy(self):
        files = self.bake()
        with open(os.path.join(modsrc.PATH, "sweep.lua"), encoding="utf-8") as f:
            src = f.read()
        self.assertTrue(files["sweep.lua"].startswith(bake.HEADER))
        self.assertTrue(files["sweep.lua"].endswith(src))

    @modsrc.needs_mod
    def test_marker_lists_lbms_names_and_converters(self):
        self.bake()
        marker = bake.read(self.game_repo).marker
        self.assertEqual(marker["lbms"], ["migrate:i_fix2_v1", "migrate:i_fix_gem_v2", "migrate:i_to_dust_v1"])
        self.assertEqual(marker["names"], ["i:old_dust", "i:old_dust2", "i:old_gem", "i:old_lone"])
        self.assertEqual(sorted(marker["converters"]), ["i/fix2", "i/fix_gem", "i/to_dust"])
        self.assertEqual(bake.staleness(self.game_repo), [])

    @modsrc.needs_mod
    def test_lbm_names_equal_live_names(self):
        lua = os.path.join(modsrc.PATH, "sweep.lua")
        with open(lua, encoding="utf-8") as f:
            self.assertIn('LBM_PREFIX .. entry.mod .. "_" .. entry.key .. "_v" .. entry.rev', f.read())
        mfs = manifest.find_manifests(self.game_repo)
        self.assertEqual(sorted(manifest.ledger_names(mfs)), sorted(bake.plan(self.game_repo, mfs, GLUE)["lbms"]))

    @modsrc.needs_mod
    def test_without_container_group_only_explicit_containers_get_an_lbm(self):
        self.bake(glue={})
        marker = bake.read(self.game_repo).marker
        self.assertEqual(marker["lbms"], ["migrate:i_fix_gem_v2"])
        self.assertIn('{ "i:chest" }', bake.render_init(bake.plan(self.game_repo, glue={}), True, {}))

    @modsrc.needs_mod
    def test_changed_sweep_source_makes_the_bake_stale(self):
        self.bake()
        alt = os.path.join(self.game_repo, "sweep_alt.lua")
        with open(os.path.join(modsrc.PATH, "sweep.lua"), encoding="utf-8") as f:
            text = f.read()
        with open(alt, "w", encoding="utf-8") as f:
            f.write(text.replace("M.STAMP_KEY = ", "M.STAMP_KEY2 = 1\nM.STAMP_KEY = "))
        old = bake.sweep_path
        bake.sweep_path = lambda game_repo: alt
        self.addCleanup(setattr, bake, "sweep_path", old)
        why = " ".join(bake.staleness(self.game_repo))
        self.assertIn("source_hash differs", why)
        self.assertIn("sweep.lua of the bake differs", why)

    def test_hash_without_item_entries_does_not_involve_the_sweep(self):
        # Existing bakes (aliases, stubs) keep their source_hash.
        self.edit("migrations.lua", lambda t: re.sub(r"\n        \{\n.*?\n        \},", "", t, flags=re.S))
        self.edit("migrations.lua", lambda t: re.sub(r"\n        \{ swap = \"i:old_lone\".*?\},", "", t))
        self.edit("migrations.lua", lambda t: t)  # no item entries are left
        with open(os.path.join(self.mod, "migrations.lua"), encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn("convert", text)
        before = bake.compute(self.game_repo)[0]
        old = bake.sweep_path
        bake.sweep_path = lambda game_repo: "/nonexistent"
        self.addCleanup(setattr, bake, "sweep_path", old)
        self.assertEqual(bake.compute(self.game_repo)[0], before)

    def test_gated_item_converter_is_not_bakeable(self):
        self.edit("migrations.lua", lambda t: t.replace("schema = 2,", 'schema = 2,\n    when_setting = "ported",'))
        with self.assertRaises(bake.BakeError) as cm:
            self.bake()
        self.assertIn("gated item converter", str(cm.exception))

    def test_missing_converter_id_blocks(self):
        self.edit("migrations_code.lua", lambda t: t.replace("fix_gem", "fix_other"))
        with self.assertRaises(bake.BakeError) as cm:
            self.bake()
        self.assertIn("converter 'fix_gem' is not a field", str(cm.exception))

    @modsrc.needs_mod
    def test_two_converters_for_one_name_both_bake(self):
        self.edit("migrations.lua", lambda t: t.replace('swap = "i:old_lone"', 'swap = "i:old_gem"'))
        files = self.bake()
        self.assertEqual(files["init.lua"].count('keep({ "i:old_gem" })'), 2)
        self.assertEqual(bake.parse_names(files["migrate_baked.lua"]).count("i:old_gem"), 1)

    def test_item_name_that_is_also_an_alias_is_an_error(self):
        self.edit("migrations.lua", lambda t: t.replace("    migrations = {", '    migrations = {\n        { swap = "i:old_gem", to = "i:gem", as = "item", since = 44 },'))
        with self.assertRaises(bake.BakeError) as cm:
            self.bake()
        self.assertIn("also declared by", str(cm.exception))

    @modsrc.needs_mod
    def test_replaces_baked_entry_is_left_out_but_keeps_its_ledger_name(self):
        self.edit("migrations.lua", lambda t: t.replace("since = 3 }", "since = 3, replaces_baked = true }"))
        self.write_ledger("migrate:i_fix2_v1")
        files = self.bake(ledger_path=self.ledger)
        self.assertNotIn("old_lone", files["init.lua"])
        self.assertNotIn("migrate:i_fix2_v1", files["migrate_baked.lua"])

    # ---- ledger

    def test_ledger_name_missing_from_the_bake_is_an_error(self):
        self.write_ledger("migrate:i_to_dust_v1", "migrate:i_gone_v1")
        with self.assertRaises(bake.BakeError) as cm:
            self.bake(ledger_path=self.ledger)
        self.assertIn("migrate:i_gone_v1", str(cm.exception))
        self.assertNotIn("i_to_dust_v1", str(cm.exception))

    @modsrc.needs_mod
    def test_higher_rev_keeps_an_older_ledger_name_valid(self):
        self.write_ledger("migrate:i_fix_gem_v1", "migrate:i_to_dust_v1")
        self.bake(ledger_path=self.ledger)

    @modsrc.needs_mod
    def test_entry_without_container_still_counts_for_the_ledger(self):
        self.write_ledger("migrate:i_to_dust_v1")
        self.bake(glue={}, ledger_path=self.ledger)  # dust registers no LBM, but is declared

    def test_ledger_with_hashes_still_reads_as_names(self):
        self.write_ledger("# head", "migrate:i_to_dust_v1 sha256:ab", "migrate:i_fix2_v1")
        self.assertEqual(manifest.read_ledger(self.ledger), {"migrate:i_to_dust_v1", "migrate:i_fix2_v1"})
        self.assertEqual(manifest.read_ledger_hashes(self.ledger)["migrate:i_to_dust_v1"], "sha256:ab")
        self.assertIsNone(manifest.read_ledger_hashes(self.ledger)["migrate:i_fix2_v1"])

    def test_ledger_write_records_hashes_and_keeps_old_ones(self):
        mfs = manifest.find_manifests(self.game_repo)
        hashes = bake.lbm_hashes(self.game_repo, mfs)
        self.write_ledger("migrate:i_to_dust_v1 sha256:keep")
        added = manifest.ledger_write(mfs, self.ledger, hashes)
        self.assertEqual(added, ["migrate:i_fix2_v1", "migrate:i_fix_gem_v2"])
        got = manifest.read_ledger_hashes(self.ledger)
        self.assertEqual(got["migrate:i_to_dust_v1"], "sha256:keep")
        self.assertEqual(got["migrate:i_fix_gem_v2"], hashes["migrate:i_fix_gem_v2"])

    # ---- converter_changed_same_rev

    def test_same_rev_warning_from_the_ledger(self):
        mfs = manifest.find_manifests(self.game_repo)
        manifest.ledger_write(mfs, self.ledger, bake.lbm_hashes(self.game_repo, mfs))
        self.assertEqual(bake.same_rev_warnings(self.game_repo, None, self.ledger), [])
        self.edit("migrations_code.lua", lambda t: t.replace('stack:set_name("i:gem")', 'stack:set_name("i:gem2")'))
        warns = bake.same_rev_warnings(self.game_repo, None, self.ledger)
        self.assertEqual(len(warns), 2)  # fix_gem and fix2 bodies both changed
        self.assertTrue(all(w.startswith("converter_changed_same_rev:") for w in warns))
        self.assertIn("migrate:i_fix_gem_v2", warns[0])
        self.assertIn("ledger", warns[0])

    def test_bumping_rev_ends_the_warning(self):
        mfs = manifest.find_manifests(self.game_repo)
        manifest.ledger_write(mfs, self.ledger, bake.lbm_hashes(self.game_repo, mfs))
        self.edit("migrations_code.lua", lambda t: t.replace('stack:set_name("i:gem")', 'stack:set_name("i:gem2")'))
        self.edit("migrations.lua", lambda t: t.replace("rev = 2", "rev = 3").replace('since = 3 }', "since = 3, rev = 2 }"))
        self.assertEqual(bake.same_rev_warnings(self.game_repo, None, self.ledger), [])

    @modsrc.needs_mod
    def test_same_rev_warning_from_the_marker(self):
        self.bake()
        self.assertEqual(bake.same_rev_warnings(self.game_repo, None, None, bake.read(self.game_repo)), [])
        self.edit("migrations_code.lua", lambda t: t.replace("DUST .. ", "DUST .. '' .. "))
        warns = bake.same_rev_warnings(self.game_repo, None, None, bake.read(self.game_repo))
        self.assertEqual(len(warns), 1)
        self.assertIn("migrate:i_to_dust_v1", warns[0])
        self.assertIn("bake marker", warns[0])

    @modsrc.needs_mod
    def test_bake_collects_same_rev_warnings_and_still_bakes(self):
        mfs = manifest.find_manifests(self.game_repo)
        manifest.ledger_write(mfs, self.ledger, bake.lbm_hashes(self.game_repo, mfs))
        self.edit("migrations_code.lua", lambda t: t.replace("DUST .. ", "DUST .. '' .. "))
        warns = []
        files = self.bake(ledger_path=self.ledger, warnings=warns)
        self.assertEqual(len(warns), 1)
        self.assertIn("init.lua", files)

    def test_ledger_check_reports_the_warning_and_exits_zero(self):
        mfs = manifest.find_manifests(self.game_repo)
        manifest.ledger_write(mfs, self.ledger, bake.lbm_hashes(self.game_repo, mfs))
        self.edit("migrations_code.lua", lambda t: t.replace("DUST .. ", "DUST .. '' .. "))
        mfs = manifest.find_manifests(self.game_repo)
        code, text = manifest.ledger_check(mfs, self.ledger, "ledger.txt", bake.lbm_hashes(self.game_repo, mfs))
        self.assertEqual(code, 0)
        self.assertIn("converter_changed_same_rev", text)

    # ---- mirrors

    @modsrc.needs_mod
    def test_helper_mirrors_register_lua(self):
        with open(os.path.join(modsrc.PATH, "register.lua"), encoding="utf-8") as f:
            src = f.read()

        def body(text, head):
            i = text.index(head)
            toks = [v for _, v, _ in converter_lint.tokens(text[i : text.index("\nend\n", i) + 4])]
            return toks[toks.index(")") + 1 :]  # past the function header

        rename = {"dd": "d", "SWEEP_LOG_INTERVAL": "LOG_INTERVAL"}
        for fn in ("counters_for", "log_failure"):
            mine = body(bake.ITEM_HELPER, "function d.register.%s(" % fn)
            live = body(src, "local function %s(" % fn)
            self.assertEqual([rename.get(t, t) for t in mine], live, fn)
        self.assertIn("local LOG_INTERVAL = 30", src)
        self.assertIn("local SWEEP_LOG_INTERVAL = 30", bake.ITEM_HELPER)

    @modsrc.needs_mod
    def test_lbm_registration_mirrors_register_lua(self):
        with open(os.path.join(modsrc.PATH, "register.lua"), encoding="utf-8") as f:
            src = f.read()
        frags = ('label = "migrate: " .. entry.label .. " item conversion"', 'name = ":" .. name,', "spec.name = name", "run_at_every_load = false")
        for frag in frags:
            self.assertIn(frag, src)
            self.assertIn(frag, bake.ITEM_HELPER)


class T15b(Base, unittest.TestCase):
    pass


LUAJIT = shutil.which("luajit")


@unittest.skipUnless(LUAJIT, "luajit not on PATH (. lua-toolchain env.sh)")
@modsrc.needs_mod
class Equivalence(Base, unittest.TestCase):
    def run_harness(self, init, *extra):
        cmd = [LUAJIT, os.path.join(HERE, "lua", "bake_equiv.lua"), "--migrate", modsrc.PATH, "--game-repo", self.game_repo, "--init", init, "--mods", "i", "--items", "1", *extra]
        res = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        return res.stdout

    def test_guarded_equals_live(self):
        self.bake()
        out = self.run_harness(os.path.join(self.dest, "init.lua"), "--container-group", "grp")
        self.assertIn("0 failures", out)

    def test_no_container_group_equals_live(self):
        self.bake(glue={})
        self.run_harness(os.path.join(self.dest, "init.lua"))

    def test_no_guard_equals_live(self):
        files = self.bake(guard=False)
        init = os.path.join(self.dest, "init.lua")
        with open(init, "w", encoding="utf-8") as f:
            f.write(files["init.lua"])
        self.run_harness(init, "--container-group", "grp")

    def test_replaced_entry_stands_down(self):
        self.bake()
        self.run_harness(os.path.join(self.dest, "init.lua"), "--container-group", "grp", "--replace", "i:old_gem")


if __name__ == "__main__":
    unittest.main()
