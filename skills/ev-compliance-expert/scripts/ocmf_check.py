#!/usr/bin/env python3
"""Structure and field check of OCMF records (Open Charge Metering Format, S.A.F.E. e.V., revision 1.4.1,
`sources/safe-ocmf.yaml`, id OCMF). Standard library only. Network: none.

  python3 ocmf_check.py <file|-> [--json]

Input: one or more records `OCMF|<payload data section>|<signature section>` [OCMF #Sections], separated by white
space. Several records are checked also as one sequence (one charging process, in the given order).
Exit code: 0 — no problems, 1 — problems found, 2 — input error (file unreadable, no `OCMF|` header, a section
that is not a JSON object).

The signature is NOT verified. Output always says: "podpis niesprawdzony (wymaga klucza publicznego i biblioteki
kryptograficznej)". Reasons from the specification: the public key comes out-of-band, e.g. from a central register
(subsection "Relation of Serial Numbers, Charge Point and Public Key" of [OCMF #JSON based OCMF Format]); the
specification only names the algorithms (ECDSA, curve, SHA-256) [OCMF #Signature methods] and the public key types
[OCMF #Public Key Types], without the key encoding or curve parameters, and the standard library has no ECDSA.
A record without problems is not proof that it is authentic.

Rules (text of OCMF-en.md; locators are heading names):
- Header "OCMF"; sections separated by "|"; "|" is not allowed inside a section [OCMF #Header]
  [OCMF #JSON based OCMF Format]. Payload and signature are JSON objects [OCMF #Payload Data Section]
  [OCMF #Signature Section].
- General information: FV, GI, GS, GV are strings 0..1; FV is <major>.<minor> [OCMF #General Information].
- PG 1..1: `<indicator><number>`, indicator T (transaction) or F (fiscal), number without leading zeros
  [OCMF #Pagination].
- Meter: MV, MM, MF 0..1, MS 1..1 [OCMF #Meter Identification]. Discrepancy: the text above the same table says the
  meter identification is optional if the gateway is identified in the general data. The tool: no MS and no GS and
  no CI = problem (the signing component cannot be identified: subsection "Relation of Serial Numbers..." of
  [OCMF #JSON based OCMF Format]); no MS with GS or CI = warning.
- User assignment (IS, IL, IF, IT, ID, TT) is present exactly when there is a transaction reference, and absent
  otherwise [OCMF #User Assignment]. The tool takes the transaction reference from PG (T/F). IS boolean 1..1,
  IL from table 11 [OCMF #State / Error], IF array of 0..4 strings from tables 13-16 (always an array)
  [OCMF #Relation Details of the User Assignment], IT 1..1 from table 17, ID per IT format of table 17
  (ISO14443: 4 or 7 bytes hex; ISO15693: 8 bytes hex; EMAID: length 14 or 15; EVCCID: at most 12 bytes hex;
  PHONE_NUMBER: leading "+"), data area up to 40 bytes [OCMF #Identification Type]; TT string 0..250.
- CF string 0..25, LC object [OCMF #EVSE Metrologic parameters]; LC: LN string 0..20, LI number, LR number 1..1,
  LU 1..1 "mOhm" or "uOhm" [OCMF #Cable Loss Compensation Parameters].
- CT from table 18 (EVSEID, CBIDC; CBIDC uses a space as separator), CI string [OCMF #Assignment of the Charge Point]
  [OCMF #Charging Point Assignment].
- RD: one or more reading objects [OCMF #Readings]. Fields equal to the previous reading are omitted, only within one
  signed record; RV, RI, RU, RT may be omitted when only a meter event is indicated; RI and RU are a group
  [OCMF #Readings]. TM 1..1 `YYYY-MM-DDThh:mm:ss,mmm+hhmm` + space + time status U/I/S/R [OCMF #Time Status];
  TX from table 7, absent without transaction reference; RV JSON Number whose representation must not be changed;
  RU from table 20 [OCMF #Units]; RT AC/DC [OCMF #Current Types]; CL number, same unit as RV, reset at TX=B;
  EF characters E (energy) and t (time); ST 1..1 from table 10 [OCMF #State / Error of the Meter].
- Vendor extension keys: payload U-Z; signature U-Z and A-F [OCMF #Extension Points in Payload Data Section]
  [OCMF #Extension Points in Signature Section]. Other unknown keys: warning.
- Signature: SA from table 22 (default ECDSA-secp256r1-SHA256) [OCMF #Signature methods], SE hex (default) or base64,
  SM application/x-der (default), SD 1..1 [OCMF #Signed Data]. The tool checks that SD decodes in the SE encoding.
- Usability for billing: TX=X — time and/or energy no longer usable from this reading (incl.); EF — quantities no
  longer usable for billing [OCMF #Readings]; error states and unusable quantities must lead to an error during the
  check [OCMF #Signing and Verification Process]. The tool reports EF with E or t, TX=X and ST other than G as
  problems.
- Sequence of records: continuous pagination, first record start of the charging process, last record end, nothing
  removed or added, all from the same source (serial number) [OCMF #Signing and Verification Process]; each
  pagination counter increments by 1 [OCMF #Pagination].
Not specified by OCMF, behaviour of this tool (Wniosek): within a transaction an energy register (RU kWh or Wh) must
not decrease and reading times of one register must not go back; energy = end - begin of the same RI, computed in
Decimal on the unchanged JSON representation, only when both readings have the same unit (no unit conversion);
a reading without its own RV counts as an event, not as a register value (the omission rule and the event rule of
[OCMF #Readings] are both possible); TM status U or I gives a warning (table 19 describes the states, it does not
say what is billable). OBIS semantics of RI (IEC 62056-6-1 is not in the register) are not checked; the extended OBIS
codes of table 25 are only named [OCMF #Extension to Billing Relevant OBIS Representation].
"""
from __future__ import annotations

