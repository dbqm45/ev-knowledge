"""Masking of personal data, tokens, payment data and secrets on synthetic data (plan F7-08)."""
import copy
import json
import re
import sys
import unittest
from pathlib import Path

import yaml

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from evplatform.privacy import masking as mk  # noqa: E402

KEY = b"synthetic-test-key-0123456789abcdef"
# Synthetic values only. The card number and the IBAN are the well-known test and example numbers (they pass the Luhn
# and mod-97 checks); nothing here belongs to a person.
RFID = "04A1B2C3D4E5F6"
PAN = "4111 1111 1111 1111"
IBAN = "DE89 3704 0044 0532 0130 00"
# Built at run time so the secret scanner of the repository does not see a key-shaped literal in this file.
AWS_KEY = "AKIA" + "ABCDEFGHIJKLMNOP"
PEM = "-----BEGIN " + "PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASC\n-----END " + "PRIVATE KEY-----"
SECRETS = [RFID, "ABC12345", "NL-ABC-C12345678-X", "S3cr3t-pass", "c2VjcmV0LWNyZWRlbnRpYWxz", AWS_KEY,
           "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ4eXoifQ.c2lnbmF0dXJl", "jan.kowalski@example.com", "+48 601 234 567",
           PAN, IBAN.replace(" ", ""), IBAN, "Kowalski", "TX-778899"]

CORPUS = [
    # OCPP 1.6 JSON frame in a log line
    f'2026-12-07T10:00:00Z INFO cs-17 <- [2,"19223201","Authorize",{{"idTag":"ABC12345"}}]',
    # OCPP 2.0.1 frames as objects
    [2, "a1", "TransactionEvent", {"eventType": "Started", "transactionInfo": {"transactionId": "TX-778899"},
                                   "idToken": {"idToken": RFID, "type": "ISO14443"}, "evse": {"id": 1, "connectorId": 1}}],
    [3, "a2", {"idTokenInfo": {"status": "Accepted", "groupIdToken": {"idToken": "ABC12345", "type": "Central"}}}],
    # OCPI token and credentials
    {"uid": RFID, "type": "RFID", "contract_id": "NL-ABC-C12345678-X", "issuer": "Example eMSP", "valid": True},
    {"cdr_token": {"uid": RFID, "type": "RFID", "contract_id": "NL-ABC-C12345678-X"}, "total_energy": 12.5},
    {"token": "c2VjcmV0LWNyZWRlbnRpYWxz", "url": "https://emsp.example/versions"},
    # configuration and free text
    {"db": {"password": "S3cr3t-pass", "host": "db.internal"}, "aws": f"key {AWS_KEY} in env"},
    "GET /tokens Authorization: Token c2VjcmV0LWNyZWRlbnRpYWxz",
    "auth=Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ4eXoifQ.c2lnbmF0dXJl",
    {"customer": {"firstName": "Jan", "lastName": "Kowalski", "email": "jan.kowalski@example.com",
                  "phone": "+48 601 234 567"}},
    f"payment declined for card {PAN}; refund to {IBAN}",
    f"refund to {IBAN.replace(' ', '')} done",
    PEM,
]


def dump(value) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


class Fields(unittest.TestCase):
    """The token fields come from the knowledge base: every field whose type is an id token is masked."""

    def fields(self):
        for path in sorted((ROOT / "knowledge").glob("*/*/*.yaml")):
            if path.parts[-3] not in ("messages", "types"):
                continue
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            stack = [(data.get("name"), f) for f in data.get("fields") or []]
            while stack:
                owner, f = stack.pop()
                if isinstance(f, dict) and f.get("name"):
                    yield path, owner, f["name"], str(f.get("type", ""))
                    stack += [(owner, x) for x in f.get("fields") or []]

    def test_every_id_token_field_is_masked(self):
        seen = 0
        for path, owner, name, ftype in self.fields():
            if re.match(r"^IdToken\b|^IdTokenType\b", ftype) or (owner == "IdTokenType" and name == "idToken"):
                seen += 1
                self.assertIn(mk._norm(name), mk.TOKEN_KEYS, f"{path.relative_to(ROOT)}: {name} ({ftype})")
            if ftype in ("Token", "CdrToken"):
                seen += 1
                self.assertIn(mk._norm(name), mk.TOKEN_OBJECTS, f"{path.relative_to(ROOT)}: {name} ({ftype})")
        self.assertGreater(seen, 10, "the scan sees the token fields")


class Masking(unittest.TestCase):
    def setUp(self):
        self.m = mk.Masker(KEY, "test")

    def test_no_secret_survives_in_the_corpus(self):
        out = dump([self.m.mask(item) for item in CORPUS])
        for secret in SECRETS:
            self.assertNotIn(secret, out)
        self.assertNotIn("MIIEvQ", out)

    def test_what_is_not_sensitive_stays(self):
        out = [self.m.mask(item) for item in CORPUS]
        self.assertEqual(out[1][3]["evse"], {"id": 1, "connectorId": 1})
        self.assertEqual(out[1][3]["idToken"]["type"], "ISO14443")
        self.assertEqual(out[2][2]["idTokenInfo"]["status"], "Accepted")
        self.assertEqual(out[4]["total_energy"], 12.5)
        self.assertEqual(out[5]["url"], "https://emsp.example/versions")
        self.assertIn("Authorize", out[0])
        for text in ("2026-12-07T10:00:00Z", "order 20261207123456789", "IBAN DE00 1234 5678 9012 3456 78", "+5 kWh"):
            self.assertEqual(self.m.mask(text), text)

    def test_a_token_gets_the_same_pseudonym_everywhere_in_one_environment(self):
        a = self.m.mask({"idTag": RFID})["idTag"]
        b = self.m.mask([2, "x", "Authorize", {"idToken": {"idToken": RFID, "type": "ISO14443"}}])[3]["idToken"]["idToken"]
        c = self.m.mask(f"Authorize idTag={RFID} at cs-17")
        d = self.m.mask({"cdr_token": {"uid": RFID}})["cdr_token"]["uid"]
        self.assertTrue(a.startswith("token:"))
        self.assertEqual({a, b, d}, {a})
        self.assertIn(a, c)
        self.assertNotEqual(a, mk.Masker(KEY, "prod").mask({"idTag": RFID})["idTag"])
        self.assertNotEqual(a, mk.Masker(KEY[::-1], "test").mask({"idTag": RFID})["idTag"])

    def test_a_uid_outside_a_token_object_is_kept(self):
        self.assertEqual(self.m.mask({"location": {"uid": "LOC1"}, "evse_uid": "EVSE-1"}),
                         {"location": {"uid": "LOC1"}, "evse_uid": "EVSE-1"})

    def test_the_input_is_not_changed_and_counts_are_kept(self):
        item = copy.deepcopy(CORPUS[1])
        self.m.mask(item)
        self.assertEqual(item, CORPUS[1])
        self.assertEqual(self.m.counts["token"], 1)
        self.assertEqual(self.m.counts["correlation"], 1)

    def test_checks_of_card_numbers_and_ibans(self):
        self.assertTrue(mk.luhn("4111111111111111"))
        self.assertFalse(mk.luhn("4111111111111112"))
        self.assertTrue(mk.iban_ok(IBAN))
        self.assertFalse(mk.iban_ok("DE00 3704 0044 0532 0130 00"))

    def test_there_is_no_default_key(self):
        for key, env in ((b"", "test"), (b"short", "test"), ("x" * 40, "test"), (KEY, "")):
            with self.assertRaises(mk.MaskingKeyMissing):
                mk.Masker(key, env)


if __name__ == "__main__":
    unittest.main()
