"""Tests of the OCA test case index (tools/oca_tests.py), its validation in knowledge_check and the links to requirements
(tools/ev_test_links.py), todo/plan-gaps.md G-021."""
import copy
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import ev_kb  # noqa: E402
import ev_test_links  # noqa: E402
import knowledge_check  # noqa: E402
import oca_tests  # noqa: E402

P6 = """\
Test case name        Cold Boot Charging Station - Accepted
Test case Id          TC_B_01_CS
Use case Id(s)        B01
Requirement(s)        B01.FR.01, B01.FR.05, L 01.FR.23,
                      A00.FR.50 8
System under test     Charging Station
Description           The Charging Station boots.
Test case name        Boot Notification - CSMS
                      continues here
Test case Id          TC_B_01_CSMS
Use case Id(s)        B01
Requirement(s)        N/a
System under test     CSMS
Description           x
Test case name        Alternatives
Test case Id          TC_C_02_CS
Use case Id(s)        C01, C02
Requirement(s)        C01.FR.02 OR C02.FR.03
System under test     Charging Station
"""

P5 = """\
4.2. Test Cases Core . . . . . . . . . . . 10
4.2. Test Cases Core
TC_B_01  Cold Boot   M
TC_C_02  Alternatives C
4.4. Test Cases Smart Charging
TC_K_01  Charging profile M
5. OCPP 2.0.1 Mandatory
TC_X_99  not a profile row
"""

E = """\
6.2.10. TC_C_02_CS - Test case removed . . . . . . . 12
6.2.11. TC_B_01_CSMS - wrong step . . . . . . . 13
"""


class Parser(unittest.TestCase):
    def test_requirement_ids_are_normalised(self):
        self.assertEqual(oca_tests.requirement_ids("B01.FR.01, L 01.FR.23, A00.FR.50 8, K01_FR_03"),
                         ["B01.FR.01", "L01.FR.23", "A00.FR.508", "K01.FR.03"])

    def test_requirement_notes(self):
        self.assertIn("N/a", oca_tests.requirement_note("N/a", []))
        self.assertIn("another part", oca_tests.requirement_note("See part 4", []))
        self.assertIn("OR", oca_tests.requirement_note("C01.FR.02 OR C02.FR.03", ["C01.FR.02", "C02.FR.03"]))
        self.assertIsNone(oca_tests.requirement_note("B01.FR.01", ["B01.FR.01"]))

    def test_build_from_texts(self):
        data = oca_tests.build({"201-P6": P6, "201-P5": P5, "201-E": E}, "2026-12-07")
        cases = {c["id"]: c for c in data["test_cases"]}
        self.assertEqual(list(cases), ["TC_B_01_CS", "TC_B_01_CSMS", "TC_C_02_CS"])
        b = cases["TC_B_01_CS"]
        self.assertEqual(b["requirements"], ["B01.FR.01", "B01.FR.05", "L01.FR.23", "A00.FR.508"])
        self.assertEqual((b["system_under_test"], b["profiles"]), ("evse", ["Core"]))
        csms = cases["TC_B_01_CSMS"]
        self.assertEqual(csms["name"], "Boot Notification - CSMS continues here")
        self.assertEqual((csms["system_under_test"], csms["requirements"]), ("csms", []))
        self.assertIn("requirements_note", csms)
        self.assertEqual(csms["errata"], ["[201-E §6.2.11]"])
        c = cases["TC_C_02_CS"]
        self.assertTrue(c["removed"])
        self.assertEqual(c["use_cases"], ["C01", "C02"])

    def test_profile_table_ends_before_chapter_5(self):
        prof = oca_tests.parse_profiles(P5)
        self.assertEqual(prof, {"TC_B_01": ["Core"], "TC_C_02": ["Core"], "TC_K_01": ["Smart Charging"]})