import argparse
import base64
import binascii
import datetime as dt
import json
import re
import sys
from decimal import Decimal
from pathlib import Path

SIGNATURE_NOT_VERIFIED = "podpis niesprawdzony (wymaga klucza publicznego i biblioteki kryptograficznej)"

R = {  # locators in the OCMF document (heading names)
    "sections": "[OCMF #Sections]", "header": "[OCMF #Header]", "json": "[OCMF #JSON based OCMF Format]",
    "general": "[OCMF #General Information]", "pg": "[OCMF #Pagination]", "meter": "[OCMF #Meter Identification]",
    "user": "[OCMF #User Assignment]", "il": "[OCMF #State / Error]",
    "if": "[OCMF #Relation Details of the User Assignment]", "it": "[OCMF #Identification Type]",
    "evse": "[OCMF #EVSE Metrologic parameters]", "lc": "[OCMF #Cable Loss Compensation Parameters]",
    "cp": "[OCMF #Assignment of the Charge Point]", "ct": "[OCMF #Charging Point Assignment]",
    "rd": "[OCMF #Readings]", "time": "[OCMF #Time Status]", "units": "[OCMF #Units]",
    "rt": "[OCMF #Current Types]", "st": "[OCMF #State / Error of the Meter]",
    "ext_p": "[OCMF #Extension Points in Payload Data Section]",
    "ext_s": "[OCMF #Extension Points in Signature Section]", "sig": "[OCMF #Signed Data]",
    "sa": "[OCMF #Signature methods]", "verify": "[OCMF #Signing and Verification Process]",
    "key": "[OCMF #JSON based OCMF Format] (podrozdział „Relation of Serial Numbers…”)",
    "obis": "[OCMF #Extension to Billing Relevant OBIS Representation]", "tool": "zachowanie narzędzia (Wniosek)",
}

PAYLOAD_KEYS = {"FV", "GI", "GS", "GV", "PG", "MV", "MM", "MS", "MF", "IS", "IL", "IF", "IT", "ID", "TT", "CF", "LC",
                "CT", "CI", "RD"}
USER_KEYS = ("IS", "IL", "IF", "IT", "ID", "TT")
READING_KEYS = {"TM", "TX", "RV", "RI", "RU", "RT", "CL", "EF", "ST"}
SIGNATURE_KEYS = {"SA", "SE", "SM", "SD"}
TX = {"B": "Begin", "C": "Charging", "X": "Exception", "E": "End", "L": "terminated locally",
      "R": "terminated remotely", "A": "Abort", "P": "Power failure", "S": "Suspended", "T": "Tariff change"}
TX_END = ("E", "L", "R", "A", "P")
UNITS = ("kWh", "Wh", "mOhm", "uOhm")
ENERGY_UNITS = ("kWh", "Wh")
CURRENT = ("AC", "DC")
METER_STATE = {"N": "NOT_PRESENT", "G": "OK", "T": "TIMEOUT", "D": "DISCONNECTED", "R": "NOT_FOUND",
               "M": "MANIPULATED", "X": "EXCHANGED", "I": "INCOMPATIBLE", "O": "OUT_OF_RANGE", "S": "SUBSTITUTE",
               "E": "OTHER_ERROR", "F": "READ_ERROR"}
TIME_STATUS = {"U": "unknown, unsynchronized", "I": "informative (info clock)", "S": "synchronized",
               "R": "relative time accounting"}
IL_VALUES = {"NONE": "without assignment", "HEARSAY": "with assignment", "TRUSTED": "with assignment",
             "VERIFIED": "with assignment", "CERTIFIED": "with assignment", "SECURE": "with assignment",
             "MISMATCH": "error", "INVALID": "error", "OUTDATED": "error", "UNKNOWN": "error"}
