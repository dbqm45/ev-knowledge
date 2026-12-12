#!/usr/bin/env python3
"""Bramka struktury wiedzy ustrukturyzowanej: knowledge/{processes,actions,messages,requirements,variables,types,tests}/ (docs/KNOWLEDGE-MODEL.md).

Sprawdza kształt plików YAML (procesy, akcje, komunikaty, wymagania i zmienne konfiguracji): wymagane pola, wartości z list zamkniętych, odwołania między plikami (komunikat, krok,
wariant) i regułę źródeł: każdy krok, wariant, komunikat i wymaganie ma `sources` (znaczniki `[ID §…]`) albo
`unavailable` (norma z sources/niedostepne.yaml). Czy znacznik wskazuje istniejącą sekcję dokumentu, sprawdza
`tools/ev_kb.py check` (obejmuje pliki .yaml), a nie ten skrypt.

Puste katalogi i brak katalogów są poprawne. Pliki zaczynające się od `_` (szablony) są pomijane.

  python3 tools/knowledge_check.py [--root KATALOG]
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
from pathlib import Path

import yaml

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import ev_kb  # noqa: E402

CATEGORIES = ("charging", "authorization", "remote-control", "device-management", "availability", "reservation",
              "payments-tariffs", "metering", "smart-charging", "firmware", "certificates-security", "connectivity",
              "roaming", "error-handling")
CONFIDENCE = ("official", "verified", "observed", "hypothesis")
REQ_KINDS = ("must", "should", "may", "undefined")
ARTIFACTS = ("code", "story", "design")
MSG_ROLES = ("request", "response", "notification")
MUTABILITY = ("readonly", "readwrite", "writeonly", "either")
TYPE_KINDS = ("enum", "class")          # data types of message fields (G-015)
# Editorial grouping of the OCPP Device Model physical components (G-059, todo/plan-site-equipment.md S1); OCPP itself
# does not group them.
EQUIPMENT_CATEGORIES = ("station", "evse-connector", "power", "metering", "protection", "user-interface",
                        "cooling-environment", "tamper", "site-parking", "general")
COMPONENT = re.compile(r"^[A-Za-z][A-Za-z0-9]*$")
DM_VARIABLE = re.compile(r"^[A-Za-z][A-Za-z0-9]*(?:\[[A-Za-z0-9]+\])?$")
SYSTEM_ACTORS = ("ev", "evse", "csms")      # uczestnicy techniczni, których nie ma w fasecie actor

KEBAB = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
PROTOCOL = re.compile(r"^[a-z][a-z0-9.-]*$")
MSG_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9]*$")
VAR_ID = re.compile(r"^[A-Za-z][A-Za-z0-9]*\.[A-Za-z][A-Za-z0-9]*$")
REQ_ID = re.compile(r"^([a-z][a-z0-9]*(?:-[a-z0-9]+)*)\.(\d{2,3})$")
TAG = re.compile(r"^\[[A-Za-z0-9][\w.-]*(?: [^\]]+)?\]$")
TEXT_MAX = 400          # wymagania to parafrazy, nie cytaty norm (licencje CC BY-ND)


class Problems:
    def __init__(self, root: Path):
        self.root = root
        self.items: list[str] = []
        self.sources = ev_kb.load_sources(root)

    def add(self, path: Path, where: str, msg: str) -> None:
        try:
            rel = path.relative_to(self.root).as_posix()
        except ValueError:
            rel = str(path)
        self.items.append(f"{rel}: {where + ': ' if where else ''}{msg}")


def _facet(root: Path, name: str) -> list[str]:
    """Wartości fasety z taxonomy.yaml (jedno źródło prawdy dla uczestników i granic)."""
    tax = root / "taxonomy" / "taxonomy.yaml"
    if not tax.exists():
        return []
    return ((yaml.safe_load(tax.read_text(encoding="utf-8")) or {}).get("facets", {}).get(name, {}) or {}).get("values", [])


def _actors(root: Path) -> set[str]:
    return set(_facet(root, "actor")) | set(SYSTEM_ACTORS)


def _files(root: Path, kind: str) -> list[Path]:
    base = root / "knowledge" / kind
    if not base.is_dir():
        return []
    return sorted(p for p in base.rglob("*.yaml") if not p.name.startswith("_"))


def _load(path: Path, pr: Problems) -> dict | None:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (yaml.YAMLError, UnicodeDecodeError) as e:
        pr.add(path, "", f"nie da się wczytać YAML: {str(e).splitlines()[0]}")
        return None
    if not isinstance(data, dict):
        pr.add(path, "", "główny element pliku musi być obiektem")
        return None
    return data


def _unknown(path: Path, where: str, node: dict, allowed: set[str], pr: Problems) -> None:
    for k in sorted(set(node) - allowed):
        pr.add(path, where, f"nieznane pole `{k}`")


def _str(path, where, node, key, pr, required=True, pattern: re.Pattern | None = None, maxlen: int | None = None) -> str | None:
    v = node.get(key)
    if v is None:
        if required:
            pr.add(path, where, f"brak pola `{key}`")
        return None
    if not isinstance(v, str) or not v.strip():
        pr.add(path, where, f"`{key}` musi być niepustym tekstem")
        return None
    if pattern and not pattern.match(v):
        pr.add(path, where, f"`{key}` ma zły format: {v!r}")
    if maxlen and len(v) > maxlen:
        pr.add(path, where, f"`{key}` ma {len(v)} znaków (limit {maxlen}); wymagania to parafrazy, nie cytaty norm")
    return v


def _enum(path, where, node, key, allowed, pr, required=True) -> str | None:
    v = node.get(key)
    if v is None:
        if required:
            pr.add(path, where, f"brak pola `{key}`")
        return None
    if v not in allowed:
        pr.add(path, where, f"`{key}` = {v!r}, dozwolone: {', '.join(allowed)}")
        return None
    return v


def _str_list(path, where, node, key, pr, required=False, item: re.Pattern | None = None) -> list[str]:
    v = node.get(key)
    if v is None:
        if required:
            pr.add(path, where, f"brak pola `{key}`")
        return []
    if not isinstance(v, list) or not v or not all(isinstance(x, str) and x.strip() for x in v):
        pr.add(path, where, f"`{key}` musi być niepustą listą tekstów")
        return []
    if item:
        for x in v:
            if not item.match(x):
                pr.add(path, where, f"`{key}`: zły format {x!r}")
    return v


def _date(path, node, pr) -> None:
    v = node.get("last_verified")
    if v is None:
        pr.add(path, "", "brak pola `last_verified`")
    elif not (isinstance(v, dt.date) or (isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v))):
        pr.add(path, "", f"`last_verified` musi być datą RRRR-MM-DD: {v!r}")


def _sourced(path: Path, where: str, node: dict, pr: Problems) -> None:
    """Reguła źródeł: `sources` albo `unavailable`; czego źródło nie określa, idzie do `not_specified`."""
    sources = _str_list(path, where, node, "sources", pr, item=TAG)
    unavailable = _str_list(path, where, node, "unavailable", pr)
    _str_list(path, where, node, "not_specified", pr)
    if not sources and not unavailable:
        pr.add(path, where, "brak `sources` i `unavailable`: każdy fakt ma znacznik [ID §…] albo wskazanie normy niedostępnej")
    for t in sources:
        if TAG.match(t) and ev_kb.split_tag(t[1:-1])[0] not in pr.sources:
            pr.add(path, where, f"`sources`: dokumentu z {t} nie ma w rejestrze sources/*.yaml")
    for u in unavailable:
        if not ev_kb.unavailable_matches(u, pr.root):
            pr.add(path, where, f"`unavailable`: {u!r} nie pasuje do żadnego wpisu w sources/niedostepne.yaml")


def _common(path: Path, data: dict, pr: Problems) -> None:
    _str(path, "", data, "title", pr)
    _enum(path, "", data, "confidence", CONFIDENCE, pr)
    _date(path, data, pr)


def _message_ids(root: Path) -> set[str]:
    return {f"{p.parent.name}/{p.stem}" for p in _files(root, "messages")}


def _variable_ids(root: Path) -> set[str]:
    return {f"{p.parent.name}.{p.stem}" for p in _files(root, "variables")}


def _var_refs(path: Path, where: str, node: dict, known: set[str], pr: Problems) -> None:
    for v in _str_list(path, where, node, "variables", pr):
        if v not in known:
            pr.add(path, where, f"zmienna {v!r}: brak pliku knowledge/variables/{v.replace('.', '/')}.yaml")


def check_variables(root: Path, pr: Problems) -> None:
    allowed = {"component", "name", "title", "aliases", "instance", "required", "mutability", "datatype", "unit", "values",
               "description", "confidence", "last_verified", "sources", "unavailable", "not_specified", "protocol", "profile"}
    for path in _files(root, "variables"):
        data = _load(path, pr)
        if data is None:
            continue
        _unknown(path, "", data, allowed, pr)
        _common(path, data, pr)
        comp = _str(path, "", data, "component", pr, pattern=re.compile(r"^[A-Za-z][A-Za-z0-9]*$"))
        if comp and comp != path.parent.name:
            pr.add(path, "", f"`component` ({comp}) różni się od katalogu ({path.parent.name})")
        name = _str(path, "", data, "name", pr, pattern=re.compile(r"^[A-Za-z][A-Za-z0-9]*$"))
        if name and name != path.stem:
            pr.add(path, "", f"`name` ({name}) różni się od nazwy pliku ({path.stem})")
        if not isinstance(data.get("required"), bool):
            pr.add(path, "", "`required` musi być true albo false")
        _enum(path, "", data, "mutability", MUTABILITY, pr)
        _str(path, "", data, "datatype", pr)
        _str(path, "", data, "description", pr)
        if data.get("unit") is not None:
            _str(path, "", data, "unit", pr)
        _str_list(path, "", data, "values", pr)
        _str_list(path, "", data, "aliases", pr)
        if data.get("instance") is not None:
            _str(path, "", data, "instance", pr)
        if data.get("protocol") is not None:       # OCPP 1.6 configuration keys live in the pseudo-component OCPP16
            _enum(path, "", data, "protocol", ("ocpp-1.6", "ocpp-2.0.1", "ocpp-2.1"), pr)
        if data.get("profile") is not None:
            _str(path, "", data, "profile", pr)
        _sourced(path, "", data, pr)


def _check_fields(path: Path, data: dict, pr: Problems, required: bool) -> None:
    """`fields` of a message or a class type: a non-empty list of {name, required, type, note} with unique names."""
    fields = data.get("fields")
    if fields is None:
        if required:
            pr.add(path, "", "a class type needs `fields`")
        return
    if not isinstance(fields, list) or not fields:
        pr.add(path, "", "`fields` musi być niepustą listą")
        return
    seen: set[str] = set()
    for i, f in enumerate(fields, 1):
        w = f"fields[{i}]"
        if not isinstance(f, dict):
            pr.add(path, w, "pole musi być obiektem")
            continue
        _unknown(path, w, f, {"name", "required", "type", "note"}, pr)
        name = _str(path, w, f, "name", pr)
        if name in seen:
            pr.add(path, w, f"duplicate field {name!r}")
        seen.add(name or "")
        if not isinstance(f.get("required"), bool):
            pr.add(path, w, "`required` musi być true albo false")


def check_types(root: Path, pr: Problems) -> None:
    """knowledge/types/<protocol>/<Name>.yaml: an enumeration (`values`) or a class (`fields`) used in message fields."""
    allowed = {"name", "protocol", "kind", "title", "description", "values", "fields", "confidence", "last_verified",
               "sources", "unavailable", "not_specified"}
    for path in _files(root, "types"):
        data = _load(path, pr)
        if data is None:
            continue
        _unknown(path, "", data, allowed, pr)
        _common(path, data, pr)
        name = _str(path, "", data, "name", pr, pattern=MSG_NAME)
        if name and name != path.stem:
            pr.add(path, "", f"`name` ({name}) differs from the file name ({path.stem})")
        proto = _str(path, "", data, "protocol", pr, pattern=PROTOCOL)
        if proto and proto != path.parent.name:
            pr.add(path, "", f"`protocol` ({proto}) differs from the directory ({path.parent.name})")
        kind = _enum(path, "", data, "kind", TYPE_KINDS, pr)
        if data.get("description") is not None:
            _str(path, "", data, "description", pr)
        if kind == "enum":
            if data.get("fields") is not None:
                pr.add(path, "", "an enumeration has `values`, not `fields`")
            values = data.get("values")
            if not isinstance(values, list) or not values:
                pr.add(path, "", "an enumeration needs a non-empty list `values`")
            else:
                seen: set[str] = set()
                for i, v in enumerate(values, 1):
                    w = f"values[{i}]"
                    if not isinstance(v, dict):
                        pr.add(path, w, "a value must be an object {value, note}")
                        continue
                    _unknown(path, w, v, {"value", "note"}, pr)
                    val = _str(path, w, v, "value", pr)
                    _str(path, w, v, "note", pr)
                    if val in seen:
                        pr.add(path, w, f"duplicate value {val!r}")
                    seen.add(val or "")
        elif kind == "class":
            if data.get("values") is not None:
                pr.add(path, "", "a class has `fields`, not `values`")
            _check_fields(path, data, pr, required=True)
        _sourced(path, "", data, pr)


TC_ID = re.compile(r"^TC_[A-Z]_\d+_(?:CS|CSMS)$")
FR_ID = re.compile(r"^[A-Z]\d{2}\.FR\.\d{2,3}$")
USE_CASE = re.compile(r"^[A-Z]\d{2}$")
PROFILES = ("Core", "Advanced Security", "Smart Charging", "ISO 15118 Support")


def check_tests(root: Path, pr: Problems) -> None:
    """Index of OCA test cases (G-021), generated by tools/oca_tests.py: one file per protocol version."""
    allowed = {"protocol", "title", "generated_by", "note", "sources", "confidence", "last_verified", "test_cases"}
    case_allowed = {"id", "name", "system_under_test", "use_cases", "requirements", "requirements_note", "profiles",
                    "errata", "removed"}
    for path in _files(root, "tests"):
        data = _load(path, pr)
        if data is None:
            continue
        _unknown(path, "", data, allowed, pr)
        _common(path, data, pr)
        proto = _str(path, "", data, "protocol", pr, pattern=PROTOCOL)
        if proto and proto != path.stem:
            pr.add(path, "", f"`protocol` ({proto}) differs from the file name ({path.stem})")
        _sourced(path, "", data, pr)
        cases = data.get("test_cases")
        if not isinstance(cases, list) or not cases:
            pr.add(path, "", "`test_cases` must be a non-empty list")
            continue
        seen: set[str] = set()
        for i, c in enumerate(cases):
            w = f"test_cases[{i}]"
            if not isinstance(c, dict):
                pr.add(path, w, "a test case must be an object")
                continue
            _unknown(path, w, c, case_allowed, pr)
            tid = _str(path, w, c, "id", pr, pattern=TC_ID)
            if tid in seen:
                pr.add(path, w, f"duplicate test case id {tid}")
            seen.add(tid or "")
            _str(path, w, c, "name", pr)
            sut = _enum(path, w, c, "system_under_test", ("evse", "csms"), pr)
            if tid and sut and tid.endswith("_CSMS") != (sut == "csms"):
                pr.add(path, w, f"`system_under_test` {sut} does not match the suffix of {tid}")
            for key, pat in (("use_cases", USE_CASE), ("requirements", FR_ID)):
                v = c.get(key)
                if not isinstance(v, list) or not all(isinstance(x, str) and pat.match(x) for x in v):
                    pr.add(path, w, f"`{key}` must be a list of ids like {pat.pattern}")
            if not c.get("requirements") and not c.get("requirements_note"):
                pr.add(path, w, "a test case without requirement ids needs `requirements_note`")
            for p in c.get("profiles") or []:
                if p not in PROFILES:
                    pr.add(path, w, f"unknown profile {p!r}")
            errata = c.get("errata")
            if errata is not None:
                if not isinstance(errata, list) or not all(isinstance(t, str) and TAG.match(t) for t in errata):
                    pr.add(path, w, "`errata` must be a list of source tags")
                else:
                    for t in errata:
                        if ev_kb.split_tag(t[1:-1])[0] not in pr.sources:
                            pr.add(path, w, f"`errata`: document of {t} is not in the registry sources/*.yaml")
            if c.get("removed") not in (None, True):
                pr.add(path, w, "`removed` is true or absent")
            if c.get("removed") and not errata:
                pr.add(path, w, "a removed test case names the errata that removes it")


def check_messages(root: Path, pr: Problems) -> None:
    actors = _actors(root)
    ids = _message_ids(root)
    allowed = {"name", "protocol", "role", "sender", "receiver", "expected_response", "statuses", "fields", "schema_file",
               "title", "confidence", "last_verified", "sources", "unavailable", "not_specified"}
    for path in _files(root, "messages"):
        data = _load(path, pr)
        if data is None:
            continue
        _unknown(path, "", data, allowed, pr)
        _common(path, data, pr)
        name = _str(path, "", data, "name", pr, pattern=MSG_NAME)
        if name and name != path.stem:
            pr.add(path, "", f"`name` ({name}) różni się od nazwy pliku ({path.stem})")
        proto = _str(path, "", data, "protocol", pr, pattern=PROTOCOL)
        if proto and proto != path.parent.name:
            pr.add(path, "", f"`protocol` ({proto}) różni się od katalogu ({path.parent.name})")
        _enum(path, "", data, "role", MSG_ROLES, pr)
        for key in ("sender", "receiver"):
            v = _str(path, "", data, key, pr)
            if v and v not in actors:
                pr.add(path, "", f"`{key}` = {v!r} nie jest znanym uczestnikiem")
        exp = data.get("expected_response")
        if exp is not None and exp not in ids:
            pr.add(path, "", f"`expected_response` {exp!r}: brak takiego komunikatu w knowledge/messages/")
        _str_list(path, "", data, "statuses", pr)
        if data.get("schema_file") is not None:
            _str(path, "", data, "schema_file", pr)
        _check_fields(path, data, pr, required=False)
        _sourced(path, "", data, pr)


def check_processes(root: Path, pr: Problems) -> None:
    actors = _actors(root)
    boundaries = tuple(_facet(root, "boundary"))
    variables = _variable_ids(root)
    msgs = _message_ids(root)
    seen: dict[str, Path] = {}
    allowed = {"id", "title", "actors", "steps", "variants", "confidence", "last_verified", "summary"}
    for path in _files(root, "processes"):
        data = _load(path, pr)
        if data is None:
            continue
        _unknown(path, "", data, allowed, pr)
        _common(path, data, pr)
        pid = _str(path, "", data, "id", pr, pattern=KEBAB)
        if pid:
            if pid != path.stem:
                pr.add(path, "", f"`id` ({pid}) różni się od nazwy pliku ({path.stem})")
            if pid in seen:
                pr.add(path, "", f"powtórzone `id` {pid} (także {seen[pid].name})")
            seen[pid] = path
        for a in _str_list(path, "", data, "actors", pr, required=True):
            if a not in actors:
                pr.add(path, "actors", f"{a!r} nie jest znanym uczestnikiem")
        step_ids: list[str] = []
        steps = data.get("steps")
        if not isinstance(steps, list) or not steps:
            pr.add(path, "", "`steps` musi być niepustą listą")
            steps = []
        for i, s in enumerate(steps, 1):
            w = f"steps[{i}]"
            if not isinstance(s, dict):
                pr.add(path, w, "krok musi być obiektem")
                continue
            _unknown(path, w, s, {"id", "name", "boundary", "from", "to", "protocols", "messages", "variables", "description",
                                   "sources", "unavailable", "not_specified"}, pr)
            sid = _str(path, w, s, "id", pr, pattern=KEBAB)
            if sid:
                if sid in step_ids:
                    pr.add(path, w, f"powtórzone `id` kroku {sid}")
                step_ids.append(sid)
            _str(path, w, s, "name", pr)
            _enum(path, w, s, "boundary", boundaries, pr)
            for key in ("from", "to"):
                if s.get(key) is not None and s[key] not in actors:
                    pr.add(path, w, f"`{key}` = {s[key]!r} nie jest znanym uczestnikiem")
            _str_list(path, w, s, "protocols", pr, item=PROTOCOL)
            _var_refs(path, w, s, variables, pr)
            for m in _str_list(path, w, s, "messages", pr):
                if m not in msgs:
                    pr.add(path, w, f"komunikat {m!r}: brak pliku knowledge/messages/{m}.yaml")
            if s.get("description") is not None:
                _str(path, w, s, "description", pr)
            _sourced(path, w, s, pr)
        used: set[str] = set()
        variant_ids: list[str] = []
        variants = data.get("variants")
        if not isinstance(variants, list) or not variants:
            pr.add(path, "", "`variants` musi być niepustą listą (pierwszy wariant jest domyślny)")
            variants = []
        for i, v in enumerate(variants, 1):
            w = f"variants[{i}]"
            if not isinstance(v, dict):
                pr.add(path, w, "wariant musi być obiektem")
                continue
            _unknown(path, w, v, {"id", "title", "condition", "variables", "sequence", "sources", "unavailable", "not_specified"}, pr)
            vid = _str(path, w, v, "id", pr, pattern=KEBAB)
            if vid:
                if vid in variant_ids:
                    pr.add(path, w, f"powtórzone `id` wariantu {vid}")
                variant_ids.append(vid)
            _str(path, w, v, "title", pr)
            _str(path, w, v, "condition", pr)
            _var_refs(path, w, v, variables, pr)
            seq = _str_list(path, w, v, "sequence", pr, required=True)
            if len(set(seq)) != len(seq):
                pr.add(path, w, "`sequence` powtarza krok")
            for sid in seq:
                if sid not in step_ids:
                    pr.add(path, w, f"`sequence`: nieznany krok {sid!r}")
            used.update(seq)
            _sourced(path, w, v, pr)
        for sid in step_ids:
            if sid not in used:
                pr.add(path, "", f"krok {sid!r} nie występuje w żadnym wariancie")


def check_actions(root: Path, pr: Problems) -> None:
    msgs = _message_ids(root)
    variables = _variable_ids(root)
    seen: dict[str, Path] = {}
    allowed = {"id", "title", "category", "summary", "variants", "confidence", "last_verified"}
    vallowed = {"protocol", "version", "messages", "variables", "trigger", "preconditions", "expected_behaviour", "impact_on_session",
                "failure_scenarios", "dependencies", "sources", "unavailable", "not_specified"}
    for path in _files(root, "actions"):
        data = _load(path, pr)
        if data is None:
            continue
        _unknown(path, "", data, allowed, pr)
        _common(path, data, pr)
        aid = _str(path, "", data, "id", pr, pattern=KEBAB)
        if aid:
            if aid != path.stem:
                pr.add(path, "", f"`id` ({aid}) różni się od nazwy pliku ({path.stem})")
            if aid in seen:
                pr.add(path, "", f"powtórzone `id` {aid} (także {seen[aid].name})")
            seen[aid] = path
        _enum(path, "", data, "category", CATEGORIES, pr)
        variants = data.get("variants")
        if not isinstance(variants, list) or not variants:
            pr.add(path, "", "`variants` musi być niepustą listą")
            continue
        for i, v in enumerate(variants, 1):
            w = f"variants[{i}]"
            if not isinstance(v, dict):
                pr.add(path, w, "wariant musi być obiektem")
                continue
            _unknown(path, w, v, vallowed, pr)
            _str(path, w, v, "protocol", pr, pattern=PROTOCOL)
            if v.get("version") is not None:
                _str(path, w, v, "version", pr)
            for m in _str_list(path, w, v, "messages", pr):
                if m not in msgs:
                    pr.add(path, w, f"komunikat {m!r}: brak pliku knowledge/messages/{m}.yaml")
            _var_refs(path, w, v, variables, pr)
            for key in ("trigger", "expected_behaviour", "impact_on_session"):
                if v.get(key) is not None:
                    _str(path, w, v, key, pr)
            for key in ("preconditions", "failure_scenarios", "dependencies"):
                _str_list(path, w, v, key, pr)
            _sourced(path, w, v, pr)


def check_requirements(root: Path, pr: Problems) -> None:
    seen: dict[str, Path] = {}
    topics: dict[str, Path] = {}
    for path in _files(root, "requirements"):
        data = _load(path, pr)
        if data is None:
            continue
        _unknown(path, "", data, {"topic", "title", "requirements", "confidence", "last_verified"}, pr)
        _common(path, data, pr)
        topic = _str(path, "", data, "topic", pr, pattern=KEBAB)
        if topic:
            if topic != path.stem:
                pr.add(path, "", f"`topic` ({topic}) różni się od nazwy pliku ({path.stem})")
            if topic in topics:
                pr.add(path, "", f"powtórzony `topic` {topic}")
            topics[topic] = path
        reqs = data.get("requirements")
        if not isinstance(reqs, list) or not reqs:
            pr.add(path, "", "`requirements` musi być niepustą listą")
            continue
        for i, r in enumerate(reqs, 1):
            w = f"requirements[{i}]"
            if not isinstance(r, dict):
                pr.add(path, w, "wymaganie musi być obiektem")
                continue
            _unknown(path, w, r, {"id", "text", "kind", "artifacts", "check_hint", "sources", "unavailable", "not_specified"}, pr)
            rid = _str(path, w, r, "id", pr)
            if rid:
                m = REQ_ID.match(rid)
                if not m:
                    pr.add(path, w, f"`id` {rid!r}: oczekiwany format <temat>.NN")
                elif topic and m.group(1) != topic:
                    pr.add(path, w, f"`id` {rid!r} nie zaczyna się od tematu {topic!r}")
                if rid in seen:
                    pr.add(path, w, f"powtórzone `id` {rid} (także {seen[rid].name})")
                seen[rid] = path
            _str(path, w, r, "text", pr, maxlen=TEXT_MAX)
            _enum(path, w, r, "kind", REQ_KINDS, pr)
            arts = _str_list(path, w, r, "artifacts", pr, required=True)
            for a in arts:
                if a not in ARTIFACTS:
                    pr.add(path, w, f"`artifacts`: {a!r}, dozwolone: {', '.join(ARTIFACTS)}")
            if r.get("check_hint") is not None:
                _str(path, w, r, "check_hint", pr)
            _sourced(path, w, r, pr)


def _kebab_id(path: Path, data: dict, seen: dict[str, Path], pr: Problems) -> str | None:
    ident = _str(path, "", data, "id", pr, pattern=KEBAB)
    if ident:
        if ident != path.stem:
            pr.add(path, "", f"`id` ({ident}) differs from the file name ({path.stem})")
        if ident in seen:
            pr.add(path, "", f"repeated `id` {ident} (also {seen[ident].name})")
        seen[ident] = path
    return ident


def check_equipment(root: Path, pr: Problems) -> None:
    """knowledge/equipment/<id>.yaml: a device or part of a charging site, tied to an OCPP Device Model component (G-059)."""
    allowed = {"id", "title", "ocpp_component", "category", "protocols", "description", "device_model_variables",
               "variables", "confidence", "last_verified", "sources", "unavailable", "not_specified"}
    variables = _variable_ids(root)
    seen: dict[str, Path] = {}
    components: dict[str, Path] = {}
    for path in _files(root, "equipment"):
        data = _load(path, pr)
        if data is None:
            continue
        _unknown(path, "", data, allowed, pr)
        _common(path, data, pr)
        _kebab_id(path, data, seen, pr)
        comp = _str(path, "", data, "ocpp_component", pr, required=False, pattern=COMPONENT)
        if comp:
            if comp in components:
                pr.add(path, "", f"component {comp} is already described in {components[comp].name}")
            components[comp] = path
        _enum(path, "", data, "category", EQUIPMENT_CATEGORIES, pr)
        _str_list(path, "", data, "protocols", pr, item=PROTOCOL)
        _str(path, "", data, "description", pr)
        names = _str_list(path, "", data, "device_model_variables", pr, item=DM_VARIABLE)
        if len(set(names)) != len(names):
            pr.add(path, "", "`device_model_variables` repeats a name")
        for v in _str_list(path, "", data, "variables", pr):
            if v not in variables:
                pr.add(path, "", f"variable {v!r}: no file knowledge/variables/{v.replace('.', '/')}.yaml")
            elif comp and v.split(".", 1)[0] != comp:
                pr.add(path, "", f"variable {v!r} belongs to another component than {comp}")
        _sourced(path, "", data, pr)


def check_site_configurations(root: Path, pr: Problems) -> None:
    """knowledge/site-configurations/<id>.yaml: a charging site setup with its equipment, actors and processes (G-059)."""
    allowed = {"id", "title", "summary", "topology", "protocols", "actors", "equipment", "other_elements", "processes",
               "confidence", "last_verified", "sources", "unavailable", "not_specified"}
    actors = _actors(root)
    equipment = {p.stem for p in _files(root, "equipment")}
    processes = {p.stem for p in _files(root, "processes")}
    seen: dict[str, Path] = {}
    for path in _files(root, "site-configurations"):
        data = _load(path, pr)
        if data is None:
            continue
        _unknown(path, "", data, allowed, pr)
        _common(path, data, pr)
        _kebab_id(path, data, seen, pr)
        _str(path, "", data, "summary", pr)
        _str(path, "", data, "topology", pr, pattern=KEBAB)
        _str_list(path, "", data, "protocols", pr, required=True, item=PROTOCOL)
        for a in _str_list(path, "", data, "actors", pr, required=True):
            if a not in actors:
                pr.add(path, "actors", f"{a!r} is not a known actor")
        for e in _str_list(path, "", data, "equipment", pr, required=True):
            if e not in equipment:
                pr.add(path, "equipment", f"{e!r}: no file knowledge/equipment/{e}.yaml")
        _str_list(path, "", data, "other_elements", pr)
        if data.get("processes") is not None and not isinstance(data.get("processes"), list):
            pr.add(path, "", "`processes` must be a list")
        for p in data.get("processes") or []:
            if p not in processes:
                pr.add(path, "processes", f"{p!r}: no file knowledge/processes/{p}.yaml")
        _sourced(path, "", data, pr)


def validate(root: Path = ROOT) -> list[str]:
    pr = Problems(root)
    check_messages(root, pr)
    check_processes(root, pr)
    check_actions(root, pr)
    check_requirements(root, pr)
    check_variables(root, pr)
    check_types(root, pr)
    check_tests(root, pr)
    check_equipment(root, pr)
    check_site_configurations(root, pr)
    return pr.items


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=str(ROOT), help="katalog główny repozytorium (domyślnie to repozytorium)")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve()
    problems = validate(root)
    counts = {k: len(_files(root, k)) for k in ("processes", "actions", "messages", "requirements", "variables", "types", "tests",
                                                "equipment", "site-configurations")}
    for p in problems:
        print(f"✗ {p}")
    print("Pliki: " + ", ".join(f"{k} {v}" for k, v in counts.items()))
    print("Werdykt: OK" if not problems else f"Werdykt: BŁĘDY ({len(problems)})")
    return 1 if problems else 0


if __name__ == "__main__":
    for _stream in (sys.stdin, sys.stdout, sys.stderr):   # Windows: konsola/rura bywa w cp125x, a narzędzia mówią UTF-8
        if _stream is not None and hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
