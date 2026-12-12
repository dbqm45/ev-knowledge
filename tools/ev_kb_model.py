#!/usr/bin/env python3
"""Dostęp do wiedzy ustrukturyzowanej z knowledge/ (procesy, akcje, komunikaty, wymagania, zmienne).

Rdzeń narzędzi MCP `ev_process`, `ev_action`, `ev_message`, `ev_requirements`, `ev_variable` oraz poleceń
`tools/ev_kb.py process|action|message|requirements|variable`. Tylko odczyt. Format plików: docs/KNOWLEDGE-MODEL.md.

Kroki, warianty i komunikaty z polem `unavailable` dostają `unavailable_details`: wpis z sources/niedostepne.yaml
(dostęp, znacznik normy płatnej, decyzja o braku zakupu, linki) oraz zbiorcze `unavailable` i `notice` na poziomie wyniku,
żeby odpowiedź podała w pierwszym zdaniu, której normy nie da się sprawdzić.
"""
from __future__ import annotations

import datetime as dt
import re
import sys
from pathlib import Path
from typing import Any

import yaml

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import ev_kb  # noqa: E402

ROOT = ev_kb.ROOT
KINDS = ("processes", "actions", "messages", "requirements", "variables", "types", "equipment", "site-configurations")
_CACHE: dict[str, tuple[tuple, dict]] = {}


def _files(root: Path, kind: str) -> list[Path]:
    base = root / "knowledge" / kind
    if not base.is_dir():
        return []
    return sorted(p for p in base.rglob("*.yaml") if not p.name.startswith("_"))


def _signature(root: Path) -> tuple:
    files = [p for k in KINDS for p in _files(root, k)]
    return (len(files), max((p.stat().st_mtime_ns for p in files), default=0))


def _jsonable(node: Any) -> Any:
    """Daty z YAML na tekst RRRR-MM-DD, żeby wynik dało się zapisać jako JSON."""
    if isinstance(node, dict):
        return {k: _jsonable(v) for k, v in node.items()}
    if isinstance(node, list):
        return [_jsonable(x) for x in node]
    if isinstance(node, (dt.date, dt.datetime)):
        return node.isoformat()
    return node


# Seam for another store of the model (the platform database, evplatform/knowledge/model.py). Unset: files.
_PROVIDER = None


def set_model_provider(fn) -> None:
    """`fn()` returns the same structure as `load_model`; None restores the files."""
    global _PROVIDER
    _PROVIDER = fn


def load_model(root: Path = ROOT) -> dict[str, dict[str, dict]]:
    """{rodzaj: {identyfikator: dane}}; identyfikatory: id pliku, `protokół/Nazwa` (komunikaty i typy danych), `temat`
    (wymagania), `Komponent.Zmienna` (zmienne). Wynik jest w pamięci podręcznej do zmiany plików (serwer długo działa)."""
    if _PROVIDER is not None:
        return _PROVIDER()
    root = Path(root).resolve()
    sig = _signature(root)
    key = str(root)
    if key in _CACHE and _CACHE[key][0] == sig:
        return _CACHE[key][1]
    model: dict[str, dict[str, dict]] = {k: {} for k in KINDS}
    for kind in KINDS:
        for p in _files(root, kind):
            data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            if not isinstance(data, dict):
                continue
            if kind in ("messages", "types"):
                ident = f"{p.parent.name}/{p.stem}"
            elif kind == "variables":
                ident = f"{p.parent.name}.{p.stem}"
            elif kind == "requirements":
                ident = str(data.get("topic") or p.stem)
            else:
                ident = str(data.get("id") or p.stem)
            model[kind][ident] = _jsonable(data)
    _CACHE[key] = (sig, model)
    return model


# ───────────────────────────── registers (sources, unavailable documents, taxonomy, skills) ─────────────────────────────
# The same seam as the model: with a provider (the platform database, MVP-1) the tools read the registers of the
# current index build; without one they read the files. `registers_from_files` is what the importer stores, so both
# backends start from the same structure (tests/test_knowledge_model.py compares them).

_REGISTERS = None


def set_registers_provider(fn) -> None:
    """`fn()` returns the structure of `registers_from_files`; None restores the files."""
    global _REGISTERS
    _REGISTERS = fn