class Validation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "knowledge" / "tests").mkdir(parents=True)
        self.data = oca_tests.build({"201-P6": P6, "201-P5": P5, "201-E": E}, "2026-12-07")

    def tearDown(self):
        self.tmp.cleanup()

    def problems(self, data):
        (self.root / "knowledge" / "tests" / "ocpp-2.0.1.yaml").write_text(yaml.safe_dump(data, allow_unicode=True),
                                                                            encoding="utf-8")
        pr = knowledge_check.Problems(ROOT)
        knowledge_check.check_tests(self.root, pr)
        return pr.items

    def test_generated_index_is_valid(self):
        self.assertEqual(self.problems(self.data), [])

    def test_errors_are_reported(self):
        d = copy.deepcopy(self.data)
        d["test_cases"][0]["system_under_test"] = "csms"
        d["test_cases"][1].pop("requirements_note")
        d["test_cases"][2]["profiles"] = ["Gold"]
        d["test_cases"].append(dict(d["test_cases"][0]))
        text = "\n".join(self.problems(d))
        for needle in ("does not match the suffix", "needs `requirements_note`", "unknown profile", "duplicate test case id"):
            self.assertIn(needle, text)

    def test_removed_needs_errata(self):
        d = copy.deepcopy(self.data)
        d["test_cases"][0]["removed"] = True
        self.assertTrue(any("removed" in p for p in self.problems(d)))


class RealIndex(unittest.TestCase):
    """The committed index and its links to the requirements of this base."""

    def test_index_loads(self):
        idx = ev_test_links.load_tests()
        self.assertIn("ocpp-2.0.1", idx)
        self.assertGreater(len(idx["ocpp-2.0.1"]["test_cases"]), 600)

    def test_one_test_case_and_filters(self):
        r = ev_test_links.cmd_tests("TC_B_01_CS")
        self.assertEqual(r["test_case"]["system_under_test"], "evse")
        self.assertEqual(r["source"], "[201-P6 TC_B_01_CS]")
        r = ev_test_links.cmd_tests(requirement="B01.FR.01", system_under_test="evse")
        self.assertIn("TC_B_01_CS", [c["id"] for c in r["items"]])
        self.assertIn("error", ev_test_links.cmd_tests("TC_Z_99_CS"))
        self.assertIn("summary", ev_test_links.cmd_tests())

    def test_requirement_links(self):
        r = ev_test_links.cmd_requirement_tests(topics=["cold-boot"])
        rows = {x["requirement"]: x for x in r["matrix"]}
        self.assertEqual(rows["cold-boot.01"]["status"], "tested")
        self.assertEqual(rows["cold-boot.01"]["link_status"], "inferred")
        self.assertIn("TC_B_01_CS", [c["id"] for c in rows["cold-boot.01"]["test_cases"]])
        self.assertTrue(all(x["topic"] == "cold-boot" for x in r["matrix"]))
        self.assertEqual(sum(r["counts"].values()), len(r["matrix"]))

    def test_removed_test_cases_are_not_linked(self):
        r = ev_test_links.cmd_requirement_tests()
        linked = {c["id"] for row in r["matrix"] for c in row.get("test_cases", [])}
        self.assertNotIn("TC_C_127_CS", linked)

    def test_unknown_topic_is_reported(self):
        self.assertEqual(ev_test_links.cmd_requirement_tests(topics=["no-such-topic"])["unknown"], ["no-such-topic"])


@unittest.skipUnless(ev_kb.load_text("201-P6", ev_kb.docs_dir(None)), "201-P6 text is not cached")
class Locator(unittest.TestCase):
    def test_test_case_locator(self):
        text = ev_kb.load_text("201-P6", ev_kb.docs_dir(None))
        self.assertEqual(ev_kb.locate("TC_B_01_CS", text)[0].status, "OK")
        self.assertEqual(ev_kb.locate("TC_Z_99_CS", text)[0].status, "SECTION_NOT_FOUND")


if __name__ == "__main__":
    unittest.main()
