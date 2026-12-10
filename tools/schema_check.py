#!/usr/bin/env python3
"""Kontrola zgodności knowledge/ z oficjalnymi schematami JSON OCPP (gdy są lokalnie).

Schematy są poza repozytorium (licencja CC BY-ND, rozmiar). Polecenia:

  python3 tools/schema_check.py extract PLIK.zip   # rozpakuj schematy JSON do .cache/schemas/<sha>/ (zip musi mieć SHA-256 z rejestru)
  python3 tools/schema_check.py check              # porównaj knowledge/messages/ocpp-* i literały z lokalnymi schematami

`check` sprawdza (dla zestawów schematów, które znajdzie w `.cache/schemas/`): pola i pola wymagane każdego komunikatu,
zgodność listy `statuses` z jedną z enumeracji schematu, typy z knowledge/types/ (wartości enumeracji, pola i pola
wymagane względem definicji o tej samej nazwie) oraz to, czy wartości triggerReason, stoppedReason, chargingState
i eventType użyte w tekstach `knowledge/` istnieją w enumeracjach (przykład rozbieżności: wymaganie F02.FR.07 pisze
EVConnectionTimeout, a enumeracja ma EVConnectTimeout). Bez lokalnych schematów kontrola jest pomijana (kod wyjścia 0).

Rozpoznawane zestawy: OCPP 1.6 (id `urn:OCPP:1.6:…`) OCPP 2.0.1 (id `urn:OCPP:Cp:2:2020:3:…`) i OCPP 2.1 (id `urn:OCPP:Cp:2:2025:1:…`).
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sys
import zipfile
from pathlib import Path

import yaml

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent

LITERAL_PROPS = ("triggerReason", "stoppedReason", "chargingState", "eventType")
# Wartości, które w knowledge/ są celowo cytowane ze źródła mimo błędu w źródle (uzasadnienie przy każdej).
QUOTED_SOURCE_TYPOS = {
    "Deauthorzed": "literówka w diagramie E05 [201-P2 E05], opisana w procesie ac-charging-rfid",
    "LimitChanged": "diagram C23 [21-P2 C23] zamiast LimitSet z C23.FR.02, opisany w procesie payment-ad-hoc",
}
MAX_MEMBER = 5_000_000
MAX_MEMBERS = 2000


def schema_dir(root: Path) -> Path:
    return root / ".cache" / "schemas"


def registry_hashes(root: Path) -> set[str]:
    found: set[str] = set()

    def walk(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k in ("sha256", "sha256_html") and isinstance(v, str):
                    found.add(v.lower())
                else:
                    walk(v)
        elif isinstance(node, list):
            for x in node:
                walk(x)
    for p in sorted((root / "sources").glob("*.yaml")):
        walk(yaml.safe_load(p.read_text(encoding="utf-8")) or {})
    return found


def _json_members(data: bytes, depth: int = 0):
    """Wszystkie pliki .json z archiwum (także z zagnieżdżonych archiwów, do 2 poziomów). Zapisujemy tylko nazwę pliku."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        infos = z.infolist()
        if len(infos) > MAX_MEMBERS:
            raise ValueError("zbyt wiele plików w archiwum")
        for info in infos:
            if info.is_dir() or info.file_size > MAX_MEMBER * 4:
                continue
            name = info.filename.replace("\\", "/").rsplit("/", 1)[-1]
            lower = name.lower()
            if lower.endswith(".json") and info.file_size <= MAX_MEMBER:
                yield name, z.read(info)
            elif lower.endswith(".zip") and depth < 2:
                yield from _json_members(z.read(info), depth + 1)


def cmd_extract(zip_path: Path, root: Path = ROOT) -> tuple[int, str]:
    data = zip_path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest not in registry_hashes(root):
        return 1, f"NOT_IN_REGISTRY: SHA-256 {digest} nie występuje w sources/*.yaml; plik nie został rozpakowany"
    out = schema_dir(root) / digest[:12]
    out.mkdir(parents=True, exist_ok=True)
    n = 0
    for name, raw in _json_members(data):
        if not re.fullmatch(r"[\w.\-]+\.json", name):
            continue
        (out / name).write_bytes(raw)
        n += 1
    (out / "_source.json").write_text(json.dumps({"sha256": digest, "file": zip_path.name, "json_files": n}), encoding="utf-8")
    return 0, f"OK: {n} plików JSON w {out}"


def kind_of(schema: dict) -> str | None:
    ident = str(schema.get("$id") or schema.get("id") or "")
    if ident.startswith("urn:OCPP:1.6"):
        return "ocpp-1.6"
    if ident.startswith("urn:OCPP:Cp:2:2020:3"):
        return "ocpp-2.0.1"
    if ident.startswith("urn:OCPP:Cp:2:2025:1"):
        return "ocpp-2.1"
    return None