def registers_from_files(root: Path = ROOT) -> dict[str, Any]:
    """sources: entries of sources/*.yaml in registry order; unavailable: entries of sources/niedostepne.yaml;
    taxonomy: taxonomy/taxonomy.yaml; skills: one entry per skill with its front matter, SKILL.md and references."""
    root = Path(root)
    skills = []
    for meta in ev_kb.list_skills(root):
        name = meta["skill"]
        main = ev_kb.read_skill(name, None, root)
        skills.append({"skill": name, "dir": name, "description": meta["description"], "references": meta["references"],
                       "front_matter": _jsonable(ev_kb._frontmatter(root / "skills" / name / "SKILL.md")),
                       "path": main["file"], "content": main["content"],
                       "files": {ref: ev_kb.read_skill(name, ref, root)["content"] for ref in meta["references"]}})
    tax = yaml.safe_load((root / "taxonomy" / "taxonomy.yaml").read_text(encoding="utf-8")) or {}
    return {"sources": list(ev_kb.load_sources(root).values()), "unavailable": _jsonable(ev_kb.load_unavailable(root)),
            "taxonomy": _jsonable(tax), "skills": skills}


def using_registers_provider() -> bool:
    return _REGISTERS is not None


def registered_sources(root: Path = ROOT) -> dict[str, ev_kb.Source]:
    if _REGISTERS is None:
        return ev_kb.load_sources(root)
    return {s.id: s for s in _REGISTERS()["sources"]}


def unavailable_entries(root: Path = ROOT) -> list[dict]:
    return ev_kb.load_unavailable(root) if _REGISTERS is None else _REGISTERS()["unavailable"]


def unavailable_matches(text: str, root: Path = ROOT) -> list[dict]:
    return ev_kb.unavailable_matches(text, root, None if _REGISTERS is None else _REGISTERS()["unavailable"])


def cmd_route(task: str, limit: int, root: Path = ROOT) -> dict:
    """Skills and taxonomy subdomains for a task (ev_route)."""
    if _REGISTERS is None:
        return ev_kb.cmd_route(task, limit, root)
    reg = _REGISTERS()
    return ev_kb.route(task, limit, reg["taxonomy"], [(s["dir"], s["front_matter"]) for s in reg["skills"]])


def cmd_skill(name: str | None = None, file: str | None = None, root: Path = ROOT) -> dict:
    """ev_skill: the list of skills, SKILL.md of one skill or one file of its references/ (the rules of ev_kb.read_skill)."""
    if _REGISTERS is None:
        return {"skills": ev_kb.list_skills(root)} if not name else ev_kb.read_skill(name, file, root)
    skills = {s["skill"]: s for s in _REGISTERS()["skills"]}            # messages as in ev_kb.read_skill (stage E2)
    if not name:
        return {"skills": [{"skill": s["skill"], "description": s["description"], "references": s["references"]}
                           for s in skills.values()]}
    if name not in skills:
        return {"error": f"nieznany skill: {name}", "skills": sorted(skills)}
    s = skills[name]
    if not file or file == "SKILL.md":
        return {"skill": name, "file": s["path"], "references": s["references"], "content": s["content"]}
    fname = Path(file).name
    if fname not in s["references"]:
        return {"error": f"brak pliku {file} w {name}/references", "references": s["references"]}
    return {"skill": name, "file": f"skills/{s['dir']}/references/{fname}", "references": s["references"],
            "content": s["files"][fname]}


# ───────────────────────────── normy niedostępne ─────────────────────────────

def _resolve_unavailable(names: list[str], root: Path) -> list[dict]:
    out = []
    for n in names:
        hits = unavailable_matches(n, root)
        out.append({"requested": n, **(hits[0] if hits else {"nazwa": n, "dostep": "nieznany"})})
    return out


def _annotate(node: Any, root: Path, collected: list[dict]) -> Any:
    """Kopia struktury z `unavailable_details` obok każdego pola `unavailable`; zbiera wpisy do `collected`."""
    if isinstance(node, dict):
        out = {k: _annotate(v, root, collected) for k, v in node.items()}
        names = node.get("unavailable")
        if isinstance(names, list) and names and all(isinstance(x, str) for x in names):
            details = _resolve_unavailable(names, root)
            out["unavailable_details"] = details
            collected.extend(details)
        return out
    if isinstance(node, list):
        return [_annotate(x, root, collected) for x in node]
    return node


