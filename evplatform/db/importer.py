"""Imports the curated knowledge from Git into the derived index (plan task F2-10, specification 02, sections 5 and 9).

Reads `knowledge/`, `skills/`, `sources/` (also `sources/poufne/`, metadata only), `taxonomy/` and writes:
  - taxonomy.facets, taxonomy.domains, taxonomy.domain_skills          (upserted, mapping of skills replaced)
  - source.sources, source_versions, documents, unavailable_documents (upserted; no document text, D-03)
  - knowledge.index_builds with entities, entity_refs, entity_sources and the typed requirements (one build per import)

Git stays the source of truth: the import can be repeated at any time and gives the same ids and counts, which
`verify()` checks (the "no losses" gate). Only the newest builds are kept (`keep`).

    EV_DB_URL=postgresql://... python -m evplatform.db.importer [--keep 2] [--verify] [--dry-run]
"""
from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import ev_kb  # noqa: E402
import ev_kb_model  # noqa: E402
import ev_test_links  # noqa: E402

KINDS_WITH_FILES = ("processes", "actions", "messages", "requirements", "variables", "types", "equipment",
                    "site-configurations")
REGISTER_KINDS = ("source_document", "unavailable_document", "taxonomy")   # registers as records of the build (0010)
ENTITY_KIND = {"processes": "process", "actions": "action", "messages": "message", "variables": "variable",
               "types": "data_type", "equipment": "equipment", "site-configurations": "site_configuration"}
CONFIDENCE = {"official", "verified", "observed", "hypothesis"}
MAX_SEARCH_TEXT = 100_000
TAG_FIELDS = ("sources",)

AUTHORITY = ev_kb.AUTHORITY                # the mapping lives in tools/ev_kb.py (also used by ev_check)
ACCESS_EN = {"platna": "paid", "niezarejestrowana": "unregistered", "zablokowany": "blocked",
             "licencja_poufna": "confidential_license"}

# Protocol version of a requirement, taken from the document it cites first (document id prefix).
PROTOCOL_BY_DOC = ev_kb.PROTOCOL_BY_DOC     # in tools/ev_kb.py (also used by ev_trace)


# ───────────────────────────── pure functions ─────────────────────────────

def new_id() -> str:
    return str(uuid.uuid4())


def authority_of(registry: str) -> str:
    return ev_kb.authority_of(registry)


def protocol_version_of(tags: list[str]) -> tuple[str, str, str | None]:
    return ev_kb.protocol_version_of(tags)


def search_text(node: Any) -> str:
    """Text of a record for full-text search: every string except source tags, cut to a safe size."""
    parts: list[str] = []

    def walk(n: Any) -> None:
        if isinstance(n, str):
            parts.append(n)
        elif isinstance(n, dict):
            for k, v in n.items():
                if k not in TAG_FIELDS:
                    walk(v)
        elif isinstance(n, (list, tuple)):
            for v in n:
                walk(v)

    walk(node)
    return " ".join(parts)[:MAX_SEARCH_TEXT]


def strings(node: Any):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for v in node.values():
            yield from strings(v)
    elif isinstance(node, (list, tuple)):
        for v in node:
            yield from strings(v)


def to_date(value: Any) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def ident_for(kind: str, path: Path, data: dict) -> str:
    """The identifier of a file record; the same rule as ev_kb_model.load_model (a test compares them)."""
    if kind in ("messages", "types"):
        return f"{path.parent.name}/{path.stem}"
    if kind == "variables":
        return f"{path.parent.name}.{path.stem}"
    if kind == "requirements":
        return str(data.get("topic") or path.stem)
    return str(data.get("id") or path.stem)


@dataclass
class Entity:
    id: str
    kind: str
    key: str
    protocol: str | None
    version: str | None
    title: str | None
    confidence: str | None
    last_verified: dt.date | None
    body: dict
    path: str
    text: str


