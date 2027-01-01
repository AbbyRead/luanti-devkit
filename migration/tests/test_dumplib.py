"""Dump identity and ordering. Run: python3 migration/tests/test_dumplib.py"""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import dumplib  # noqa: E402


def dump(label=None, game_version=None):
    meta = {}
    if label is not None:
        meta["label"] = label
    if game_version is not None:
        meta["game_version"] = game_version
    return {"meta": meta, "nodes": {}, "lbms": []}


class OrderTest(unittest.TestCase):
    def order(self, labels, **kw):
        got, why = dumplib._order([(l, l + ".json", {}) for l in labels], kw.get("keep_order", False), None)
        return [l for l, _ in got], why

    def test_numeric_not_lexical(self):
        got, why = self.order(["3", "2.1", "HEAD", "1", "2", "2.10", "2.9"])
        self.assertEqual(got, ["1", "2", "2.1", "2.9", "2.10", "3", "HEAD"])
        self.assertEqual(why, "")

    def test_head_is_last_in_any_case(self):
        got, _ = self.order(["head", "9", "100"])
        self.assertEqual(got, ["9", "100", "head"])

    def test_non_versioned_label_keeps_given_order(self):
        got, why = self.order(["3", "dev", "1"])
        self.assertEqual(got, ["3", "dev", "1"])
        self.assertIn("dev", why)
        got, _ = self.order(["new", "old"])
        self.assertEqual(got, ["new", "old"])

    def test_keep_order_flag(self):
        got, why = self.order(["3", "1", "2"], keep_order=True)
        self.assertEqual(got, ["3", "1", "2"])
        self.assertEqual(why, "--keep-order")

    def test_is_versioned(self):
        for ok in ("1", "v1", "v1.0", "2.1", "HEAD", "head", "1.2.3"):
            self.assertTrue(dumplib.is_versioned(ok), ok)
        for bad in ("dev", "old", "2-rc1", "1234", "20240101", "", "2."):
            self.assertFalse(dumplib.is_versioned(bad), bad)


class IdentityTest(unittest.TestCase):
    def test_label_wins_over_game_version(self):
        # Release 2 reports game_version 1: only the label tells it from 1.
        self.assertEqual(dumplib.dump_label(dump("2", 1), "registry_x.json"), "2")

    def test_falls_back_to_file_stem(self):
        self.assertEqual(dumplib.dump_label(dump(None, 1), "dumps/registry_2.1.json"), "2.1")
        self.assertEqual(dumplib.dump_label(dump(""), "dumps/registry_HEAD.json"), "HEAD")
        self.assertEqual(dumplib.dump_label(dump(None), "tests/fixture_old.json"), "fixture_old")
        self.assertEqual(dumplib.stem_label("dumps/history/3.json"), "3")


class LoadTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = self._tmp.name
        self.addCleanup(self._tmp.cleanup)

    def put(self, name, data):
        path = os.path.join(self.dir, name)
        with open(path, "w") as f:
            json.dump(data, f)
        return path

    def test_directory_is_ordered_by_label_not_file_name(self):
        # `sort -V` on the file names puts registry_2.1.json before registry_2.json.
        self.put("registry_2.1.json", dump("2.1", 2.1))
        self.put("registry_2.json", dump("2", 1))
        self.put("registry_HEAD.json", dump("HEAD", 49))
        self.put("registry_1.json", dump("1", 1))
        os.makedirs(os.path.join(self.dir, "history"))
        self.put("history/3.json", {"meta": {"label": "3"}, "names": []})  # not a full dump: skipped
        dumps, why = dumplib.load_ordered([self.dir])
        self.assertEqual([d["_label"] for d in dumps], ["1", "2", "2.1", "HEAD"])
        self.assertEqual(why, "")

    def test_old_full_folder_is_refused(self):
        os.makedirs(os.path.join(self.dir, "full"))
        top = self.put("registry_1.json", dump("1", 1))
        self.assertEqual(dumplib.expand_inputs([self.dir]), [top])  # an empty full/ is fine
        self.put("full/registry_1.json", dump("1", 1))
        with self.assertRaisesRegex(dumplib.DumpError, "old dump layout: 1 dumps"):
            dumplib.expand_inputs([self.dir])

    def test_release_tags_are_every_version_tag_in_order(self):
        repo = os.path.join(self.dir, "repo")
        os.makedirs(repo)
        git = ["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "tag.gpgSign=false",
               "-c", "commit.gpgSign=false"]
        for args in (["init", "-q"], ["commit", "-qm", "x", "--allow-empty"]):
            subprocess.run(git + args, check=True)
        for tag in ("3", "9", "2.1", "100", "1.2", "2", "old_hotfix"):
            subprocess.run(git + ["tag", tag], check=True)
        self.assertEqual(dumplib.release_tags(repo), (["1.2", "2", "2.1", "3", "9", "100"], ["old_hotfix"]))
        self.put("registry_9.json", dump("9", 9))
        gaps = dumplib.tag_gaps(repo, self.dir)
        self.assertIn("1.2, 2, 2.1, 3, 100", gaps[0])
        self.assertIn("old_hotfix", gaps[1])
        self.assertEqual(dumplib.release_tags(self.dir), ([], []))  # not a repo of its own

    def test_two_dumps_with_same_game_version_stay_distinct(self):
        a = self.put("a.json", dump("1", 1))
        b = self.put("b.json", dump("2", 1))
        dumps, _ = dumplib.load_ordered([b, a])
        self.assertEqual([d["_label"] for d in dumps], ["1", "2"])

    def test_fixture_labels_keep_cli_order(self):
        a = self.put("a.json", dump("old"))
        b = self.put("b.json", dump("new"))
        dumps, why = dumplib.load_ordered([b, a])
        self.assertEqual([d["_label"] for d in dumps], ["new", "old"])
        self.assertIn("non-versioned", why)

    def test_duplicate_labels_fall_back_to_file_names(self):
        a = self.put("registry_1.json", dump("dev"))
        b = self.put("registry_2.json", dump("dev"))
        c = self.put("registry_3.json", dump("dev"))
        dumps, _ = dumplib.load_ordered([c, a, b])
        self.assertEqual([d["_label"] for d in dumps], ["1", "2", "3"])
        dumps, _ = dumplib.load_ordered([a, b])
        self.assertEqual([d["_label"] for d in dumps], ["1", "2"])

    def test_unresolvable_duplicate_labels(self):
        sub = os.path.join(self.dir, "sub")
        os.makedirs(sub)
        a = self.put("registry_x.json", dump("dev"))
        b = os.path.join(sub, "registry_x.json")
        with open(b, "w") as f:
            json.dump(dump("dev"), f)
        with self.assertRaises(dumplib.DumpError) as ctx:
            dumplib.load_ordered([a, b])
        self.assertIn("appears twice", str(ctx.exception))
        dumplib.load_ordered([a, a])  # a file against itself is allowed

    def test_bad_input(self):
        bad = os.path.join(self.dir, "bad.json")
        with open(bad, "w") as f:
            f.write("not json")
        for path in (bad, os.path.join(self.dir, "missing.json")):
            with self.assertRaises(dumplib.DumpError):
                dumplib.load_ordered([path])
        empty = os.path.join(self.dir, "empty")
        os.makedirs(empty)
        with self.assertRaises(dumplib.DumpError):
            dumplib.expand_inputs([empty])

    def test_check_callback(self):
        a = self.put("a.json", {"meta": {"label": "1"}})

        def check(data):
            if "nodes" not in data:
                raise ValueError("no nodes")

        with self.assertRaises(dumplib.DumpError) as ctx:
            dumplib.load_ordered([a], check=check)
        self.assertIn("no nodes", str(ctx.exception))

    def test_cli_prints_ordered_paths(self):
        for label in ("3", "2.1", "2", "1", "HEAD"):
            self.put("registry_%s.json" % label, dump(label))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = dumplib.main(["--labels", self.dir])
        self.assertEqual(code, 0)
        got = [line.split("\t")[0] for line in out.getvalue().splitlines()]
        self.assertEqual(got, ["1", "2", "2.1", "3", "HEAD"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            dumplib.main(["--keep-order", os.path.join(self.dir, "registry_3.json"), os.path.join(self.dir, "registry_1.json")])
        self.assertEqual([os.path.basename(p) for p in out.getvalue().split()], ["registry_3.json", "registry_1.json"])

    def test_cli_error_exit_code(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = dumplib.main([os.path.join(self.dir, "missing.json")])
        self.assertEqual(code, 2)
        self.assertTrue(err.getvalue().startswith("dumplib: "))


class FieldTest(unittest.TestCase):
    def test_an_absent_key_is_unknown_before_schema_3(self):
        for schema in (None, 1, 2):
            self.assertEqual(dumplib.field({}, "light_source", schema), (False, None))
        self.assertEqual(dumplib.field({}, "light_source", 3), (True, 0))
        self.assertEqual(dumplib.field({"light_source": 5}, "light_source", 2), (True, 5))
        self.assertEqual(dumplib.field({}, "drop", 3), (False, None))


class NormalizeTest(unittest.TestCase):
    LINE = '    "%s": {"description":"X\\nStores %s\\nY"},'

    def test_battery_unit_is_canonical(self):
        for name in ("sbz_power:creative_battery", "sbz_power:real_creative_battery"):
            got = dumplib.normalize_text(self.LINE % (name, "1000 MCj"))
            self.assertEqual(got, self.LINE % (name, "1 GCj"))

    def test_other_names_and_canonical_form_untouched(self):
        other = self.LINE % ("sbz_power:battery", "1000 MCj")
        self.assertEqual(dumplib.normalize_text(other), other)
        canon = self.LINE % ("sbz_power:creative_battery", "1 GCj")
        self.assertEqual(dumplib.normalize_text(canon), canon)


if __name__ == "__main__":
    unittest.main()