def _finish(result: dict, root: Path, collected: list[dict]) -> dict:
    if collected:
        seen, uniq = set(), []
        for d in collected:
            if d.get("nazwa") not in seen:
                seen.add(d.get("nazwa"))
                uniq.append({k: v for k, v in d.items() if k != "requested"})
        result["unavailable"] = uniq
        result["notice"] = ev_kb.unavailable_notice(uniq)
    return result


def _score(query: str, *texts: str) -> int:
    terms = ev_kb.terms(query)
    return sum(ev_kb.score(terms, t) for t in texts if t)


# ───────────────────────────── procesy ─────────────────────────────

def process_summary(p: dict) -> dict:
    return {"id": p.get("id"), "title": p.get("title"), "summary": p.get("summary"), "actors": p.get("actors"),
            "variants": [{"id": v.get("id"), "title": v.get("title"), "condition": v.get("condition")}
                         for v in p.get("variants") or []]}


def cmd_process(id: str | None = None, query: str | None = None, variant: str | None = None, root: Path = ROOT) -> dict:
    model = load_model(root)["processes"]
    if id:
        p = model.get(id)
        if p is None:
            return {"error": f"nieznany proces {id!r}", "known": sorted(model)}
        collected: list[dict] = []
        result = {"process": _annotate(p, root, collected)}
        if variant:
            v = next((x for x in p.get("variants") or [] if x.get("id") == variant), None)
            if v is None:
                return {"error": f"nieznany wariant {variant!r}", "known_variants": [x.get("id") for x in p.get("variants") or []]}
            by_id = {s.get("id"): s for s in p.get("steps") or []}
            collected = []
            result = {"process": {"id": p.get("id"), "title": p.get("title"), "confidence": p.get("confidence"),
                                  "last_verified": p.get("last_verified")},
                      "variant": _annotate(v, root, collected),
                      "steps_in_order": [_annotate(by_id[s], root, collected) for s in v.get("sequence") or [] if s in by_id]}
        return _finish(result, root, collected)
    if query:
        scored = []
        for p in model.values():
            text = " ".join([str(p.get("title")), str(p.get("summary"))] +
                            [f"{s.get('name')} {s.get('description')}" for s in p.get("steps") or []] +
                            [f"{v.get('title')} {v.get('condition')}" for v in p.get("variants") or []])
            sc = _score(query, text)
            if sc:
                scored.append((sc, p))
        hits = [process_summary(p) | {"score": sc} for sc, p in sorted(scored, key=lambda x: -x[0])[:5]]
        # trafienia na poziomie kroków i wariantów (do wskazania, który wariant dotyczy pytania)
        parts = []
        for p in model.values():
            for v in p.get("variants") or []:
                sc = _score(query, f"{v.get('title')} {v.get('condition')}")
                if sc:
                    parts.append({"process": p.get("id"), "variant": v.get("id"), "title": v.get("title"), "score": sc})
            for s in p.get("steps") or []:
                sc = _score(query, f"{s.get('name')} {s.get('description')}")
                if sc:
                    parts.append({"process": p.get("id"), "step": s.get("id"), "name": s.get("name"), "score": sc})
        parts = sorted(parts, key=lambda x: -x["score"])[:8]
        return {"processes": hits, "matches": parts,
                "note": "" if hits else "Brak trafień: baza nie ma takiego procesu. Nie uzupełniaj z pamięci."}
    return {"processes": [process_summary(p) for p in model.values()]}


# ───────────────────────────── akcje ─────────────────────────────

def _match_version(variant: dict, version: str | None) -> bool:
    return not version or version.lower() in str(variant.get("version", "")).lower()


def cmd_action(name: str | None = None, protocol: str | None = None, version: str | None = None,
               category: str | None = None, root: Path = ROOT) -> dict:
    model = load_model(root)["actions"]
    if not name:
        rows = [{"id": a.get("id"), "title": a.get("title"), "category": a.get("category"), "summary": a.get("summary"),
                 "protocols": sorted({v.get("protocol") for v in a.get("variants") or []})}
                for a in model.values() if not category or a.get("category") == category]
        return {"actions": rows}
    key = name.strip().lower()
    action = model.get(name) or next((a for i, a in model.items() if i.lower() == key or str(a.get("title", "")).lower() == key), None)
    if action is None:
        scored = sorted(((_score(name, f"{a.get('id')} {a.get('title')} {a.get('summary')}"), a) for a in model.values()),
                        key=lambda x: -x[0])
        close = [a.get("id") for sc, a in scored if sc][:5]
        return {"error": f"nieznana akcja {name!r}", "similar": close, "known": sorted(model)}
    variants = [v for v in action.get("variants") or []
                if (not protocol or str(v.get("protocol", "")).lower() == protocol.lower()) and _match_version(v, version)]
    if not variants:
        return {"error": "brak wariantu o takim protokole i wersji (źródło tego wariantu nie opracowano)",
                "available": [{"protocol": v.get("protocol"), "version": v.get("version")} for v in action.get("variants") or []]}
    collected: list[dict] = []
    result = {"action": _annotate({k: v for k, v in action.items() if k != "variants"} | {"variants": variants}, root, collected)}
    return _finish(result, root, collected)


