"""Read-only queries over the catalog snapshots (plan F7-05, F7-09). Every result names the repository, the commit and
the snapshot it comes from; nothing is read from a checkout."""
from __future__ import annotations

from typing import Any


def _snapshot(conn: Any, repository: str, commit: str | None = None) -> tuple | None:
    """(snapshot id, commit, indexed at) of a repository: the given commit (a prefix is enough when it is unique) or the
    newest ready snapshot."""
    if commit:
        rows = conn.execute("SELECT s.id, s.commit_sha, s.indexed_at FROM architecture.repository_snapshots s "
                            "JOIN architecture.repositories r ON r.id = s.repository_id WHERE r.name = %s AND s.status = 'ready' "
                            "AND s.commit_sha LIKE %s", (repository, commit.lower() + "%")).fetchall()
        if len(rows) > 1:
            raise ValueError(f"commit prefix {commit!r} is ambiguous")
        return rows[0] if rows else None
    return conn.execute("SELECT s.id, s.commit_sha, s.indexed_at FROM architecture.repository_snapshots s "
                        "JOIN architecture.repositories r ON r.id = s.repository_id WHERE r.name = %s AND s.status = 'ready' "
                        "ORDER BY s.indexed_at DESC LIMIT 1", (repository,)).fetchone()


def _not_found(repository: str, commit: str | None, conn: Any) -> dict:
    known = [r[0] for r in conn.execute("SELECT name FROM architecture.repositories ORDER BY name").fetchall()]
    what = f"commit {commit!r} of {repository!r}" if commit else f"a ready snapshot of {repository!r}"
    return {"error": f"no {what} in the catalog", "code": "NOT_FOUND", "repositories": known,
            "note": "The catalog holds only imported snapshots; nothing is read from a checkout."}


def overview(conn: Any, repository: str | None = None, commit: str | None = None) -> dict:
    if repository is None:
        rows = conn.execute(
            "SELECT r.name, count(s.id) FILTER (WHERE s.status = 'ready'), max(s.indexed_at) FILTER (WHERE s.status = 'ready') "
            "FROM architecture.repositories r LEFT JOIN architecture.repository_snapshots s ON s.repository_id = r.id "
            "GROUP BY r.name ORDER BY r.name").fetchall()
        return {"repositories": [{"repository": n, "snapshots": c, "latest": t.isoformat() if t else None} for n, c, t in rows]}
    snap = _snapshot(conn, repository, commit)
    if snap is None:
        return _not_found(repository, commit, conn)
    comps = conn.execute(
        "SELECT c.id, c.stable_key, c.name, c.language, c.metadata, "
        "(SELECT count(*) FROM architecture.api_endpoints e WHERE e.component_id = c.id), "
        "(SELECT count(*) FROM architecture.database_entities d WHERE d.component_id = c.id) "
        "FROM architecture.components c WHERE c.snapshot_id = %s ORDER BY c.stable_key", (snap[0],)).fetchall()
    return {"repository": repository, "commit": snap[1], "indexed_at": snap[2].isoformat(),
            "components": [{"component": k, "name": n, "language": lang, "markers": m.get("markers", []),
                            "endpoints": ne, "tables": nt, "config_files": [f["file"] for f in m.get("config", [])],
                            "warnings": m.get("warnings", [])} for _i, k, n, lang, m, ne, nt in comps]}


def endpoints(conn: Any, repository: str, query: str | None = None, commit: str | None = None, limit: int = 100) -> dict:
    snap = _snapshot(conn, repository, commit)
    if snap is None:
        return _not_found(repository, commit, conn)
    like = f"%{query.lower()}%" if query else "%"
    rows = conn.execute(
        "SELECT c.stable_key, e.method, e.path, e.schema FROM architecture.api_endpoints e "
        "JOIN architecture.components c ON c.id = e.component_id WHERE c.snapshot_id = %s "
        "AND (lower(e.path) LIKE %s OR lower(coalesce(e.schema->>'operation_id', '')) LIKE %s) "
        "ORDER BY c.stable_key, e.path, e.method LIMIT %s", (snap[0], like, like, limit)).fetchall()
    return {"repository": repository, "commit": snap[1],
            "endpoints": [{"component": k, "method": m, "path": p, **s} for k, m, p, s in rows]}