IF_GROUPS = {  # tables 13-16
    "RFID": ("RFID_NONE", "RFID_PLAIN", "RFID_RELATED", "RFID_PSK"),
    "OCPP": ("OCPP_NONE", "OCPP_RS", "OCPP_AUTH", "OCPP_RS_TLS", "OCPP_AUTH_TLS", "OCPP_CACHE", "OCPP_WHITELIST",
             "OCPP_CERTIFIED"),
    "ISO15118": ("ISO15118_NONE", "ISO15118_PNC"),
    "PLMN": ("PLMN_NONE", "PLMN_RING", "PLMN_SMS"),
}
IT_VALUES = ("NONE", "DENIED", "UNDEFINED", "ISO14443", "ISO15693", "EMAID", "EVCCID", "EVCOID", "ISO7812",
             "CARD_TXN_NR", "CENTRAL", "CENTRAL_1", "CENTRAL_2", "LOCAL", "LOCAL_1", "LOCAL_2", "PHONE_NUMBER",
             "KEY_CODE")
CT_VALUES = ("EVSEID", "CBIDC")
SA_VALUES = ("ECDSA-secp192k1-SHA256", "ECDSA-secp256k1-SHA256", "ECDSA-secp192r1-SHA256", "ECDSA-secp256r1-SHA256",
             "ECDSA-brainpool256r1-SHA256", "ECDSA-secp384r1-SHA256", "ECDSA-brainpool384r1-SHA256")
SA_DEFAULT = "ECDSA-secp256r1-SHA256"
OBIS_EXT = {"B0": "Total Import Mains Energy", "B1": "Total Import Device Energy",
            "B2": "Transaction Import Mains Energy", "B3": "Transaction Import Device Energy",
            "C0": "Total Export Mains Energy", "C1": "Total Export Device Energy",
            "C2": "Transaction Export Mains Energy", "C3": "Transaction Export Device Energy"}

TM_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2}),(\d{3})([+-])(\d{2})(\d{2}) (\S+)$")
PG_RE = re.compile(r"^([A-Z])(0|[1-9]\d*)$")
FV_RE = re.compile(r"^\d+\.\d+$")
HEX_RE = re.compile(r"^(?:[0-9A-Fa-f]{2})*$")
OBIS_EXT_RE = re.compile(r":([BC][0-3])\.08\.00\*")


class InputError(Exception):
    pass


def _is_number(v) -> bool:
    return isinstance(v, (int, float, Decimal)) and not isinstance(v, bool)


def _hex_bytes(v: str) -> int | None:
    return len(v) // 2 if isinstance(v, str) and v and HEX_RE.match(v) else None


def parse_tm(v):
    """(datetime with offset, time status) or (None, None) when the format of table 7 is not met."""
    m = TM_RE.match(v) if isinstance(v, str) else None
    if not m:
        return None, None
    y, mo, d, h, mi, s, ms, sign, oh, om, status = m.groups()
    try:
        off = dt.timedelta(hours=int(oh), minutes=int(om)) * (1 if sign == "+" else -1)
        t = dt.datetime(int(y), int(mo), int(d), int(h), int(mi), int(s), int(ms) * 1000, dt.timezone(off))
    except ValueError:
        return None, None
    return t, status


def split_records(text: str) -> list[dict]:
    """Records `OCMF|{payload}|{signature}` one after another; InputError when the text is not OCMF at all."""
    s = text.lstrip("﻿")
    dec = json.JSONDecoder(parse_float=Decimal, parse_int=Decimal)
    out, i, n = [], 0, len(s)

    def ws(j):
        while j < n and s[j] in " \t\r\n":
            j += 1
        return j

    i = ws(i)
    if i >= n:
        raise InputError("pusty plik: brak rekordu OCMF")
    while i < n:
        k = len(out) + 1
        if not s.startswith("OCMF", i):
            raise InputError(f"rekord {k}: brak nagłówka 'OCMF' {R['header']}")
        j = ws(i + 4)
        if j >= n or s[j] != "|":
            raise InputError(f"rekord {k}: po nagłówku brak separatora '|' {R['sections']}")
        sections = []
        for name in ("payload", "podpis"):
            j = ws(j + 1)
            try:
                obj, end = dec.raw_decode(s, j)
            except json.JSONDecodeError as e:
                raise InputError(f"rekord {k}: sekcja {name} nie jest poprawnym JSON ({e.msg}, znak {e.pos})") from e
            if not isinstance(obj, dict):
                raise InputError(f"rekord {k}: sekcja {name} musi być obiektem JSON {R['json']}")
            sections.append((obj, s[j:end]))
            j = ws(end)
            if name == "payload" and (j >= n or s[j] != "|"):
                raise InputError(f"rekord {k}: brak separatora '|' przed sekcją podpisu {R['sections']}")
        out.append({"payload": sections[0][0], "payload_raw": sections[0][1], "signature": sections[1][0],
                    "signature_raw": sections[1][1]})
        i = j
    return out


