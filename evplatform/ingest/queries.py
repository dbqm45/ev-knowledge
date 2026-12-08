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


def _iso(t: Any) -> str | None:
    return t.isoformat() if t else None


def _attention(detail: dict | None) -> list[str]:
    """Why the last sync run of a source was not ok: one line per document (our messages and HTTP statuses only)."""
    docs = (detail or {}).get("documents") or {}
    out = [f"{k}: {d.get('reason') or d.get('outcome')}" for k, d in docs.items() if d.get("outcome") != "ok"]
    if (detail or {}).get("reason"):
        out.append(str(detail["reason"]))
    return out[:5]


def sync_overview(conn: Any) -> dict:
    """Sync state of the public registered sources (F5-14, F5-15): status, last check, last successful sync and the
    current and newest versions. The freshness indicator is computed from `last_successful_sync_at`, never assumed.
    The summary counts the sources the sync job checks (enabled, delivered by fetching); manual ones are counted apart.
    Sources classified other than public are left out: the knowledge browser only shows public knowledge."""
    rows = conn.execute(
        "SELECT s.source_key, s.name, s.delivery, s.update_frequency, s.sync_status, s.last_checked_at, "
        "s.last_successful_sync_at, s.enabled, cur.version_label, cur.fetched_at, "
        "(SELECT count(*) FROM source.source_versions v WHERE v.source_id = s.id AND v.status IN ('candidate', 'verified')), "
        "(SELECT r.detail FROM ops.source_sync_runs r WHERE r.source_id = s.id AND r.finished_at IS NOT NULL "
        "ORDER BY r.started_at DESC LIMIT 1) "
        "FROM source.sources s LEFT JOIN LATERAL (SELECT version_label, fetched_at FROM source.source_versions v "
        "WHERE v.source_id = s.id AND v.status = 'current' ORDER BY v.fetched_at DESC LIMIT 1) cur ON true "
        "WHERE s.classification = 'public' ORDER BY s.source_key").fetchall()
    sources = [{"source": r[0], "name": r[1], "delivery": r[2], "update_frequency": r[3], "sync_status": r[4],
                "last_checked_at": _iso(r[5]), "last_successful_sync_at": _iso(r[6]), "enabled": r[7],
                "current_version": r[8], "current_fetched_at": _iso(r[9]), "pending_versions": r[10],
                "attention": _attention(r[11])} for r in rows]
    on = [s for s in sources if s["enabled"] and s["delivery"] == "fetched"]     # manual sources are not fetched
    synced = sorted(s["last_successful_sync_at"] for s in on if s["last_successful_sync_at"])
    summary = {"sources": len(sources), "enabled": len(on), "synced": len(synced),
               "manual": sum(s["enabled"] and s["delivery"] != "fetched" for s in sources),
               "never_synced": len(on) - len(synced),
               "failed": sum(s["sync_status"] in ("failed", "needs_human") for s in on),
               "running": sum(s["sync_status"] == "running" for s in on),
               "pending_versions": sum(s["pending_versions"] for s in on),
               "last_successful_sync_at": synced[-1] if synced else None,
               "oldest_successful_sync_at": synced[0] if synced else None}
    return {"summary": summary, "sources": sources}


TERMINAL = ("succeeded", "failed", "needs_human", "cancelled")
STALE_RUN = "1 hour"            # a run still 'running' after this was interrupted (used by sync.close_interrupted)


def job_metrics(conn: Any) -> dict:
    """F3-10 (spec 01 §9, ingestion): every job ends in a terminal status, and no change waits unseen.

    Per job type: how many jobs, how many are terminal, how many are running and how many of those are older than the
    interrupted-run limit. `changes_waiting` counts what a person must look at: candidate or verified versions not yet
    current, and sources whose last sync found a change or a refusal (`needs_human`)."""
    rows = conn.execute(
        "SELECT job_type, count(*), count(*) FILTER (WHERE status = ANY(%s)), count(*) FILTER (WHERE status = 'running'), "
        f"count(*) FILTER (WHERE status = 'running' AND started_at < now() - interval '{STALE_RUN}'), "
        "count(*) FILTER (WHERE status = 'failed') FROM ops.jobs GROUP BY job_type ORDER BY job_type",
        (list(TERMINAL),)).fetchall()
    by_type = {r[0]: {"jobs": r[1], "terminal": r[2], "running": r[3], "stale_running": r[4], "failed": r[5]} for r in rows}
    total = sum(v["jobs"] for v in by_type.values())
    done = sum(v["terminal"] + v["running"] - v["stale_running"] for v in by_type.values())
    pending = conn.execute("SELECT count(*) FROM source.source_versions WHERE status IN ('candidate', 'verified')").fetchone()[0]
    human = conn.execute("SELECT count(*) FROM source.sources WHERE sync_status = 'needs_human'").fetchone()[0]
    return {"jobs": total, "by_type": by_type,
            "terminal_or_in_progress_share": round(done / total, 4) if total else None,
            "stale_running": sum(v["stale_running"] for v in by_type.values()),
            "changes_waiting": {"versions_to_review": pending, "sources_needing_a_person": human},
            "target": "every job terminal (running ones younger than the interrupted-run limit); no change unseen"}


def recent_changes(conn: Any, limit: int = 20) -> list[dict]:
    """The newest ingest runs across all public documents: counts of changed sections and the records that need a
    re-check (record keys only, no source text). `compared` is false when there was no earlier version to compare."""
    limit = max(1, min(int(limit), 100))
    rows = conn.execute(
        "SELECT j.id::text, j.status, j.created_at, j.finished_at, j.payload->>'doc', j.payload->>'source', j.result, "
        "v.version_label, v.status, (SELECT a.result->'summary' FROM ops.jobs a WHERE a.job_type = 'impact.analysis' "
        "AND a.status = 'succeeded' AND a.payload->>'compare_job' = j.id::text ORDER BY a.finished_at DESC LIMIT 1) "
        "FROM ops.jobs j "
        "JOIN source.sources s ON s.source_key = j.payload->>'source' AND s.classification = 'public' "
        "LEFT JOIN source.source_versions v ON v.id::text = j.result->>'version_id' "
        "WHERE j.job_type = 'ingest.compare' ORDER BY j.created_at DESC LIMIT %s", (limit,)).fetchall()
    out = []
    for jid, status, created, finished, doc, source, result, label, vstatus, impact in rows:
        result = result or {}
        diff = result.get("diff") or {}
        out.append({"job_id": jid, "status": status, "created_at": _iso(created), "finished_at": _iso(finished),
                    "document": doc, "source": source, "version_label": label, "version_status": vstatus,
                    "sections": result.get("sections"), "compared": "diff" in result,
                    **{k: len(diff.get(k, [])) for k in ("added", "removed", "changed", "renumbered")},
                    "records_to_recheck": list(result.get("records_to_recheck", [])), "note": result.get("note"),
                    "impact": impact})          # summary of the impact analysis (F9-01), None until the runner made it
    return out
