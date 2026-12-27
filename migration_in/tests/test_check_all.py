"""check_all.sh: dump discovery, ordering and the arguments each step gets.

A spy stands in for python3 (env PYTHON): it logs the arguments and, except for
dumplib.py and paths.py, answers with empty output, so the checks do not scan the repo.
Run: python3 mods/migrate/tools/tests/test_check_all.py
"""

import os
import shutil
import subprocess
import json
import sys
import tempfile
import unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dumplib  # noqa: E402
import hostgame  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(HERE)
REPO = os.path.dirname(os.path.dirname(os.path.dirname(TOOLS_DIR)))



def write_dump(folder, name, label, game_version=1):
    """Write a minimal dump; label None leaves meta.label out."""
    meta = {"game_version": game_version}
    if label is not None:
        meta["label"] = label
    path = os.path.join(folder, name)
    with open(path, "w") as f:
        json.dump({"meta": meta, "nodes": {"m:a": {"description": "X", "groups": {}}}, "lbms": [], "aliases": {}}, f)
    return path


SCRIPT = os.path.join(TOOLS_DIR, "check_all.sh")
SPY = """#!/bin/sh
case "$1" in
  *dumplib.py|*paths.py) exec python3 "$@" ;;
esac
printf '%s\\n' "$*" >> "$SPY_LOG"
exit 0
"""