# ───────────────────────────── komunikaty ─────────────────────────────

def cmd_message(protocol: str | None = None, name: str | None = None, version: str | None = None, root: Path = ROOT) -> dict:
    model = load_model(root)["messages"]
    if not name:
        rows = [{"id": i, "protocol": m.get("protocol"), "name": m.get("name"), "role": m.get("role"), "title": m.get("title")}
                for i, m in model.items() if not protocol or str(m.get("protocol", "")).lower().startswith(protocol.lower())]
        return {"messages": rows}
    candidates = [i for i in model if i.rsplit("/", 1)[-1].lower() == name.lower() or i.lower() == name.lower()]
    if protocol:
        candidates = [i for i in candidates if i.split("/", 1)[0].lower().startswith(protocol.lower())]
    if version:
        candidates = [i for i in candidates if version.lower() in i.split("/", 1)[0].lower()]
    if not candidates:
        similar = sorted(i for i in model if name.lower() in i.lower())[:8]
        return {"error": f"nieznany komunikat {name!r}", "similar": similar}
    collected: list[dict] = []
    out = []
    for i in candidates:
        m = dict(model[i])
        exp = m.get("expected_response")
        item = {"id": i, **_annotate(m, root, collected)}
        types = field_types(m, i.split("/", 1)[0], root)
        if types:
            item["types"] = types
        if exp and exp in model:
            item["expected_response_message"] = {"id": exp, **_annotate(model[exp], root, collected)}
        out.append(item)
    return _finish({"messages": out}, root, collected)


# ───────────────────────────── wymagania ─────────────────────────────

def _errata_tags(tags: list | None) -> list[str] | None:
    """F3-12: the errata sections a requirement cites. The requirement applies as amended by them (SP-03); the database
    keeps them in knowledge.requirement_amendments."""
    out = [t for t in tags or [] if isinstance(t, str) and ev_kb.split_tag(t.strip().strip("[]"))[0] in ev_kb.ERRATA_DOCS]
    return out or None


def cmd_requirements(topic: str | None = None, artifact: str | None = None, kind: str | None = None,
                     query: str | None = None, root: Path = ROOT) -> dict:
    model = load_model(root)["requirements"]
    if not topic and not query and not artifact and not kind:
        return {"topics": [{"topic": t, "title": d.get("title"), "count": len(d.get("requirements") or [])} for t, d in model.items()]}
    rows = []
    topics = [topic] if topic else list(model)
    if topic and topic not in model:
        return {"error": f"nieznany temat {topic!r}", "known": sorted(model)}
    for t in topics:
        d = model[t]
        for r in d.get("requirements") or []:
            if artifact and artifact not in (r.get("artifacts") or []):
                continue
            if kind and r.get("kind") != kind:
                continue
            sc = _score(query, f"{r.get('text')} {r.get('check_hint', '')} {d.get('title')}") if query else 1
            if query and not sc:
                continue
            rows.append((sc, {"id": r.get("id"), "topic": t, "text": r.get("text"), "kind": r.get("kind"),
                              "artifacts": r.get("artifacts"), "check_hint": r.get("check_hint"),
                              "sources": r.get("sources"), "unavailable": r.get("unavailable"),
                              "not_specified": r.get("not_specified"), "errata": _errata_tags(r.get("sources"))}))
    rows.sort(key=lambda x: -x[0])
    reqs = [{k: v for k, v in r.items() if v is not None} for _, r in rows[:60]]
    collected: list[dict] = []
    result = {"requirements": _annotate(reqs, root, collected), "count": len(rows),
              "note": "Parafrazy wymagań z oficjalnych dokumentów, nie cytaty. Siłę wymagania opisuje `kind`: must, should, may albo undefined (źródło nie określa)."}
    if len(rows) > 60:
        result["truncated"] = True
    if not rows:
        result["note"] = "Brak wymagań dla tych kryteriów: baza tego nie obejmuje. Nie uzupełniaj z pamięci."
    return _finish(result, root, collected)


