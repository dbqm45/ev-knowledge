#!/usr/bin/env python3
"""Identifier checker for EV charging: each verdict says which registered source it comes from.

  python3 ev_id_check.py <ID> [<ID> ...] [--type auto|evse|operator|provider|contract|uid|evse-uid|party|country|pool]
      [--system oicp,ocpi,eipa,afir] [--eipa-operator PL-S77] [--json]

Exit code: 0 — every ID matches at least one checked format (or nothing could be checked), 1 — at least one ID
matches none of the checked formats, 2 — input error (empty ID, unknown --system). Standard library only. Network:
none.

Only rules written in registered documents (sources/*.yaml, text in .cache/ev-kb/) are implemented:
  OICP 2.3   regular expressions copied verbatim from the Data Types chapter: EvseIDType [OICP23-CPO-DT #EvseIDType],
             OperatorIDType [OICP23-CPO-DT #OperatorIDType], ProviderIDType [OICP23-CPO-DT #ProviderIDType],
             EvcoIDType [OICP23-CPO-DT #EvcoIDType], UIDType [OICP23-CPO-DT #UIDType], ChargingPoolIDType
             [OICP23-CPO-DT #ChargingPoolIDType]. Upper-case conversion only where Hubject states it: UID
             [OICP23-CPO-DT #RFIDmifarefamilyIdentificationType] [OICP23-CPO-DT #RFIDIdentificationType], EvcoID
             [OICP23-CPO-DT #QRCodeIdentificationType] [OICP23-CPO-DT #RemoteIdentificationType]. ProviderID "*"
             (Offer-to-All) only in pricing data [OICP23-CPO-DT #PricingProductDataType]
             [OICP23-CPO-DT #EVSEPricingType].
  OCPI       CiString(n): case-insensitive, printable ASCII only [OCPI230 §17.4] [OCPI221 §16.1]; n is read as the
             maximum length (the spec writes "maximum length of string(20)" [OCPI230 §12.3.2]). Lengths:
             country_code 2, party_id 3 [OCPI230 §7.4.1] [OCPI221 §7.4.1]; EVSE.uid 36, evse_id 48
             [OCPI230 §8.3.2] [OCPI221 §8.3.2]; Token.uid 36, contract_id 36 [OCPI230 §12.3.2]
             [OCPI221 §12.3.2]. The FORMAT of evse_id / contract_id is delegated to the EVRF document
             "E-mobility ID-codes" (2.3.0) or eMI3 V1.0 Part 2 (2.2.1), and party_id "follows ISO-15118":
             none of them is registered, so the tool reports "nie da się sprawdzić".
  EIPA       point code ^E[A-Z0-9]{8}$ [EIPA-API definitions/Point3/code], pool (Baza) code ^P[A-Z0-9]{8}$
             [EIPA-API definitions/Pool3/code]; the full EIPA identifier = operator identifier from the Register +
             part from the operator starting with E (point) / P (Baza) followed by 8 characters, example
             PL-S77-E12345ABC [EIPA-OPIS §3]. Format of the operator identifier: examples only (PL-S77, PL-BOS).
  AFIR       Recharging Point ID code: contains the operator ID code issued by the IDRO, data format
             "combination of string/text and numeric" [AFIR-655 Annex, tabela B] — no checkable format.

Never checked (documents not registered, sources/niedostepne.yaml): eMA ID / EVSE ID syntax of the EVRF
"E-mobility ID-codes", eMI3 V1.0 Part 2, DIN SPEC 91286, ISO 15118 (EMAID and its check digit algorithm), the list
of ISO 3166-1 country codes, ITU-T E.164 country calling codes, registries of operator / provider codes.
No separator normalisation: no registered source defines that "DE*AB7*E840*6487" and "DEAB7E8406487" are the same ID.
"""
from __future__ import annotations

import argparse
import json
import re
import sys

# ───────────────────────────── sources ─────────────────────────────