class Findings:
    def __init__(self):
        self.items: list[dict] = []

    def add(self, level: str, code: str, msg: str, ref: str, where: str = ""):
        self.items.append({"level": level, "code": code, "where": where, "msg": msg, "ref": ref})

    def problem(self, *a, **k):
        self.add("problem", *a, **k)

    def warn(self, *a, **k):
        self.add("warning", *a, **k)


def _str_field(f: Findings, obj: dict, key: str, ref: str, where: str, maxlen: int | None = None):
    if key not in obj:
        return
    v = obj[key]
    if not isinstance(v, str):
        f.problem("type", f"{key} musi być tekstem (String), jest {type(v).__name__}", ref, where)
    elif maxlen is not None and len(v) > maxlen:
        f.problem("length", f"{key} ma {len(v)} znaków, dopuszczalne 0..{maxlen}", ref, where)


def _check_id(f: Findings, it: str, ident, where: str):
    ref = R["it"]
    if not isinstance(ident, str):
        f.problem("type", "ID musi być tekstem", R["user"], where)
        return
    if len(ident.encode("utf-8")) > 40:
        f.problem("length", f"ID ma {len(ident.encode('utf-8'))} bajtów; obszar danych do 40 bajtów", ref, where)
    if it == "ISO14443" and _hex_bytes(ident) not in (4, 7):
        f.problem("id-format", f"ID dla ISO14443 to 4 albo 7 bajtów zapisanych szesnastkowo: {ident!r}", ref, where)
    elif it == "ISO15693" and _hex_bytes(ident) != 8:
        f.problem("id-format", f"ID dla ISO15693 to 8 bajtów zapisanych szesnastkowo: {ident!r}", ref, where)
    elif it == "EMAID" and len(ident) not in (14, 15):
        f.problem("id-format", f"EMAID ma długość 14 albo 15 znaków, jest {len(ident)}", ref, where)
    elif it == "EVCCID" and (_hex_bytes(ident) is None or _hex_bytes(ident) > 12):
        f.problem("id-format", f"EVCCID to najwyżej 12 bajtów zapisanych szesnastkowo: {ident!r}", ref, where)
    elif it == "PHONE_NUMBER" and not ident.startswith("+"):
        f.problem("id-format", "PHONE_NUMBER to numer międzynarodowy z wiodącym „+”", ref, where)