def entities(conn: Any, repository: str, query: str | None = None, commit: str | None = None, limit: int = 50) -> dict:
    snap = _snapshot(conn, repository, commit)
    if snap is None:
        return _not_found(repository, commit, conn)
    like = f"%{query.lower()}%" if query else "%"
    rows = conn.execute(
        "SELECT c.stable_key, d.entity_name, d.schema_definition FROM architecture.database_entities d "
        "JOIN architecture.components c ON c.id = d.component_id WHERE c.snapshot_id = %s AND (lower(d.entity_name) LIKE %s "
        "OR EXISTS (SELECT 1 FROM jsonb_array_elements(d.schema_definition->'columns') col WHERE lower(col->>'name') LIKE %s)) "
        "ORDER BY c.stable_key, d.entity_name LIMIT %s", (snap[0], like, like, limit)).fetchall()
    return {"repository": repository, "commit": snap[1], "note": "structure only, from migrations; no record values",
            "entities": [{"component": k, "table": t, **d} for k, t, d in rows]}


def compare(conn: Any, repository: str, old_commit: str, new_commit: str | None = None) -> dict:
    """Components, endpoints, tables and columns added, removed and changed between two snapshots."""
    old, new = _snapshot(conn, repository, old_commit), _snapshot(conn, repository, new_commit)
    if old is None:
        return _not_found(repository, old_commit, conn)
    if new is None:
        return _not_found(repository, new_commit, conn)

    def load(sid: Any) -> tuple[dict, dict, dict]:
        comps = {k: m for k, m in conn.execute("SELECT stable_key, metadata FROM architecture.components WHERE snapshot_id = %s",
                                               (sid,)).fetchall()}
        eps = {(k, m, p): s for k, m, p, s in conn.execute(
            "SELECT c.stable_key, e.method, e.path, e.schema FROM architecture.api_endpoints e JOIN architecture.components c "
            "ON c.id = e.component_id WHERE c.snapshot_id = %s", (sid,)).fetchall()}
        tabs = {(k, t): d for k, t, d in conn.execute(
            "SELECT c.stable_key, d.entity_name, d.schema_definition FROM architecture.database_entities d "
            "JOIN architecture.components c ON c.id = d.component_id WHERE c.snapshot_id = %s", (sid,)).fetchall()}
        return comps, eps, tabs

    oc, oe, ot = load(old[0])
    nc, ne, nt = load(new[0])

    def strip(s: dict) -> dict:
        return {k: v for k, v in s.items() if k != "file"}

    col_changes = []
    for key in sorted(set(ot) & set(nt)):
        a = {c["name"]: c for c in ot[key]["columns"]}
        b = {c["name"]: c for c in nt[key]["columns"]}
        ch = {"added": sorted(set(b) - set(a)), "removed": sorted(set(a) - set(b)),
              "changed": sorted(n for n in set(a) & set(b) if a[n] != b[n])}
        if any(ch.values()) or ot[key]["primary_key"] != nt[key]["primary_key"]:
            col_changes.append({"component": key[0], "table": key[1], **ch,
                                "primary_key": None if ot[key]["primary_key"] == nt[key]["primary_key"]
                                else {"old": ot[key]["primary_key"], "new": nt[key]["primary_key"]}})

    def ep(k: tuple) -> dict:
        return {"component": k[0], "method": k[1], "path": k[2]}

    return {"repository": repository, "old_commit": old[1], "new_commit": new[1], "classification": "machine_generated",
            "components": {"added": sorted(set(nc) - set(oc)), "removed": sorted(set(oc) - set(nc))},
            "endpoints": {"added": [ep(k) for k in sorted(set(ne) - set(oe))],
                          "removed": [ep(k) for k in sorted(set(oe) - set(ne))],
                          "changed": [ep(k) for k in sorted(set(oe) & set(ne)) if strip(oe[k]) != strip(ne[k])]},
            "tables": {"added": [{"component": k[0], "table": k[1]} for k in sorted(set(nt) - set(ot))],
                       "removed": [{"component": k[0], "table": k[1]} for k in sorted(set(ot) - set(nt))],
                       "changed": col_changes}}
