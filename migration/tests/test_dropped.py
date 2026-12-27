"""The `dropped` kind in manifest.py and the scripts. Run: python3 mods/migrate/tools/tests/test_dropped.py"""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import alias_lint  # noqa: E402
import compat_inventory  # noqa: E402
import leftover_names  # noqa: E402
import manifest  # noqa: E402
import registry_diff  # noqa: E402
import hostgame  # noqa: E402

DROP = (
    '{ since = 3, swap = { "m:gone", "m:gone_ent" },'
    ' gone = "dev tool", decided = "2026-12-11" }'
)


def capture(fn, argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = fn(argv)
    return code, buf.getvalue()


def dump(nodes=(), entities=(), aliases=None):
    return {
        "meta": {"label": "t"},
        "nodes": {n: {"description": "x", "groups": {}} for n in nodes},
        "entities": {e: {"callbacks": ["on_activate"], "modname": "m"} for e in entities},
        "aliases": aliases or {},
        "lbms": [],
    }


class DroppedTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        self.addCleanup(self._tmp.cleanup)

    def manifest(self, body, mod="m"):
        path = os.path.join(self.root, "mods", mod)
        os.makedirs(path, exist_ok=True)
        with open(os.path.join(path, "migrations.lua"), "w") as f:
            f.write("return { schema = 2, migrations = { %s } }\n" % body)

    def write(self, name, data):
        path = os.path.join(self.root, name)
        with open(path, "w") as f:
            json.dump(data, f)
        return path

    def lint(self, body, **kw):
        self.manifest(body)
        return manifest.lint(manifest.find_manifests(self.root), self.root, **kw)

    # ------------------------------------------------------------ manifest.py

    def test_valid_entry(self):
        self.assertEqual(self.lint(DROP), [])
        entry = manifest.find_manifests(self.root)[0].entries[0]
        self.assertEqual(entry.dropped(), ["m:gone", "m:gone_ent"])
        self.assertEqual(entry.froms(), [])
        self.assertEqual(sorted(manifest.dropped_names([entry])), ["m:gone", "m:gone_ent"])

    def test_required_fields_and_types(self):
        cases = {
            "no names": '{ since = 1, gone = "r", decided = "2026-12-11" }',
            "no decided": '{ since = 1, swap = "m:a", gone = "r" }',
            "bad date": '{ since = 1, swap = "m:a", gone = "r", decided = "12/11/2026" }',
            "bad month": '{ since = 1, swap = "m:a", gone = "r", decided = "2026-13-01" }',
            "reason not text": '{ since = 1, swap = "m:a", gone = 5, decided = "2026-12-11" }',
            "no since": '{ swap = "m:a", gone = "r", decided = "2026-12-11" }',
            "foreign field": '{ since = 1, swap = "m:a", gone = "r", decided = "2026-12-11", to = "m:b" }',
        }
        for label, body in cases.items():
            codes = [f[2] for f in self.lint(body)]
            self.assertIn("schema", codes, label)

    def test_blank_reason_is_a_warning(self):
        found = self.lint('{ since = 1, swap = "m:a", gone = " ", decided = "2026-12-11" }')
        self.assertEqual([(f[0], f[2]) for f in found], [("warning", "reason_blank")])
        self.assertEqual(len(manifest.find_manifests(self.root)[0].entries), 1)

    def test_name_in_another_entry_is_an_error(self):
        body = DROP + ',\n{ swap = "m:old", to = "m:gone", as = "node", since = 3 }'
        found = self.lint(body)
        self.assertEqual([f[2] for f in found], ["dropped_conflict"])
        # Order does not matter, and a second dropped entry counts too.
        body = '{ swap = "m:gone", to = "m:new", as = "node", since = 3 },\n' + DROP
        self.assertEqual([f[2] for f in self.lint(body)], ["dropped_conflict"])
        twin = DROP.replace('"m:gone", ', "")
        self.assertEqual([f[2] for f in self.lint(DROP + ",\n" + twin)], ["dropped_conflict"])

    def test_group_targets_are_not_names(self):
        body = DROP + ',\n{ as = "item", since = 3, swap = "m:keep", convert = "x", containers = "group:g" }'
        self.assertNotIn("dropped_conflict", [f[2] for f in self.lint(body)])

    def test_dump_checks(self):
        self.manifest(DROP)
        mfs = manifest.find_manifests(self.root)
        bad = dump(nodes=["m:gone"], entities=["m:gone_ent"], aliases={"m:gone": "m:gone"})
        codes = sorted(f[2] for f in manifest.lint(mfs, self.root, new_dump=bad))
        self.assertEqual(codes, ["dropped_aliased", "dropped_registered", "dropped_registered"])
        self.assertEqual(manifest.lint(mfs, self.root, new_dump=dump()), [])
        old = dump(nodes=["m:gone"], entities=["m:gone_ent"])
        self.assertEqual(manifest.lint(mfs, self.root, old_dumps=[old], new_dump=dump()), [])
        found = manifest.lint(mfs, self.root, old_dumps=[dump(nodes=["m:gone"])])
        self.assertEqual([f[2] for f in found], ["from_unseen"])
        self.assertIn("m:gone_ent", found[0][3])

    # ------------------------------------------------------------ registry_diff.py

    def test_registry_diff_class_and_exit_code(self):
        self.manifest(DROP)
        old = self.write("old.json", dump(nodes=["m:gone", "m:keep"], entities=["m:gone_ent"]))
        new = self.write("new.json", dump(nodes=["m:keep"]))
        code, out = capture(registry_diff.main, [old, new, "--root", self.root])
        self.assertEqual(code, 0)
        self.assertIn("| dropped | `m:gone` | node | m/dropped m:gone at mods/m/migrations.lua:", out)
        self.assertIn("dev tool", out)
        self.assertIn("| dropped | `m:gone_ent` | entity |", out)
        self.assertIn("dropped 2", out.split("\n")[2])
        self.assertIn("UNCOVERED 0", out)

    def test_registry_diff_still_fails_for_uncovered(self):
        self.manifest(DROP)
        old = self.write("old.json", dump(nodes=["m:gone", "m:lost"]))
        new = self.write("new.json", dump())
        code, out = capture(registry_diff.main, [old, new, "--root", self.root])
        self.assertEqual(code, 1)
        self.assertIn("| UNCOVERED | `m:lost` |", out)

    def test_registry_diff_without_manifests(self):
        self.manifest(DROP)
        old = self.write("old.json", dump(nodes=["m:gone"]))
        new = self.write("new.json", dump())
        code, out = capture(registry_diff.main, [old, new, "--root", self.root, "--no-manifests"])
        self.assertEqual(code, 1)
        self.assertIn("| UNCOVERED | `m:gone` |", out)

    # ------------------------------------------------------------ alias_lint.py

    def test_alias_lint_flags_old_name_and_target(self):
        self.manifest(DROP)
        aliases = {"m:gone": "m:keep", "m:other": "m:gone", "m:via": "m:other", "m:fine": "m:keep"}
        path = self.write("d.json", dump(nodes=["m:keep"], aliases=aliases))
        code, out = capture(alias_lint.main, [path, "--root", self.root])
        self.assertEqual(code, 1)
        section = out.split("## Aliases that involve a dropped name")[1].split("\n## ")[0]
        self.assertIn("(3)", out)
        self.assertIn("`m:gone` -> `m:keep`: old name is dropped by m/dropped m:gone", section)
        self.assertIn("`m:other` -> `m:gone`: target `m:gone` is dropped by m/dropped m:gone", section)
        self.assertIn("`m:via` -> `m:other`: target `m:gone` is dropped by m/dropped m:gone", section)
        self.assertNotIn("m:fine", section)

    def test_alias_lint_static_and_clean(self):
        self.manifest(DROP + ',\n{ swap = "m:old", to = "m:new", as = "node", since = 3 }')
        with open(os.path.join(self.root, "mods", "m", "init.lua"), "w") as f:
            f.write('core.register_alias("m:gone", "m:new")\n')
        code, out = capture(alias_lint.main, ["--root", self.root])
        self.assertEqual(code, 1)
        self.assertIn("Aliases that involve a dropped name (1)", out)
        os.remove(os.path.join(self.root, "mods", "m", "init.lua"))
        code, out = capture(alias_lint.main, ["--root", self.root])
        self.assertEqual(code, 0)
        self.assertIn("Aliases that involve a dropped name (0)", out)

    # ------------------------------------------------------------ leftover_names.py

    def test_leftover_names_scans_references_and_hides_the_manifest(self):
        self.manifest(DROP)
        with open(os.path.join(self.root, "mods", "m", "init.lua"), "w") as f:
            f.write('core.register_craft({ output = "m:keep", recipe = { { "m:gone" } } })\n')
        code, out = capture(leftover_names.main, ["--manifests", "--root", self.root])
        self.assertIn("Names checked: 2 ", out)
        self.assertEqual(code, 1)
        self.assertIn("init.lua:1", out)
        self.assertNotIn("migrations.lua", out)
        code, out = capture(leftover_names.main, ["--manifests", "--root", self.root, "--show-compat"])
        self.assertIn("manifest entry", out)

    def test_leftover_names_clean_when_only_the_manifest_mentions_it(self):
        self.manifest(DROP)
        code, out = capture(leftover_names.main, ["--manifests", "--root", self.root])
        self.assertEqual(code, 0)
        self.assertIn("Names with only hidden compat references", out)

    # ------------------------------------------------------------ compat_inventory.py

    def test_compat_inventory_lists_dropped(self):
        self.manifest(DROP)
        absent = self.write("a.json", dump(nodes=["m:keep"]))
        code, out = capture(compat_inventory.main, ["--root", self.root])
        row = next(ln for ln in out.splitlines() if ln.startswith("| m/dropped m:gone |"))
        self.assertIn("| dropped |", row)
        self.assertIn("dev tool", row)
        self.assertIn("| no dump |", row)
        code, out = capture(compat_inventory.main, [absent, "--root", self.root])
        self.assertIn("| absent |", next(ln for ln in out.splitlines() if ln.startswith("| m/dropped m:gone |")))
        live = self.write("b.json", dump(nodes=["m:gone"]))
        code, out = capture(compat_inventory.main, [live, "--root", self.root])
        self.assertIn("| still in dump |", next(ln for ln in out.splitlines() if ln.startswith("| m/dropped m:gone |")))

    # ------------------------------------------------------------ the real repo

    @hostgame.needs_host
    def test_real_declarations(self):
        root = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
        if not os.path.isdir(os.path.join(root, "mods", "migrate")):
            self.skipTest("not inside the game repo")
        entries = manifest.active(manifest.find_manifests(root))
        names = manifest.dropped_names(entries)
        want = ["stairs:leveled_tool", "sbz_stairs:leveled_tool"] + ["screwdriver:screwdriver%d" % i for i in range(1, 5)]
        want += ["voxelmodel:table", "voxelmodel:voxel", "voxelmodel:cat", "sbz_power:interactor", "sbz_logic_devices:hologram"]
        self.assertEqual(sorted(names), sorted(want))
        for name in want:
            self.assertFalse(names[name].gated, name)
            self.assertTrue(names[name].get("reason").strip(), name)
        for name in want:
            self.assertEqual(names[name].mod, "game_migrate", name)


if __name__ == "__main__":
    unittest.main()