@unittest.skipUnless(shutil.which("bash"), "needs bash")
class CheckAllTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = self._tmp.name
        self.addCleanup(self._tmp.cleanup)
        self.dumps = os.path.join(self.dir, "dumps")
        os.makedirs(self.dumps)
        self.spy = os.path.join(self.dir, "spy.sh")
        with open(self.spy, "w") as f:
            f.write(SPY)
        os.chmod(self.spy, 0o755)
        self.log = os.path.join(self.dir, "spy.log")

    def dump(self, label, gv=1):
        """The label equals the file name part. game_version is the same for all."""
        return write_dump(self.dumps, "registry_%s.json" % label, label, gv)

    def run_script(self, *args, spy=True, env=None):
        e = dict(os.environ, SPY_LOG=self.log, TMPDIR=self.dir)
        if spy:
            e["PYTHON"] = self.spy
        e.update(env or {})
        res = subprocess.run(["bash", SCRIPT, "-o", os.path.join(self.dir, "out")] + list(args),
                             capture_output=True, text=True, env=e, cwd=self.dir)
        calls = []
        if os.path.exists(self.log):
            with open(self.log) as f:
                calls = f.read().splitlines()
        return res, calls

    @staticmethod
    def basenames(call):
        return [os.path.basename(a) for a in call.split() if a.endswith(".json")]

    def call(self, calls, script):
        hits = [c for c in calls if " %s" % script in " " + c.replace(TOOLS_DIR + "/", "")]
        self.assertEqual(len(hits), 1, (script, calls))
        return hits[0]

    def four(self):
        # sort -V would put registry_2.1.json before registry_2.json.
        return [self.dump(x) for x in ("HEAD", "3", "2.1", "2")]

    def test_directory_ordered_by_label(self):
        self.four()
        res, calls = self.run_script("-d", self.dumps)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Dumps: 4 found, in order: 2, 2.1, 3, HEAD (oldest 2, newest HEAD)", res.stdout)
        order = ["registry_2.json", "registry_2.1.json", "registry_3.json", "registry_HEAD.json"]
        self.assertEqual(self.basenames(self.call(calls, "registry_diff.py")), order)
        self.assertEqual(self.basenames(self.call(calls, "compat_inventory.py")), order)

    def test_registry_diff_gets_every_dump_in_order_and_keep_order(self):
        self.four()
        _, calls = self.run_script("-d", self.dumps)
        diff = self.call(calls, "registry_diff.py")
        self.assertIn("--keep-order", diff)  # check_all already ordered them

    def test_manifest_step_gets_every_older_dump(self):
        self.four()
        _, calls = self.run_script("-d", self.dumps)
        args = self.call(calls, "manifest.py --old").split()
        olds = [os.path.basename(args[i + 1]) for i, a in enumerate(args) if a == "--old"]
        self.assertEqual(olds, ["registry_2.json", "registry_2.1.json", "registry_3.json"])
        self.assertEqual(os.path.basename(args[args.index("--new") + 1]), "registry_HEAD.json")

    def test_ledger_step_runs_the_check(self):
        self.four()
        res, calls = self.run_script("-d", self.dumps)
        self.assertTrue(self.call(calls, "manifest.py --ledger").endswith("--ledger check"))
        self.assertIn("[2f]", res.stdout)

    def test_alias_lint_and_leftover_use_the_newest(self):
        self.four()
        _, calls = self.run_script("-d", self.dumps)
        self.assertEqual(self.basenames(self.call(calls, "alias_lint.py")), ["registry_HEAD.json"])
        self.assertIn("registry_HEAD.json", self.basenames(self.call(calls, "leftover_names.py")))

    def test_positional_files_are_ordered_by_label_too(self):
        files = self.four()
        res, calls = self.run_script(*files)
        self.assertIn("oldest 2, newest HEAD", res.stdout)
        self.assertEqual(self.basenames(self.call(calls, "registry_diff.py"))[:2], ["registry_2.json", "registry_2.1.json"])

    def test_k_keeps_the_given_order(self):
        files = [self.dump("3"), self.dump("2")]
        res, calls = self.run_script("-k", *files)
        self.assertIn("oldest 3, newest 2", res.stdout)
        self.assertEqual(self.basenames(self.call(calls, "registry_diff.py")), ["registry_3.json", "registry_2.json"])

    def test_one_dump_skips_the_diff(self):
        self.dump("HEAD")
        res, calls = self.run_script("-d", self.dumps)
        self.assertIn("[2a]", res.stdout)
        self.assertIn("SKIPPED", res.stdout)
        self.assertFalse([c for c in calls if "registry_diff.py" in c])

    def test_missing_dump_dir_means_source_only(self):
        res, calls = self.run_script("-d", os.path.join(self.dir, "nope"))
        self.assertIn("Dumps: none in", res.stdout)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.basenames(self.call(calls, "compat_inventory.py")), [])

    def test_label_clash_falls_back_to_file_names(self):
        a = write_dump(self.dumps, "registry_2.json", "dev")
        b = write_dump(self.dumps, "registry_1.json", "dev")
        res, calls = self.run_script(a, b)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("in order: 1, 2 (oldest 1, newest 2)", res.stdout)
        self.assertEqual(self.basenames(self.call(calls, "registry_diff.py")), ["registry_1.json", "registry_2.json"])

    def test_unresolvable_label_clash_is_a_failure(self):
        a = write_dump(self.dumps, "registry_x.json", "dev")
        os.makedirs(os.path.join(self.dir, "other"))
        b = write_dump(os.path.join(self.dir, "other"), "registry_x.json", "dev")
        res, _ = self.run_script(a, b)
        self.assertEqual(res.returncode, 2)
        self.assertIn("appears twice", res.stderr)

    @hostgame.needs_host
    def test_default_dump_dir_is_util_migration_dumps(self):
        """No -d, no files: the repo's own dumps, real scripts, nothing mocked."""
        res, _ = self.run_script(spy=False)
        self.assertIn(res.returncode, (0, 1), res.stderr)
        first = res.stdout.splitlines()[0]
        # Expect every release tag that has a dump, in version order, then HEAD.
        tags = dumplib.release_tags(hostgame.ROOT)[0]
        dumps = os.path.join(hostgame.ROOT, "util", "migration", "dumps")
        labels = [t for t in tags if os.path.isfile(os.path.join(dumps, "registry_%s.json" % t))] + ["HEAD"]
        n = len(labels)
        self.assertTrue(first.startswith("Dumps: %d found, in order: %s " % (n, ", ".join(labels))), first)
        self.assertIn("%d dumps, %d pairs" % (n, n), res.stdout)
        with open(os.path.join(self.dir, "out", "2a.md")) as f:
            self.assertIn("# Registry diff: " + " -> ".join(labels), f.read())


if __name__ == "__main__":
    unittest.main()