def check_record(rec: dict, f: Findings, prefix: str = "") -> dict:
    """Checks one record; returns a summary (pagination, serials, registers, transaction codes)."""
    p, sig = rec["payload"], rec["signature"]
    w = lambda x="": f"{prefix}{x}"  # noqa: E731
    summary = {"PG": p.get("PG"), "context": None, "MS": p.get("MS"), "GS": p.get("GS"), "FV": p.get("FV"),
               "tx_codes": [], "registers": [], "readings": 0}

    for name in ("payload_raw", "signature_raw"):
        if "|" in rec[name]:
            f.problem("pipe", "znak '|' wewnątrz sekcji jest niedozwolony", R["json"], w())

    # general information, pagination, meter
    for k in ("FV", "GI", "GS", "GV"):
        _str_field(f, p, k, R["general"], w(k))
    if isinstance(p.get("FV"), str) and not FV_RE.match(p["FV"]):
        f.problem("value", f"FV ma postać <major>.<minor>: {p['FV']!r}", R["general"], w("FV"))
    pg = p.get("PG")
    if "PG" not in p:
        f.problem("missing", "brak PG (paginacja, 1..1)", R["pg"], w("PG"))
    elif not isinstance(pg, str) or not PG_RE.match(pg):
        f.problem("value", f"PG to litera kontekstu i numer bez zer wiodących: {pg!r}", R["pg"], w("PG"))
    elif pg[0] not in ("T", "F"):
        f.problem("value", f"kontekst paginacji {pg[0]!r}: zdefiniowane są T i F", R["pg"], w("PG"))
    else:
        summary["context"], summary["number"] = pg[0], int(pg[1:])
    for k in ("MV", "MM", "MS", "MF"):
        _str_field(f, p, k, R["meter"], w(k))
    if "MS" not in p:
        if "GS" in p or "CI" in p:
            f.warn("missing", "brak MS (w tabeli 1..1; tekst sekcji dopuszcza brak, gdy komponent podpisujący "
                   "jest zidentyfikowany w danych ogólnych)", R["meter"], w("MS"))
        else:
            f.problem("missing", "brak MS, GS i CI: nie da się powiązać rekordu z kluczem publicznym",
                      R["key"], w("MS"))

    # user assignment: present exactly with a transaction reference
    ctx = summary["context"]
    present = [k for k in USER_KEYS if k in p]
    if ctx == "F" and present:
        f.problem("user-assignment", f"rekord bez odniesienia do transakcji (PG={pg}) nie ma pól przypisania "
                  f"użytkownika, a ma: {', '.join(present)}", R["user"], w())
    if ctx == "T":
        for k in ("IS", "IT"):
            if k not in p:
                f.problem("missing", f"brak {k} (przypisanie użytkownika, 1..1 przy transakcji)", R["user"], w(k))
    if "IS" in p and not isinstance(p["IS"], bool):
        f.problem("type", f"IS musi być true albo false, jest {p['IS']!r}", R["user"], w("IS"))
    il = p.get("IL")
    if "IL" in p:
        if il not in IL_VALUES:
            f.problem("value", f"IL={il!r} spoza tabeli 11", R["il"], w("IL"))
        elif IL_VALUES[il] == "error":
            f.warn("user-assignment-error", f"IL={il}: błąd przypisania użytkownika", R["il"], w("IL"))
        if p.get("IS") is True and il == "NONE":
            f.warn("inconsistent", "IS=true, a IL=NONE (brak przypisania)", R["il"], w("IL"))
        if p.get("IS") is False and IL_VALUES.get(il) == "with assignment":
            f.warn("inconsistent", f"IS=false, a IL={il} oznacza przypisanie", R["il"], w("IL"))
    if "IF" in p:
        flags = p["IF"]
        if not isinstance(flags, list):
            f.problem("type", "IF zapisuje się zawsze jako tablicę (także jeden albo zero elementów)", R["user"], w("IF"))
        else:
            if len(flags) > 4:
                f.problem("cardinality", f"IF ma {len(flags)} elementów, dopuszczalne 0..4", R["user"], w("IF"))
            seen: dict[str, str] = {}
            for x in flags:
                grp = next((g for g, vals in IF_GROUPS.items() if x in vals), None)
                if grp is None:
                    f.problem("value", f"IF zawiera {x!r} spoza tabel 13-16", R["if"], w("IF"))
                elif grp in seen:
                    f.warn("value", f"IF ma dwie wartości z grupy {grp} ({seen[grp]}, {x}); pole ma cztery "
                           "podpola", R["if"], w("IF"))
                else:
                    seen[grp] = x
    it = p.get("IT")
    if "IT" in p and it not in IT_VALUES:
        f.problem("value", f"IT={it!r} spoza tabeli 17", R["it"], w("IT"))
    if "ID" in p:
        _check_id(f, it, p["ID"], w("ID"))
    _str_field(f, p, "TT", R["user"], w("TT"), 250)
    if p.get("IS") is False:
        f.warn("user-not-assigned", "IS=false: użytkownik nieprzypisany", R["user"], w("IS"))

    # EVSE metrologic parameters, charge point
    _str_field(f, p, "CF", R["evse"], w("CF"), 25)
    lc = p.get("LC")
    if "LC" in p:
        if not isinstance(lc, dict):
            f.problem("type", "LC musi być obiektem", R["evse"], w("LC"))
        else:
            _str_field(f, lc, "LN", R["lc"], w("LC.LN"), 20)
            for k in ("LI", "LR"):
                if k in lc and not _is_number(lc[k]):
                    f.problem("type", f"LC.{k} musi być liczbą (Number)", R["lc"], w(f"LC.{k}"))
            for k in ("LR", "LU"):
                if k not in lc:
                    f.problem("missing", f"brak LC.{k} (1..1)", R["lc"], w(f"LC.{k}"))
            if "LU" in lc and lc["LU"] not in ("mOhm", "uOhm"):
                f.problem("value", f"LC.LU musi być mOhm albo uOhm: {lc['LU']!r}", R["lc"], w("LC.LU"))
    if "CT" in p and p["CT"] not in CT_VALUES:
        f.problem("value", f"CT={p['CT']!r} spoza tabeli 18", R["ct"], w("CT"))
    _str_field(f, p, "CI", R["cp"], w("CI"))
    if p.get("CT") == "CBIDC" and isinstance(p.get("CI"), str) and " " not in p["CI"]:
        f.problem("value", "CBIDC: identyfikator stacji i złącza rozdziela spacja (np. „STEVE_01 1”)", R["ct"], w("CI"))

    for k in p:
        if k not in PAYLOAD_KEYS and k[:1] not in "UVWXYZ":
            f.warn("unknown-field", f"nieznane pole {k} (pola producenta zaczynają się od U-Z)", R["ext_p"], w(k))

    # readings
    rd = p.get("RD")
    readings: list[dict] = []
    if "RD" not in p:
        f.problem("missing", "brak RD (odczyty)", R["rd"], w("RD"))
    elif not isinstance(rd, list) or not rd:
        f.problem("value", "RD to tablica z co najmniej jednym odczytem", R["rd"], w("RD"))
    else:
        prev: dict = {}
        for i, raw in enumerate(rd):
            where = w(f"RD[{i}]")
            if not isinstance(raw, dict):
                f.problem("type", "odczyt musi być obiektem", R["rd"], where)
                continue
            eff = dict(prev)
            eff.update(raw)
            event = "RV" not in raw
            if event:
                eff.pop("RV", None)
                if prev.get("RV") is not None:
                    f.warn("rv-omitted", "odczyt bez RV: według specyfikacji to albo wartość jak w poprzednim "
                           "odczycie, albo samo zdarzenie licznika; narzędzie traktuje go jako zdarzenie",
                           R["rd"], where)
            prev = {k: v for k, v in eff.items()}
            if "RV" in raw:
                prev["RV"] = raw["RV"]
            readings.append({"i": i, "raw": raw, "eff": eff, "event": event, "where": where})
            for k in raw:
                if k not in READING_KEYS:
                    f.warn("unknown-field", f"nieznane pole odczytu {k}", R["rd"], where)
            t, status = parse_tm(eff.get("TM"))
            if "TM" not in eff:
                f.problem("missing", "odczyt bez TM (1..1)", R["rd"], where)
            elif t is None:
                f.problem("value", f"TM ma postać RRRR-MM-DDThh:mm:ss,mmm±hhmm i stan czasu po spacji: "
                          f"{eff['TM']!r}", R["rd"], where)
            elif status not in TIME_STATUS:
                f.problem("value", f"stan czasu {status!r} spoza tabeli 19 (U, I, S, R)", R["time"], where)
            elif status in ("U", "I"):
                f.warn("time-status", f"stan czasu {status} ({TIME_STATUS[status]})", R["time"], where)
            readings[-1]["t"] = t
            if "TX" in eff:
                if ctx == "F":
                    f.problem("value", "TX występuje, a rekord nie ma odniesienia do transakcji (PG=F…)", R["rd"], where)
                if eff["TX"] not in TX:
                    f.problem("value", f"TX={eff['TX']!r} spoza listy (B, C, X, E, L, R, A, P, S, T)", R["rd"], where)
                elif "TX" in raw:
                    summary["tx_codes"].append(eff["TX"])
                if raw.get("TX") == "X":
                    f.problem("exception", "TX=X: czas lub energia od tego odczytu (włącznie) nie nadają się do "
                              "rozliczenia", R["rd"], where)
            elif ctx == "T" and i == 0:
                f.warn("missing", "odczyt transakcyjny bez TX", R["rd"], where)
            if "RV" in raw and not _is_number(raw["RV"]):
                f.problem("type", f"RV musi być liczbą JSON (Number), nie {type(raw['RV']).__name__}", R["rd"], where)
            if not event and "RU" not in eff:
                f.problem("missing", "odczyt z RV bez jednostki RU (1..1)", R["rd"], where)
            if ("RI" in eff) != ("RU" in eff) and not event:
                f.warn("group", "RI i RU tworzą grupę (oba albo żadne); RI 0..1, RU 1..1 w tabeli 7", R["rd"], where)
            if "RU" in eff and eff["RU"] not in UNITS:
                f.problem("value", f"RU={eff['RU']!r} spoza tabeli 20 (kWh, Wh, mOhm, uOhm)", R["units"], where)
            if "RT" in eff and eff["RT"] not in CURRENT:
                f.problem("value", f"RT={eff['RT']!r} spoza tabeli 21 (AC, DC)", R["rt"], where)
            if "RI" in eff and not isinstance(eff["RI"], str):
                f.problem("type", "RI musi być tekstem (kod OBIS)", R["rd"], where)
            if "CL" in raw:
                if not _is_number(raw["CL"]):
                    f.problem("type", "CL musi być liczbą", R["rd"], where)
                elif eff.get("TX") == "B" and raw["CL"] != 0:
                    f.warn("cl-reset", f"CL={raw['CL']} przy TX=B; CL jest zerowane przy TX=B", R["rd"], where)
            ef = eff.get("EF", "")
            if not isinstance(ef, str) or set(ef) - {"E", "t"}:
                f.problem("value", f"EF może zawierać tylko znaki E i t: {ef!r}", R["rd"], where)
            else:
                names = {"E": "energia", "t": "czas"}
                for ch in sorted(set(ef)):
                    f.problem("error-flag", f"EF zawiera {ch}: {names[ch]} nie nadaje się do rozliczenia",
                              R["rd"], where)
            if "ST" not in eff:
                f.problem("missing", "odczyt bez ST (1..1)", R["rd"], where)
            elif eff["ST"] not in METER_STATE:
                f.problem("value", f"ST={eff['ST']!r} spoza tabeli 10", R["st"], where)
            elif eff["ST"] != "G":
                f.problem("meter-state", f"stan licznika {eff['ST']} ({METER_STATE[eff['ST']]}); stan błędu "
                          "prowadzi do błędu sprawdzenia", R["verify"], where)
    summary["readings"] = len(readings)

    # registers: begin/end pairs, consistency (tool behaviour)
    regs: dict = {}
    for r in readings:
        regs.setdefault(r["eff"].get("RI"), []).append(r)
    for ri, rows in regs.items():
        name = ri if ri is not None else "(bez RI)"
        reg = {"RI": ri, "unit": None, "begin": None, "end": None, "end_tx": None, "energy": None, "CL": None}
        m = OBIS_EXT_RE.search(ri) if isinstance(ri, str) else None
        if m:
            reg["obis_table_25"] = OBIS_EXT[m.group(1)]
        vals = [r for r in rows if not r["event"] and _is_number(r["raw"].get("RV"))]
        for a, b in zip(rows, rows[1:]):
            if a.get("t") and b.get("t") and b["t"] < a["t"]:
                f.problem("time-order", f"czas odczytu cofa się w rejestrze {name}", R["tool"], b["where"])
        if ctx == "T":
            for a, b in zip(vals, vals[1:]):
                ua, ub = a["eff"].get("RU"), b["eff"].get("RU")
                if ua == ub and ua in ENERGY_UNITS and b["raw"]["RV"] < a["raw"]["RV"]:
                    f.problem("decreasing", f"odczyt energii maleje w rejestrze {name}", R["tool"], b["where"])
        begin = next((r for r in vals if r["eff"].get("TX") == "B" and r["raw"].get("TX") == "B"), None)
        end = next((r for r in reversed(vals) if r["raw"].get("TX") in TX_END), None)
        if begin:
            reg["begin"], reg["unit"] = str(begin["raw"]["RV"]), begin["eff"].get("RU")
            reg["begin_tm"] = begin["eff"].get("TM")
        if end:
            reg["end"], reg["end_tx"] = str(end["raw"]["RV"]), end["raw"]["TX"]
            reg["end_tm"] = end["eff"].get("TM")
            reg["unit"] = reg["unit"] or end["eff"].get("RU")
            if "CL" in end["raw"]:
                reg["CL"] = str(end["raw"]["CL"])
            if end["raw"]["TX"] in ("A", "P"):
                f.warn("aborted", f"rejestr {name}: koniec {end['raw']['TX']} ({TX[end['raw']['TX']]})",
                       R["rd"], end["where"])
        if begin and end and end["i"] > begin["i"]:
            ub, ue = begin["eff"].get("RU"), end["eff"].get("RU")
            if ub != ue:
                f.problem("unit", f"rejestr {name}: jednostka początku {ub} i końca {ue} różne; narzędzie nie "
                          "przelicza jednostek", R["tool"], end["where"])
            else:
                reg["energy"] = str(end["raw"]["RV"] - begin["raw"]["RV"])
                if end["raw"]["RV"] < begin["raw"]["RV"]:
                    f.problem("decreasing", f"rejestr {name}: koniec {end['raw']['RV']} < początek "
                              f"{begin['raw']['RV']}", R["tool"], end["where"])
            if begin.get("t") and end.get("t") and end["t"] < begin["t"]:
                f.problem("time-order", f"rejestr {name}: czas końca przed czasem początku", R["tool"], end["where"])
        summary["registers"].append(reg)

    # signature section
    for k in ("SA", "SE", "SM", "SD"):
        _str_field(f, sig, k, R["sig"], w(k))
    if "SD" not in sig:
        f.problem("missing", "brak SD (dane podpisu, 1..1)", R["sig"], w("SD"))
    sa = sig.get("SA", SA_DEFAULT)
    if sa not in SA_VALUES:
        f.problem("value", f"SA={sa!r} spoza tabeli 22", R["sa"], w("SA"))
    se = sig.get("SE", "hex")
    if se not in ("hex", "base64"):
        f.problem("value", f"SE musi być hex albo base64: {se!r}", R["sig"], w("SE"))
    elif isinstance(sig.get("SD"), str):
        ok = bool(HEX_RE.match(sig["SD"])) if se == "hex" else True
        if se == "base64":
            try:
                base64.b64decode(sig["SD"], validate=True)
            except (ValueError, binascii.Error):
                ok = False
        if not ok or not sig["SD"]:
            f.problem("value", f"SD nie jest poprawnym zapisem {se}", R["sig"], w("SD"))
    sm = sig.get("SM", "application/x-der")
    if sm != "application/x-der":
        f.problem("value", f"SM={sm!r}: zdefiniowano tylko application/x-der", R["sig"], w("SM"))
    for k in sig:
        if k not in SIGNATURE_KEYS and k[:1] not in "UVWXYZABCDEF":
            f.warn("unknown-field", f"nieznane pole podpisu {k} (U-Z producent, A-F dalsze przetwarzanie)",
                   R["ext_s"], w(k))
    summary["signature"] = {"SA": sa, "SE": se, "SM": sm, "verified": False}
    return summary


