#!/usr/bin/env python3
"""Eksport procesów z knowledge/processes/ do Structurizr DSL (widoki dynamiczne: jeden na wariant procesu).

Plik `.dsl` otwierasz w Structurizr (Lite, on-premises albo playground), żeby zobaczyć przepływ jako diagram z
numerowanymi krokami. Eksport niczego nie wysyła: powstaje tekst, który wklejasz do narzędzia w swojej organizacji.
Składnia wg https://docs.structurizr.com/dsl/language (widok `dynamic`, krok `N: a -> b "opis"`, `autoLayout`,
style relacji). Krok musi odwoływać się do istniejącej relacji, więc dla każdej pary uczestników model ma jedną relację.

Czego DSL nie niesie: znaczników źródeł (są w komentarzach przy krokach), granic komunikacji i norm niedostępnych
(opis kroku dostaje dopisek UNAVAILABLE). Kroki bez dwóch różnych uczestników (wewnątrz stacji, wewnątrz systemu) nie są
strzałkami: trafiają do komentarza. Pełny widok z źródłami jest w przeglądarce wiedzy.

  python3 tools/export_structurizr.py [--process ID] [--out KATALOG]     # domyślnie site/structurizr/
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

PERSONS = {"driver"}


def ident(text: str) -> str:
    """Identyfikator DSL: litery, cyfry i podkreślenie, zaczyna się od litery."""
    s = re.sub(r"[^A-Za-z0-9_]", "_", text)
    return s if s[:1].isalpha() else "x_" + s


def q(text: object) -> str:
    """Tekst w cudzysłowie DSL: bez cudzysłowów, odwrotnych ukośników i łamania wierszy (źródło: parafrazy z bazy)."""
    s = re.sub(r"\s+", " ", str(text or "")).replace("\\", "/").replace('"', "'").strip()
    return f'"{s}"'


def process_to_dsl(pid: str, p: dict, names: dict[str, str]) -> str:
    steps = {s["id"]: s for s in p.get("steps") or []}
    actors = [a for a in p.get("actors") or [] if a]
    used_pairs: dict[tuple[str, str], str] = {}
    for s in steps.values():
        a, b = s.get("from"), s.get("to")
        if a and b and a != b and a in actors and b in actors:
            used_pairs.setdefault((a, b), s.get("boundary") or "")
    out = [f"// Eksport procesu {pid} z EV Intelligence (knowledge/processes/{pid}.yaml).",
           "// Źródła przy krokach są w komentarzach; pełny widok: przeglądarka wiedzy.",
           f"workspace {q(p.get('title') or pid)} {q(p.get('summary') or '')} {{", "    model {"]
    for a in actors:
        kind = "person" if a in PERSONS else "softwareSystem"
        out.append(f"        {ident(a)} = {kind} {q(names.get(a, a))}")
    for (a, b), _ in used_pairs.items():
        out.append(f"        {ident(a)} -> {ident(b)} {q('komunikacja')}")
    out += ["    }", "    views {"]
    for v in p.get("variants") or []:
        key = ident(f"{pid}_{v['id']}")
        out += [f"        dynamic * {key} {q(v.get('condition') or v.get('title') or v['id'])} {{",
                f"            title {q((p.get('title') or pid) + ': ' + str(v.get('title') or v['id']))}",
                "            autoLayout lr"]
        n = 0
        for sid in v.get("sequence") or []:
            s = steps.get(sid)
            if not s:
                continue
            tags = " ".join(str(t) for t in s.get("sources") or [])
            msgs = ", ".join(m.partition("/")[2] for m in (s.get("messages") or [])[:3])
            text = str(s.get("name") or sid) + (f" ({msgs})" if msgs else "")
            if s.get("unavailable"):
                text += " [UNAVAILABLE: " + ", ".join(s["unavailable"]) + "]"
            a, b = s.get("from"), s.get("to")
            if a and b and a != b and (a, b) in used_pairs:
                n += 1
                out.append(f"            // {tags}" if tags else "            //")
                out.append(f"            {n}: {ident(a)} -> {ident(b)} {q(text)}")
            else:
                out.append(f"            // bez strzałki ({s.get('from') or s.get('to') or '?'}): {text} {tags}".rstrip())
        out.append("        }")
    out += ["        styles {", "            element \"Person\" {", "                shape Person", "            }", "        }",
            "    }", "}", ""]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--process")
    ap.add_argument("--out", default=str(ROOT / "site" / "structurizr"))
    a = ap.parse_args(argv)
    import ev_kb_model
    import render_site
    procs = ev_kb_model.load_model(ROOT)["processes"]
    if a.process and a.process not in procs:
        print(f"Nieznany proces {a.process!r}; znane: {', '.join(sorted(procs))}", file=sys.stderr)
        return 2
    names = {k: v[0] for k, v in render_site.ACTORS.items()}
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for pid, p in procs.items():
        if a.process and pid != a.process:
            continue
        (out / f"{pid}.dsl").write_text(process_to_dsl(pid, p, names), encoding="utf-8")
        print(f"✓ {out / (pid + '.dsl')}")
    return 0


if __name__ == "__main__":
    for _s in (sys.stdin, sys.stdout, sys.stderr):
        if _s is not None and hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())