# ───────────────────────────── zmienne ─────────────────────────────

def cmd_variable(id: str | None = None, query: str | None = None, root: Path = ROOT) -> dict:
    model = load_model(root)["variables"]
    if id:
        v = model.get(id)
        if v is None:
            alias = next((i for i, d in model.items() if id in (d.get("aliases") or []) or id.split(".")[-1] in (d.get("aliases") or [])), None)
            if alias is None:
                return {"error": f"nieznana zmienna {id!r}", "known": sorted(model)}
            v, id = model[alias], alias
        collected: list[dict] = []
        return _finish({"variable": {"id": id, **_annotate(v, root, collected)}}, root, collected)
    if query:
        scored = sorted(((_score(query, f"{i} {d.get('title')} {d.get('description')} {' '.join(d.get('aliases') or [])}"), i, d)
                         for i, d in model.items()), key=lambda x: -x[0])
        return {"variables": [{"id": i, "title": d.get("title"), "datatype": d.get("datatype"), "score": sc}
                              for sc, i, d in scored if sc][:8]}
    return {"variables": [{"id": i, "title": d.get("title"), "datatype": d.get("datatype")} for i, d in model.items()]}


# ───────────────────────────── data types (G-015) ─────────────────────────────

_TYPE_NAME = re.compile(r"^\s*([A-Za-z][A-Za-z0-9]*)")


def base_type(field_type: Any) -> str | None:
    """`MeterValueType (0..*)` → `MeterValueType`; `string[0..20]` → `string`."""
    m = _TYPE_NAME.match(field_type) if isinstance(field_type, str) else None
    return m.group(1) if m else None


def field_types(node: dict, protocol: str, root: Path = ROOT) -> list[str]:
    """Ids of the described data types (`protocol/Name`) used by the `fields` of a message or a class type."""
    known = load_model(root)["types"]
    out: list[str] = []
    for f in node.get("fields") or []:
        tid = f"{protocol}/{base_type(f.get('type'))}" if isinstance(f, dict) else None
        if tid in known and tid not in out:
            out.append(tid)
    return out


def type_users(type_id: str, root: Path = ROOT) -> dict[str, list[str]]:
    """Messages and class types whose fields use the type, in the same protocol."""
    model = load_model(root)
    proto = type_id.split("/", 1)[0]
    msgs = [i for i, m in model["messages"].items() if i.split("/", 1)[0] == proto and type_id in field_types(m, proto, root)]
    types = [i for i, t in model["types"].items() if i.split("/", 1)[0] == proto and type_id in field_types(t, proto, root)]
    return {"messages": msgs, "types": types}


def cmd_type(name: str | None = None, protocol: str | None = None, query: str | None = None, root: Path = ROOT) -> dict:
    """A data type of message fields (enumeration with values or class with fields), with the messages and types using it."""
    model = load_model(root)["types"]
    rows = [(i, t) for i, t in model.items()
            if not protocol or i.split("/", 1)[0].lower() == protocol.lower() or i.split("/", 1)[0].lower().endswith(protocol.lower())]
    if name:
        hits = [(i, t) for i, t in rows if i.rsplit("/", 1)[-1].lower() == name.lower() or i.lower() == name.lower()]
        if not hits:
            similar = sorted(i for i in model if name.lower() in i.lower())[:8]
            return {"error": f"unknown data type {name!r}", "similar": similar,
                    "note": "Not described in this base: do not fill it in from memory."}
        collected: list[dict] = []
        out = []
        for i, t in hits:
            proto = i.split("/", 1)[0]
            item = {"id": i, **_annotate(t, root, collected), "used_by": type_users(i, root)}
            nested = field_types(t, proto, root)
            if nested:
                item["types"] = nested
            out.append(item)
        return _finish({"types": out}, root, collected)
    if query:
        scored = sorted(((_score(query, i, str(t.get("title")), str(t.get("description") or ""),
                                 " ".join(str(v.get("value")) for v in t.get("values") or [] if isinstance(v, dict)),
                                 " ".join(str(f.get("name")) for f in t.get("fields") or [] if isinstance(f, dict))), i, t)
                         for i, t in rows), key=lambda x: -x[0])
        return {"types": [{"id": i, "kind": t.get("kind"), "title": t.get("title"), "score": sc} for sc, i, t in scored if sc][:10]}
    return {"types": [{"id": i, "kind": t.get("kind"), "title": t.get("title")} for i, t in rows]}