def check_sequence(summaries: list[dict], f: Findings):
    """Several records = one charging process in the given order [OCMF #Signing and Verification Process]."""
    ref = R["verify"]
    serials = {(s.get("GS"), s.get("MS")) for s in summaries}
    if len(serials) > 1:
        f.problem("source", "rekordy pochodzą z różnych źródeł (GS/MS): " +
                  ", ".join(f"{gs}/{ms}" for gs, ms in sorted(serials, key=str)), ref)
        return
    for c in ("T", "F"):
        nums = [(i, s["number"]) for i, s in enumerate(summaries) if s.get("context") == c]
        for (ia, a), (ib, b) in zip(nums, nums[1:]):
            if b != a + 1:
                f.problem("pagination", f"paginacja {c}: po {c}{a} jest {c}{b} (oczekiwano {c}{a + 1}); rekordy "
                          "usunięte, dodane albo w złej kolejności", ref, f"rekord {ib + 1}")
    tx = [s for s in summaries if s.get("context") == "T"]
    if tx:
        if "B" not in tx[0]["tx_codes"]:
            f.problem("sequence", "pierwszy rekord transakcji nie oznacza początku ładowania (TX=B)", ref, "rekord 1")
        if not set(tx[-1]["tx_codes"]) & set(TX_END):
            f.problem("sequence", "ostatni rekord transakcji nie oznacza końca ładowania (TX E, L, R, A, P)", ref,
                      f"rekord {len(summaries)}")


