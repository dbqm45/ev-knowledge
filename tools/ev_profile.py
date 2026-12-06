#!/usr/bin/env python3
"""Profil implementacji projektu i porównanie z wymaganiami z bazy (`ev_compare`).

Profil to plik YAML w repozytorium konsumenta (domyślnie `.ev-intelligence/profile.yaml`): które tematy wymagań system
deklaruje, które wymagania spełnia (z odniesieniem do kodu), jakie ma znane odstępstwa. Narzędzie zestawia go z
`knowledge/requirements/` i zwraca macierz wymaganie × status.

POUFNOŚĆ: profil opisuje cudzy system, więc jest czytany wyłącznie lokalnie (serwer MCP w trybie stdio, katalog projektu).
Serwer HTTP nie udostępnia `ev_compare`, a plik spoza katalogu projektu jest odrzucany. Format: docs/KNOWLEDGE-MODEL.md
(sekcja „Profil implementacji”) i integrations/claude-code/profile.example.yaml.

  python3 tools/ev_profile.py [--profile PLIK] [--topic temat ...] [--root KATALOG_WIEDZY]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import yaml

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import ev_kb  # noqa: E402
import ev_kb_model  # noqa: E402

ROOT = ev_kb.ROOT
DEFAULT_PROFILE = Path(".ev-intelligence") / "profile.yaml"
STATUSES = ("implemented", "declared", "not-compliant", "unknown")
TOP_KEYS = {"profile_version", "system", "protocols", "topics", "requirements", "deviations"}
MAX_BYTES = 200_000
MAX_ROWS = 300
MAX_TEXT = 500


def project_dir() -> Path:
    return Path(os.environ.get("EV_KB_PROJECT") or Path.cwd()).resolve()


def resolve_profile(path: str | None, base: Path | None = None) -> tuple[Path | None, str | None]:
    """Ścieżka profilu: domyślnie `.ev-intelligence/profile.yaml`; musi leżeć w katalogu projektu."""
    base = (base or project_dir()).resolve()
    p = (base / (path or DEFAULT_PROFILE)).resolve()
    try:
        p.relative_to(base)
    except ValueError:
        return None, "profil musi leżeć w katalogu projektu (odrzucono ścieżkę spoza niego)"
    if p.suffix not in (".yaml", ".yml"):
        return None, "profil musi być plikiem .yaml albo .yml"
    if not p.is_file():
        return None, f"brak pliku profilu {p.relative_to(base).as_posix()} (szablon: integrations/claude-code/profile.example.yaml)"
    if p.stat().st_size > MAX_BYTES:
        return None, "plik profilu jest za duży"
    return p, None


def _text(v, where: str, errors: list[str]) -> str | None:
    if v is None:
        return None
    if not isinstance(v, (str, int, float)) or len(str(v)) > MAX_TEXT:
        errors.append(f"{where}: oczekiwano krótkiego tekstu (do {MAX_TEXT} znaków)")
        return None
    return str(v)


def validate_profile(data, model_reqs: dict) -> tuple[dict, list[str]]:
    """Normalizuje profil; zwraca (profil, błędy). Nieznane klucze, statusy i identyfikatory są błędami."""
    errors: list[str] = []
    if not isinstance(data, dict):
        return {}, ["profil musi być mapą YAML"]
    for k in data:
        if k not in TOP_KEYS:
            errors.append(f"nieznany klucz `{k}` (dozwolone: {', '.join(sorted(TOP_KEYS))})")
    if data.get("profile_version") != 1:
        errors.append("profile_version musi mieć wartość 1")
    ids = {r["id"]: t for t, d in model_reqs.items() for r in d.get("requirements") or []}
    out: dict = {"system": data.get("system") if isinstance(data.get("system"), dict) else {},
                 "protocols": data.get("protocols") or [], "topics": {}, "requirements": {}, "deviations": []}
    topics = data.get("topics") or {}
    if not isinstance(topics, dict):
        errors.append("topics: oczekiwano mapy temat → status")
        topics = {}
    for t, st in topics.items():
        if t not in model_reqs:
            errors.append(f"topics.{t}: nieznany temat (lista: ev_requirements bez argumentów)")
        elif st not in STATUSES:
            errors.append(f"topics.{t}: status {st!r} spoza {STATUSES}")
        else:
            out["topics"][t] = st
    reqs = data.get("requirements") or {}
    if not isinstance(reqs, dict):
        errors.append("requirements: oczekiwano mapy id → wpis")
        reqs = {}
    for rid, e in reqs.items():
        w = f"requirements.{rid}"
        if rid not in ids:
            errors.append(f"{w}: nieznane wymaganie")
            continue
        e = {"status": e} if isinstance(e, str) else e
        if not isinstance(e, dict) or e.get("status") not in STATUSES:
            errors.append(f"{w}: wymagany status z {STATUSES}")
            continue
        ev = e.get("evidence") or []
        if not isinstance(ev, list) or len(ev) > 20 or not all(isinstance(x, str) and len(x) <= MAX_TEXT for x in ev):
            errors.append(f"{w}.evidence: lista do 20 tekstów (np. plik:linia)")
            ev = []
        out["requirements"][rid] = {"status": e["status"], "evidence": ev, "note": _text(e.get("note"), w + ".note", errors)}
    devs = data.get("deviations") or []
    if not isinstance(devs, list):
        errors.append("deviations: oczekiwano listy")
        devs = []
    for i, d in enumerate(devs, 1):
        w = f"deviations[{i}]"
        if not isinstance(d, dict) or d.get("requirement") not in ids:
            errors.append(f"{w}: pole `requirement` musi wskazywać znane wymaganie")
            continue
        out["deviations"].append({"requirement": d["requirement"], "reason": _text(d.get("reason"), w + ".reason", errors),
                                  "ticket": _text(d.get("ticket"), w + ".ticket", errors)})
    return out, errors


def compare(profile: dict, root: Path = ROOT, topics: list[str] | None = None) -> dict:
    model = ev_kb_model.load_model(root)["requirements"]
    dev = {d["requirement"]: d for d in profile["deviations"]}
    covered = set(profile["topics"]) | {model_t for rid in list(profile["requirements"]) + list(dev)
                                        for model_t, d in model.items() if any(r["id"] == rid for r in d.get("requirements") or [])}
    selected = [t for t in (topics or sorted(covered) or list(model)) if t in model]
    rows, warnings = [], []
    for t in selected:
        for r in model[t].get("requirements") or []:
            rid = r["id"]
            entry = profile["requirements"].get(rid)
            if rid in dev:
                status, ev, note = "not-compliant", (entry or {}).get("evidence", []), dev[rid].get("reason")
            elif entry:
                status, ev, note = entry["status"], entry["evidence"], entry.get("note")
            else:
                status, ev, note = profile["topics"].get(t, "unknown"), [], None
            if status == "implemented" and not ev:
                warnings.append(f"{rid}: status implemented bez evidence (odniesienia do kodu)")
            rows.append({"id": rid, "topic": t, "kind": r.get("kind"), "text": r.get("text"), "status": status,
                         "evidence": ev, "note": note, "ticket": dev.get(rid, {}).get("ticket"), "sources": r.get("sources"),
                         "unavailable": r.get("unavailable")})
    matrix: dict[str, dict[str, int]] = {}
    for r in rows:
        matrix.setdefault(str(r["kind"]), {s: 0 for s in STATUSES})[r["status"]] += 1
    attention = [r["id"] for r in rows if r["kind"] == "must" and r["status"] in ("not-compliant", "unknown", "declared")]
    collected: list[dict] = []
    shown = [{k: v for k, v in r.items() if v not in (None, [])} for r in rows[:MAX_ROWS]]
    result = {"system": profile["system"], "protocols": profile["protocols"], "topics": selected, "count": len(rows),
              "matrix": matrix, "attention_must": attention, "warnings": warnings,
              "rows": ev_kb_model._annotate(shown, root, collected),
              "note": ("Macierz: wymaganie × status z profilu (implemented, declared, not-compliant, unknown). `unknown` oznacza brak "
                       "wpisu w profilu, a nie niezgodność. Wymagania mają siłę `kind`; brak `should` to najwyżej zalecenie. "
                       "Profil jest poufny: nie przekazuj go do narzędzi zdalnych.")}
    if len(rows) > MAX_ROWS:
        result["truncated"] = True
    return ev_kb_model._finish(result, root, collected)


def cmd_compare(profile_path: str | None = None, topics: list[str] | None = None, root: Path = ROOT,
                base: Path | None = None) -> dict:
    path, err = resolve_profile(profile_path, base)
    if err:
        return {"error": err}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        return {"error": f"nie da się odczytać profilu: {str(exc)[:200]}"}
    profile, errors = validate_profile(data, ev_kb_model.load_model(root)["requirements"])
    if errors:
        return {"error": "profil jest niepoprawny", "problems": errors[:50]}
    return compare(profile, root, topics)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--profile")
    ap.add_argument("--topic", action="append")
    ap.add_argument("--root", default=str(ROOT))
    a = ap.parse_args(argv)
    res = cmd_compare(a.profile, a.topic, Path(a.root))
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 1 if "error" in res else 0


if __name__ == "__main__":
    for _stream in (sys.stdin, sys.stdout, sys.stderr):
        if _stream is not None and hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())