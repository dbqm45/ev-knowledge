"""Full-text search of the knowledge records in the derived index (MVP-1; plan F4-03, F4-05, F4-06).

Reads `knowledge.entities` of the current build (PostgreSQL full-text search, configuration `simple`) and returns
records with their protocol version and source tags. It never returns document text: the index is built from our own
records and paraphrases (decision D-03).

Version guard (F4-05): OCPP 1.6, 2.0.1 and 2.1 and OCPI 2.2.1 and 2.3.0 are not compatible. A search can be limited
with `protocol` and `version`; without them, a result that mixes versions of one protocol carries a warning and every
hit names its version. Records without a version (skills) are listed as unversioned and dropped when a version is asked.
"""
from __future__ import annotations

import re
from typing import Any

from evplatform.db import importer

MAX_TERMS = 12
CANDIDATES = 100
STOP = {"the", "and", "for", "with", "what", "how", "does", "are", "is", "of", "to", "in", "a", "an", "on", "do", "can"}
# Authority order of the result (F4-06): official requirements and messages first, then processes, then our skills.
KIND_RANK = {"requirement": 0, "message": 1, "data_type": 2, "variable": 3, "action": 4, "process": 5, "skill_reference": 6,
             "skill": 7}


def terms(query: str) -> list[str]:
    seen: list[str] = []
    for t in re.findall(r"[\w][\w.\-]*", query.lower()):
        t = t.strip(".-")
        if len(t) >= 3 and t not in STOP and t not in seen:
            seen.append(t)
    return seen[:MAX_TERMS]


def version_of(protocol: str | None, version: str | None, docs: list[str]) -> tuple[str, str] | None:
    """(protocol, version) of a record, from its own fields or from the documents it cites; None when unversioned."""
    if protocol:
        m = re.match(r"^(ocpp|ocpi)[-\s]?(\d[\w.]*)$", protocol.strip().lower())
        if m:
            return m.group(1).upper(), m.group(2)
        if version:
            return protocol.upper(), str(version)
    pv = importer.protocol_version_of([f"{d} §0" for d in docs])
    if pv[1] != "unversioned":
        return pv[0], pv[1]
    return None


def search(conn: Any, query: str, limit: int = 5, protocol: str | None = None, version: str | None = None) -> dict:
    limit = max(1, min(int(limit), 30))
    toks = terms(query)
    if not toks:
        return {"hits": [], "note": "The query has no searchable terms."}
    tsq = " || ".join("plainto_tsquery('simple', %s)" for _ in toks)
    rows = conn.execute(
        f"WITH q AS (SELECT {tsq} AS q) "
        "SELECT e.id, e.kind, e.key, e.protocol, e.version, e.title, e.path, e.confidence, "
        "       ts_rank_cd(e.search_vector, q.q) AS rank "
        "FROM knowledge.entities e JOIN knowledge.index_builds b ON b.id = e.build_id AND b.status = 'current', q "
        "WHERE e.search_vector @@ q.q ORDER BY rank DESC, e.kind, e.key LIMIT %s", (*toks, CANDIDATES)).fetchall()
    ids = [r[0] for r in rows]
    tags: dict[Any, list[str]] = {}
    docs: dict[Any, list[str]] = {}
    if ids:
        for eid, doc, tag in conn.execute("SELECT entity_id, doc_key, tag FROM knowledge.entity_sources "
                                          "WHERE entity_id = ANY(%s) AND unavailable_id IS NULL ORDER BY tag", (ids,)).fetchall():
            tags.setdefault(eid, []).append(tag)
            docs.setdefault(eid, []).append(doc)
    hits, dropped = [], 0
    for eid, kind, key, proto, ver, title, path, conf, rank in rows:
        pv = version_of(proto, ver, docs.get(eid, []))
        if protocol and (pv is None or pv[0].lower() != protocol.lower()):
            dropped += 1
            continue
        if version and (pv is None or pv[1] != version):
            dropped += 1
            continue
        hits.append({"kind": kind, "key": key, "title": title, "protocol": pv[0] if pv else None,
                     "version": pv[1] if pv else None, "file": path, "confidence": conf,
                     "score": round(float(rank), 4), "tags": tags.get(eid, [])[:8]})
    hits.sort(key=lambda h: (KIND_RANK.get(h["kind"], 9), -h["score"], h["key"]))
    hits = hits[:limit]
    result: dict[str, Any] = {"hits": hits, "backend": "database",
                              "note": "" if hits else "No hits: the base does not cover this. Do not fill the gap from memory."}
    warnings = []
    families: dict[str, set] = {}
    for h in hits:
        if h["protocol"]:
            families.setdefault(h["protocol"], set()).add(h["version"])
    for fam, vs in families.items():
        if len(vs) > 1 and not version:
            warnings.append(f"The hits mix versions of {fam} ({', '.join(sorted(vs))}); they are not compatible. "
                            "Name the version in the answer or repeat the search with `version`.")
    if dropped:
        warnings.append(f"{dropped} candidate(s) dropped by the protocol or version filter (unversioned records are dropped too).")
    if warnings:
        result["warnings"] = warnings
    return result