UNAVAILABLE = {
    "evrf": "EVRF „E-mobility ID-codes: the purpose of IDs, ID usage and ID format” (OCPI 2.3.0 odsyła do niego "
            "po format evse_id i contract_id) — niezarejestrowany",
    "emi3": "eMI3 standard version V1.0, Part 2 (OCPI 2.2.1 odsyła do niego po format evse_id i contract_id) — "
            "niezarejestrowany",
    "din91286": "DIN SPEC 91286:2011-11 (podstawa wariantu DIN wyrażeń OICP) — niezarejestrowana",
    "iso15118": "ISO 15118-1/-2 (podstawa wariantu ISO; format EMAID i algorytm cyfry kontrolnej) — norma płatna",
    "iso3166": "ISO 3166-1 (lista kodów krajów: czy kod istnieje) — niezarejestrowana",
    "e164": "ITU-T E.164 (czy numer kierunkowy kraju istnieje) — niezarejestrowana",
    "registry": "rejestry kodów operatorów i dostawców (IDRO, rejestry krajowe, Rejestr EIPA): czy kod jest "
                "nadany — poza zakresem narzędzia (bez sieci)",
}

T = {
    "evse_oicp": "[OICP23-CPO-DT #EvseIDType]",
    "operator_oicp": "[OICP23-CPO-DT #OperatorIDType]",
    "provider_oicp": "[OICP23-CPO-DT #ProviderIDType]",
    "provider_all": "[OICP23-CPO-DT #PricingProductDataType] [OICP23-CPO-DT #EVSEPricingType]",
    "evco_oicp": "[OICP23-CPO-DT #EvcoIDType]",
    "evco_upper": "[OICP23-CPO-DT #QRCodeIdentificationType] [OICP23-CPO-DT #RemoteIdentificationType]",
    "uid_oicp": "[OICP23-CPO-DT #UIDType]",
    "uid_upper": "[OICP23-CPO-DT #RFIDmifarefamilyIdentificationType] [OICP23-CPO-DT #RFIDIdentificationType]",
    "pool_oicp": "[OICP23-CPO-DT #ChargingPoolIDType]",
    "cistring": "[OCPI230 §17.4] [OCPI221 §16.1]",
    "maxlen": "[OCPI230 §12.3.2]",
    "party": "[OCPI230 §7.4.1] [OCPI221 §7.4.1]",
    "evse_ocpi": "[OCPI230 §8.3.2] [OCPI221 §8.3.2]",
    "token_ocpi": "[OCPI230 §12.3.2] [OCPI221 §12.3.2]",
    "eipa_point": "[EIPA-API definitions/Point3/code] [EIPA-OPIS §3]",
    "eipa_pool": "[EIPA-API definitions/Pool3/code] [EIPA-OPIS §3]",
    "eipa_operator": "[EIPA-OPIS §3]",
    "afir_point": "[AFIR-655 Annex, tabela B]",
}

# Regular expressions copied character for character from OICP 2.3 Data Types (OICP23-CPO-DT).
OICP_EVSE = re.compile(r"^(([A-Z]{2}\*?[A-Z0-9]{3}\*?E[A-Z0-9\*]{1,30})|(\+?[0-9]{1,3}\*[0-9]{3}\*[0-9\*]{1,32}))$")
OICP_OPERATOR = re.compile(r"^(([A-Za-z]{2}\*?[A-Za-z0-9]{3})|(\+?[0-9]{1,3}\*[0-9]{3}))$")
OICP_PROVIDER = re.compile(r"^([A-Za-z]{2}\-?[A-Za-z0-9]{3}|[A-Za-z]{2}[\*|-]?[A-Za-z0-9]{3})$")
OICP_EVCO = re.compile(r"^(([A-Za-z]{2}\-?[A-Za-z0-9]{3}\-?C[A-Za-z0-9]{8}\-?[\d|A-Za-z])|"
                       r"([A-Za-z]{2}[\*|\-]?[A-Za-z0-9]{3}[\*|\-]?[A-Za-z0-9]{6}[\*|\-]?[\d|X]))$")
