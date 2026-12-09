"""Tests of evplatform/roaming/ocpi.py (F7-11): OCPI module matrix and partner profile check."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from evplatform.roaming import ocpi  # noqa: E402

CPO_221 = {"version": "2.2.1", "endpoints": [
    {"identifier": "credentials", "role": "SENDER", "url": "https://cpo.example/ocpi/2.2.1/credentials"},
    {"identifier": "locations", "role": "SENDER", "url": "https://cpo.example/ocpi/2.2.1/locations"},
    {"identifier": "tokens", "role": "RECEIVER", "url": "https://cpo.example/ocpi/2.2.1/tokens"}]}
VERSIONS = [{"version": "2.1.1", "url": "https://cpo.example/ocpi/2.1.1"},
            {"version": "2.2.1", "url": "https://cpo.example/ocpi/2.2.1"}]


def rules(result):
    return sorted(f["rule"] for f in result["findings"])


class Matrix(unittest.TestCase):
    def test_versions_and_payments(self):
        m221, m230 = ocpi.matrix("2.2.1"), ocpi.matrix("2.3.0")
        self.assertEqual(len(m221["modules"]), 9)
        self.assertEqual(len(m230["modules"]), 10)
        pay = next(r for r in m230["modules"] if r["module"] == "payments")
        self.assertEqual((pay["data_owner"], pay["source"]), ("PTP", "[OCPI230 §16]"))
        self.assertEqual([i["role"] for i in pay["interfaces"]], ["RECEIVER", "SENDER"])
        self.assertTrue(m230["discrepancies"])                 # the ModuleID table omits payments
        self.assertEqual(m221["discrepancies"], [])
        self.assertEqual(ocpi.compare_matrix()["added"], ["payments"])
        self.assertIn("error", ocpi.matrix("2.1.1"))

    def test_credentials_is_required_and_role_free(self):
        cred = next(r for r in ocpi.matrix("2.2.1")["modules"] if r["module"] == "credentials")
        self.assertEqual((cred["required"], cred["interfaces"]), (True, []))

    def test_tokens_receiver_is_typically_the_cpo(self):
        tok = next(r for r in ocpi.matrix("2.3.0")["modules"] if r["module"] == "tokens")
        self.assertIn({"role": "RECEIVER", "typically_implemented_by": "CPO", "source": "[OCPI230 §12.2.1]"},
                      tok["interfaces"])


class Partner(unittest.TestCase):
    def test_clean_partner(self):
        r = ocpi.check_partner("2.2.1", VERSIONS, CPO_221, ["CPO"])
        self.assertEqual(r["findings"], [])
        offered = {(x["module"], x["role"]): x["offered"] for x in r["typical_interfaces"]}
        self.assertTrue(offered[("locations", "SENDER")])
        self.assertFalse(offered[("cdrs", "SENDER")])          # listed, not a finding: "typically"

    def test_defects(self):
        details = {"version": "2.2", "endpoints": [
            {"identifier": "locations", "role": "BOTH", "url": "u"},
            {"identifier": "locations", "role": "BOTH", "url": "u"},
            {"identifier": "payments", "role": "SENDER"}]}
        r = ocpi.check_partner("2.2.1", [{"version": "2.2", "url": "u"}, {"version": "9"}], details)
        self.assertEqual(rules(r), ["credentials_missing", "details_version", "endpoint_duplicate", "endpoint_field",
                                    "endpoint_module", "endpoint_role", "endpoint_role", "version_deprecated",
                                    "version_field", "version_missing", "version_unknown"])
        module = next(f for f in r["findings"] if f["rule"] == "endpoint_module")
        self.assertIn("module of OCPI 2.3.0", module["what"])
        self.assertEqual(module["source"], "[OCPI221 §6.2.5.1]")

    def test_payments_is_a_230_module_and_custom_modules_need_an_agreement(self):
        details = {"version": "2.3.0", "endpoints": CPO_221["endpoints"] + [
            {"identifier": "payments", "role": "RECEIVER", "url": "u"},
            {"identifier": "nltnm-tokens", "role": "SENDER", "url": "u"}]}
        r = ocpi.check_partner("2.3.0", None, details)
        self.assertEqual(rules(r), ["endpoint_module"])
        self.assertNotIn("prefix", r["findings"][0]["what"])   # the custom id already has a prefix
        self.assertEqual(ocpi.check_partner("2.3.0", None, details, custom_agreed=["nltnm-tokens"])["findings"], [])

    def test_hub_role(self):
        r = ocpi.check_partner("2.2.1", None, CPO_221, ["Hub"])
        self.assertEqual([(x["module"], x["role"]) for x in r["typical_interfaces"]], [("hubclientinfo", "SENDER")])


@unittest.skipUnless((ROOT / ".cache/ev-kb/OCPI230.txt").exists() and (ROOT / ".cache/ev-kb/OCPI221.txt").exists(),
                     "no local copy of the OCPI texts")
class Sources(unittest.TestCase):
    def test_every_tag_resolves_to_its_heading(self):
        import ev_kb
        tags = set(re.findall(r"\[OCPI2[23][01] §[0-9.]+\]", (ROOT / "evplatform/roaming/ocpi.py").read_text()))
        for v in ocpi.VERSIONS:
            for row in ocpi.matrix(v)["modules"]:
                tags.add(row["source"])
                tags.update(i["source"] for i in row["interfaces"])
        for tag in sorted(tags):
            doc, sec = tag.strip("[]").split(" ", 1)
            text = (ROOT / f".cache/ev-kb/{doc}.txt").read_text()
            part = ev_kb.locate(sec, text)[0]
            self.assertEqual(part.status, "OK", tag)
            self.assertTrue(text.splitlines()[part.line - 1].strip().startswith(sec[1:] + "."), tag)


if __name__ == "__main__":
    unittest.main()
