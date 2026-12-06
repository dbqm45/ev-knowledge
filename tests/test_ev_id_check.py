"""Tests for skills/ev-domain-expert/scripts/ev_id_check.py (stdlib unittest).

Examples are copied from the registered documents (sources/*.yaml, text in .cache/ev-kb/):
- OICP 2.3 Data Types: EvseIDType, OperatorIDType, ProviderIDType, EvcoIDType, UIDType, ChargingPoolIDType
  [OICP23-CPO-DT #EvseIDType] [OICP23-CPO-DT #OperatorIDType] [OICP23-CPO-DT #ProviderIDType]
  [OICP23-CPO-DT #EvcoIDType] [OICP23-CPO-DT #UIDType] [OICP23-CPO-DT #ChargingPoolIDType];
- OCPI 2.3.0 / 2.2.1 examples: evse_id "BE*BEC*E041503003" [OCPI230 §8.2.2.2], contract_id "DE8ACC12E46L89"
  [OCPI230 §12.3.2.1], "NL-TST-C12345678-S" [OCPI230 §9.3.1.1]; the same in [OCPI221 §12.3.2.1];
- EIPA: "PL-S77-E12345ABC", "PL-S77" [EIPA-OPIS §3]; API codes "E272W2100", "P882GA125"
  [EIPA-API definitions/Point3/code] [EIPA-API definitions/Pool3/code].
Known discrepancies tested as such (resolution in references/walidator-identyfikatorow.md):
- the EIPA example with "-" does not match the OICP EvseID expression (only "*");
- the OICP UIDType example "AFFH1768" does not match its own expression (H is not hexadecimal);
- the OCPI contract_id example "DE8ACC12E46L89" does not match OICP EvcoIDType;
- the EIPA operator example "PL-S77" does not match OICP OperatorIDType;
- ProviderID "*" (Offer-to-All) in pricing data is not matched by ProviderIDType [OICP23-CPO-DT #PricingProductDataType].
"""
import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True  # do not leave __pycache__ inside the skill directory

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "ev-domain-expert" / "scripts" / "ev_id_check.py"
_spec = importlib.util.spec_from_file_location("ev_id_check", SCRIPT)
m = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m)


def run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, encoding="utf-8", errors="replace")


def find(result, system, fmt_part=""):
    """The single check of a system (optionally whose format contains fmt_part)."""
    hits = [c for c in result["checks"] if c["system"] == system and fmt_part in c["format"]]
    assert len(hits) == 1, (system, fmt_part, result["checks"])
    return hits[0]


def oicp(raw, kind):
    return find(m.check(raw, kind, ("oicp",)), "oicp")


class OicpDocumentExamples(unittest.TestCase):
    """Every example printed in the OICP 2.3 Data Types chapter (except UIDType "AFFH1768", see discrepancies)."""

    def test_evse_iso_and_din(self):
        for raw, variant in (("DE*AB7*E840*6487", "ISO"), ("DEAB7E8406487", "ISO"), ("+49*810*000*438", "DIN")):
            c = oicp(raw, "evse")
            self.assertEqual(c["status"], m.OK, raw)
            self.assertIn(variant, c["format"])
            self.assertIn("[OICP23-CPO-DT #EvseIDType]", c["source"])

    def test_operator(self):
        for raw, variant in (("DE*A36", "ISO"), ("DEA36", "ISO"), ("+49*536", "DIN")):
            c = oicp(raw, "operator")
            self.assertEqual(c["status"], m.OK, raw)
            self.assertIn(variant, c["format"])

    def test_provider(self):
        for raw in ("DE8EO", "DE-8EO", "DE*8EO"):
            self.assertEqual(oicp(raw, "provider")["status"], m.OK, raw)

    def test_evco_iso_and_din(self):
        for raw, variant in (("DE-8EO-CAet5e4XY-3", "ISO"), ("DE8EOCAet5e43X1", "ISO"),
                             ("DE*8EO*Aet5e4*3", "DIN"), ("DE-8EO-Aet5e4-3", "DIN"), ("DE8EOAet5e43", "DIN")):
            c = oicp(raw, "contract")
            self.assertEqual(c["status"], m.OK, raw)
            self.assertIn(variant, c["format"])

    def test_uid_second_example(self):
        self.assertEqual(oicp("7568290FFF765F", "uid")["status"], m.OK)

    def test_charging_pool(self):
        self.assertEqual(oicp("IT*123*P456*AB789", "pool")["status"], m.OK)

    def test_regexes_are_verbatim(self):
        self.assertEqual(m.OICP_EVSE.pattern,
                         r"^(([A-Z]{2}\*?[A-Z0-9]{3}\*?E[A-Z0-9\*]{1,30})|(\+?[0-9]{1,3}\*[0-9]{3}\*[0-9\*]{1,32}))$")
        self.assertEqual(m.OICP_UID.pattern, r"^([0-9A-F]{8,8}|[0-9A-F]{14,14}|[0-9A-F]{20,20})$")
        self.assertEqual(m.OICP_OPERATOR.pattern, r"^(([A-Za-z]{2}\*?[A-Za-z0-9]{3})|(\+?[0-9]{1,3}\*[0-9]{3}))$")
        self.assertEqual(m.OICP_PROVIDER.pattern, r"^([A-Za-z]{2}\-?[A-Za-z0-9]{3}|[A-Za-z]{2}[\*|-]?[A-Za-z0-9]{3})$")