# ───────────────────────────── site equipment and configurations (G-059) ─────────────────────────────

def _brief_equipment(i: str, e: dict) -> dict:
    return {"id": i, "title": e.get("title"), "ocpp_component": e.get("ocpp_component"), "category": e.get("category")}


def site_configurations_using(equipment_id: str, root: Path = ROOT) -> list[str]:
    """Ids of the site configurations that list the equipment."""
    return [i for i, c in load_model(root)["site-configurations"].items() if equipment_id in (c.get("equipment") or [])]


def cmd_equipment(id: str | None = None, query: str | None = None, category: str | None = None, root: Path = ROOT) -> dict:
    """A device or part of a charging site (OCPP Device Model component), with the site configurations that use it."""
    model = load_model(root)["equipment"]
    if id:
        e = model.get(id) or next((d for d in model.values() if str(d.get("ocpp_component", "")).lower() == id.lower()), None)
        if e is None:
            similar = sorted(i for i in model if id.lower() in i)[:8]
            return {"error": f"unknown equipment {id!r}", "similar": similar,
                    "note": "Not described in this base: do not fill it in from memory."}
        ident = str(e.get("id"))
        collected: list[dict] = []
        item = {"id": ident, **_annotate(e, root, collected), "site_configurations": site_configurations_using(ident, root)}
        return _finish({"equipment": item}, root, collected)
    rows = [(i, e) for i, e in model.items() if not category or e.get("category") == category]
    if query:
        scored = sorted(((_score(query, i, str(e.get("title")), str(e.get("ocpp_component")), str(e.get("description") or ""),
                                 " ".join(e.get("device_model_variables") or [])), i, e) for i, e in rows), key=lambda x: -x[0])
        return {"equipment": [dict(_brief_equipment(i, e), score=sc) for sc, i, e in scored if sc][:10]}
    return {"equipment": [_brief_equipment(i, e) for i, e in rows],
            "note": "Categories are an editorial grouping of this base; OCPP does not group the components."}


def cmd_site_configuration(id: str | None = None, query: str | None = None, root: Path = ROOT) -> dict:
    """A charging site configuration (topology, payment setup, several EVSEs) with its equipment and processes."""
    model = load_model(root)
    configs, equipment = model["site-configurations"], model["equipment"]
    if id:
        c = configs.get(id)
        if c is None:
            return {"error": f"unknown site configuration {id!r}", "known": sorted(configs),
                    "note": "Not described in this base: do not fill it in from memory."}
        collected: list[dict] = []
        item = {"id": id, **_annotate(c, root, collected)}
        item["equipment"] = [_brief_equipment(e, equipment[e]) if e in equipment else {"id": e} for e in c.get("equipment") or []]
        item["processes"] = [{"id": p, "title": (model["processes"].get(p) or {}).get("title")} for p in c.get("processes") or []]
        return _finish({"site_configuration": item}, root, collected)
    if query:
        scored = sorted(((_score(query, i, str(c.get("title")), str(c.get("summary") or ""),
                                 " ".join(c.get("equipment") or []), " ".join(c.get("other_elements") or [])), i, c)
                         for i, c in configs.items()), key=lambda x: -x[0])
        return {"site_configurations": [{"id": i, "title": c.get("title"), "score": sc} for sc, i, c in scored if sc][:10]}
    return {"site_configurations": [{"id": i, "title": c.get("title"), "topology": c.get("topology"),
                                     "protocols": c.get("protocols")} for i, c in configs.items()]}


# ───────────────────────────── source register tools ─────────────────────────────

ACCESS_EN = {"platna": "paid", "niezarejestrowana": "unregistered", "zablokowany": "blocked",
             "licencja_poufna": "confidential_license"}
ACCESS_PL = {v: k for k, v in ACCESS_EN.items()}
PURCHASE_EN = {"nie-planowany": "not-planned"}
MAX_PAGE = 100


def _age_days(date: str) -> int | None:
    try:
        return (dt.date.today() - dt.date.fromisoformat(str(date)[:10])).days
    except ValueError:
        return None


