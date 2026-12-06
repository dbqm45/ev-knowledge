"""Testy tools/schema_check.py (stdlib unittest; własne katalogi tymczasowe, bez sieci i bez prawdziwych schematów)."""
import hashlib
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import yaml

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import schema_check as sc  # noqa: E402

RESET_REQUEST = {"$id": "urn:OCPP:Cp:2:2020:3:ResetRequest", "comment": "OCPP 2.0.1 FINAL", "type": "object",
                 "definitions": {"ResetEnumType": {"type": "string", "enum": ["Immediate", "OnIdle"]},
                                 "CustomDataType": {"type": "object"}},
                 "properties": {"customData": {"$ref": "#/definitions/CustomDataType"}, "type": {"$ref": "#/definitions/ResetEnumType"},
                                "evseId": {"type": "integer"}},
                 "required": ["type"]}
RESET_RESPONSE = {"$id": "urn:OCPP:Cp:2:2020:3:ResetResponse", "type": "object",
                  "definitions": {"ResetStatusEnumType": {"type": "string", "enum": ["Accepted", "Rejected", "Scheduled"]}},
                  "properties": {"status": {"$ref": "#/definitions/ResetStatusEnumType"}}, "required": ["status"]}
TX_EVENT = {"$id": "urn:OCPP:Cp:2:2020:3:TransactionEventRequest", "type": "object",
            "definitions": {"TriggerReasonEnumType": {"type": "string", "enum": ["Authorized", "RemoteStop", "EVConnectTimeout"]},
                            "ReasonEnumType": {"type": "string", "enum": ["Local", "Remote", "DeAuthorized"]},
                            "ChargingStateEnumType": {"type": "string", "enum": ["Charging", "EVConnected"]},
                            "TransactionEventEnumType": {"type": "string", "enum": ["Started", "Updated", "Ended"]},
                            "TransactionType": {"type": "object", "properties": {
                                "chargingState": {"$ref": "#/definitions/ChargingStateEnumType"},
                                "stoppedReason": {"$ref": "#/definitions/ReasonEnumType"}}}},
            "properties": {"eventType": {"$ref": "#/definitions/TransactionEventEnumType"},
                           "triggerReason": {"$ref": "#/definitions/TriggerReasonEnumType"},
                           "transactionInfo": {"$ref": "#/definitions/TransactionType"}},
            "required": ["eventType", "triggerReason", "transactionInfo"]}
RESET_16 = {"id": "urn:OCPP:1.6:2019:12:ResetRequest", "type": "object",
            "properties": {"type": {"type": "string", "enum": ["Hard", "Soft"]}}, "required": ["type"]}
RESET_16_CONF = {"id": "urn:OCPP:1.6:2019:12:ResetResponse", "type": "object",
                 "properties": {"status": {"type": "string", "enum": ["Accepted", "Rejected"]}}, "required": ["status"]}