OICP_UID = re.compile(r"^([0-9A-F]{8,8}|[0-9A-F]{14,14}|[0-9A-F]{20,20})$")
OICP_POOL = re.compile(r"([A-Za-z]{2}\*?[A-Za-z0-9]{3}\*?P[A-Za-z0-9\*]{1,30})")   # no ^…$ in the document

# The ISO / DIN alternatives of the same expressions, split only to say which variant matched.
OICP_EVSE_ISO = re.compile(r"^[A-Z]{2}\*?[A-Z0-9]{3}\*?E[A-Z0-9\*]{1,30}$")
OICP_OPERATOR_ISO = re.compile(r"^[A-Za-z]{2}\*?[A-Za-z0-9]{3}$")
OICP_PROVIDER_ISO = re.compile(r"^[A-Za-z]{2}\-?[A-Za-z0-9]{3}$")
OICP_EVCO_ISO = re.compile(r"^[A-Za-z]{2}\-?[A-Za-z0-9]{3}\-?C[A-Za-z0-9]{8}\-?[\d|A-Za-z]$")

EIPA_POINT = re.compile(r"^E[A-Z0-9]{8}$")
EIPA_POOL = re.compile(r"^P[A-Z0-9]{8}$")

TYPES = ("evse", "operator", "provider", "contract", "uid", "evse-uid", "party", "country", "pool")
SYSTEMS = ("oicp", "ocpi", "eipa", "afir")
TYPE_NAMES = {"evse": "EVSE ID / punkt", "operator": "kod operatora (CPO)", "provider": "kod dostawcy (EMP/eMSP)",
              "contract": "kontrakt (EvcoID / contract_id)", "uid": "UID tokenu / karty RFID",
              "evse-uid": "OCPI EVSE.uid", "party": "OCPI party_id", "country": "OCPI country_code",
              "pool": "pula / baza (Charging Pool, Baza EIPA)"}

OK, FAIL, NA = "ZGODNY", "NIEZGODNY", "NIE_DA_SIE"


class InputError(Exception):
    pass


def _c(system: str, fmt: str, source: str, status: str, reason: str, **extra) -> dict:
    d = {"system": system, "format": fmt, "source": source, "status": status, "reason": reason}
    d.update({k: v for k, v in extra.items() if v not in (None, [], "")})
    return d


# ───────────────────────────── OCPI ─────────────────────────────

def _cistring(s: str, n: int, fmt: str, source: str, unavailable: list[str] | None = None, note: str = "") -> dict:
    bad = sorted({ch for ch in s if not 0x20 <= ord(ch) <= 0x7E})
    errors = []
    if len(s) > n:
        errors.append(f"długość {len(s)} > {n}")
    if bad:
        errors.append("znaki spoza drukowalnego ASCII: " + ", ".join(repr(ch) for ch in bad))
    notes = ["CiString nie rozróżnia wielkości liter: porównuj bez względu na wielkość liter "
             f"(klucz porównania narzędzia: {s.upper()!r}) {T['cistring']}"]
    if note:
        notes.append(note)
    src = f"{source} {T['cistring']}" + ("" if T["maxlen"] in source else f" {T['maxlen']}")
    if errors:
        return _c("ocpi", fmt, src, FAIL, "; ".join(errors), notes=notes)
    return _c("ocpi", fmt, src, OK,
              f"CiString({n}): długość {len(s)} ≤ {n}, tylko drukowalne ASCII", notes=notes,
              not_checked=[UNAVAILABLE[u] for u in (unavailable or [])])


