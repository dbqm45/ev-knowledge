"""Masking before indexing, embedding or sending to a model (plan F7-08; specification 01 section 7, 02 section 10,
03 section 9).

What is masked:
- identification tokens (RFID and other idTokens, contract ids): replaced by a stable pseudonym, a keyed hash
  (HMAC-SHA-256) per environment, so the same token correlates across logs of one environment and not across
  environments. The token fields are those whose type in the knowledge base is an id token (test:
  tests/test_masking.py::Fields), plus the OCPI token ids named below;
- correlation keys (transaction and correlation ids): pseudonymized the same way;
- secrets (passwords, credentials tokens, API keys, authorization headers, private keys, JWTs, access keys) and payment
  data (card numbers that pass the Luhn check, IBANs that pass the mod-97 check, CVV): removed;
- personal data (e-mail addresses, phone numbers in international form, name fields): removed.

Detection is by field name in structured data and by pattern in every string, so a token inside a log line or a JSON
frame in a string is found too. It is a safety net, not a guarantee: a token in free text with no field name and no
pattern is not recognized, which is why raw CPMS data is not sent anywhere before an owner decision (D-06).

The pseudonym cannot be reversed here. Reversal for the auditor role (specification 03 section 9) needs a protected
mapping and an access log; it is not built and depends on D-06. There is no default key: without one the masker refuses.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
from collections import Counter
from typing import Any

MIN_KEY_BYTES = 32

# Field names (compared case-insensitively, without "_" and "-").
TOKEN_KEYS = {"idtag", "parentidtag", "idtoken", "additionalidtoken", "groupidtoken", "tokenuid", "contractid"}
# OCPI objects that describe a token: their `uid` is a token id (a `uid` elsewhere is not). An object that has a
# `contract_id` is treated as a token description too.
TOKEN_OBJECTS = {"token", "cdrtoken"}
CORRELATION_KEYS = {"transactionid", "transactionref", "correlationid"}
SECRET_KEYS = {"password", "passwd", "secret", "clientsecret", "apikey", "accesskey", "secretaccesskey", "authorization",
               "privatekey", "basicauthpassword", "credentials", "accesstoken", "refreshtoken"}
# A string under `token` is a credentials token (OCPI credentials); an object under it is a token description.
SECRET_IF_STRING = {"token"}
PAYMENT_KEYS = {"cardnumber", "pan", "iban", "cvv", "cvc", "cvv2"}
PERSONAL_KEYS = {"email", "emailaddress", "phone", "phonenumber", "mobile", "firstname", "lastname", "fullname",
                 "dateofbirth", "birthdate"}

PATTERNS = [
    ("secret", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S)),
    ("secret", re.compile(r"\b(?:Bearer|Basic|Token)\s+[A-Za-z0-9._~+/=-]{8,}", re.I)),
    ("secret", re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}")),
    ("secret", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("secret", re.compile(r"(?i)\b(?:password|passwd|secret|api[_-]?key|client[_-]?secret)\b\s*[=:]\s*\"?[^\s\",;}]+\"?")),
    ("personal", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("payment", re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){2,7}(?:[ ]?[A-Z0-9]{1,3})?\b")),
    ("payment", re.compile(r"(?<![\w.:])(?:\d[ -]?){12,18}\d(?![\d.])")),
    ("personal", re.compile(r"(?<![\w+])\+\d{1,3}(?:[ -]?\d{2,4}){2,5}\b")),
]


# `key = value`, `key: value`, `"key": "value"` in free text (a log line, a query string).
KEY_VALUE = re.compile(r"((\"?)([A-Za-z][A-Za-z_-]*)\2\s*[:=]\s*\"?)([^\s\",;}{\]\[]+)")


def _norm(key: Any) -> str:
    return re.sub(r"[_\-\s]", "", str(key)).lower()


def luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def iban_ok(text: str) -> bool:
    s = text.replace(" ", "")
    if not 15 <= len(s) <= 34:
        return False
    num = "".join(str(int(c, 36)) for c in s[4:] + s[:4])
    return int(num) % 97 == 1


class MaskingKeyMissing(ValueError):
    pass


class Masker:
    def __init__(self, key: bytes, environment: str):
        if not isinstance(key, (bytes, bytearray)) or len(key) < MIN_KEY_BYTES:
            raise MaskingKeyMissing(f"a masking key of at least {MIN_KEY_BYTES} bytes per environment is required")
        if not environment:
            raise MaskingKeyMissing("the environment of the masking key is required")
        self._key, self.environment = bytes(key), environment
        self.counts: Counter = Counter()

    def pseudonym(self, kind: str, value: Any) -> str:
        digest = hmac.new(self._key, f"{self.environment}\x1f{kind}\x1f{value}".encode(), hashlib.sha256).hexdigest()
        self.counts[kind] += 1
        return f"{kind}:{digest[:16]}"

    def _removed(self, kind: str) -> str:
        self.counts[kind] += 1
        return f"[REDACTED:{kind}]"

    def _by_key(self, k: str, value: Any, parent: str | None = None) -> Any:
        """The masked value for a field name, or None when the name is not sensitive."""
        if k in SECRET_KEYS or (k in SECRET_IF_STRING and isinstance(value, str)):
            return self._removed("secret")
        if k in PAYMENT_KEYS:
            return self._removed("payment")
        if k in PERSONAL_KEYS:
            return self._removed("personal")
        if k in TOKEN_KEYS or (k == "uid" and parent in TOKEN_OBJECTS):
            return self.pseudonym("token", value)
        if k in CORRELATION_KEYS:
            return self.pseudonym("correlation", value)
        return None

    def mask_text(self, text: str) -> str:
        """A masked copy of a string: a JSON document is masked by field; other text by `key=value` pairs and patterns."""
        stripped = text.strip()
        if stripped[:1] in "[{":
            try:
                return json.dumps(self.mask(json.loads(stripped)), ensure_ascii=False, separators=(",", ":"))
            except ValueError:
                pass

        def by_key(m: re.Match) -> str:
            masked = self._by_key(_norm(m.group(3)), m.group(4))
            return m.group(0) if masked is None else m.group(1) + masked
        # Secrets first: "Authorization: Bearer <token>" must go whole, before the key-value pass takes "Bearer" as the value.
        for kind, rx in PATTERNS:
            if kind == "secret":
                text = rx.sub(lambda m: self._removed("secret"), text)
        text = KEY_VALUE.sub(by_key, text)
        for kind, rx in PATTERNS:
            if kind == "secret":
                continue
            def repl(m: re.Match, kind: str = kind) -> str:
                s = m.group(0)
                if kind == "payment" and s[:2].isalpha():
                    return self._removed(kind) if iban_ok(s) else s
                if kind == "payment":
                    digits = re.sub(r"\D", "", s)
                    return self._removed(kind) if 13 <= len(digits) <= 19 and luhn(digits) else s
                return self._removed(kind)
            text = rx.sub(repl, text)
        return text

    def mask(self, value: Any, key: str | None = None, parent: str | None = None) -> Any:
        """A masked copy of `value` (dicts, lists, strings and scalars); the input is not changed."""
        k = _norm(key) if key is not None else ""
        if isinstance(value, dict):
            # An object with a contract id describes a token (OCPI Token, CdrToken) even when it has no parent field.
            owner = "token" if "contractid" in {_norm(x) for x in value} else k
            return {kk: self.mask(vv, kk, owner) for kk, vv in value.items()}
        if isinstance(value, list):
            return [self.mask(v, key, parent) for v in value]
        if value is None or isinstance(value, bool):
            return value
        masked = self._by_key(k, value, parent)
        if masked is not None:
            return masked
        if isinstance(value, str):
            return self.mask_text(value)
        return value
