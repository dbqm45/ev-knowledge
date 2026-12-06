"""Tests for skills/ev-compliance-expert/scripts/ocmf_check.py (stdlib unittest).

The base record is the "Example File" of the OCMF specification (S.A.F.E. e.V., revision 1.4.1, OCMF-en.md,
sources/safe-ocmf.yaml) [OCMF #Example File], copied without changes (pretty-printed as in the document; the SD
value is the placeholder of the example, not a real signature). The other cases change one field of that example
and check the rule from the text: [OCMF #Pagination] [OCMF #User Assignment] [OCMF #Readings]
[OCMF #Identification Type] [OCMF #Signed Data] [OCMF #Signature methods] [OCMF #Cable Loss Compensation Parameters]
[OCMF #Signing and Verification Process]. Sequence cases (several records) are synthetic, built from the example.
"""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

sys.dont_write_bytecode = True  # do not leave __pycache__ inside the skill directory

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "ev-compliance-expert" / "scripts" / "ocmf_check.py"

_spec = importlib.util.spec_from_file_location("ocmf_check", SCRIPT)
M = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(M)

# [OCMF #Example File], verbatim.
EXAMPLE = """OCMF|{
    "FV": "1.4",
    "GI": "ABL SBC-301",
    "GS": "808829900001",
    "GV": "1.4p3",
    "PG": "T12345",
    "MV": "Phoenix Contact",
    "MM": "EEM-350-D-MCB",
    "MS": "BQ27400330016",
    "MF": "1.0",
    "IS": true,
    "IL": "VERIFIED",
    "IF": [
        "RFID_PLAIN",
        "OCPP_RS_TLS"
    ],
    "IT": "ISO14443",
    "ID": "1F2D3A4F5506C7",
    "TT": "Tarif 1",
    "LC": {
        "LN": "cable_name",
        "LI": 1,
        "LR": 2,
        "LU": "mOhm"
    },
    "RD": [
        {
            "TM": "2018-07-24T13:22:04,000+0200 S",
            "TX": "B",
            "RV": 2935.600,
            "RI": "01-0B:01.08.00*FF",
            "RU": "kWh",
            "RT": "DC",
            "EF": "",
            "ST": "G"
        },
        {
            "TM": "2018-07-24T13:26:04,000+0200 S",
            "TX": "E",
            "RV": 2965.100,
            "CL": 0.5,
            "RI": "01-0B:01.08.00*FF",
            "RU": "kWh",
            "RT": "DC",
            "EF": "",
            "ST": "G"
        },
        {
            "TM": "2018-07-24T13:22:04,000+0200 S",
            "TX": "B",
            "RV": 2905.600,
            "RI": "01-0B:B1.08.00*FF",
            "RU": "kWh",
            "RT": "DC",
            "EF": "",
            "ST": "G"
        },
        {
            "TM": "2018-07-24T13:26:04,000+0200 S",
            "TX": "E",
            "RV": 2934.600,
            "RI": "01-0B:B1.08.00*FF",
            "RU": "kWh",
            "RT": "DC",
            "EF": "",
            "ST": "G"
        },
        {
            "TM": "2018-07-24T13:22:04,000+0200 S",
            "TX": "B",
            "RV": 0.000,
            "RI": "01-0B:B3.08.00*FF",
            "RU": "kWh",
            "RT": "DC",
            "EF": "",
            "ST": "G"
        },
        {
            "TM": "2018-07-24T13:26:04,000+0200 S",
            "TX": "E",
            "RV": 29.000,
            "RI": "01-0B:B3.08.00*FF",
            "RU": "kWh",
            "RT": "DC",
            "EF": "",
            "ST": "G"
        }
    ]
}|{
    "SD": "1234567890ABCDEF1234567890ABCDEF1234567890ABCDEF1234567890ABCDEF1234567890ABCDEF1234567890ABCDEF"
}"""


def _payload():
    return json.loads(EXAMPLE.split("|")[1], parse_float=Decimal)


def _sig():
    return json.loads(EXAMPLE.split("|")[2])


def to_text(p, s=None) -> str:
    def enc(o):
        if isinstance(o, Decimal):
            return f"@@{o}@@"
        raise TypeError
    text = json.dumps(p, default=enc)
    text = text.replace('"@@', "").replace('@@"', "")
    return "OCMF|" + text + "|" + json.dumps(_sig() if s is None else s)


def codes(result, level="problems"):
    return [x["code"] for x in result[level]]