def ocpi_checks(s: str, kind: str) -> list[dict]:
    if kind == "evse":
        note = ("„#NA” jest dozwolone w CdrLocation.evse_id tylko dla CDR rezerwacji bez sesji [OCPI230 §10.4.4]"
                if s == "#NA" else "")
        return [_cistring(s, 48, "OCPI EVSE.evse_id CiString(48)", T["evse_ocpi"], ["evrf", "emi3"], note),
                _c("ocpi", "OCPI evse_id: format EVSE ID", T["evse_ocpi"], NA,
                   "OCPI 2.3.0: „Compliant with … E-mobility ID-codes”; OCPI 2.2.1: „eMI3 standard version V1.0, "
                   "Part 2” — żaden z tych dokumentów nie jest w rejestrze źródeł",
                   not_checked=[UNAVAILABLE["evrf"], UNAVAILABLE["emi3"]])]
    if kind == "contract":
        return [_cistring(s, 36, "OCPI Token.contract_id CiString(36)", T["token_ocpi"]),
                _c("ocpi", "OCPI contract_id: format eMA ID", T["token_ocpi"], NA,
                   "OCPI tylko zaleca („Recommended to follow”) format eMA ID z dokumentu EVRF (2.3.0) / eMI3 "
                   "(2.2.1) — niezarejestrowane; cyfry kontrolnej nie definiuje żaden zarejestrowany dokument",
                   not_checked=[UNAVAILABLE["evrf"], UNAVAILABLE["emi3"], UNAVAILABLE["iso15118"]])]
    if kind == "uid":
        return [_cistring(s, 36, "OCPI Token.uid CiString(36)", T["token_ocpi"],
                          note="unikalna jest para uid + type, nie sam uid [OCPI230 §12.3.2]")]
    if kind == "evse-uid":
        return [_cistring(s, 36, "OCPI EVSE.uid CiString(36)", T["evse_ocpi"])]
    if kind == "party":
        return [_cistring(s, 3, "OCPI party_id CiString(3)", T["party"], ["iso15118"],
                          note="party_id i country_code nie mają bezpośredniego związku z kodami w EVSE ID i "
                               "Contract ID [OCPI230 §7.3.1]")]
    if kind == "country":
        r = _cistring(s, 2, "OCPI country_code CiString(2)", T["party"], ["iso3166"])
        if r["status"] == OK and not re.fullmatch(r"[A-Za-z]{2}", s):
            r = _c("ocpi", r["format"], r["source"] + " " + T["evse_oicp"], FAIL,
                   "OCPI wymaga kodu „ISO-3166 alpha-2”; kod alfa-2 to dwie litery (tak definiuje go wyrażenie OICP "
                   "dla kraju w EvseID ISO) — tu nie są to dwie litery", notes=r.get("notes"))
        return [r]
    return []


# ───────────────────────────── OICP ─────────────────────────────

def _pipe_note(s: str, tag: str) -> list[str]:
    if "|" in s:
        return ["znak „|” przechodzi przez wyrażenie tylko dlatego, że stoi wewnątrz klasy znaków (np. [\\*|\\-]); "
                "tekst i przykłady dokumentu pokazują jako separatory tylko „*” i „-” " + tag]
    return []


