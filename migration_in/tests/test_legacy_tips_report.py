"""Legacy tooltip report logic. Run: python3 mods/migrate/tools/tests/test_legacy_tips_report.py"""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import legacy_tips_report as lt  # noqa: E402

DESC = "\\27(T@legacy_content)(Legacy) \\27FName\\27E\\27E\\n\\27(c@#0080ffff)Legacy\\27(c@#fff)"
RENDERED = "(Legacy) Name\nLegacy"


def item(name, recycle=True, outputs=("a:b",), **extra):
    base = {
        "name": name,
        "kind": "craft",
        "description_raw": DESC,
        "description_rendered": RENDERED,
        "description_lines": 2,
        "balanced": True,
        "on_recycle_form": "list" if recycle else "none",
        "recycle_type": "crushing" if recycle else None,
        "recycle_outputs": list(outputs) if recycle else None,
        "recycle_crafts": [{"type": "crushing", "output": list(outputs)}] if recycle else [],
        "craftguide_name": DESC,
        "in_all_items": True,
        "in_most_everything": False,
        "not_in_creative_inventory": 1,
    }
    base.update(extra)
    return base


def doc(items, synthetic=False):
    meta = {"label": "x", "engine": "5", "synthetic_only": synthetic, "load_order": {"legacy_content": 1}}
    return {"meta": meta, "items": items}


class LegacyTipsReport(unittest.TestCase):
    def test_findings_confirm_duplicate_line(self):
        text = "\n".join(lt.findings(doc([item("a:x"), item("a:y", recycle=False)])))
        self.assertIn("S1 confirmed: 2 of 2", text)
        self.assertIn("S2 confirmed: 2 of 2", text)
        self.assertIn("1 of 2 items have a recycle craft; 0 tooltips mention recycling; claim disagrees with the craft for 1", text)
        self.assertIn("0 disagree", text)

    def test_mismatch_is_listed(self):
        bad = item("a:bad", recycle_crafts=[])
        text = "\n".join(lt.findings(doc([bad])))
        self.assertIn("1 disagree with the registered crafts (`a:bad`)", text)

    def test_status_word_is_not_silent(self):
        said = item("a:said", description_rendered="(Legacy) Name\nRetired. Does nothing.")
        text = "\n".join(lt.findings(doc([said])))
        self.assertIn("S2 resolved: 0 of 1", text)

    def test_differences(self):
        a, b = doc([item("a:x"), item("a:y")]), doc([item("a:x", stack_max=1)])
        self.assertEqual(lt.differences(a, a), [])
        self.assertEqual(lt.differences(a, b), ["`a:x` differs between runs", "`a:y` only in the off run"])

    def test_render_marks_synthetic_and_stays_short(self):
        d = doc([item("a:x")], synthetic=True)
        text = lt.render(d, d)
        self.assertIn("synthetic harness items only", text)
        self.assertIn("Identical item lists", text)
        findings = text.split("## Findings")[1].strip().split("\n")
        self.assertLessEqual(len(findings), 10)


if __name__ == "__main__":
    unittest.main()