def dump(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def msg(name, role, fields, proto="ocpp-2.0.1", statuses=None):
    d = {"name": name, "protocol": proto, "role": role, "title": name, "fields": fields}
    if statuses:
        d["statuses"] = statuses
    return d


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        sd = self.root / ".cache" / "schemas" / "abc"
        for n, s in (("ResetRequest", RESET_REQUEST), ("ResetResponse", RESET_RESPONSE), ("TransactionEventRequest", TX_EVENT),
                     ("Reset", RESET_16), ("ResetResponse16", RESET_16_CONF)):
            sd.mkdir(parents=True, exist_ok=True)
            (sd / f"{n}.json").write_text(json.dumps(s), encoding="utf-8")
        k = self.root / "knowledge" / "messages"
        dump(k / "ocpp-2.0.1" / "Reset.yaml", msg("Reset", "request", [{"name": "type", "required": True}, {"name": "evseId", "required": False}]))
        dump(k / "ocpp-2.0.1" / "ResetResponse.yaml", msg("ResetResponse", "response", [{"name": "status", "required": True}],
                                                          statuses=["Accepted", "Rejected", "Scheduled"]))
        dump(k / "ocpp-1.6" / "Reset.yaml", msg("Reset", "request", [{"name": "type", "required": True}], proto="ocpp-1.6"))
        dump(k / "ocpp-1.6" / "ResetConf.yaml", msg("ResetConf", "response", [{"name": "status", "required": True}], proto="ocpp-1.6",
                                                    statuses=["Accepted", "Rejected"]))
        dump(k / "ocpi-2.3.0" / "PutSession.yaml", msg("PutSession", "request", [{"name": "id", "required": True}], proto="ocpi-2.3.0"))

    def tearDown(self):
        self._tmp.cleanup()

    def run_check(self):
        sets = sc.load_sets(self.root)
        probs, checked, skipped = sc.check_messages(self.root, sets)
        lp, lits = sc.check_literals(self.root, sets)
        return probs + lp, checked, skipped, lits

    def mutate(self, rel, fn):
        p = self.root / "knowledge" / "messages" / rel
        d = yaml.safe_load(p.read_text(encoding="utf-8"))
        fn(d)
        dump(p, d)


class SchemaSets(unittest.TestCase):
    def test_schema_ids_map_to_protocol_sets(self):
        self.assertEqual(sc.kind_of({"$id": "urn:OCPP:1.6:2019:12:ResetRequest"}), "ocpp-1.6")
        self.assertEqual(sc.kind_of({"$id": "urn:OCPP:Cp:2:2020:3:ResetRequest"}), "ocpp-2.0.1")
        self.assertEqual(sc.kind_of({"$id": "urn:OCPP:Cp:2:2025:1:ResetRequest"}), "ocpp-2.1")
        self.assertIsNone(sc.kind_of({"$id": "urn:other:ResetRequest"}))


class Messages(Base):
    def test_matching_messages_pass_and_other_protocols_are_skipped(self):
        probs, checked, skipped, _ = self.run_check()
        self.assertEqual(probs, [])
        self.assertEqual((checked, skipped), (4, 1))

    def test_extra_and_missing_fields(self):
        self.mutate("ocpp-2.0.1/Reset.yaml", lambda d: d.update(fields=[{"name": "type", "required": True}, {"name": "zmyslone", "required": False}]))
        probs = self.run_check()[0]
        self.assertTrue(any("brak pola `evseId`" in p for p in probs), probs)
        self.assertTrue(any("`zmyslone` nie występuje" in p for p in probs), probs)

    def test_required_flag_must_match(self):
        self.mutate("ocpp-2.0.1/Reset.yaml", lambda d: d["fields"][0].update(required=False))
        self.assertTrue(any("jest wymagane w schemacie" in p for p in self.run_check()[0]))
        self.mutate("ocpp-2.0.1/Reset.yaml", lambda d: d["fields"][0].update(required=True) or d["fields"][1].update(required=True))
        self.assertTrue(any("jest opcjonalne w schemacie" in p for p in self.run_check()[0]))

    def test_statuses_must_equal_an_enumeration(self):
        self.mutate("ocpp-2.0.1/ResetResponse.yaml", lambda d: d.update(statuses=["Accepted", "Rejected", "Reboot"]))
        self.assertTrue(any("`statuses`" in p and "Reboot" in p for p in self.run_check()[0]))

    def test_1_6_response_name_maps_to_response_schema(self):
        self.assertEqual(sc.schema_title("ResetConf", "response"), "ResetResponse")
        self.assertEqual(sc.schema_title("Reset", "request"), "ResetRequest")
        self.assertEqual(sc.schema_title("ResetResponse", "response"), "ResetResponse")

    def test_missing_schema_is_reported(self):
        dump(self.root / "knowledge" / "messages" / "ocpp-2.0.1" / "Nieistniejacy.yaml", msg("Nieistniejacy", "request", []))
        self.assertTrue(any("brak schematu NieistniejacyRequest" in p for p in self.run_check()[0]))


class Literals(Base):
    def write(self, text):
        p = self.root / "knowledge" / "processes"
        p.mkdir(parents=True, exist_ok=True)
        (p / "x.yaml").write_text(text, encoding="utf-8")

    def test_known_values_pass(self):
        self.write('d: "stacja wysyła TransactionEvent z eventType Ended, triggerReason RemoteStop i stoppedReason Remote, chargingState EVConnected"\n')
        probs, _, _, lits = self.run_check()
        self.assertEqual(probs, [])
        self.assertEqual(lits, 4)

    def test_unknown_value_is_reported(self):
        self.write('d: "triggerReason EVConnectionTimeout"\n')
        self.assertTrue(any("triggerReason EVConnectionTimeout" in p for p in self.run_check()[0]))

    def test_value_only_in_2_1_is_allowed(self):
        self.write('d: "triggerReason TxResumed"\n')
        s21 = {"$id": "urn:OCPP:Cp:2:2025:1:TransactionEventRequest", "type": "object",
               "properties": {"triggerReason": {"$ref": "#/definitions/T"}},
               "definitions": {"T": {"enum": ["TxResumed"]}}}
        probs, n = sc.check_literals(self.root, {"ocpp-2.1": {"TransactionEventRequest": s21}})
        self.assertEqual((probs, n), ([], 1))
    def test_quoted_source_typo_is_allowed(self):
        self.write('d: "diagram pisze stoppedReason Deauthorzed"\n')
        self.assertEqual(self.run_check()[0], [])

    def test_no_schemas_means_skip(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(sc.main(["--root", d, "check"]), 0)


class Extract(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def make_zip(self, members: dict) -> Path:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for n, data in members.items():
                z.writestr(n, data)
        p = self.root / "paczka.zip"
        p.write_bytes(buf.getvalue())
        return p

    def register(self, path: Path):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        dump(self.root / "sources" / "test.yaml", {"documents": [{"id": "T", "title": "t", "sha256": digest}]})

    def test_zip_with_unregistered_hash_is_refused(self):
        z = self.make_zip({"a.json": json.dumps(RESET_REQUEST)})
        dump(self.root / "sources" / "test.yaml", {"documents": []})
        code, text = sc.cmd_extract(z, self.root)
        self.assertEqual(code, 1)
        self.assertIn("NOT_IN_REGISTRY", text)
        self.assertFalse((self.root / ".cache").exists())

    def test_registered_zip_is_extracted_with_nested_archive_and_safe_names(self):
        inner = io.BytesIO()
        with zipfile.ZipFile(inner, "w") as z:
            z.writestr("ResetRequest.json", json.dumps(RESET_REQUEST))
        z = self.make_zip({"x/schemas/json/Reset.json": json.dumps(RESET_16), "nested/schemas.zip": inner.getvalue(),
                           "../../ucieczka.json": "{}", "readme.txt": "tekst"})
        self.register(z)
        code, text = sc.cmd_extract(z, self.root)
        self.assertEqual(code, 0, text)
        out = next((self.root / ".cache" / "schemas").iterdir())
        names = sorted(p.name for p in out.glob("*.json"))
        self.assertIn("Reset.json", names)
        self.assertIn("ResetRequest.json", names)
        self.assertFalse((self.root / "ucieczka.json").exists())
        self.assertEqual(set(sc.load_sets(self.root)), {"ocpp-1.6", "ocpp-2.0.1"})


if __name__ == "__main__":
    unittest.main()