def oicp_checks(s: str, kind: str) -> list[dict]:
    out: list[dict] = []
    if kind == "evse":
        if OICP_EVSE.match(s):
            variant = "ISO" if OICP_EVSE_ISO.match(s) else "DIN"
            out.append(_c("oicp", f"OICP EvseID ({variant})", T["evse_oicp"], OK, f"pasuje do wyrażenia EvseIDType, "
                          f"wariant {variant}", not_checked=[UNAVAILABLE["iso15118" if variant == "ISO" else
                                                                          "din91286"],
                                                             UNAVAILABLE["iso3166" if variant == "ISO" else "e164"]]))
        else:
            hint = []
            if s != s.upper() and OICP_EVSE.match(s.upper()):
                hint.append("wielkimi literami pasowałby, ale OICP nie podaje konwersji wielkości liter dla EvseID "
                            "(wyrażenie ISO dopuszcza tylko A–Z)")
            if "-" in s and OICP_EVSE.match(s.replace("-", "*")):
                hint.append("z „*” zamiast „-” pasowałby: wyrażenie dopuszcza tylko separator „*”")
            out.append(_c("oicp", "OICP EvseID (ISO | DIN)", T["evse_oicp"], FAIL,
                          "nie pasuje do wyrażenia EvseIDType " + OICP_EVSE.pattern, notes=hint))
    elif kind == "operator":
        if OICP_OPERATOR.match(s):
            variant = "ISO" if OICP_OPERATOR_ISO.match(s) else "DIN"
            out.append(_c("oicp", f"OICP OperatorID ({variant})", T["operator_oicp"], OK,
                          f"pasuje do wyrażenia OperatorIDType, wariant {variant}"))
        else:
            hint = (["z „*” zamiast „-” pasowałby: wyrażenie dopuszcza tylko separator „*”"]
                    if "-" in s and OICP_OPERATOR.match(s.replace("-", "*")) else [])
            out.append(_c("oicp", "OICP OperatorID (ISO | DIN)", T["operator_oicp"], FAIL,
                          "nie pasuje do wyrażenia OperatorIDType " + OICP_OPERATOR.pattern, notes=hint))
    elif kind == "provider":
        if s == "*":
            out.append(_c("oicp", "OICP ProviderID „*” (Offer-to-All)", T["provider_all"], OK,
                          "„*” dozwolone tylko w danych cenowych (PricingProductData, EVSEPricing) dla cen dla "
                          "wszystkich EMP; wyrażenie ProviderIDType go nie przepuszcza " + T["provider_oicp"]))
        elif OICP_PROVIDER.match(s):
            variant = "ISO" if OICP_PROVIDER_ISO.match(s) else "DIN"
            out.append(_c("oicp", f"OICP ProviderID ({variant})", T["provider_oicp"], OK,
                          f"pasuje do wyrażenia ProviderIDType, wariant {variant}"
                          + (" (zapis zgodny z obydwoma wariantami)" if variant == "ISO" else ""),
                          notes=_pipe_note(s, T["provider_oicp"])))
        else:
            out.append(_c("oicp", "OICP ProviderID (ISO | DIN)", T["provider_oicp"], FAIL,
                          "nie pasuje do wyrażenia ProviderIDType " + OICP_PROVIDER.pattern))
    elif kind == "contract":
        if OICP_EVCO.match(s):
            variant = "ISO" if OICP_EVCO_ISO.match(s) else "DIN"
            if variant == "DIN" and "|" in s[:-1]:
                out.append(_c("oicp", "OICP EvcoID (DIN)", T["evco_oicp"], FAIL,
                              "wyrażenie przepuszcza „|” jako separator, ale tekst: „The optional separating "
                              "character can either be “*” or “-“” — obowiązują oba wymagania (MUST)"))
            else:
                upper = s.upper()
                out.append(_c("oicp", f"OICP EvcoID ({variant})", T["evco_oicp"], OK,
                              f"pasuje do wyrażenia EvcoIDType, wariant {variant}", normalized=upper,
                              notes=_pipe_note(s, T["evco_oicp"]) + [f"Hubject zamienia małe litery na wielkie: {upper!r} "
                                                     f"{T['evco_upper']}",
                                                     "ostatni znak sprawdzony tylko co do dozwolonych znaków; "
                                                     "jego wartości (cyfry kontrolnej eMA ID, o której wspomina "
                                                     f"{T['pool_oicp']}) nie da się sprawdzić"],
                              not_checked=[UNAVAILABLE["iso15118"]] +
                              ([UNAVAILABLE["din91286"]] if variant == "DIN" else [])))
        elif OICP_EVCO.match(s.upper()) and "|" not in s:
            variant = "ISO" if OICP_EVCO_ISO.match(s.upper()) else "DIN"
            out.append(_c("oicp", f"OICP EvcoID ({variant})", f"{T['evco_oicp']} {T['evco_upper']}",
                          "ZGODNY_PO_KONWERSJI", "w podanej postaci nie pasuje (wyrażenie ma wielkie „C” w wariancie "
                          "ISO i wielkie „X” w DIN), ale Hubject zamienia małe litery na wielkie w EvcoID w "
                          "QRCodeIdentification i RemoteIdentification", normalized=s.upper(),
                          notes=["dla PlugAndChargeIdentification dokument takiej konwersji nie podaje "
                                 "[OICP23-CPO-DT #PlugAndChargeIdentificationType]"],
                          not_checked=[UNAVAILABLE["iso15118"]]))
        else:
            out.append(_c("oicp", "OICP EvcoID (ISO | DIN)", T["evco_oicp"], FAIL,
                          "nie pasuje do wyrażenia EvcoIDType " + OICP_EVCO.pattern,
                          notes=["ISO: kraj 2 + dostawca 3 + „C” + 8 znaków + 1 znak; DIN: kraj 2 + dostawca 3 + "
                                 "6 znaków + cyfra albo „X” (separatory opcjonalne)"]))
    elif kind == "uid":
        if OICP_UID.match(s):
            out.append(_c("oicp", "OICP UID (RFID)", T["uid_oicp"], OK, f"pasuje do wyrażenia UIDType ({len(s)} "
                          "znaków szesnastkowych)"))
        elif OICP_UID.match(s.upper()):
            out.append(_c("oicp", "OICP UID (RFID)", f"{T['uid_oicp']} {T['uid_upper']}", "ZGODNY_PO_KONWERSJI",
                          "w podanej postaci nie pasuje (wyrażenie dopuszcza tylko A–F wielkie), ale Hubject zamienia "
                          "małe litery na wielkie", normalized=s.upper()))
        else:
            out.append(_c("oicp", "OICP UID (RFID)", T["uid_oicp"], FAIL,
                          "nie pasuje do wyrażenia UIDType " + OICP_UID.pattern + " (8, 14 albo 20 znaków 0–9, A–F)"))
    elif kind == "pool":
        exact = OICP_POOL.fullmatch(s)
        if exact or OICP_POOL.fullmatch(s.upper()):
            notes = ["dokument podaje wyrażenie bez ^…$; narzędzie wymaga dopasowania całego ciągu, bo ABNF opisuje "
                     "całą strukturę Evse Pool ID"]
            inst = re.match(r"^[A-Za-z]{2}\*?[A-Za-z0-9]{3}\*?[Pp](.*)$", s).group(1)
            if inst.startswith("*"):
                notes.append("ABNF: <Pool Instance> zaczyna się od znaku alfanumerycznego; wyrażenie dopuszcza „*” "
                             "na początku")
            if exact:
                out.append(_c("oicp", "OICP ChargingPoolID", T["pool_oicp"], OK, "pasuje do wyrażenia "
                              "ChargingPoolIDType", notes=notes))
            else:
                out.append(_c("oicp", "OICP ChargingPoolID", T["pool_oicp"], "ZGODNY_PO_KONWERSJI",
                              "wyrażenie ma wielkie „P”, ale tekst: „Alpha characters SHALL be interpreted case "
                              "insensitively” — pasuje bez rozróżniania wielkości liter", normalized=s.upper(),
                              notes=notes))
        else:
            out.append(_c("oicp", "OICP ChargingPoolID", T["pool_oicp"], FAIL,
                          "nie pasuje do wyrażenia ChargingPoolIDType " + OICP_POOL.pattern))
    return out


