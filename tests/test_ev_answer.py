"""Answer rules (tools/ev_answer.py; F5-09, F5-10, F5-11) and ev_check(answer=true)."""
import asyncio
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import ev_answer  # noqa: E402
import ev_kb  # noqa: E402

try:
    from mcp import Client
    import ev_kb_mcp
    HAVE_MCP = True
except ImportError:  # pragma: no cover
    HAVE_MCP = False

ISO = {"nazwa": "ISO 15118"}


def check(text, missing=()):
    sources = ev_kb.load_sources(ROOT)
    tags = [tag for _, tag in ev_kb.extract_tags(text, sources)]
    return ev_answer.check_answer(text, tags, list(missing),
                                  lambda t: [ISO] if "15118" in t else [], lambda t: "official_standard")


def statuses(r):
    return [f["status"] for f in r["findings"]]


class Claims(unittest.TestCase):
    def test_normative_sentence_needs_a_tag(self):
        self.assertEqual(statuses(check("The Charging Station must send a BootNotificationRequest.")), ["UNTAGGED_CLAIM"])
        self.assertEqual(statuses(check("Stacja musi wysłać BootNotificationRequest.")), ["UNTAGGED_CLAIM"])
        self.assertEqual(statuses(check("See B01.FR.01 for the boot.")), ["UNTAGGED_CLAIM"])
        self.assertTrue(check("The Charging Station must send it `[201-P2 B01.FR.01]`.")["ok"])

    def test_each_sentence_is_judged_on_its_own(self):
        r = check("The station must boot `[201-P2 B01.FR.01]`. It shall also retry after a rejection.")
        self.assertEqual(statuses(r), ["UNTAGGED_CLAIM"])
        self.assertIn("retry", r["findings"][0]["sentence"])

    def test_recommendations_and_gaps_are_not_claims(self):
        self.assertTrue(check("**Wniosek:** the CSMS should keep the interval short.")["ok"])
        self.assertTrue(check("The specification does not specify whether the station must retry.")["ok"])
        self.assertTrue(check("The station sends a Heartbeat.")["ok"])

    def test_a_wrapped_sentence_keeps_its_tag(self):
        self.assertTrue(check("The Charging Station must send a\nBootNotificationRequest `[201-P2 B01.FR.01]`.")["ok"])
        r = check("- The station must boot `[201-P2 B01.FR.01]`.\n- The CSMS must answer.")
        self.assertEqual([(f["status"], f["line"]) for f in r["findings"]], [("UNTAGGED_CLAIM", 2)])

    def test_code_blocks_headings_and_tables_rules_are_skipped(self):
        text = "# It must work\n\n```\nmust = True\n```\n|---|---|\nPlain prose."
        self.assertTrue(check(text)["ok"])


class Unavailable(unittest.TestCase):
    def test_first_sentence_names_the_unavailable_document(self):
        self.assertTrue(check("ISO 15118-2 cannot be checked here. Plug and Charge uses it.", [ISO])["ok"])
        r = check("Plug and Charge uses certificates. ISO 15118-2 defines the exchange.", [ISO])
        self.assertEqual(statuses(r), ["UNAVAILABLE_NOT_FIRST"])
        self.assertEqual(r["findings"][0]["documents"], ["ISO 15118"])


class Conflicts(unittest.TestCase):
    def test_a_conflict_shows_both_citations_with_authority(self):
        one = check("There is a discrepancy between the text and the schema `[201-P2 §1.48]`.")
        self.assertEqual(statuses(one), ["CONFLICT_ONE_SIDE"])
        two = check("The text `[201-P2 B01.FR.01]` and the schema `[201-P2 §1.48]` are in conflict.")
        self.assertTrue(two["ok"])
        cites = [w for w in two["warnings"] if w["status"] == "CONFLICT"][0]["citations"]
        self.assertEqual([c["tag"] for c in cites], ["201-P2 B01.FR.01", "201-P2 §1.48"])
        self.assertTrue(all(c["authority"] == "official_standard" for c in cites))


class Versions(unittest.TestCase):
    def test_protocol_without_version_is_a_warning(self):
        r = check("OCPP has a Reset message.")
        self.assertTrue(r["ok"])
        self.assertEqual([w["protocol"] for w in r["warnings"]], ["OCPP"])
        self.assertFalse(check("OCPP 2.0.1 has a Reset message.")["warnings"])
        self.assertFalse(check("OCPP has a Reset message `[201-P2 §1.48]`.")["warnings"])


class Authority(unittest.TestCase):
    def test_one_mapping_for_importer_and_tools(self):
        self.assertEqual(ev_kb.authority_of("oca-ocpp.yaml"), "official_standard")
        self.assertEqual(ev_kb.authority_of("eu-afir.yaml"), "regulator")
        self.assertEqual(ev_kb.authority_of("urzadzenia-polowe.yaml"), "vendor_official")


@unittest.skipUnless(HAVE_MCP, "needs the mcp 2.x package")
class Tool(unittest.TestCase):
    def call(self, args):
        async def go():
            async with Client(ev_kb_mcp.server) as c:
                return await c.call_tool("ev_check", args)
        return asyncio.run(go()).structured_content

    def test_answer_mode_is_opt_in(self):
        text = "The Charging Station must send a BootNotificationRequest."
        self.assertTrue(self.call({"text": text})["ok"])
        r = self.call({"text": text, "answer": True})
        self.assertFalse(r["ok"])
        self.assertEqual([f["status"] for f in r["answer"]["findings"]], ["UNTAGGED_CLAIM"])

    def test_real_unavailable_register_and_registry_authority(self):
        r = self.call({"text": "Plug and Charge uses certificates. ISO 15118-2 defines the exchange.", "answer": True})
        self.assertIn("UNAVAILABLE_NOT_FIRST", [f["status"] for f in r["answer"]["findings"]])
        r = self.call({"text": "The text `[201-P2 B01.FR.01]` and the schema `[201-P2 §1.48]` disagree: a conflict.",
                       "answer": True})
        cites = [w for w in r["answer"]["warnings"] if w["status"] == "CONFLICT"][0]["citations"]
        self.assertEqual({c["authority"] for c in cites}, {"official_standard"})


if __name__ == "__main__":
    unittest.main()
