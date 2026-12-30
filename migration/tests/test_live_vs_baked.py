"""live_vs_baked.py: variant cutting and result normalizing (no engine).

Run: python3 migration/tests/test_live_vs_baked.py
"""

import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "headless"))
import live_vs_baked as lvb  # noqa: E402


def write(path, text=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


class VariantTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.src = os.path.join(self._tmp.name, "game")
        m = os.path.join(self.src, "mods")
        write(os.path.join(m, "migrate", "mod.conf"), "name = migrate\n")
        write(os.path.join(m, "migrate", "init.lua"))
        write(os.path.join(m, "migrate", "dump.lua"), "-- tool\n")
        write(os.path.join(m, "glue", "mod.conf"), "name = glue\ndepends = migrate, base\n")
        write(os.path.join(m, "glue", "init.lua"))
        write(os.path.join(m, "glue", "adapter.lua"), "-- kept\n")
        write(os.path.join(m, "tools", "mod.conf"), "name = tools\ndepends = base, glue\noptional_depends = migrate?\n")
        write(os.path.join(m, "legacy_content", "mod.conf"), "optional_depends = migrate\n")
        write(os.path.join(self.src, ".git", "HEAD"))

    def tearDown(self):
        self._tmp.cleanup()

    def variant(self, name):
        dst = os.path.join(self._tmp.name, name)
        return dst, lvb.make_variant(self.src, dst, name, glue=["glue"])

    def test_live_drops_only_the_baked_mod(self):
        dst, cut = self.variant("live")
        self.assertEqual(cut, ["legacy_content"])
        self.assertFalse(os.path.exists(os.path.join(dst, "mods", "legacy_content")))
        self.assertTrue(os.path.exists(os.path.join(dst, "mods", "migrate", "init.lua")))
        self.assertFalse(os.path.exists(os.path.join(dst, ".git")))

    def test_baked_strips_api_and_glue_but_keeps_files(self):
        dst, cut = self.variant("baked")
        self.assertEqual(cut, ["glue", "migrate"])
        m = os.path.join(dst, "mods")
        for name in cut:
            self.assertFalse(os.path.exists(os.path.join(m, name, "mod.conf")))
            self.assertFalse(os.path.exists(os.path.join(m, name, "init.lua")))
        self.assertTrue(os.path.exists(os.path.join(m, "migrate", "dump.lua")))
        self.assertTrue(os.path.exists(os.path.join(m, "glue", "adapter.lua")))
        self.assertTrue(os.path.exists(os.path.join(m, "legacy_content", "mod.conf")))
        with open(os.path.join(m, "tools", "mod.conf")) as f:
            conf = f.read()
        self.assertIn("depends = base\n", conf)
        self.assertIn("optional_depends = \n", conf)
        self.assertNotIn("migrate", conf.replace("name", ""))
        self.assertNotIn("glue", conf)

    def test_untouched_and_empty_dep_lines_stay_as_written(self):
        self.assertEqual(lvb.strip_deps("depends =\noptional_depends = a,b\n", {"x"}), "depends =\noptional_depends = a,b\n")

    def test_both_is_a_plain_copy(self):
        dst, cut = self.variant("both")
        self.assertEqual(cut, [])
        self.assertTrue(os.path.exists(os.path.join(dst, "mods", "glue", "mod.conf")))


class CompareTest(unittest.TestCase):
    def test_registry_ignores_modname_and_migrate_keys(self):
        a = {"meta": {"label": "a"}, "migrate": {"x": 1}, "nodes": {"n": {"modname": "m1", "tiles": ["t"]}}}
        b = {"meta": {"label": "b"}, "nodes": {"n": {"modname": "legacy_content", "tiles": ["t"]}}}
        self.assertEqual(lvb.diff(lvb.norm_registry(a), lvb.norm_registry(b)), [])

    def test_diff_names_the_path(self):
        a = {"aliases": {"o": "n1"}, "nodes": {"x": 1}}
        b = {"aliases": {"o": "n2"}, "nodes": {}}
        self.assertEqual(
            lvb.diff(a, b),
            [("/aliases/o", "differs"), ("/nodes/x", "only left")],
        )

    def test_container_tag_is_ignored_when_the_baked_mod_does_not_read_it(self):
        tag = ("/nodes/m:box/groups/grp", "only left")
        other = [("/nodes/m:box/groups/cracky", "only left"), ("/nodes/m:bin/groups/grp", "only right")]
        self.assertEqual(lvb.split_tags([tag, *other], "grp", "-- aliases only"), (other, [tag]))

    def test_container_tag_counts_when_a_baked_lbm_watches_the_group(self):
        d = [("/nodes/m:box/groups/grp", "only left")]
        self.assertEqual(lvb.split_tags(d, "grp", 'nodenames = { "group:grp" }'), (d, []))

    def test_no_container_group_ignores_nothing(self):
        d = [("/nodes/m:box/groups/grp", "only left")]
        self.assertEqual(lvb.split_tags(d, None, ""), (d, []))

    def test_verify_drops_run_paths_and_order(self):
        a = {"checks": {"c": True}, "drifts": ["b", "a"], "gaps": ["e /tmp/x1/mods/m/f.lua:1"], "mismatches": []}
        b = {"checks": {"c": True}, "drifts": ["a", "b"], "gaps": ["e /var/y/mods/m/f.lua:1"], "mismatches": []}
        self.assertEqual(lvb.norm_verify(a), lvb.norm_verify(b))

    def test_verify_notices_a_new_mismatch(self):
        a = {"mismatches": ["node at 0,0,0: want a, got b"]}
        self.assertNotEqual(lvb.norm_verify(a), lvb.norm_verify({"mismatches": []}))

    def test_verify_compares_wrong_list_contents(self):
        same = {"mismatches": ["list main at 0,0,0 (m:box) differs"]}
        a = dict(same, actual_lists=["0,0,0 main: m:a=1"])
        b = dict(same, actual_lists=["0,0,0 main: m:b=1"])
        self.assertNotEqual(lvb.norm_verify(a), lvb.norm_verify(b))

    def test_verify_compares_converted_entities(self):
        a = {"actual_entities": ["m:rock emitter"]}
        for other in (["m:rock matter_blob"], ["m:rock emitter"] * 2, []):
            self.assertNotEqual(lvb.norm_verify(a), lvb.norm_verify({"actual_entities": other}))
        self.assertEqual(lvb.norm_verify({"actual_entities": None}), lvb.norm_verify({}))


if __name__ == "__main__":
    unittest.main()