# ───────────────────────────── EIPA i AFIR ─────────────────────────────

def _eipa_full(s: str, letter: str, pattern: re.Pattern, tag: str, what: str, operator: str | None) -> dict:
    fmt = f"EIPA identyfikator {what} (kod operatora + {letter} + 8 znaków)"
    if pattern.match(s):
        return _c("eipa", f"EIPA code {what} (API)", tag, OK, f"pasuje do wzorca API ^{letter}[A-Z0-9]{{8}}$ "
                  "(sama część nadana przez operatora, bez identyfikatora operatora)")
    if operator:
        if not s.startswith(operator):
            return _c("eipa", fmt, tag, FAIL, f"nie zaczyna się od identyfikatora operatora {operator!r}")
        code = s[len(operator):]
        sep_note = ""
        if code.startswith("-"):
            code, sep_note = code[1:], "separator „-” jak w przykładzie EIPA (żaden tekst go nie wymaga)"
    else:
        if "-" not in s:
            return _c("eipa", fmt, tag, FAIL, "brak części operatora w zapisie z przykładu EIPA "
                      f"(np. PL-S77-{letter}12345ABC); podaj --eipa-operator, jeśli zapis jest inny")
        operator, code = s.rsplit("-", 1)
        sep_note = "podział na część operatora i kod po ostatnim „-” według przykładu EIPA (format nieokreślony)"
    if not pattern.match(code):
        return _c("eipa", fmt, tag, FAIL, f"część operatora {operator!r}, kod {code!r}: kod musi pasować do "
                  f"^{letter}[A-Z0-9]{{8}}$ (wielkie litery i cyfry)")
    return _c("eipa", fmt, tag, OK, f"część operatora {operator!r}, kod {code!r} pasuje do ^{letter}[A-Z0-9]{{8}}$",
              notes=[n for n in (sep_note,) if n],
              not_checked=["format identyfikatora operatora EIPA: dokument podaje tylko przykłady (PL-S77, PL-BOS) "
                           + T["eipa_operator"], UNAVAILABLE["registry"]])


