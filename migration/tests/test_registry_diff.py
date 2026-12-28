"""Run: python3 migration/tests/test_registry_diff.py"""

import contextlib
import io
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import registry_diff  # noqa: E402


def run(*extra, old="fixture_old.json", new="fixture_new.json"):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = registry_diff.main([os.path.join(HERE, old), os.path.join(HERE, new), *extra])
    return code, buf.getvalue()


class RegistryDiffTest(unittest.TestCase):
    def test_classes(self):
        code, out = run()
        self.assertEqual(code, 1)
        for row in (
            "| aliased | `m:renamed` | node | -> m:target, target exists |",
            "| UNCOVERED | `m:chained` | node | alias chain to m:final (chain via m:hop): the engine resolves one hop |",
            "| aliased | `m:dropped` | node | -> (empty target) |",
            "| UNCOVERED | `m:dangling` | node | alias target missing: m:nowhere |",
            "| UNCOVERED | `m:lost` | node | no alias, no LBM |",
            "| UNCOVERED | `m:gone` | entity | entity gone, no stub |",
            "| LBM | `m:lbm_exact` | node | m:fix_exact |",
            "| LBM | `m:lbm_group` | node | m:fix_group |",
            "| stubbed entity | `m:stubby` | entity | callbacks now: on_activate |",
        ):
            self.assertIn(row, out)
        self.assertNotIn("`m:full`", out.split("## Changed")[0])
        self.assertNotIn("`m:tubed`", out)

    def test_changed(self):
        _, out = run()
        changed = out.split("## Changed")[1]
        self.assertIn("`m:regroup`: cracky:3->2; +new_g=1; -old_g", changed)
        self.assertIn("`m:retext`: description", changed)
        self.assertIn("`m:stack`: stack_max:99->64", changed)
        self.assertIn("`m:moved`: modname:m->m2", changed)
        self.assertNotIn("`m:tagged`", changed)

    def test_strict_desc(self):
        _, out = run("--strict-desc")
        self.assertIn("`m:tagged`: description", out)

    def test_exit_zero_when_covered(self):
        code, out = run(old="fixture_new.json", new="fixture_new.json")
        self.assertEqual(code, 0)
        self.assertIn("Removed or stubbed names: 0", out)

    def test_bad_input(self):
        for name in ("no_such_file.json", "leftover_names.txt"):
            err = io.StringIO()
            with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as ctx:
                run(old=name)
            self.assertEqual(ctx.exception.code, 2)
            self.assertTrue(err.getvalue().startswith("registry_diff: "))
            self.assertNotIn("Traceback", err.getvalue())


if __name__ == "__main__":
    unittest.main()