def check(text: str) -> dict:
    records = split_records(text)
    f = Findings()
    summaries = []
    for n, rec in enumerate(records, 1):
        prefix = f"rekord {n}: " if len(records) > 1 else ""
        summaries.append(check_record(rec, f, prefix))
    if len(records) > 1:
        check_sequence(summaries, f)
    elif summaries[0].get("context") == "T":
        codes = set(summaries[0]["tx_codes"])
        if not ("B" in codes and codes & set(TX_END)):
            f.warn("partial", "pojedynczy rekord bez pary początek/koniec (np. tryb SR: start i stop w osobnych "
                   "rekordach); podaj wszystkie rekordy transakcji, żeby sprawdzić ciągłość", R["verify"])
    problems = [x for x in f.items if x["level"] == "problem"]
    return {
        "records": summaries,
        "problems": problems,
        "warnings": [x for x in f.items if x["level"] == "warning"],
        "signature": SIGNATURE_NOT_VERIFIED,
        "not_checked": [
            f"{SIGNATURE_NOT_VERIFIED}; klucz publiczny przychodzi spoza rekordu {R['key']}",
            f"znaczenie kodu OBIS w RI (IEC 62056-6-1 poza rejestrem); nazwane tylko kody z tabeli 25 {R['obis']}",
            "zgodność z prawem metrologicznym (MID, Eichrecht) i dokumentacją stacji (np. CF)",
        ],
        "ok": not problems,
    }