def eipa_checks(s: str, kind: str, operator: str | None) -> list[dict]:
    if kind == "evse":
        return [_eipa_full(s, "E", EIPA_POINT, T["eipa_point"], "punktu", operator)]
    if kind == "pool":
        return [_eipa_full(s, "P", EIPA_POOL, T["eipa_pool"], "bazy", operator)]
    if kind == "operator":
        return [_c("eipa", "EIPA identyfikator operatora", T["eipa_operator"], NA,
                   "dokument podaje tylko przykłady (PL-S77, PL-BOS) i to, że nadaje go Rejestr; format nieokreślony",
                   not_checked=[UNAVAILABLE["registry"]])]
    return []


def afir_checks(s: str, kind: str) -> list[dict]:
    if kind in ("evse", "operator"):
        return [_c("afir", "AFIR Recharging Point ID code" if kind == "evse" else "AFIR kod operatora (IDRO)",
                   T["afir_point"], NA, "AFIR 2025/655: ID punktu zawiera kod operatora nadany przez IDRO, format "
                   "danych „Discrete/numeric value (combination of string/text and numeric)” — struktury nie podaje",
                   not_checked=[UNAVAILABLE["registry"]])]
    return []


# ───────────────────────────── wynik ─────────────────────────────

def check(raw: str, kind: str = "auto", systems: tuple[str, ...] = SYSTEMS, eipa_operator: str | None = None) -> dict:
    if raw == "":
        raise InputError("pusty identyfikator")
    kinds = TYPES if kind == "auto" else (kind,)
    checks: list[dict] = []
    for k in kinds:
        part: list[dict] = []
        if "oicp" in systems:
            part += oicp_checks(raw, k)
        if "ocpi" in systems:
            part += ocpi_checks(raw, k)
        if "eipa" in systems:
            part += eipa_checks(raw, k, eipa_operator)
        if "afir" in systems:
            part += afir_checks(raw, k)
        for c in part:
            c["type"] = k
        checks += part
    statuses = {c["status"] for c in checks}
    if statuses & {OK, "ZGODNY_PO_KONWERSJI"}:
        verdict = OK
    elif FAIL in statuses:
        verdict = FAIL
    else:
        verdict = NA
    not_checked = sorted({n for c in checks for n in c.get("not_checked", [])})
    return {"id": raw, "type": kind, "verdict": verdict,
            "matches": [f"{c['type']}: {c['format']}" for c in checks if c["status"] in (OK, "ZGODNY_PO_KONWERSJI")],
            "checks": checks, "not_checked": not_checked}


