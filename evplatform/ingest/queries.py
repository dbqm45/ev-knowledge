"""Read-only queries over ingested document versions (MVP-2; used by the MCP tools `ev_compare_versions`,
`ev_document_changes` and `ev_related_requirements`).

They return locators, titles, hashes and counts, never source text (decision D-03). Every function takes an open
connection and only runs SELECT statements.
"""
from __future__ import annotations

from typing import Any

from evplatform.ingest import sections as sec


def _version_sections(conn: Any, version_id: str, doc_key: str) -> list[sec.Section]:
    rows = conn.execute("SELECT s.locator, s.title, s.section_hash FROM source.document_sections s "
                        "JOIN source.documents d ON d.id = s.document_id "
                        "WHERE d.source_version_id = %s AND d.doc_key = %s ORDER BY s.locator", (version_id, doc_key)).fetchall()
    return [sec.Section(loc, title, 1, 0, h, 0) for loc, title, h in rows]


def versions_of(conn: Any, doc_key: str) -> list[dict]:
    """Versions of the source that holds the document, newest first, with the number of sections of the document."""
    rows = conn.execute(
        "SELECT v.id::text, v.version_label, v.status, v.fetched_at, v.parser_version, "
        "(SELECT count(*) FROM source.document_sections s WHERE s.document_id = d.id) "
        "FROM source.documents d JOIN source.source_versions v ON v.id = d.source_version_id "
        "WHERE d.doc_key = %s ORDER BY v.fetched_at DESC", (doc_key,)).fetchall()
    return [{"version_id": r[0], "label": r[1], "status": r[2], "fetched_at": r[3].isoformat() if r[3] else None,
             "parser": r[4], "sections": r[5]} for r in rows]


def _cited(conn: Any, doc_key: str) -> list[tuple[str, str, str, str]]:
    rows = conn.execute(
        "SELECT e.kind, e.key, s.doc_key, s.locator FROM knowledge.entity_sources s "
        "JOIN knowledge.entities e ON e.id = s.entity_id "
        "JOIN knowledge.index_builds b ON b.id = e.build_id AND b.status = 'current' "
        "WHERE s.doc_key = %s AND s.locator IS NOT NULL", (doc_key,)).fetchall()
    return [(k, key, d, part) for k, key, d, loc in rows for part in (sec.parts_of(loc) or [loc])]


def compare_versions(conn: Any, doc_key: str, old_version: str | None = None, new_version: str | None = None) -> dict:
    """Diff of two versions of a document. Default: the newest version against the current one."""
    versions = versions_of(conn, doc_key)
    with_sections = [v for v in versions if v["sections"]]
    if not with_sections:
        return {"error": f"no ingested sections for document {doc_key!r}", "code": "NOT_INGESTED"}
    new = next((v for v in with_sections if v["version_id"] == new_version), None) if new_version else with_sections[0]
    if old_version:
        old = next((v for v in with_sections if v["version_id"] == old_version), None)
    else:
        old = next((v for v in with_sections if v["status"] == "current" and (new is None or v is not new)), None) \
            or next((v for v in with_sections if v is not new), None)
    if new is None or old is None:
        return {"error": "need two ingested versions to compare", "code": "NOT_ENOUGH_VERSIONS", "versions": versions}
    d = sec.diff(_version_sections(conn, old["version_id"], doc_key), _version_sections(conn, new["version_id"], doc_key))
    hits = sec.impact(d, doc_key, _cited(conn, doc_key))
    return {"document": doc_key, "old": old, "new": new, "diff": d.as_dict(), "impact": hits,
            "records_to_recheck": sorted({f"{h['kind']}:{h['key']}" for h in hits}),
            "note": "machine-generated: locators and hashes only; a person verifies before a version becomes current"}


def document_changes(conn: Any, doc_key: str, limit: int = 10) -> dict:
    """Ingest runs for a document, newest first: what changed and how many records need a re-check."""
    limit = max(1, min(int(limit), 50))
    rows = conn.execute(
        "SELECT id::text, status, finished_at, result FROM ops.jobs WHERE job_type = 'ingest.compare' "
        "AND payload->>'doc' = %s ORDER BY created_at DESC LIMIT %s", (doc_key, limit)).fetchall()
    runs = []
    for jid, status, finished, result in rows:
        result = result or {}
        diff = result.get("diff") or {}
        runs.append({"job_id": jid, "status": status, "finished_at": finished.isoformat() if finished else None,
                     "version_id": result.get("version_id"), "sections": result.get("sections"),
                     "added": len(diff.get("added", [])), "removed": len(diff.get("removed", [])),
                     "changed": len(diff.get("changed", [])), "renumbered": len(diff.get("renumbered", [])),
                     "records_to_recheck": len(result.get("records_to_recheck", [])), "note": result.get("note")})
    return {"document": doc_key, "versions": versions_of(conn, doc_key), "runs": runs}


def related_requirements(conn: Any, doc_key: str, locator: str, kind: str | None = "requirement") -> dict:
    """Records of the knowledge base that cite a section or its parent or child. `kind` None returns every kind."""
    probe = sec.Diff(added=[], removed=[], changed=[locator], renumbered=[], unchanged=0)
    hits = sec.impact(probe, doc_key, _cited(conn, doc_key))
    if kind:
        hits = [h for h in hits if h["kind"] == kind]
    return {"document": doc_key, "locator": locator,
            "records": [{"kind": h["kind"], "key": h["key"], "cites": h["cites"], "relation": h["relation"]} for h in hits]}
