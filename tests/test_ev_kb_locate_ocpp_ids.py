"""ev_kb.locate on OCPP 2.x use case and requirement ids: heading and table row win over prose mentions.

Synthetic text shaped like pdftotext output of OCPP 2.x part 2; runs without the document cache.
"""
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import ev_kb  # noqa: E402

DOC = "\n".join([
    "Table of Contents",                                                                       # 1
    "         K11 - Set / Update External Charging Limit . . . . . . . . . . . . . 412",        # 2
    "         K13 - Reset / Release External Charging Limit . . . . . . . . . . . . 420",       # 3
    "K01 - SetChargingProfile",                                                                # 4
    "1. The CSMS can influence charging by sending a SetChargingProfile message.",             # 5
    "via an External Smart Charging Control signal. See K11 - Set / Update External C",        # 6
    "Note: the limit can be released by the external system (see",                             # 7
    "K11.FR.04 and K13.FR.03)",                                                                # 8
    "   Related use cases",                                                                    # 9
    "                                  K13 - Reset / Release External Charging Limit",         # 10
    "K11 - Set / Update External Charging Limit",                                              # 11
    "K11 - Set / Update External Charging Limit - Requirements",                               # 12
    "  K11.FR.04    K11.FR.01                       The Charging Station SHALL send a",        # 13
    "  K11.FR.05 When the external limit changes  The Charging Station SHALL notify",          # 14
    "  K11.FR.06",                                                                             # 15
    "   (2.1)                                     The Charging Station SHALL report",          # 16
    "K13 - Reset / Release External Charging Limit",                                           # 17
    "      K13.FR.03       K13.FR.01 AND                                        The Charging",  # 18
    "Only mentioned: K13.FR.09 in prose.",                                                     # 19
])


class TestLocateOcppIds(unittest.TestCase):
    def loc(self, rest):
        r = ev_kb.locate(rest, DOC)[-1]
        return r.status, r.line

    def test_use_case_heading_beats_cross_reference_and_toc(self):
        self.assertEqual(self.loc("K11"), ("OK", 11))      # not the "See K11 - ..." line 6 or the TOC line 2
        self.assertEqual(self.loc("K13"), ("OK", 17))      # not the note line 8 or the indented table cell line 10
        self.assertEqual(self.loc("K01"), ("OK", 4))

    def test_requirement_row_beats_prose_line_starting_with_id(self):
        self.assertEqual(self.loc("K11.FR.04"), ("OK", 13))   # not "K11.FR.04 and K13.FR.03)" on line 8
        self.assertEqual(self.loc("K13.FR.03"), ("OK", 18))
        self.assertEqual(self.loc("K11.FR.05"), ("OK", 14))   # one space before the precondition text
        self.assertEqual(self.loc("K11.FR.06"), ("OK", 15))   # id alone, "(2.1)" marker on the next line

    def test_prose_mention_falls_back_to_first_mention(self):
        self.assertEqual(self.loc("K13.FR.09"), ("OK", 19))
        self.assertEqual(self.loc("K27"), ("SECTION_NOT_FOUND", None))
        self.assertEqual(self.loc("K12.FR.01"), ("SECTION_NOT_FOUND", None))

    def test_range_and_status_values_unchanged(self):
        parts = ev_kb.locate("K11–K13, K11.FR.04", DOC)
        self.assertEqual([(p.status, p.line) for p in parts], [("OK", 17), ("OK", 13)])
        self.assertIn("SHALL send", parts[1].excerpt)


if __name__ == "__main__":
    unittest.main()