class ExampleFile(unittest.TestCase):
    def test_example_has_no_problems(self):
        r = M.check(EXAMPLE)
        self.assertTrue(r["ok"], r["problems"])
        self.assertEqual(r["signature"], "podpis niesprawdzony (wymaga klucza publicznego i biblioteki kryptograficznej)")

    def test_energy_per_register_keeps_representation(self):
        regs = {x["RI"]: x for x in M.check(EXAMPLE)["records"][0]["registers"]}
        self.assertEqual(regs["01-0B:01.08.00*FF"]["energy"], "29.500")
        self.assertEqual(regs["01-0B:01.08.00*FF"]["begin"], "2935.600")
        self.assertEqual(regs["01-0B:01.08.00*FF"]["CL"], "0.5")
        self.assertEqual(regs["01-0B:B3.08.00*FF"]["energy"], "29.000")
        self.assertEqual(regs["01-0B:B1.08.00*FF"]["obis_table_25"], "Total Import Device Energy")

    def test_signature_defaults(self):
        s = M.check(EXAMPLE)["records"][0]["signature"]
        self.assertEqual((s["SA"], s["SE"], s["SM"], s["verified"]),
                         ("ECDSA-secp256r1-SHA256", "hex", "application/x-der", False))

    def test_compact_form_equals_pretty_form(self):
        self.assertTrue(M.check(to_text(_payload()))["ok"])


class InputErrors(unittest.TestCase):
    def test_no_header(self):
        with self.assertRaises(M.InputError):
            M.check(EXAMPLE[4:])

    def test_broken_json(self):
        with self.assertRaises(M.InputError):
            M.check("OCMF|{\"PG\": |{}")

    def test_missing_signature_section(self):
        with self.assertRaises(M.InputError):
            M.check(EXAMPLE.split("}|{")[0] + "}")

    def test_empty(self):
        with self.assertRaises(M.InputError):
            M.check("  \n")


class Fields(unittest.TestCase):
    def mutate(self, fn):
        p = _payload()
        fn(p)
        return M.check(to_text(p))

    def test_pg_required_and_format(self):
        self.assertIn("missing", codes(self.mutate(lambda p: p.pop("PG"))))
        self.assertIn("value", codes(self.mutate(lambda p: p.update(PG="T012"))))
        self.assertIn("value", codes(self.mutate(lambda p: p.update(PG="X5"))))

    def test_fv_major_minor(self):
        self.assertIn("value", codes(self.mutate(lambda p: p.update(FV="1.4.1"))))

    def test_ms_missing_with_gs_is_warning(self):
        r = self.mutate(lambda p: p.pop("MS"))
        self.assertTrue(r["ok"])
        self.assertIn("missing", codes(r, "warnings"))

    def test_no_serial_at_all_is_problem(self):
        r = self.mutate(lambda p: (p.pop("MS"), p.pop("GS")))
        self.assertIn("missing", codes(r))

    def test_user_assignment_required_in_transaction(self):
        self.assertIn("missing", codes(self.mutate(lambda p: p.pop("IS"))))
        self.assertIn("missing", codes(self.mutate(lambda p: p.pop("IT"))))
        self.assertIn("type", codes(self.mutate(lambda p: p.update(IS="true"))))

    def test_fiscal_record_without_user_assignment_and_tx(self):
        def fiscal(p):
            p["PG"] = "F7"
            for k in ("IS", "IL", "IF", "IT", "ID", "TT"):
                p.pop(k)
            for r in p["RD"]:
                r.pop("TX")
        self.assertTrue(self.mutate(fiscal)["ok"])
        self.assertIn("user-assignment", codes(self.mutate(lambda p: p.update(PG="F7"))))

    def test_if_array_and_values(self):
        self.assertIn("type", codes(self.mutate(lambda p: p.update(IF="RFID_PLAIN"))))
        self.assertIn("value", codes(self.mutate(lambda p: p.update(IF=["RFID_FOO"]))))
        self.assertIn("cardinality", codes(self.mutate(lambda p: p.update(IF=["RFID_NONE", "OCPP_NONE",
                                                                             "ISO15118_NONE", "PLMN_NONE",
                                                                             "RFID_PLAIN"]))))
        self.assertTrue(self.mutate(lambda p: p.update(IF=[]))["ok"])

    def test_il_and_it_values(self):
        self.assertIn("value", codes(self.mutate(lambda p: p.update(IL="GOOD"))))
        self.assertIn("value", codes(self.mutate(lambda p: p.update(IT="RFID"))))

    def test_id_formats_table_17(self):
        self.assertIn("id-format", codes(self.mutate(lambda p: p.update(ID="1F2D3A4F55"))))   # 5 bytes
        self.assertTrue(self.mutate(lambda p: p.update(ID="1F2D3A4F"))["ok"])              # 4 bytes
        self.assertIn("id-format", codes(self.mutate(lambda p: p.update(IT="EMAID", ID="DE8AA001234567"[:13]))))
        self.assertTrue(self.mutate(lambda p: p.update(IT="EMAID", ID="DE8AA001234567"))["ok"])
        self.assertIn("id-format", codes(self.mutate(lambda p: p.update(IT="EVCCID", ID="00" * 13))))
        self.assertIn("id-format", codes(self.mutate(lambda p: p.update(IT="PHONE_NUMBER", ID="4930123"))))
        self.assertIn("length", codes(self.mutate(lambda p: p.update(IT="CENTRAL", ID="x" * 41))))

    def test_tt_length(self):
        self.assertIn("length", codes(self.mutate(lambda p: p.update(TT="x" * 251))))

    def test_cable_loss(self):
        self.assertIn("missing", codes(self.mutate(lambda p: p["LC"].pop("LR"))))
        self.assertIn("value", codes(self.mutate(lambda p: p["LC"].update(LU="Ohm"))))
        self.assertIn("length", codes(self.mutate(lambda p: p["LC"].update(LN="x" * 21))))

    def test_charge_point_type(self):
        self.assertIn("value", codes(self.mutate(lambda p: p.update(CT="EVSE", CI="DE*ABC*E1"))))
        self.assertIn("value", codes(self.mutate(lambda p: p.update(CT="CBIDC", CI="STEVE_01"))))
        self.assertTrue(self.mutate(lambda p: p.update(CT="CBIDC", CI="STEVE_01 1"))["ok"])

    def test_vendor_extension_keys(self):
        r = self.mutate(lambda p: p.update(XA="vendor"))
        self.assertTrue(r["ok"])
        self.assertNotIn("unknown-field", codes(r, "warnings"))
        self.assertIn("unknown-field", codes(self.mutate(lambda p: p.update(QQ=1)), "warnings"))

    def test_pipe_inside_section(self):
        self.assertIn("pipe", codes(self.mutate(lambda p: p.update(GV="1.4|p3"))))


