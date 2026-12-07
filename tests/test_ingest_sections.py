"""Tests of the section index, version diff and impact analysis (evplatform/ingest/sections.py)."""
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from evplatform.ingest import sections as s  # noqa: E402

DOC_V1 = """Table of contents
1. Introduction ........ 3
2. Messages ........ 5
OCPP 2.0.1 Edition 4 - © Open Charge Alliance 2025 3/10
1. Introduction
Intro text.
2. Messages
2.1. Reset
Reset text one.
2.2. Heartbeat
Heartbeat text.
B01 - Cold Boot
B01.FR.01 The station sends BootNotification.
B01.FR.02 The CSMS answers.
3. Station list
1. The station sends the request.
"""
DOC_V2 = DOC_V1.replace("Reset text one.", "Reset text two.").replace("2.2. Heartbeat", "2.3. Heartbeat") \
    .replace("B01.FR.02 The CSMS answers.", "B01.FR.02 The CSMS answers.\nB01.FR.03 New.")


class TestIndex(unittest.TestCase):
    def test_toc_and_noise_are_skipped(self):
        locs = [x.locator for x in s.index_text(DOC_V1)]
        self.assertEqual(locs.count("§1"), 1)
        ix = {x.locator: x for x in s.index_text(DOC_V1)}
        self.assertEqual(ix["§1"].line, 5)
        self.assertIn("B01", ix)
        self.assertIn("B01.FR.01", ix)

    def test_later_duplicate_locator_is_ignored(self):
        ix = s.index_text(DOC_V1)
        self.assertEqual(len([x for x in ix if x.locator == "§1"]), 1)

    def test_dotted_heading_with_closing_period(self):
        ix = s.index_text("5.16.3. Setting a charging profile.\nbody\n")
        self.assertEqual([x.locator for x in ix], ["§5.16.3"])

    def test_single_number_sentence_is_not_a_heading(self):
        self.assertEqual(s.index_text("2. The station sends the request.\n"), [])

    def test_lower_case_title(self):
        self.assertEqual([x.locator for x in s.index_text("17.7. number type\nx\n")], ["§17.7"])


class TestScopedIndex(unittest.TestCase):
    PART2 = "\n".join(["A. Security . . . . . . . 16", "2.1.2. Requirements take precedence over text", "intro",
                        "A. Security", "1.3. Security Profiles", "a", "E. Transactions", "1.3. Delivering messages", "e",
                        "Messages, Datatypes & Enumerations", "1.3. CancelReservation", "m", "2.10. ChargingProfileType",
                        "d", "3.3. AuthorizationStatusEnumType", "n", "Referenced Components and Variables",
                        "2.1.2. AllowNewSessionsPendingFirmwareUpdate", "v"])

    def test_part2_headings_get_scoped_locators(self):
        ix = {x.locator: x for x in s.index_text(self.PART2)}
        for loc, line in (("§2.1.2", 2), ("General §2.1.2", 2), ("§1.3", 5), ("A §1.3", 5), ("E §1.3", 8),
                          ("Messages §1.3", 11), ("Datatypes §2.10", 13), ("Enumerations §3.3", 15),
                          ("Variables §2.1.2", 18)):
            self.assertEqual(ix[loc].line, line, loc)
        self.assertEqual(ix["§1.3"].hash, ix["A §1.3"].hash)            # one span, two locators
        self.assertNotEqual(ix["A §1.3"].hash, ix["E §1.3"].hash)

    def test_other_documents_stay_unscoped(self):
        locs = [x.locator for x in s.index_text("A. Something\n1.3. Heading\nx\n")]
        self.assertEqual(locs, ["§1.3"])

    def test_scoped_parts(self):
        self.assertEqual(s.parts_of("E §1.3–1.4"), ["E §1.3", "E §1.4"])
        self.assertEqual(s.parts_of("Variables §2.7.4 SignReadings"), ["Variables §2.7.4"])


class TestDiff(unittest.TestCase):
    def setUp(self):
        self.d = s.diff(s.index_text(DOC_V1), s.index_text(DOC_V2))

    def test_changed_added_renumbered(self):
        self.assertIn("§2.1", self.d.changed)
        self.assertIn("B01.FR.03", self.d.added)
        self.assertIn(("§2.2", "§2.3"), self.d.renumbered)
        self.assertNotIn("§2.2", self.d.removed)

    def test_identical_texts_give_an_empty_diff(self):
        d = s.diff(s.index_text(DOC_V1), s.index_text(DOC_V1))
        self.assertTrue(d.empty())

    def test_output_has_no_source_text(self):
        self.assertNotIn("Reset text", str(self.d.as_dict()))


class TestImpact(unittest.TestCase):
    def test_relations(self):
        d = s.Diff(added=[], removed=[], changed=["B01.FR.02", "§2.1"], renumbered=[], unchanged=0)
        cited = [("requirement", "a", "201-P2", "B01.FR.02"), ("process", "p", "201-P2", "B01"),
                 ("process", "q", "201-P2", "§2"), ("process", "other", "OCPI230", "B01.FR.02"),
                 ("action", "z", "201-P2", "§3")]
        rel = {(r["key"], r["relation"]) for r in s.impact(d, "201-P2", cited)}
        self.assertIn(("a", "exact"), rel)
        self.assertIn(("p", "cites_a_parent"), rel)
        self.assertIn(("q", "cites_a_parent"), rel)
        self.assertFalse({k for k, _ in rel} & {"other", "z"})


class TestParts(unittest.TestCase):
    def test_lists_and_ranges(self):
        self.assertEqual(s.parts_of("§10.1, §10.2"), ["§10.1", "§10.2"])
        self.assertEqual(s.parts_of("§6.49–6.50"), ["§6.49", "§6.50"])
        self.assertEqual(s.parts_of("B03.FR.07–08"), ["B03.FR.07", "B03.FR.08"])
        self.assertEqual(s.parts_of("§6.45 StartTransaction.req"), ["§6.45"])

    def test_resolve(self):
        ix = s.index_text(DOC_V1)
        found, missing = s.resolve(ix, ["§2.1", "§9.9", "B01.FR.01"])
        self.assertEqual(found, ["§2.1", "B01.FR.01"])
        self.assertEqual(missing, ["§9.9"])


class TestRealTexts(unittest.TestCase):
    """Run only when the texts are cached locally (.cache/ev-kb is not committed)."""

    def test_cited_locators_resolve(self):
        from evplatform.db import importer
        plan = importer.build_plan(ROOT)
        by: dict[str, set] = {}
        for es in plan.entity_sources:
            if es.get("locator"):
                by.setdefault(es["doc"], set()).add(es["locator"])
        checked = 0
        for doc, minimum in (("201-P2", 0.9), ("21-P2", 0.85), ("16", 0.95)):
            f = ROOT / ".cache" / "ev-kb" / f"{doc}.txt"
            if not f.is_file() or doc not in by:
                continue
            ix = s.index_text(f.read_text(encoding="utf-8", errors="replace"))
            found, missing = s.resolve(ix, sorted(by[doc]))
            ratio = len(found) / max(1, len(found) + len(missing))
            self.assertGreaterEqual(ratio, minimum, f"{doc}: missing {missing[:10]}")
            checked += 1
        if not checked:
            self.skipTest("no cached texts in .cache/ev-kb")


if __name__ == "__main__":
    unittest.main()
