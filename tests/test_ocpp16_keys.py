"""Tests of the OCPP 1.6 configuration keys in knowledge/variables/OCPP16 (gap G-052)."""
import sys
import unittest
from pathlib import Path

import yaml

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import ev_kb_model  # noqa: E402

KEYS = ROOT / "knowledge" / "variables" / "OCPP16"
SOURCE_TEXT = ROOT / ".cache" / "ev-kb" / "16.txt"


def load(name):
    return yaml.safe_load((KEYS / f"{name}.yaml").read_text(encoding="utf-8"))


class TestKeys(unittest.TestCase):
    def test_all_keys_are_present_and_consistent(self):
        files = sorted(KEYS.glob("*.yaml"))
        self.assertEqual(len(files), 45)           # 43 keys of section 9 plus two added by the errata sheet
        for p in files:
            d = yaml.safe_load(p.read_text(encoding="utf-8"))
            self.assertEqual((d["component"], d["name"], d["protocol"]), ("OCPP16", p.stem, "ocpp-1.6"), p.name)
            self.assertIn(d["profile"], {"Core", "LocalAuthListManagement", "Reservation", "SmartCharging"}, p.name)
            self.assertIn(d["mutability"], {"readonly", "readwrite", "either"}, p.name)
            self.assertIsInstance(d["required"], bool, p.name)
            self.assertTrue(all(s.startswith(("[16 §", "[16E §", "[J16E §")) for s in d["sources"]), p.name)

    def test_facts_from_the_registered_document(self):
        d = load("HeartbeatInterval")
        self.assertEqual((d["required"], d["mutability"], d["datatype"], d["unit"]), (True, "readwrite", "integer", "seconds"))
        d = load("NumberOfConnectors")
        self.assertEqual((d["required"], d["mutability"]), (True, "readonly"))
        d = load("AuthorizeRemoteTxRequests")
        self.assertEqual(d["mutability"], "either")            # the source leaves the choice to the implementation

    def test_errata_changes_are_applied_and_cited(self):
        d = load("StopTransactionOnEVSideDisconnect")           # errata 3.80: optional, R or RW
        self.assertEqual((d["required"], d["mutability"]), (False, "either"))
        self.assertIn("[16E §3.80]", d["sources"])
        d = load("UnlockConnectorOnEVSideDisconnect")           # errata 3.84 and 3.85: R or RW
        self.assertEqual(d["mutability"], "either")
        self.assertIn("[16E §3.84]", d["sources"])
        for name, tag in (("MessageTimeout", "[16E §3.83]"), ("StopTransactionMaxMeterValues", "[16E §3.91]")):
            self.assertEqual(load(name)["sources"], [tag])      # keys that exist only through the errata sheet

    def test_lists_of_values(self):
        self.assertIn("RemoteTrigger", load("SupportedFeatureProfiles")["values"])
        self.assertEqual(load("ChargingScheduleAllowedChargingRateUnit")["values"], ["Current", "Power"])

    @unittest.skipUnless(SOURCE_TEXT.is_file(), "no local copy of the OCPP 1.6 text")
    def test_descriptions_are_paraphrases_not_quotations(self):
        source = " ".join(SOURCE_TEXT.read_text(encoding="utf-8", errors="replace").split())
        copied = []
        for p in sorted(KEYS.glob("*.yaml")):
            words = " ".join(yaml.safe_load(p.read_text(encoding="utf-8"))["description"].split()).split()
            for i in range(max(0, len(words) - 7)):          # no run of 8 consecutive words taken over from the source
                if " ".join(words[i:i + 8]) in source:
                    copied.append(f"{p.stem}: {words[i:i + 8]}")
                    break
        self.assertEqual(copied, [], "descriptions must be paraphrases")

    def test_variables_are_found_through_the_tool_core(self):
        r = ev_kb_model.cmd_variable("OCPP16.HeartbeatInterval", None, ROOT)
        self.assertEqual(r["variable"]["id"], "OCPP16.HeartbeatInterval")
        r = ev_kb_model.cmd_variable(None, "local authorization list", ROOT)
        self.assertTrue(any(v["id"].startswith("OCPP16.") for v in r["variables"]))

    def test_one_process_step_and_actions_reference_the_keys(self):
        model = ev_kb_model.load_model(ROOT)
        steps = model["processes"]["ac-charging-16"]["steps"]
        used = {v for s in steps for v in s.get("variables", [])}
        self.assertIn("OCPP16.StopTransactionOnEVSideDisconnect", used)
        self.assertIn("OCPP16.MeterValueSampleInterval", used)
        for action, key in (("remote-start", "OCPP16.AuthorizeRemoteTxRequests"),
                            ("clear-authorization-cache", "OCPP16.AuthorizationCacheEnabled"),
                            ("send-local-authorization-list", "OCPP16.SendLocalListMaxLength"),
                            ("reservation", "OCPP16.ReserveConnectorZeroSupported")):
            variants = [v for v in model["actions"][action]["variants"] if v["protocol"] == "ocpp-1.6"]
            self.assertIn(key, variants[0].get("variables", []), action)


if __name__ == "__main__":
    unittest.main()