class Readings(unittest.TestCase):
    def mutate(self, fn):
        p = _payload()
        fn(p["RD"])
        return M.check(to_text(p))

    def test_tm_format_and_status(self):
        self.assertIn("value", codes(self.mutate(lambda rd: rd[0].update(TM="2018-07-24T13:22:04.000+02:00 S"))))
        self.assertIn("value", codes(self.mutate(lambda rd: rd[0].update(TM="2018-07-24T13:22:04,000+0200"))))
        self.assertIn("value", codes(self.mutate(lambda rd: rd[0].update(TM="2018-07-24T13:22:04,000+0200 Q"))))
        r = self.mutate(lambda rd: rd[0].update(TM="2018-07-24T13:22:04,000+0200 U"))
        self.assertTrue(r["ok"])
        self.assertIn("time-status", codes(r, "warnings"))

    def test_tx_st_ru_rt_values(self):
        self.assertIn("value", codes(self.mutate(lambda rd: rd[1].update(TX="Z"))))
        self.assertIn("value", codes(self.mutate(lambda rd: rd[0].update(ST="Q"))))
        self.assertIn("meter-state", codes(self.mutate(lambda rd: rd[1].update(ST="M"))))
        self.assertIn("value", codes(self.mutate(lambda rd: rd[0].update(RU="MWh"))))
        self.assertIn("value", codes(self.mutate(lambda rd: rd[0].update(RT="3P"))))

    def test_rv_must_be_number(self):
        self.assertIn("type", codes(self.mutate(lambda rd: rd[0].update(RV="2935.600"))))

    def test_error_flags_and_exception(self):
        self.assertIn("error-flag", codes(self.mutate(lambda rd: rd[1].update(EF="E"))))
        self.assertIn("error-flag", codes(self.mutate(lambda rd: rd[1].update(EF="t"))))
        self.assertIn("value", codes(self.mutate(lambda rd: rd[1].update(EF="x"))))
        self.assertIn("exception", codes(self.mutate(lambda rd: rd[1].update(TX="X"))))

    def test_end_below_begin(self):
        self.assertIn("decreasing", codes(self.mutate(lambda rd: rd[1].update(RV=Decimal("2900.000")))))

    def test_end_before_begin_time(self):
        self.assertIn("time-order", codes(self.mutate(lambda rd: rd[1].update(TM="2018-07-24T13:20:04,000+0200 S"))))

    def test_unit_mismatch_no_conversion(self):
        r = self.mutate(lambda rd: rd[1].update(RU="Wh", RV=Decimal("2965100")))
        self.assertIn("unit", codes(r))

    def test_omitted_fields_inherit_within_record(self):
        def strip(rd):
            for k in ("RI", "RU", "RT", "EF", "ST"):
                rd[1].pop(k)
        r = self.mutate(strip)
        self.assertTrue(r["ok"], r["problems"])
        regs = {x["RI"]: x for x in r["records"][0]["registers"]}
        self.assertEqual(regs["01-0B:01.08.00*FF"]["energy"], "29.500")

    def test_reading_without_rv_is_event(self):
        r = self.mutate(lambda rd: rd.insert(1, {"TM": "2018-07-24T13:24:04,000+0200 S", "TX": "C", "ST": "D"}))
        self.assertIn("rv-omitted", codes(r, "warnings"))
        self.assertIn("meter-state", codes(r))

    def test_cl_not_reset_at_begin(self):
        self.assertIn("cl-reset", codes(self.mutate(lambda rd: rd[0].update(CL=Decimal("0.2"))), "warnings"))

    def test_empty_rd(self):
        p = _payload()
        p["RD"] = []
        self.assertIn("value", codes(M.check(to_text(p))))


