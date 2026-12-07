"""Ingest pipeline over the platform database (plan F3-04..F3-07, specification 01 section 5.1, 02 section 7).

    ingest(conn, doc_key, text, ...)      a new candidate version of a registered source: sections, diff against the
                                          current version, impact on the knowledge base, a job row with the report
    promote(conn, version_id, to, actor)  candidate -> verified -> current; the previous current one becomes superseded

Only locators, titles and hashes are stored (decision D-03); the text is read, indexed and dropped. A new version never
overwrites an older one. Nothing becomes `current` without a person: `promote` needs an actor, and a change that
touches records of the knowledge base is reported for re-check, not applied to them.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from evplatform.ingest import sections as sec

PARSER_VERSION = "sections-1"
TRANSITIONS = {
    "candidate": {"verified", "withdrawn", "failed"},
    "verified": {"current", "withdrawn"},
    "current": {"superseded", "withdrawn"},
    "superseded": set(),
    "withdrawn": set(),
    "failed": set(),
}


class PipelineError(Exception):
    pass


def new_id() -> str:
    return str(uuid.uuid4())


def parent_locator(locator: str, have: set[str]) -> str | None:
    """Locator of the enclosing section: "§5.16.3" -> "§5.16", a requirement "B01.FR.02" -> use case "B01"."""
    if locator.startswith("§"):
        parts = locator[1:].split(".")
        for n in range(len(parts) - 1, 0, -1):
            cand = "§" + ".".join(parts[:n])
            if cand in have:
                return cand
        return None
    if ".FR." in locator:
        uc = locator.split(".FR.")[0]
        return uc if uc in have else None
    return None


def allowed(current: str, target: str) -> bool:
    return target in TRANSITIONS.get(current, set())


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _rows_to_sections(rows: list[tuple]) -> list[sec.Section]:
    return [sec.Section(loc, title, 1, 0, h, 0) for loc, title, h in rows]


def _cited(conn, doc_key: str) -> list[tuple[str, str, str, str]]:
    """(kind, key, doc, locator) of every source tag of the current build that cites `doc_key`, split into parts."""
    rows = conn.execute(
        "SELECT e.kind, e.key, s.doc_key, s.locator FROM knowledge.entity_sources s "
        "JOIN knowledge.entities e ON e.id = s.entity_id "
        "JOIN knowledge.index_builds b ON b.id = e.build_id AND b.status = 'current' "
        "WHERE s.doc_key = %s AND s.locator IS NOT NULL", (doc_key,)).fetchall()
    return [(k, key, d, part) for k, key, d, loc in rows for part in (sec.parts_of(loc) or [loc])]


def _resolve_source(conn: Any, doc_key: str, source_key: str | None) -> tuple:
    """(source id, source key, storage mode, classification) of the source that holds a document. A document is
    registered inside a source (a package such as the OCPP 2.0.1 set holds several), so it is found by its key."""
    if source_key:
        return conn.execute("SELECT id, source_key, storage_mode, classification FROM source.sources WHERE source_key = %s",
                            (source_key,)).fetchone()
    return conn.execute(
        "SELECT s.id, s.source_key, s.storage_mode, s.classification FROM source.sources s "
        "JOIN source.source_versions v ON v.source_id = s.id JOIN source.documents d ON d.source_version_id = v.id "
        "WHERE d.doc_key = %s ORDER BY (v.status = 'current') DESC, v.fetched_at DESC LIMIT 1", (doc_key,)).fetchone()


def ingest(conn: Any, doc_key: str, text: str, *, source_key: str | None = None, version_label: str | None = None,
           hash_kind: str = "normalized", fetched_at: Any = None) -> dict:
    """Records a candidate version of the source that holds `doc_key`. Returns a summary; the full report is in the
    job row (`ops.jobs.result`). The other documents of the source are carried over to the new version."""
    src = _resolve_source(conn, doc_key, source_key)
    if src is None:
        raise PipelineError(f"document {doc_key!r} is not in the registry")
    source_id, source_key, storage_mode, classification = src
    if classification == "confidential":
        raise PipelineError("confidential sources are checked locally only (tools/ev_kb_poufne.py), never ingested")
    if storage_mode == "metadata_only":                 # F3-02a: no section index, not even locators and hashes
        raise PipelineError(f"source {source_key!r} is metadata_only: its document structure is not recorded")
    index = sec.index_text(text)
    chash = text_hash(" ".join(f"{s.locator}:{s.hash}" for s in index))          # a hash of the structure, not the text
    existing = conn.execute("SELECT id, status FROM source.source_versions WHERE source_id = %s AND hash_kind = %s "
                            "AND content_hash = %s", (source_id, hash_kind, chash)).fetchone()
    if existing:
        return {"status": "UNCHANGED", "version_id": str(existing[0]), "version_status": existing[1]}
    prev = conn.execute("SELECT id FROM source.source_versions WHERE source_id = %s AND status = 'current' "
                        "ORDER BY fetched_at DESC LIMIT 1", (source_id,)).fetchone()
    job_id = new_id()
    conn.execute("INSERT INTO ops.jobs (id, job_type, status, payload, started_at) VALUES (%s, 'ingest.compare', 'running', %s, now())",
                 (job_id, json.dumps({"source": source_key, "doc": doc_key})))
    try:                                      # F3-10: a job row always ends in a terminal status
        with conn.transaction():              # a failure leaves no partial version behind
            vid = new_id()
            conn.execute("INSERT INTO source.source_versions (id, source_id, version_label, fetched_at, hash_kind, content_hash, status, parser_version) "
                         "VALUES (%s, %s, %s, COALESCE(%s, now()), %s, %s, 'candidate', %s)",
                         (vid, source_id, version_label, fetched_at, hash_kind, chash, PARSER_VERSION))
            did = None
            if prev:
                for d_key, d_title, d_type, d_url in conn.execute(
                        "SELECT doc_key, title, document_type, canonical_url FROM source.documents WHERE source_version_id = %s",
                        (prev[0],)).fetchall():
                    nid = new_id()
                    conn.execute("INSERT INTO source.documents (id, source_version_id, doc_key, title, document_type, canonical_url) "
                                 "VALUES (%s, %s, %s, %s, %s, %s)", (nid, vid, d_key, d_title, d_type, d_url))
                    if d_key == doc_key:
                        did = nid
            if did is None:
                did = new_id()
                conn.execute("INSERT INTO source.documents (id, source_version_id, doc_key, title, document_type) "
                             "VALUES (%s, %s, %s, %s, 'document')", (did, vid, doc_key, doc_key))
            have = {s.locator for s in index}
            ids = {s.locator: new_id() for s in index}
            for s in index:                                   # parents first: the index is in document order
                conn.execute("INSERT INTO source.document_sections (id, document_id, parent_id, locator, title, section_hash) "
                             "VALUES (%s, %s, %s, %s, %s, %s)",
                             (ids[s.locator], did, ids.get(parent_locator(s.locator, have) or ""), s.locator, s.title, s.hash))
            report: dict[str, Any] = {"version_id": vid, "sections": len(index), "previous_version_id": str(prev[0]) if prev else None}
            old_rows = []
            if prev:
                old_rows = conn.execute("SELECT s.locator, s.title, s.section_hash FROM source.document_sections s "
                                        "JOIN source.documents d ON d.id = s.document_id WHERE d.source_version_id = %s AND d.doc_key = %s",
                                        (prev[0], doc_key)).fetchall()
                if not old_rows:
                    report["note"] = "the current version has no sections for this document: nothing to compare"
            if old_rows:
                d = sec.diff(_rows_to_sections(old_rows), _rows_to_sections([(s.locator, s.title, s.hash) for s in index]))
                hits = sec.impact(d, doc_key, _cited(conn, doc_key))
                report.update({"diff": d.as_dict(), "impact": hits,
                               "records_to_recheck": sorted({f"{h['kind']}:{h['key']}" for h in hits})})
            report["storage_mode"] = storage_mode
            conn.execute("UPDATE ops.jobs SET status = 'succeeded', result = %s, finished_at = now() WHERE id = %s",
                         (json.dumps(report), job_id))
    except Exception as exc:
        try:
            conn.execute("UPDATE ops.jobs SET status = 'failed', finished_at = now(), error = %s WHERE id = %s",
                         (f"{type(exc).__name__}: {exc}"[:500], job_id))
        except Exception:                     # the connection itself failed: close_interrupted ends the row later
            pass
        raise
    return {"status": "CANDIDATE", "version_id": vid, "job_id": job_id, **{k: report[k] for k in ("sections",) if k in report},
            "records_to_recheck": report.get("records_to_recheck", [])}


def recheck_count(conn: Any, version_id: str) -> int:
    """Number of records of the base the comparison of this version marked for a new check (its ingest job report)."""
    row = conn.execute("SELECT result FROM ops.jobs WHERE job_type = 'ingest.compare' AND status = 'succeeded' "
                       "AND result->>'version_id' = %s ORDER BY finished_at DESC LIMIT 1", (str(version_id),)).fetchone()
    return len((row[0] or {}).get("records_to_recheck") or []) if row else 0


def is_reviewer(conn: Any, actor: str) -> bool:
    return conn.execute("SELECT 1 FROM iam.users u JOIN iam.user_roles ur ON ur.user_id = u.id JOIN iam.roles r "
                        "ON r.id = ur.role_id WHERE u.external_id = %s AND r.name = 'reviewer'",
                        (actor.strip(),)).fetchone() is not None


def promote(conn: Any, version_id: str, to: str, actor: str) -> dict:
    """Moves a version along TRANSITIONS. `current` supersedes the previous current version of the same source. A
    version whose comparison marked records of the base for a new check becomes current only by a user with the role
    reviewer (a change of high impact, F3-06); other promotions need a named actor."""
    if not actor or not actor.strip():
        raise PipelineError("a promotion needs a named actor")
    row = conn.execute("SELECT source_id, status FROM source.source_versions WHERE id = %s", (version_id,)).fetchone()
    if row is None:
        raise PipelineError(f"unknown version {version_id}")
    source_id, status = row
    if not allowed(status, to):
        raise PipelineError(f"{status} -> {to} is not allowed")
    if to == "current":
        affected = recheck_count(conn, version_id)
        if affected and not is_reviewer(conn, actor):
            raise PipelineError(f"this version changes sections that {affected} records of the base cite; making it "
                                "current needs a user with the role reviewer (F3-06)")
    if to == "current":
        conn.execute("UPDATE source.source_versions SET status = 'superseded' WHERE source_id = %s AND status = 'current' AND id <> %s",
                     (source_id, version_id))
    conn.execute("UPDATE source.source_versions SET status = %s WHERE id = %s", (to, version_id))
    conn.execute("INSERT INTO ops.jobs (id, job_type, status, payload, finished_at) VALUES (%s, 'ingest.promote', 'succeeded', %s, now())",
                 (new_id(), json.dumps({"version": version_id, "from": status, "to": to, "actor": actor})))
    return {"version_id": version_id, "from": status, "to": to}