def _source_entry(s: ev_kb.Source, root: Path, full: bool = False) -> dict:
    entry = {"id": s.id, "title": s.title, "package": s.package or None, "registry": s.registry, "date": s.date or None,
             "age_days": _age_days(s.date), "delivery": s.delivery or "fetched",
             "text_indexed": (ev_kb.docs_dir(None, root) / f"{s.id}.txt").is_file()}
    if full:
        entry.update({"url": s.url or None, "sha256": s.sha256 or None, "hash_kind": s.sha_kind or None,
                      "licence": s.licence or None, "file": s.file or None, "note": s.note[:600] or None})
    return entry


def cmd_sources(source: str | None = None, registry: str | None = None, query: str | None = None,
                limit: int = 50, offset: int = 0, root: Path = ROOT) -> dict:
    """Registered sources. No arguments: a summary per registry file. `source`: one source with its package members.
    `registry` or `query`: a page of matching sources. Content of the documents is never returned (decision D-03)."""
    sources = registered_sources(root)
    if source:
        s = sources.get(source)
        if s is None:
            import difflib
            return {"error": f"unknown source {source!r}", "similar": difflib.get_close_matches(source, list(sources), 5, 0.5)}
        members = [x.id for x in sources.values() if s.package and x.package == s.package and x.id != s.id]
        return {"source": _source_entry(s, root, full=True), "package_members": members}
    pool = list(sources.values())
    if registry:
        pool = [s for s in pool if s.registry == registry or s.registry == f"{registry}.yaml"]
    if query:
        q = query.lower()
        pool = [s for s in pool if q in f"{s.id} {s.title} {s.package} {s.file}".lower()]
    if registry or query:
        limit, offset = max(1, min(int(limit), MAX_PAGE)), max(0, int(offset))
        page = pool[offset:offset + limit]
        res: dict[str, Any] = {"total": len(pool), "offset": offset, "limit": limit,
                               "sources": [_source_entry(s, root) for s in page]}
        if offset + limit < len(pool):
            res["next_offset"] = offset + limit
        return res
    groups: dict[str, list[ev_kb.Source]] = {}
    for s in pool:
        groups.setdefault(s.registry, []).append(s)
    registries = []
    for name, items in sorted(groups.items()):
        dates = sorted(d for d in (str(x.date)[:10] for x in items) if d)
        registries.append({"registry": name, "documents": len(items), "oldest": dates[0] if dates else None,
                           "newest": dates[-1] if dates else None,
                           "delivered_manually": sum(1 for x in items if x.delivery == "manual")})
    return {"total": len(pool), "registries": registries,
            "unavailable_documents": len(unavailable_entries(root)),
            "note": "Use `registry` or `query` for a list and `source` for one document."}


def cmd_unavailable(query: str | None = None, access: str | None = None, root: Path = ROOT) -> dict:
    """Register of standards and documents this base does not have (paid, not yet registered, blocked host,
    confidential licence). Entries have no id and cannot be cited."""
    entries = unavailable_entries(root)
    if access:
        pl = ACCESS_PL.get(access, access)
        if pl not in ACCESS_EN:
            return {"error": f"unknown access value {access!r}", "valid": sorted(ACCESS_PL)}
        entries = [e for e in entries if e["dostep"] == pl]
    if query:
        q = query.lower()
        by_key = {e["nazwa"] for e in entries if any(re.search(r"(?<![\w.])" + re.escape(k) + r"(?![\w])", q) for k in e["keys"])}
        entries = [e for e in entries if e["nazwa"] in by_key or q in f"{e['nazwa']} {e['temat']} {e['uwaga']}".lower()]
    out = [{"name": e["nazwa"], "access": ACCESS_EN.get(e["dostep"], e["dostep"]), "topic": e["temat"] or None,
            "note": e["uwaga"] or None, "purchase": PURCHASE_EN.get(e["zakup"], e["zakup"]) or None,
            "publishers": e["wydawcy"], "links": e["linki"], "referenced_by": e["przywolana_przez"],
            "referenced_in_skills": e["przywolana_w"]} for e in entries]
    res: dict[str, Any] = {"count": len(out), "entries": out}
    if any(e["purchase"] == "not-planned" for e in out):
        res["decision"] = "No purchase of paid standards is planned (owner decision, 2026-12-03); a purchase needs separate approval."
    if not out:
        res["note"] = "No matching entry. This does not mean the standard is available: check ev_sources."
    return res