def load_sets(root: Path) -> dict[str, dict[str, dict]]:
    """{rodzaj: {tytuł schematu (np. ResetRequest): schemat}} ze wszystkich katalogów .cache/schemas/*/."""
    sets: dict[str, dict[str, dict]] = {}
    base = schema_dir(root)
    if not base.is_dir():
        return sets
    for p in sorted(base.glob("*/*.json")):
        if p.name == "_source.json":
            continue
        try:
            s = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        k = kind_of(s) if isinstance(s, dict) else None
        if k:
            title = str(s.get("$id") or s.get("id")).rsplit(":", 1)[-1]
            sets.setdefault(k, {})[title] = s
    return sets


def _enums(node, out: list[list[str]]) -> None:
    if isinstance(node, dict):
        e = node.get("enum")
        if isinstance(e, list) and all(isinstance(x, str) for x in e):
            out.append(e)
        for v in node.values():
            _enums(v, out)
    elif isinstance(node, list):
        for x in node:
            _enums(x, out)


def _resolve(schema: dict, node: dict) -> dict:
    ref = node.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/definitions/"):
        return schema.get("definitions", {}).get(ref.rsplit("/", 1)[-1], {})
    return node


def property_enums(schema: dict) -> dict[str, set[str]]:
    """Nazwa właściwości → zbiór wartości enumeracji (także we właściwościach zagnieżdżonych definicji)."""
    out: dict[str, set[str]] = {}

    def visit(props: dict):
        for name, node in props.items():
            tgt = _resolve(schema, node) if isinstance(node, dict) else {}
            if isinstance(tgt.get("enum"), list):
                out.setdefault(name, set()).update(x for x in tgt["enum"] if isinstance(x, str))
    visit(schema.get("properties", {}))
    for d in schema.get("definitions", {}).values():
        if isinstance(d, dict) and isinstance(d.get("properties"), dict):
            visit(d["properties"])
    return out


def schema_title(name: str, role: str) -> str:
    base = name[:-4] if name.endswith("Conf") else name
    if role == "response":
        return base if base.endswith("Response") else base + "Response"
    return base if base.endswith("Request") else base + "Request"


def check_messages(root: Path, sets: dict[str, dict[str, dict]]) -> tuple[list[str], int, int]:
    problems: list[str] = []
    checked = skipped = 0
    for p in sorted((root / "knowledge" / "messages").glob("*/*.yaml")) if (root / "knowledge" / "messages").is_dir() else []:
        if p.name.startswith("_"):
            continue
        m = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        proto = p.parent.name
        rel = p.relative_to(root).as_posix()
        if proto not in sets:
            skipped += 1
            continue
        title = schema_title(str(m.get("name", p.stem)), str(m.get("role", "request")))
        schema = sets[proto].get(title)
        if schema is None:
            problems.append(f"{rel}: brak schematu {title} w lokalnym zestawie {proto}")
            continue
        checked += 1
        props = set(schema.get("properties", {})) - {"customData"}
        req = set(schema.get("required", []))
        fields = {f["name"] for f in m.get("fields") or [] if isinstance(f, dict) and "name" in f}
        freq = {f["name"] for f in m.get("fields") or [] if isinstance(f, dict) and f.get("required") is True}
        for n in sorted(props - fields):
            problems.append(f"{rel}: brak pola `{n}` ze schematu {title}")
        for n in sorted(fields - props):
            problems.append(f"{rel}: pole `{n}` nie występuje w schemacie {title}")
        for n in sorted(req - freq):
            problems.append(f"{rel}: pole `{n}` jest wymagane w schemacie {title}")
        for n in sorted((freq - req) & props):
            problems.append(f"{rel}: pole `{n}` jest opcjonalne w schemacie {title}")
        statuses = m.get("statuses")
        if statuses:
            all_enums: list[list[str]] = []
            _enums(schema, all_enums)
            if not any(set(e) == set(statuses) for e in all_enums):
                problems.append(f"{rel}: `statuses` {sorted(statuses)} nie zgadza się z żadną enumeracją schematu {title}")
    return problems, checked, skipped


def definitions(schemas: dict[str, dict]) -> dict[str, dict]:
    """Every named definition of one set of schemas (the same type has the same definition in each message)."""
    out: dict[str, dict] = {}
    for sch in schemas.values():
        for name, d in (sch.get("definitions") or {}).items():
            if isinstance(d, dict):
                out.setdefault(name, d)
    return out