class OicpRules(unittest.TestCase):
    def test_evse_iso_upper_case_only(self):
        c = oicp("de*ab7*e840*6487", "evse")
        self.assertEqual(c["status"], m.FAIL)
        self.assertTrue(any("wielkimi literami" in n for n in c.get("notes", [])))

    def test_evse_point_length_30(self):
        self.assertEqual(oicp("DE*AB7*E" + "1" * 30, "evse")["status"], m.OK)
        self.assertEqual(oicp("DE*AB7*E" + "1" * 31, "evse")["status"], m.FAIL)

    def test_evse_din_needs_star(self):
        self.assertEqual(oicp("+49810000438", "evse")["status"], m.FAIL)

    def test_evco_iso_needs_c_and_check_char(self):
        self.assertEqual(oicp("DE-8EO-XAet5e4XY-3", "contract")["status"], m.FAIL)   # no "C"
        self.assertEqual(oicp("DE-8EO-CAet5e4XY", "contract")["status"], m.FAIL)     # no last character

    def test_evco_din_last_char_digit_or_x(self):
        self.assertEqual(oicp("DE*8EO*Aet5e4*X", "contract")["status"], m.OK)
        self.assertEqual(oicp("DE*8EO*Aet5e4*Y", "contract")["status"], m.FAIL)

    def test_evco_upper_case_conversion_reported(self):
        c = oicp("DE-8EO-CAet5e4XY-3", "contract")
        self.assertEqual(c["status"], m.OK)
        self.assertEqual(c["normalized"], "DE-8EO-CAET5E4XY-3")
        self.assertIn("#QRCodeIdentificationType", " ".join(c["notes"]))
        # the ISO expression has a literal upper-case "C": lower case passes only after Hubject's conversion
        self.assertFalse(m.OICP_EVCO.match("de-8eo-caet5e4xy-3"))
        c = oicp("de-8eo-caet5e4xy-3", "contract")
        self.assertEqual(c["status"], "ZGODNY_PO_KONWERSJI")
        self.assertIn("#PlugAndChargeIdentificationType", " ".join(c["notes"]))

    def test_evco_check_digit_value_not_checked(self):
        r = m.check("DE-8EO-CAet5e4XY-3", "contract", ("oicp",))
        self.assertTrue(any("ISO 15118" in n for n in r["not_checked"]))
        # no check digit algorithm: any last character allowed by the expression passes
        self.assertEqual(oicp("DE-8EO-CAet5e4XY-9", "contract")["status"], m.OK)

    def test_pipe_in_class_is_not_a_separator(self):
        # the expression lets "|" through (it stands inside a character class); the text allows only "*" and "-"
        self.assertTrue(m.OICP_EVCO.match("DE|8EO|Aet5e4|3"))
        c = oicp("DE|8EO|Aet5e4|3", "contract")
        self.assertEqual(c["status"], m.FAIL)
        self.assertIn("separating", c["reason"])

    def test_uid_lower_case_after_hubject_conversion(self):
        c = oicp("7568290fff765f", "uid")
        self.assertEqual(c["status"], "ZGODNY_PO_KONWERSJI")
        self.assertEqual(c["normalized"], "7568290FFF765F")
        self.assertIn("#RFIDmifarefamilyIdentificationType", c["source"])

    def test_uid_lengths(self):
        for n, ok in ((8, True), (10, False), (14, True), (20, True), (7, False)):
            self.assertEqual(oicp("A" * n, "uid")["status"] == m.OK, ok, n)

    def test_pool_case_insensitive_and_star_start_note(self):
        # regex has a literal "P"; the text says alpha characters SHALL be interpreted case insensitively
        self.assertEqual(oicp("it*123*P456", "pool")["status"], m.OK)
        self.assertEqual(oicp("it*123*p456", "pool")["status"], "ZGODNY_PO_KONWERSJI")
        c = oicp("IT*123P*456", "pool")
        self.assertEqual(c["status"], m.OK)
        self.assertTrue(any("ABNF" in n and "alfanumeryczn" in n for n in c["notes"]))