class Signature(unittest.TestCase):
    def sig(self, s):
        return M.check(to_text(_payload(), s))

    def test_sd_required(self):
        self.assertIn("missing", codes(self.sig({})))

    def test_sd_hex_and_base64(self):
        self.assertIn("value", codes(self.sig({"SD": "XYZ0"})))
        self.assertIn("value", codes(self.sig({"SD": "ABC"})))
        self.assertTrue(self.sig({"SE": "base64", "SD": "MEUCIQ=="})["ok"])
        self.assertIn("value", codes(self.sig({"SE": "base64", "SD": "!!"})))
        self.assertIn("value", codes(self.sig({"SE": "base32", "SD": "AA"})))

    def test_sa_table_22(self):
        self.assertTrue(self.sig({"SA": "ECDSA-brainpool384r1-SHA256", "SD": "AA"})["ok"])
        # Table 23 lists public key types (no hash), they are not signature algorithms
        self.assertIn("value", codes(self.sig({"SA": "ECDSA-secp256r1", "SD": "AA"})))

    def test_sm_only_der(self):
        self.assertIn("value", codes(self.sig({"SM": "application/pkcs7", "SD": "AA"})))

    def test_extension_keys_signature(self):
        r = self.sig({"SD": "AA", "A1": "processed", "U1": "vendor"})
        self.assertNotIn("unknown-field", codes(r, "warnings"))


class Sequence(unittest.TestCase):
    """Several records of one charging process (SR mode: start and stop in separate records)."""

    def two(self, pg2="T12346", ms2=None):
        p1, p2 = _payload(), _payload()
        p1["RD"] = [p1["RD"][0]]
        p2["RD"] = [p2["RD"][1]]
        p2["PG"] = pg2
        if ms2:
            p2["MS"] = ms2
        return to_text(p1) + "\n" + to_text(p2)

    def test_continuous(self):
        r = M.check(self.two())
        self.assertTrue(r["ok"], r["problems"])
        self.assertEqual(len(r["records"]), 2)

    def test_gap_in_pagination(self):
        self.assertIn("pagination", codes(M.check(self.two(pg2="T12348"))))

    def test_different_source(self):
        self.assertIn("source", codes(M.check(self.two(ms2="OTHER"))))

    def test_missing_end(self):
        p1 = _payload()
        p1["RD"] = [p1["RD"][0]]
        p2 = _payload()
        p2["PG"] = "T12346"
        p2["RD"] = [dict(p2["RD"][0], TX="C", RV=Decimal("2950.000"))]
        self.assertIn("sequence", codes(M.check(to_text(p1) + to_text(p2))))

    def test_single_partial_record_warns(self):
        p = _payload()
        p["RD"] = [p["RD"][0]]
        r = M.check(to_text(p))
        self.assertTrue(r["ok"])
        self.assertIn("partial", codes(r, "warnings"))


class Cli(unittest.TestCase):
    def run_cli(self, text, *args):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "r.ocmf"
            f.write_text(text, encoding="utf-8")
            return subprocess.run([sys.executable, "-B", str(SCRIPT), str(f), *args], capture_output=True, encoding="utf-8", errors="replace")

    def test_exit_codes(self):
        self.assertEqual(self.run_cli(EXAMPLE).returncode, 0)
        p = _payload()
        p["RD"][1]["ST"] = "M"
        self.assertEqual(self.run_cli(to_text(p)).returncode, 1)
        self.assertEqual(self.run_cli("not ocmf").returncode, 2)

    def test_json_output(self):
        out = self.run_cli(EXAMPLE, "--json")
        data = json.loads(out.stdout)
        self.assertTrue(data["ok"])
        self.assertIn("podpis niesprawdzony", data["signature"])

    def test_text_output_says_signature_not_verified(self):
        self.assertIn("podpis niesprawdzony", self.run_cli(EXAMPLE).stdout)


if __name__ == "__main__":
    unittest.main()