@dataclass
class Plan:
    root: Path
    git_commit: str
    taxonomy_version: str | None = None
    facets: list[tuple[str, str, str | None]] = field(default_factory=list)
    domains: list[dict] = field(default_factory=list)
    domain_skills: list[tuple[str, str]] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)
    unavailable: list[dict] = field(default_factory=list)
    entities: list[Entity] = field(default_factory=list)
    refs: list[tuple[str, str, str]] = field(default_factory=list)                  # from id, to id, ref type
    entity_sources: list[dict] = field(default_factory=list)
    requirements: list[dict] = field(default_factory=list)
    test_links: list[dict] = field(default_factory=list)          # requirement entity id, test_ref, evidence
    amendments: list[dict] = field(default_factory=list)          # requirement entity id, errata doc, locator (F3-12)
    doc_relations: list[tuple[str, str]] = field(default_factory=list)   # errata doc, amended doc of the same package

    def counts(self) -> dict[str, int]:
        c: dict[str, int] = {}
        for e in self.entities:
            c[e.kind] = c.get(e.kind, 0) + 1
        c.update({"facets": len(self.facets), "domains": len(self.domains), "domain_skills": len(self.domain_skills),
                  "sources": len(self.sources), "documents": sum(len(s["documents"]) for s in self.sources),
                  "unavailable": len(self.unavailable), "test_links": len(self.test_links),
                  "amendments": len(self.amendments)})
        return c

    def keys(self) -> dict[str, set[str]]:
        out: dict[str, set[str]] = {}
        for e in self.entities:
            out.setdefault(e.kind, set()).add(e.key)
        return out


def git_commit_of(root: Path) -> str:
    try:
        return subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True,
                                       stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _plan_taxonomy(plan: Plan) -> None:
    data = yaml.safe_load((plan.root / "taxonomy" / "taxonomy.yaml").read_text(encoding="utf-8")) or {}
    plan.taxonomy_version = str((data.get("taxonomy") or {}).get("version") or "") or None
    for facet, spec in (data.get("facets") or {}).items():
        for value in (spec or {}).get("values") or []:
            plan.facets.append((facet, str(value), None))
    for d in data.get("domains") or []:
        plan.domains.append({"key": d["id"], "parent": None, "name": d.get("name_en") or d["name"], "level": 1,
                             "slug": d.get("key"), "priority": d.get("priority")})
        for s in d.get("skills") or []:
            plan.domain_skills.append((d["id"], s))
        for sub in d.get("subdomains") or []:
            plan.domains.append({"key": sub["id"], "parent": d["id"], "name": sub.get("name_en") or sub["name"],
                                 "level": 2, "slug": sub.get("key"), "priority": sub.get("priority")})
            for s in sub.get("skills") or []:
                plan.domain_skills.append((sub["id"], s))