def check_types(root: Path, sets: dict[str, dict[str, dict]]) -> tuple[list[str], int]:
    """knowledge/types/<protocol>/<Name>.yaml against the definition of the same name: enum values, fields, required."""
    problems: list[str] = []
    checked = 0
    base = root / "knowledge" / "types"
    defs_by_proto = {k: definitions(v) for k, v in sets.items()}
    for p in sorted(base.glob("*/*.yaml")) if base.is_dir() else []:
        if p.name.startswith("_") or p.parent.name not in sets:
            continue
        t = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        rel = p.relative_to(root).as_posix()
        name = str(t.get("name", p.stem))
        d = defs_by_proto[p.parent.name].get(name)
        if d is None:
            problems.append(f"{rel}: no definition {name} in the local {p.parent.name} schemas")
            continue
        checked += 1
        if t.get("kind") == "enum":
            ours = {str(v.get("value")) for v in t.get("values") or [] if isinstance(v, dict)}
            theirs = set(d.get("enum") or [])
            for v in sorted(theirs - ours):
                problems.append(f"{rel}: value `{v}` of the schema is missing")
            for v in sorted(ours - theirs):
                problems.append(f"{rel}: value `{v}` is not in the schema")
        else:
            props = set(d.get("properties") or {}) - {"customData"}
            req = set(d.get("required") or [])
            fields = {f["name"] for f in t.get("fields") or [] if isinstance(f, dict) and "name" in f}
            freq = {f["name"] for f in t.get("fields") or [] if isinstance(f, dict) and f.get("required") is True}
            for n in sorted(props - fields):
                problems.append(f"{rel}: field `{n}` of the schema is missing")
            for n in sorted(fields - props):
                problems.append(f"{rel}: field `{n}` is not in the schema")
            for n in sorted(req - freq):
                problems.append(f"{rel}: field `{n}` is required in the schema")
            for n in sorted((freq - req) & props):
                problems.append(f"{rel}: field `{n}` is optional in the schema")
    return problems, checked


def check_literals(root: Path, sets: dict[str, dict[str, dict]]) -> tuple[list[str], int]:
    known: dict[str, set[str]] = {}
    # Suma enumeracji 2.0.1 i 2.1: wartość występująca tylko w 2.1 (np. TxResumed) jest poprawna w treści o 2.1.
    for kind in ("ocpp-2.0.1", "ocpp-2.1"):
        for sch in (sets.get(kind) or {}).values():
            for name, vals in property_enums(sch).items():
                if name in LITERAL_PROPS:
                    known.setdefault(name, set()).update(vals)
    if not known:
        return [], 0
    pat = re.compile(r"\b(" + "|".join(LITERAL_PROPS) + r")(?:\s+(?:=|równym|równe|z wartością|ma wartość|musi mieć wartość|to))?\s+([A-Z][A-Za-z]+)")
    problems: list[str] = []
    n = 0
    base = root / "knowledge"
    for p in sorted(base.rglob("*.yaml")) if base.is_dir() else []:
        if p.name.startswith("_"):
            continue
        for lineno, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            for m in pat.finditer(line):
                prop, val = m.group(1), m.group(2)
                n += 1
                if prop in known and val not in known[prop] and val not in QUOTED_SOURCE_TYPOS:
                    problems.append(f"{p.relative_to(root).as_posix()}:{lineno}: {prop} {val} nie należy do enumeracji schematu")
    return problems, n


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=str(ROOT))
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("extract")
    e.add_argument("zip")
    sub.add_parser("check")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve()
    if a.cmd == "extract":
        code, msg = cmd_extract(Path(a.zip), root)
        print(msg)
        return code
    sets = load_sets(root)
    if not sets:
        print("Brak lokalnych schematów (.cache/schemas/): kontrola pominięta. Rozpakuj je poleceniem `extract` (docs/KNOWLEDGE-MODEL.md).")
        return 0
    problems, checked, skipped = check_messages(root, sets)
    lit_problems, lits = check_literals(root, sets)
    type_problems, types_checked = check_types(root, sets)
    problems += lit_problems + type_problems
    for pr in problems:
        print(f"✗ {pr}")
    print(f"Zestawy: {', '.join(sorted(sets))}; komunikatów porównanych {checked}, pominiętych (brak schematu protokołu) {skipped}; literałów sprawdzonych {lits}; types checked {types_checked}")
    print("Werdykt: OK" if not problems else f"Werdykt: BŁĘDY ({len(problems)})")
    return 1 if problems else 0


if __name__ == "__main__":
    for _stream in (sys.stdin, sys.stdout, sys.stderr):
        if _stream is not None and hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