class Discrepancies(unittest.TestCase):
    def test_eipa_example_vs_oicp_evse(self):
        r = m.check("PL-S77-E12345ABC", "evse")
        self.assertEqual(find(r, "oicp")["status"], m.FAIL)
        self.assertTrue(any("„*”" in n for n in find(r, "oicp")["notes"]))
        self.assertEqual(find(r, "eipa")["status"], m.OK)
        self.assertEqual(find(r, "ocpi", "CiString")["status"], m.OK)
        self.assertEqual(oicp("PL*S77*E12345ABC", "evse")["status"], m.OK)

    def test_oicp_uid_example_vs_own_regex(self):
        self.assertEqual(oicp("AFFH1768", "uid")["status"], m.FAIL)

    def test_ocpi_contract_examples_vs_oicp_evco(self):
        for raw in ("DE8ACC12E46L89", "NL8ACC12E46L89"):
            r = m.check(raw, "contract")
            self.assertEqual(find(r, "oicp")["status"], m.FAIL, raw)
            self.assertEqual(find(r, "ocpi", "CiString")["status"], m.OK, raw)
            self.assertEqual(find(r, "ocpi", "eMA")["status"], m.NA, raw)
        self.assertEqual(oicp("NL-TST-C12345678-S", "contract")["status"], m.OK)
        self.assertEqual(oicp("FA54320", "contract")["status"], m.FAIL)

    def test_eipa_operator_vs_oicp_operator(self):
        r = m.check("PL-S77", "operator")
        self.assertEqual(find(r, "oicp")["status"], m.FAIL)
        self.assertEqual(find(r, "eipa")["status"], m.NA)
        self.assertEqual(oicp("PL*S77", "operator")["status"], m.OK)

    def test_provider_offer_to_all(self):
        c = oicp("*", "provider")
        self.assertEqual(c["status"], m.OK)
        self.assertIn("#PricingProductDataType", c["source"])
        self.assertFalse(m.OICP_PROVIDER.match("*"))


class Ocpi(unittest.TestCase):
    def test_spec_evse_examples(self):
        for raw in ("BE*BEC*E041503003", "DE*ALL*EGO0000001", "NL*ALF*E000000001", "SE*EVC*E000000123"):
            r = m.check(raw, "evse")
            self.assertEqual(find(r, "ocpi", "CiString")["status"], m.OK, raw)
            self.assertEqual(find(r, "oicp")["status"], m.OK, raw)

    def test_lengths(self):
        self.assertEqual(find(m.check("A" * 48, "evse", ("ocpi",)), "ocpi", "CiString")["status"], m.OK)
        self.assertEqual(find(m.check("A" * 49, "evse", ("ocpi",)), "ocpi", "CiString")["status"], m.FAIL)
        self.assertEqual(find(m.check("A" * 36, "contract", ("ocpi",)), "ocpi", "CiString")["status"], m.OK)
        self.assertEqual(find(m.check("A" * 37, "contract", ("ocpi",)), "ocpi", "CiString")["status"], m.FAIL)
        self.assertEqual(find(m.check("A" * 37, "uid", ("ocpi",)), "ocpi")["status"], m.FAIL)
        self.assertEqual(find(m.check("A" * 37, "evse-uid", ("ocpi",)), "ocpi")["status"], m.FAIL)
        self.assertEqual(find(m.check("TNMX", "party", ("ocpi",)), "ocpi")["status"], m.FAIL)
        self.assertEqual(find(m.check("TNM", "party", ("ocpi",)), "ocpi")["status"], m.OK)

    def test_printable_ascii_only(self):
        for raw in ("ab\tc", "ŁÓDŹ1", "a\nb"):
            c = find(m.check(raw, "contract", ("ocpi",)), "ocpi", "CiString")
            self.assertEqual(c["status"], m.FAIL, raw)

    def test_case_insensitive_comparison_key(self):
        c = find(m.check("de8acc12e46l89", "contract", ("ocpi",)), "ocpi", "CiString")
        self.assertIn("'DE8ACC12E46L89'", " ".join(c["notes"]))
        self.assertIn("[OCPI230 §17.4]", c["source"])
        self.assertIn("[OCPI221 §16.1]", c["source"])

    def test_country_code(self):
        self.assertEqual(find(m.check("nl", "country", ("ocpi",)), "ocpi")["status"], m.OK)
        self.assertEqual(find(m.check("N1", "country", ("ocpi",)), "ocpi")["status"], m.FAIL)
        self.assertEqual(find(m.check("NLD", "country", ("ocpi",)), "ocpi")["status"], m.FAIL)
        self.assertTrue(any("ISO 3166" in n for n in m.check("NL", "country", ("ocpi",))["not_checked"]))

    def test_format_delegated_not_checked(self):
        r = m.check("whatever", "evse", ("ocpi",))
        self.assertEqual(find(r, "ocpi", "format")["status"], m.NA)
        self.assertTrue(any("E-mobility ID-codes" in n for n in r["not_checked"]))
        self.assertTrue(any("eMI3" in n for n in r["not_checked"]))

    def test_cdr_na_note(self):
        c = find(m.check("#NA", "evse", ("ocpi",)), "ocpi", "CiString")
        self.assertIn("[OCPI230 §10.4.4]", " ".join(c["notes"]))