def _plan_sources(plan: Plan) -> None:
    sources = ev_kb.load_sources(plan.root)
    groups: dict[str, list[ev_kb.Source]] = {}
    for s in sources.values():
        groups.setdefault(s.package or s.id, []).append(s)
    for key, members in sorted(groups.items()):
        first = members[0]
        shas = sorted(m.sha256 for m in members if m.sha256)
        if len(members) == 1 and first.sha256 and not first.package:
            kind, chash = "bytes", first.sha256
        elif shas:
            kind, chash = "normalized", sha256_text("\n".join(shas))
        else:
            kind, chash = "normalized", sha256_text(json.dumps([m.id for m in members], sort_keys=True))
        plan.sources.append({
            "key": key, "registry": first.registry, "name": first.title or key, "type": "package" if first.package else "document",
            "url": first.url or None, "authority": authority_of(first.registry), "license": first.licence or "unspecified",
            "classification": "public", "storage_mode": "locator_only", "delivery": "manual" if any(m.delivery == "manual" for m in members) else "fetched",
            "version_label": first.date or None, "fetched_at": to_date(first.date), "hash_kind": kind, "content_hash": chash,
            "enabled": not all(m.superseded_by for m in members),     # a superseded snapshot is not synced
            "documents": [{"key": m.id, "title": m.title or m.id, "type": "package-member" if m.package else "document",
                           "url": m.url or None} for m in members]})
    # confidential sources: metadata only, never text
    for path in sorted((plan.root / "sources" / "poufne").glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        docs = data.get("documents") or []
        chash = sha256_text("\n".join(sorted(str(d.get("sha256", "")) for d in docs)))
        plan.sources.append({
            "key": str(data.get("source") or path.stem), "registry": f"poufne/{path.name}", "name": str(data.get("source") or path.stem),
            "type": "confidential", "url": data.get("access_url"), "authority": "partner", "license": str(data.get("licence") or "confidential"),
            "classification": "confidential", "storage_mode": "metadata_only", "delivery": "fetched", "version_label": None,
            "fetched_at": to_date(data.get("retrieved")), "hash_kind": "normalized", "content_hash": chash, "enabled": True,
            "documents": [{"key": str(d["id"]), "title": str(d.get("title") or d["id"]), "type": "confidential", "url": d.get("url")} for d in docs]})
    for e in ev_kb.load_unavailable(plan.root):
        plan.unavailable.append({"title": e["nazwa"], "access": ACCESS_EN.get(e["dostep"], e["dostep"]), "topic": e["temat"] or None,
                                 "referenced_by": e["przywolana_przez"], "referenced_in": e["przywolana_w"],
                                 "links": e["linki"] + [dict(p, kind="publisher") for p in e["wydawcy"]],
                                 "purchase": {"nie-planowany": "not-planned"}.get(e["zakup"], e["zakup"] or "not-planned")})


def _plan_entities(plan: Plan) -> None:
    root = plan.root
    sources = ev_kb.load_sources(root)
    for kind in KINDS_WITH_FILES:
        for path in ev_kb_model._files(root, kind):
            data = ev_kb_model._jsonable(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
            rel = path.relative_to(root).as_posix()
            if kind == "requirements":
                for pos, r in enumerate(data.get("requirements") or []):
                    body = dict(r, topic=data.get("topic") or path.stem, topic_title=data.get("title"), position=pos)
                    plan.entities.append(Entity(new_id(), "requirement", str(r["id"]), None, None, str(r["id"]),
                                                data.get("confidence") if data.get("confidence") in CONFIDENCE else None,
                                                to_date(data.get("last_verified")), body, rel, search_text(body)))
                continue
            key = ident_for(kind, path, data)
            plan.entities.append(Entity(new_id(), ENTITY_KIND[kind], key, data.get("protocol"), data.get("version"),
                                        data.get("title") or data.get("name") or key,
                                        data.get("confidence") if data.get("confidence") in CONFIDENCE else None,
                                        to_date(data.get("last_verified")), data, rel, search_text(data)))
    registers = ev_kb_model.registers_from_files(root)
    for pos, s in enumerate(registers["skills"]):
        name = s["skill"]
        body = {"name": name, "description": s["description"], "references": s["references"], "content": s["content"],
                "dir": s["dir"], "front_matter": s["front_matter"], "position": pos}
        plan.entities.append(Entity(new_id(), "skill", name, None, None, name, None, None, body, s["path"],
                                    search_text({k: body[k] for k in ("name", "description", "references", "content")})))
        for ref in s["references"]:
            rb = {"skill": name, "file": ref, "content": s["files"][ref]}
            plan.entities.append(Entity(new_id(), "skill_reference", f"{name}/{ref}", None, None, ref, None, None, rb,
                                        f"skills/{s['dir']}/references/{ref}", search_text(rb)))
    _plan_test_cases(plan)
    content_entities = list(plan.entities)
    # registers: not searchable, no source links (they describe the sources, they do not cite them)
    for pos, src in enumerate(registers["sources"]):
        plan.entities.append(Entity(new_id(), "source_document", src.id, None, None, src.title or src.id, None,
                                    to_date(src.date), dict(dataclasses.asdict(src), position=pos),
                                    f"sources/{src.registry}", ""))
    for pos, u in enumerate(registers["unavailable"]):
        plan.entities.append(Entity(new_id(), "unavailable_document", u["nazwa"], None, None, u["nazwa"], None, None,
                                    dict(u, position=pos), "sources/niedostepne.yaml", ""))
    plan.entities.append(Entity(new_id(), "taxonomy", "taxonomy", None, None, "taxonomy", None, None, registers["taxonomy"],
                                "taxonomy/taxonomy.yaml", ""))
    by_key = {(e.kind, e.key): e for e in content_entities}
    unav_titles = {u["title"] for u in plan.unavailable}
    for e in content_entities:
        for ref_kind, field_name in (("message", "messages"), ("variable", "variables")):
            targets: list[str] = []
            for node in _nodes_with(e.body, field_name):
                targets += [x for x in node if isinstance(x, str)]
            if e.kind == "message" and ref_kind == "message" and isinstance(e.body.get("expected_response"), str):
                targets.append(e.body["expected_response"])
            for t in dict.fromkeys(targets):
                other = by_key.get((ref_kind, t))
                if other and other.id != e.id:
                    plan.refs.append((e.id, other.id, ref_kind))
        if e.kind in ("message", "data_type") and e.protocol:       # field types → described data types (G-015)
            linked: set[str] = set()
            for f in e.body.get("fields") or []:
                name = ev_kb_model.base_type(f.get("type")) if isinstance(f, dict) else None
                other = by_key.get(("data_type", f"{e.protocol}/{name}"))
                if other and other.id != e.id and other.id not in linked:
                    linked.add(other.id)
                    plan.refs.append((e.id, other.id, "data_type"))
        if e.kind == "site_configuration":                            # site → equipment and processes (G-059)
            for ref_kind, field_name in (("equipment", "equipment"), ("process", "processes")):
                for t in dict.fromkeys(x for x in e.body.get(field_name) or [] if isinstance(x, str)):
                    other = by_key.get((ref_kind, t))
                    if other:
                        plan.refs.append((e.id, other.id, ref_kind))
        seen: set[str] = set()
        for text in strings(e.body):
            if "[" not in text:
                continue
            for _line, tag in ev_kb.extract_tags(text, sources):
                if tag in seen:
                    continue
                seen.add(tag)
                doc, loc = ev_kb.split_tag(tag)
                plan.entity_sources.append({"entity": e.id, "doc": doc, "locator": loc or None, "tag": tag, "unavailable": None})
        for names in _unavailable_lists(e.body):
            for name in names:
                for hit in ev_kb.unavailable_matches(name, root)[:1]:
                    title = hit["nazwa"]
                    tag = f"unavailable:{title}"
                    if title in unav_titles and tag not in seen:
                        seen.add(tag)
                        plan.entity_sources.append({"entity": e.id, "doc": "UNAVAILABLE", "locator": None, "tag": tag, "unavailable": title})
        if e.kind == "requirement":
            tags = [t for t in (e.body.get("sources") or []) if isinstance(t, str)]
            proto, version, edition = protocol_version_of(tags)
            plan.requirements.append({
                "entity": e.id, "topic": e.body.get("topic"), "key": e.key, "protocol": proto, "version": version, "edition": edition,
                "paraphrase": e.body.get("text") or "", "kind": e.body.get("kind") or "undefined",
                "artifacts": [a for a in e.body.get("artifacts") or [] if a in ("code", "story", "design")],
                "check_hint": e.body.get("check_hint"), "status": "verified" if e.confidence == "verified" else "candidate"})
            _plan_amendments(plan, e.id, tags, sources)


def _plan_amendments(plan: Plan, entity_id: str, tags: list[str], sources: dict) -> None:
    """F3-12, SP-03: a requirement that cites an errata sheet is amended by the cited errata section. The errata sheet
    amends the other documents the requirement cites from the same package. Only tags already in the file are used;
    the kind of change (adds, changes, withdraws) is left for a person to classify."""
    cited = [ev_kb.split_tag(str(t).strip().strip("[]")) for t in tags]
    for doc, locator in cited:
        if doc not in ev_kb.ERRATA_DOCS or not locator:
            continue
        plan.amendments.append({"entity": entity_id, "doc": doc, "locator": locator})
        package = getattr(sources.get(doc), "package", "")
        for other, _ in cited:
            src = sources.get(other)
            if other not in ev_kb.ERRATA_DOCS and src is not None and package and src.package == package:
                if (doc, other) not in plan.doc_relations:
                    plan.doc_relations.append((doc, other))


def _plan_test_cases(plan: Plan) -> None:
    """OCA test cases (G-021): one record per test case, not searchable (ev_tests reads them), with the source tags of
    the index file and its errata tags; and the inferred links from the requirements that share a requirement id with a test case."""
    for proto, data in ev_test_links.load_tests(plan.root).items():
        rel = f"knowledge/tests/{proto}.yaml"
        cases = data.get("test_cases") or []
        index = {k: v for k, v in data.items() if k != "test_cases"}     # the file-level fields (mapping gap 4)
        plan.entities.append(Entity(new_id(), "test_index", proto, proto, None, data.get("title") or proto,
                                    data.get("confidence") if data.get("confidence") in CONFIDENCE else None,
                                    to_date(data.get("last_verified")), dict(index, test_cases=len(cases)), rel, ""))
        for pos, c in enumerate(cases):
            body = dict(c, sources=list(data.get("sources") or []), position=pos)     # the tags of the file, no new ones
            plan.entities.append(Entity(new_id(), "test_case", c["id"], proto, None, c.get("name") or c["id"],
                                        data.get("confidence") if data.get("confidence") in CONFIDENCE else None,
                                        to_date(data.get("last_verified")), body, rel, ""))
    res = ev_test_links.cmd_requirement_tests(root=plan.root)
    req_entity = {e.key: e.id for e in plan.entities if e.kind == "requirement"}
    for row in res.get("matrix") or []:
        for c in row.get("test_cases") or []:
            plan.test_links.append({"entity": req_entity[row["requirement"]], "test_ref": f"oca:ocpp-2.0.1:{c['id']}",
                                    "evidence": {"basis": "shared requirement id", "requirement_ids": c["via"],
                                                 "test_case": c["id"], "source": f"[201-P6 {c['id']}]"}})


def _nodes_with(node: Any, field_name: str):
    if isinstance(node, dict):
        for k, v in node.items():
            if k == field_name and isinstance(v, list):
                yield v
            else:
                yield from _nodes_with(v, field_name)
    elif isinstance(node, (list, tuple)):
        for v in node:
            yield from _nodes_with(v, field_name)


def _unavailable_lists(node: Any):
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "unavailable" and isinstance(v, list) and all(isinstance(x, str) for x in v):
                yield v
            else:
                yield from _unavailable_lists(v)
    elif isinstance(node, (list, tuple)):
        for v in node:
            yield from _unavailable_lists(v)


def build_plan(root: Path = ROOT) -> Plan:
    plan = Plan(Path(root).resolve(), git_commit_of(Path(root)))
    _plan_taxonomy(plan)
    _plan_sources(plan)
    _plan_entities(plan)
    return plan


# ───────────────────────────── database ─────────────────────────────

def apply(conn, plan: Plan) -> dict[str, int]:
    """Writes the plan in one transaction; returns the counts stored in the new build."""
    from psycopg.types.json import Jsonb

    with conn.transaction():
        for facet, value, name in plan.facets:
            conn.execute("INSERT INTO taxonomy.facets (facet, value, name) VALUES (%s, %s, %s) "
                         "ON CONFLICT (facet, value) DO UPDATE SET name = EXCLUDED.name", (facet, value, name))
        for d in sorted(plan.domains, key=lambda x: x["level"]):
            conn.execute("INSERT INTO taxonomy.domains (key, parent_key, name, level, slug, priority) VALUES (%s, %s, %s, %s, %s, %s) "
                         "ON CONFLICT (key) DO UPDATE SET parent_key = EXCLUDED.parent_key, name = EXCLUDED.name, "
                         "level = EXCLUDED.level, slug = EXCLUDED.slug, priority = EXCLUDED.priority",
                         (d["key"], d["parent"], d["name"], d["level"], d["slug"], d["priority"]))
        conn.execute("DELETE FROM taxonomy.domain_skills")
        for key, skill in dict.fromkeys(plan.domain_skills):
            conn.execute("INSERT INTO taxonomy.domain_skills (domain_key, skill_name) VALUES (%s, %s)", (key, skill))

        for s in plan.sources:
            sid = conn.execute(
                "INSERT INTO source.sources (id, source_key, registry_file, name, source_type, canonical_url, authority_level, "
                "license_policy, storage_mode, classification, delivery, update_frequency, enabled) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'unspecified', %s) "
                "ON CONFLICT (source_key) DO UPDATE SET registry_file = EXCLUDED.registry_file, name = EXCLUDED.name, "
                "source_type = EXCLUDED.source_type, canonical_url = EXCLUDED.canonical_url, authority_level = EXCLUDED.authority_level, "
                "license_policy = EXCLUDED.license_policy, storage_mode = EXCLUDED.storage_mode, "
                "classification = EXCLUDED.classification, delivery = EXCLUDED.delivery, enabled = EXCLUDED.enabled RETURNING id",
                (new_id(), s["key"], s["registry"], s["name"], s["type"], s["url"], s["authority"], s["license"],
                 s["storage_mode"], s["classification"], s["delivery"], s["enabled"])).fetchone()[0]
            fetched = dt.datetime.combine(s["fetched_at"] or dt.date.today(), dt.time.min, tzinfo=dt.timezone.utc)
            vid = conn.execute(
                "INSERT INTO source.source_versions (id, source_id, version_label, fetched_at, hash_kind, content_hash, status) "
                "VALUES (%s, %s, %s, %s, %s, %s, 'current') "
                "ON CONFLICT (source_id, hash_kind, content_hash) DO UPDATE SET version_label = EXCLUDED.version_label "
                "RETURNING id", (new_id(), sid, s["version_label"], fetched, s["hash_kind"], s["content_hash"])).fetchone()[0]
            conn.execute("UPDATE source.source_versions SET status = 'superseded' WHERE source_id = %s AND id <> %s AND status = 'current' AND parser_version IS NULL",
                         (sid, vid))
            for d in s["documents"]:
                conn.execute("INSERT INTO source.documents (id, source_version_id, doc_key, title, document_type, canonical_url) "
                             "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (source_version_id, doc_key) "
                             "DO UPDATE SET title = EXCLUDED.title, document_type = EXCLUDED.document_type, canonical_url = EXCLUDED.canonical_url",
                             (new_id(), vid, d["key"], d["title"], d["type"], d["url"]))
        unav_ids: dict[str, str] = {}
        for u in plan.unavailable:
            unav_ids[u["title"]] = conn.execute(
                "INSERT INTO source.unavailable_documents (id, title, access, topic, referenced_by, referenced_in, links, purchase_decision) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (title) DO UPDATE SET access = EXCLUDED.access, "
                "topic = EXCLUDED.topic, referenced_by = EXCLUDED.referenced_by, referenced_in = EXCLUDED.referenced_in, "
                "links = EXCLUDED.links, purchase_decision = EXCLUDED.purchase_decision RETURNING id",
                (new_id(), u["title"], u["access"], u["topic"], Jsonb(u["referenced_by"]), Jsonb(u["referenced_in"]),
                 Jsonb(u["links"]), u["purchase"])).fetchone()[0]

        conn.execute("UPDATE knowledge.index_builds SET status = 'superseded' WHERE status = 'current'")
        counts = plan.counts()
        build = new_id()
        conn.execute("INSERT INTO knowledge.index_builds (id, git_commit, taxonomy_version, counts, status) VALUES (%s, %s, %s, %s, 'building')",
                     (build, plan.git_commit, plan.taxonomy_version, Jsonb(counts)))
        for e in plan.entities:
            conn.execute("INSERT INTO knowledge.entities (id, build_id, kind, key, protocol, version, title, confidence, last_verified, "
                         "body, path, search_vector) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
                         "to_tsvector('simple', %s))",
                         (e.id, build, e.kind, e.key, e.protocol, e.version, e.title, e.confidence, e.last_verified,
                          Jsonb(e.body), e.path, e.text))
        for a, b, t in dict.fromkeys(plan.refs):
            conn.execute("INSERT INTO knowledge.entity_refs (build_id, from_entity, to_entity, ref_type) VALUES (%s, %s, %s, %s)",
                         (build, a, b, t))
        for es in plan.entity_sources:
            conn.execute("INSERT INTO knowledge.entity_sources (entity_id, doc_key, locator, tag, unavailable_id) VALUES (%s, %s, %s, %s, %s)",
                         (es["entity"], es["doc"], es["locator"], es["tag"], unav_ids.get(es["unavailable"]) if es["unavailable"] else None))
        pv_cache: dict[tuple, str] = {}
        req_ids: dict[str, Any] = {}
        for r in plan.requirements:
            pkey = (r["protocol"], r["version"], r["edition"])
            if pkey not in pv_cache:
                pid = conn.execute("INSERT INTO knowledge.protocols (id, name) VALUES (%s, %s) ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name RETURNING id",
                                   (new_id(), r["protocol"])).fetchone()[0]
                row = conn.execute("SELECT id FROM knowledge.protocol_versions WHERE protocol_id = %s AND version_label = %s "
                                   "AND edition IS NOT DISTINCT FROM %s", (pid, r["version"], r["edition"])).fetchone()
                pv_cache[pkey] = row[0] if row else conn.execute(
                    "INSERT INTO knowledge.protocol_versions (id, protocol_id, version_label, edition, status) VALUES (%s, %s, %s, %s, 'current') RETURNING id",
                    (new_id(), pid, r["version"], r["edition"])).fetchone()[0]
            req_ids[r["entity"]] = conn.execute("INSERT INTO knowledge.requirements (id, entity_id, topic, req_key, scope, protocol_version_id, paraphrase, kind, "
                         "artifacts, check_hint, status) VALUES (%s, %s, %s, %s, 'standard', %s, %s, %s, %s, %s, %s) "
                         "ON CONFLICT (protocol_version_id, req_key) WHERE scope = 'standard' DO UPDATE SET "
                         "entity_id = EXCLUDED.entity_id, topic = EXCLUDED.topic, paraphrase = EXCLUDED.paraphrase, kind = EXCLUDED.kind, "
                         "artifacts = EXCLUDED.artifacts, check_hint = EXCLUDED.check_hint, status = EXCLUDED.status RETURNING id",
                         (new_id(), r["entity"], r["topic"], r["key"], pv_cache[pkey], r["paraphrase"], r["kind"], r["artifacts"],
                          r["check_hint"], r["status"])).fetchone()[0]
        # Inferred links to OCA test cases (G-021). A link a person reviewed (confirmed, rejected) or proposed is kept as
        # it is; inferred links that the current files no longer give are removed.
        wanted = set()
        for t in plan.test_links:
            rid = req_ids[t["entity"]]
            wanted.add((rid, t["test_ref"]))
            conn.execute("INSERT INTO process.requirement_test_links (requirement_id, test_ref, link_status, evidence) "
                         "VALUES (%s, %s, 'inferred', %s) ON CONFLICT (requirement_id, test_ref) DO UPDATE SET "
                         "evidence = EXCLUDED.evidence WHERE process.requirement_test_links.link_status = 'inferred'",
                         (rid, t["test_ref"], Jsonb(t["evidence"])))
        for rid, ref in conn.execute("SELECT requirement_id, test_ref FROM process.requirement_test_links "
                                     "WHERE link_status = 'inferred' AND test_ref LIKE 'oca:%'").fetchall():
            if (rid, ref) not in wanted:
                conn.execute("DELETE FROM process.requirement_test_links WHERE requirement_id = %s AND test_ref = %s", (rid, ref))
        # Errata (F3-12): relations between the current documents and the amendments of each requirement. A row a person
        # classified (adds, changes, withdraws) is kept; unclassified rows the files no longer give are removed.
        doc_ids = dict(conn.execute(
            "SELECT DISTINCT ON (d.doc_key) d.doc_key, d.id FROM source.documents d JOIN source.source_versions v "
            "ON v.id = d.source_version_id WHERE v.status = 'current' ORDER BY d.doc_key, v.fetched_at DESC").fetchall())
        for errata, doc in plan.doc_relations:
            if errata in doc_ids and doc in doc_ids:
                conn.execute("INSERT INTO source.source_relations (from_document_id, to_document_id, relation_type) "
                             "VALUES (%s, %s, 'amends') ON CONFLICT DO NOTHING", (doc_ids[errata], doc_ids[doc]))
        wanted_am = set()
        for a in plan.amendments:
            if a["doc"] not in doc_ids:
                continue
            key = (req_ids[a["entity"]], doc_ids[a["doc"]], a["locator"])
            wanted_am.add(key)
            conn.execute("INSERT INTO knowledge.requirement_amendments (requirement_id, document_id, locator, change_type) "
                         "VALUES (%s, %s, %s, 'unclassified') ON CONFLICT DO NOTHING", key)
        for key in conn.execute("SELECT requirement_id, document_id, locator FROM knowledge.requirement_amendments "
                                "WHERE change_type = 'unclassified'").fetchall():
            if tuple(key) not in wanted_am:
                conn.execute("DELETE FROM knowledge.requirement_amendments WHERE requirement_id = %s AND document_id = %s "
                             "AND locator = %s", key)
        conn.execute("UPDATE knowledge.index_builds SET status = 'current' WHERE id = %s", (build,))
    return counts


def prune(conn, keep: int = 2) -> int:
    """Deletes superseded builds beyond the newest `keep` (not referenced by an evaluation run); returns how many."""
    old = [r[0] for r in conn.execute(
        "SELECT b.id FROM knowledge.index_builds b WHERE b.status = 'superseded' AND NOT EXISTS "
        "(SELECT 1 FROM eval.eval_runs r WHERE r.index_build_id = b.id) ORDER BY b.built_at DESC OFFSET %s", (max(0, keep - 1),)).fetchall()]
    with conn.transaction():
        for b in old:
            # a requirement that is no longer in Git keeps its row (audits may reference it) as withdrawn, without an entity
            conn.execute("UPDATE knowledge.requirements SET entity_id = NULL, status = 'withdrawn' "
                         "WHERE entity_id IN (SELECT id FROM knowledge.entities WHERE build_id = %s)", (b,))
            conn.execute("DELETE FROM knowledge.entity_sources WHERE entity_id IN (SELECT id FROM knowledge.entities WHERE build_id = %s)", (b,))
            conn.execute("DELETE FROM knowledge.entity_refs WHERE build_id = %s", (b,))
            conn.execute("DELETE FROM knowledge.entities WHERE build_id = %s", (b,))
            conn.execute("DELETE FROM knowledge.index_builds WHERE id = %s", (b,))
    return len(old)


def verify(conn, plan: Plan) -> list[str]:
    """The "no losses" gate: the current build and the registers match what is in Git."""
    problems: list[str] = []
    row = conn.execute("SELECT id, counts FROM knowledge.index_builds WHERE status = 'current'").fetchone()
    if row is None:
        return ["there is no current index build"]
    build, stored = row
    expected = plan.counts()
    for k, v in expected.items():
        if stored.get(k) != v:
            problems.append(f"counts[{k}]: Git has {v}, the build recorded {stored.get(k)}")
    have: dict[str, set[str]] = {}
    for kind, key in conn.execute("SELECT kind, key FROM knowledge.entities WHERE build_id = %s", (build,)):
        have.setdefault(kind, set()).add(key)
    want = plan.keys()
    for kind in sorted(set(have) | set(want)):
        for missing in sorted(want.get(kind, set()) - have.get(kind, set())):
            problems.append(f"missing in the database: {kind} {missing}")
        for extra in sorted(have.get(kind, set()) - want.get(kind, set())):
            problems.append(f"not in Git any more: {kind} {extra}")
    for table, want_n in (("taxonomy.domains", len(plan.domains)), ("source.unavailable_documents", len(plan.unavailable))):
        got = conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        if got < want_n:
            problems.append(f"{table}: {got} rows, Git has {want_n}")
    got = conn.execute("SELECT count(*) FROM knowledge.requirement_amendments a JOIN knowledge.requirements r "
                       "ON r.id = a.requirement_id JOIN knowledge.entities e ON e.id = r.entity_id "
                       "WHERE e.build_id = %s", (build,)).fetchone()[0]
    if got < len(plan.amendments):          # a row a person classified may outlive its tag in Git
        problems.append(f"knowledge.requirement_amendments: {got} rows for the current build, Git has {len(plan.amendments)}")
    got = conn.execute("SELECT count(*) FROM source.sources").fetchone()[0]
    if got < len(plan.sources):
        problems.append(f"source.sources: {got} rows, Git has {len(plan.sources)}")
    return problems


def import_knowledge(url: str, root: Path = ROOT, keep: int = 2) -> dict:
    import psycopg

    plan = build_plan(root)
    with psycopg.connect(url, autocommit=True) as conn:
        counts = apply(conn, plan)
        pruned = prune(conn, keep)
        problems = verify(conn, plan)
    return {"counts": counts, "pruned_builds": pruned, "problems": problems, "git_commit": plan.git_commit}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Import the knowledge from Git into the derived index.")
    ap.add_argument("--url", default=os.environ.get("EV_DB_URL"))
    ap.add_argument("--keep", type=int, default=2, help="how many builds to keep (default 2)")
    ap.add_argument("--verify", action="store_true", help="only check the current build against Git")
    ap.add_argument("--dry-run", action="store_true", help="read Git and print the counts, no database")
    ap.add_argument("--root", default=str(ROOT))
    args = ap.parse_args(argv)
    root = Path(args.root)
    if args.dry_run:
        print(json.dumps(build_plan(root).counts(), indent=2))
        return 0
    if not args.url:
        print("No database URL: set EV_DB_URL or pass --url.", file=sys.stderr)
        return 2
    import psycopg
    if args.verify:
        with psycopg.connect(args.url, autocommit=True) as conn:
            problems = verify(conn, build_plan(root))
    else:
        result = import_knowledge(args.url, root, args.keep)
        problems = result["problems"]
        print(json.dumps({k: v for k, v in result.items() if k != "problems"}, indent=2))
    for p in problems:
        print("PROBLEM:", p, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    for _s in (sys.stdout, sys.stderr):
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