def describe(r: dict, verbose: bool) -> str:
    """verbose (one --type): every check. auto: format matches in full, OCPI length checks and the rest in summary."""
    mark = {OK: "✓", FAIL: "✗", NA: "?"}[r["verdict"]]
    out = [f"{mark} {r['id']!r} ({r['type']}): {r['verdict']}"]
    passed = {OK, "ZGODNY_PO_KONWERSJI"}
    for c in r["checks"]:
        if not verbose and (c["status"] not in passed or c["system"] == "ocpi"):
            continue
        out.append(f"  [{c['status']}] {TYPE_NAMES[c['type']]} — {c['format']}: {c['reason']} {c['source']}")
        if c.get("normalized"):
            out.append(f"      postać po konwersji: {c['normalized']}")
        out += [f"      ⚠ {n}" for n in c.get("notes", [])]
    if not verbose:
        cis = [c["format"].replace("OCPI ", "") for c in r["checks"] if c["system"] == "ocpi" and c["status"] in passed]
        if cis:
            out.append(f"  OCPI, tylko długość i znaki (CiString, bez rozróżniania wielkości liter) {T['cistring']}: "
                       "mieści się w " + ", ".join(cis))
        failed = [f"{c['type']}: {c['format']}" for c in r["checks"] if c["status"] == FAIL]
        if failed:
            out.append("  nie pasuje do: " + "; ".join(failed) + " (szczegóły: --type <typ>)")
        na = [f"{c['type']}: {c['format']}" for c in r["checks"] if c["status"] == NA]
        if na:
            out.append("  format nieokreślony w zarejestrowanych źródłach: " + "; ".join(na))
    if r["not_checked"]:
        out.append("  nie da się sprawdzić:")
        out += [f"    - {n}" for n in r["not_checked"]]
    return "\n".join(out)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Walidator identyfikatorów EV według zarejestrowanych źródeł (OICP 2.3, "
                                             "OCPI 2.3.0/2.2.1, EIPA, AFIR 2025/655); bez sieci.")
    ap.add_argument("ids", nargs="+", metavar="ID")
    ap.add_argument("--type", choices=("auto", *TYPES), default="auto",
                    help="rodzaj identyfikatora; auto = sprawdź wszystkie rodzaje")
    ap.add_argument("--system", default=",".join(SYSTEMS), help="lista systemów: oicp,ocpi,eipa,afir")
    ap.add_argument("--eipa-operator", help="identyfikator operatora EIPA (np. PL-S77) do podziału ID EIPA")
    ap.add_argument("--json", action="store_true", help="wynik jako JSON (lista)")
    args = ap.parse_args(argv)
    try:
        systems = tuple(x.strip().lower() for x in args.system.split(",") if x.strip())
        unknown = [x for x in systems if x not in SYSTEMS]
        if unknown or not systems:
            raise InputError(f"nieznany system: {', '.join(unknown) or '(pusta lista)'}; dozwolone: {', '.join(SYSTEMS)}")
        results = [check(i, args.type, systems, args.eipa_operator) for i in args.ids]
    except InputError as e:
        print(f"✗ {e}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=1))
    else:
        print("\n".join(describe(r, args.type != "auto") for r in results))
    return 1 if any(r["verdict"] == FAIL for r in results) else 0


if __name__ == "__main__":
    import sys as _sys
    for _stream in (_sys.stdin, _sys.stdout, _sys.stderr):   # Windows: konsola/rura bywa w cp125x, a narzędzia mówią UTF-8
        if _stream is not None and hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main(sys.argv[1:]))