def describe(r: dict) -> str:
    lines = []
    for n, s in enumerate(r["records"], 1):
        head = f"rekord {n}: PG={s.get('PG')} FV={s.get('FV')} MS={s.get('MS')} odczyty={s['readings']}"
        lines.append(head)
        for reg in s["registers"]:
            label = reg["RI"] if reg["RI"] is not None else "(bez RI)"
            extra = f" [{reg['obis_table_25']}]" if reg.get("obis_table_25") else ""
            if reg["energy"] is not None:
                cl = f", CL {reg['CL']}" if reg.get("CL") else ""
                lines.append(f"  {label}{extra}: {reg['begin']} → {reg['end']} {reg['unit']} "
                             f"= {reg['energy']} {reg['unit']} (koniec {reg['end_tx']}{cl})")
            else:
                lines.append(f"  {label}{extra}: początek {reg['begin']}, koniec {reg['end']} {reg['unit'] or ''}")
    for mark, key in (("✗", "problems"), ("⚠", "warnings")):
        for x in r[key]:
            lines.append(f"  {mark} [{x['code']}] " + (f"{x['where']}: " if x["where"] else "") + f"{x['msg']} {x['ref']}")
    lines.append("Nie sprawdzono: " + "; ".join(r["not_checked"]))
    lines.append("✓ bez problemów (podpis niesprawdzony)" if r["ok"] else f"✗ problemów: {len(r['problems'])}")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Sprawdzenie struktury i pól rekordów OCMF (bez weryfikacji podpisu).")
    ap.add_argument("record", help="plik z rekordem lub rekordami OCMF albo - dla stdin")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        text = sys.stdin.read() if args.record == "-" else Path(args.record).read_text(encoding="utf-8")
        result = check(text)
    except (OSError, UnicodeDecodeError, InputError) as e:
        print(f"✗ {e}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    else:
        print(describe(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    import sys as _sys
    for _stream in (_sys.stdin, _sys.stdout, _sys.stderr):   # Windows: konsola/rura bywa w cp125x, a narzędzia mówią UTF-8
        if _stream is not None and hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main(sys.argv[1:]))