class EipaAfir(unittest.TestCase):
    def test_api_codes(self):
        self.assertEqual(find(m.check("E272W2100", "evse", ("eipa",)), "eipa")["status"], m.OK)
        self.assertEqual(find(m.check("P882GA125", "pool", ("eipa",)), "eipa")["status"], m.OK)
        self.assertEqual(find(m.check("e272w2100", "evse", ("eipa",)), "eipa")["status"], m.FAIL)

    def test_full_point_and_pool(self):
        self.assertEqual(find(m.check("PL-S77-P12345ABC", "pool", ("eipa",)), "eipa")["status"], m.OK)
        self.assertEqual(find(m.check("PL-S77-E1234ABC", "evse", ("eipa",)), "eipa")["status"], m.FAIL)  # 7 chars
        self.assertEqual(find(m.check("PL-S77-X12345ABC", "evse", ("eipa",)), "eipa")["status"], m.FAIL)

    def test_eipa_operator_option(self):
        ok = find(m.check("PL-S77-E12345ABC", "evse", ("eipa",), "PL-S77"), "eipa")
        self.assertEqual(ok["status"], m.OK)
        bad = find(m.check("PL-BOS-E12345ABC", "evse", ("eipa",), "PL-S77"), "eipa")
        self.assertEqual(bad["status"], m.FAIL)

    def test_afir_has_no_format(self):
        r = m.check("PL-S77-E12345ABC", "evse", ("afir",))
        self.assertEqual(r["verdict"], m.NA)
        self.assertIn("[AFIR-655 Annex, tabela B]", find(r, "afir")["source"])


class Cli(unittest.TestCase):
    def test_json_exit_0(self):
        p = run("DE*AB7*E840*6487", "NL-TST-C12345678-S", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        data = json.loads(p.stdout)
        self.assertEqual([d["verdict"] for d in data], [m.OK, m.OK])

    def test_mismatch_exit_1(self):
        p = run("PL-S77-E12345ABC", "--type", "evse", "--system", "oicp")
        self.assertEqual(p.returncode, 1)
        self.assertIn("NIEZGODNY", p.stdout)

    def test_only_unverifiable_exit_0(self):
        p = run("PL-S77-E12345ABC", "--type", "evse", "--system", "afir")
        self.assertEqual(p.returncode, 0)
        self.assertIn("NIE_DA_SIE", p.stdout)

    def test_input_errors_exit_2(self):
        self.assertEqual(run("X", "--system", "foo").returncode, 2)
        self.assertEqual(run("").returncode, 2)
        self.assertEqual(run("X", "--type", "emaid").returncode, 2)
        self.assertEqual(run().returncode, 2)

    def test_auto_lists_matches(self):
        p = run("+49*810*000*438")
        self.assertEqual(p.returncode, 0)
        self.assertIn("OICP EvseID (DIN)", p.stdout)
        self.assertIn("nie da się sprawdzić", p.stdout)


if __name__ == "__main__":
    unittest.main()
