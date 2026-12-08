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
    od = {(e["source"], e["target"], e["type"]) for e in _edges(conn, old[0])}
    nd = {(e["source"], e["target"], e["type"]) for e in _edges(conn, new[0])}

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
                       "changed": col_changes},
            "dependencies": {"added": [{"source": s, "target": t, "type": ty} for s, t, ty in sorted(nd - od)],
                             "removed": [{"source": s, "target": t, "type": ty} for s, t, ty in sorted(od - nd)]}}


INFERRED_NOTE = ("Dependencies are inferred from configuration, migrations and build manifests of the snapshot: each is a "
                 "proposal with its evidence, not a confirmed fact about the running system.")


def _edges(conn: Any, sid: Any) -> list[dict]:
    rows = conn.execute(
        "SELECT s.stable_key, t.stable_key, d.dependency_type, d.evidence FROM architecture.component_dependencies d "
        "JOIN architecture.components s ON s.id = d.source_component_id "
        "JOIN architecture.components t ON t.id = d.target_component_id WHERE d.snapshot_id = %s "
        "ORDER BY 1, 2, 3", (sid,)).fetchall()
    return [{"source": s, "target": t, "type": ty, "link_status": ev.get("link_status", "inferred"),
             "evidence": ev.get("items", [])} for s, t, ty, ev in rows]


def component_map(conn: Any, repository: str, commit: str | None = None) -> dict:
    """Components of a snapshot as nodes and their inferred dependencies as edges (F7-09)."""
    snap = _snapshot(conn, repository, commit)
    if snap is None:
        return _not_found(repository, commit, conn)
    base = overview(conn, repository, snap[1])
    nodes = [{k: c[k] for k in ("component", "name", "language", "endpoints", "tables")} for c in base["components"]]
    return {"repository": repository, "commit": snap[1], "classification": "machine_generated", "note": INFERRED_NOTE,
            "components": nodes, "dependencies": _edges(conn, snap[0])}


def component_profile(conn: Any, repository: str, component: str, commit: str | None = None) -> dict:
    """One component: build markers, endpoints, tables, configuration keys (no values), what it depends on and what
    depends on it."""
    snap = _snapshot(conn, repository, commit)
    if snap is None:
        return _not_found(repository, commit, conn)
    row = conn.execute("SELECT id, stable_key, name, language, path, metadata FROM architecture.components "
                       "WHERE snapshot_id = %s AND (stable_key = %s OR name = %s) ORDER BY stable_key LIMIT 1",
                       (snap[0], component, component)).fetchone()
    if row is None:
        known = [k for (k,) in conn.execute("SELECT stable_key FROM architecture.components WHERE snapshot_id = %s "
                                            "ORDER BY 1", (snap[0],)).fetchall()]
        return {"error": f"no component {component!r} in commit {snap[1][:12]} of {repository!r}", "code": "NOT_FOUND",
                "components": known}
    cid, key, name, lang, path, meta = row
    eps = conn.execute("SELECT method, path, schema->>'operation_id', (schema->>'secured')::boolean FROM "
                       "architecture.api_endpoints WHERE component_id = %s ORDER BY path, method", (cid,)).fetchall()
    tabs = conn.execute("SELECT entity_name, jsonb_array_length(schema_definition->'columns') FROM "
                        "architecture.database_entities WHERE component_id = %s ORDER BY 1", (cid,)).fetchall()
    edges = _edges(conn, snap[0])
    pkg = meta.get("package") or {}
    return {"repository": repository, "commit": snap[1], "component": key, "name": name, "language": lang, "path": path,
            "markers": meta.get("markers", []), "package": {"manifest": pkg.get("file"), "name": pkg.get("name")} if pkg else None,
            "endpoints": [{"method": m, "path": p, "operation_id": o, "secured": s} for m, p, o, s in eps],
            "tables": [{"table": t, "columns": n} for t, n in tabs],
            "configuration": [{"file": f["file"], "keys": [e["key"] for e in f["entries"]]} for f in meta.get("config", [])],
            "depends_on": [e for e in edges if e["source"] == key],
            "used_by": [e for e in edges if e["target"] == key],
            "warnings": meta.get("warnings", []), "note": INFERRED_NOTE}


def change_impact(conn: Any, repository: str, component: str | None = None, endpoint: str | None = None,
                  table: str | None = None, commit: str | None = None, depth: int = 3) -> dict:
    """Which components a change of a component, an endpoint ("GET /cdrs/{id}" or a path) or a table may affect: the
    owners, the components linked to the changed element directly, and then those that depend on them (up to `depth`
    steps). Machine-generated from inferred dependencies; a reviewer decides."""
    if sum(x is not None for x in (component, endpoint, table)) != 1:
        return {"error": "give exactly one of component, endpoint or table", "code": "INVALID_ARGUMENT"}
    snap = _snapshot(conn, repository, commit)
    if snap is None:
        return _not_found(repository, commit, conn)
    sid, depth = snap[0], max(1, min(int(depth), 5))
    edges = _edges(conn, sid)
    owners: list[str]
    direct: dict[str, dict] = {}
    if component is not None:
        row = conn.execute("SELECT stable_key FROM architecture.components WHERE snapshot_id = %s AND "
                           "(stable_key = %s OR name = %s) LIMIT 1", (sid, component, component)).fetchone()
        owners = [row[0]] if row else []
        changed = {"component": component}
    elif endpoint is not None:
        parts = endpoint.strip().split(None, 1)
        method, path = (parts[0].upper(), parts[1]) if len(parts) == 2 else (None, parts[0] if parts else "")
        rows = conn.execute("SELECT c.stable_key, e.method, e.path FROM architecture.api_endpoints e JOIN "
                            "architecture.components c ON c.id = e.component_id WHERE c.snapshot_id = %s AND e.path = %s "
                            "AND (%s::text IS NULL OR e.method = %s)", (sid, path, method, method)).fetchall()
        owners = sorted({k for k, _m, _p in rows})
        eps = {f"{m} {p}" for _k, m, p in rows}
        for e in edges:
            if e["type"] != "calls_api" or e["target"] not in owners:
                continue
            exact = [i for i in e["evidence"] if i.get("endpoint") in eps]
            by_host = [i for i in e["evidence"] if "host" in i]
            if exact:
                direct[e["source"]] = {"component": e["source"], "via": e, "confidence": "calls_this_endpoint"}
            elif by_host:
                direct.setdefault(e["source"], {"component": e["source"], "via": e, "confidence": "calls_the_owner"})
        changed = {"endpoint": endpoint}
    else:
        short = table.split(".")[-1]
        rows = conn.execute("SELECT c.stable_key FROM architecture.database_entities d JOIN architecture.components c "
                            "ON c.id = d.component_id WHERE c.snapshot_id = %s AND (d.entity_name = %s OR "
                            "split_part(d.entity_name, '.', 2) = %s)", (sid, table, short)).fetchall()
        owners = sorted({k for (k,) in rows})
        for e in edges:
            hit = [i for i in e["evidence"] if (i.get("references") or i.get("table") or "").split(".")[-1] == short]
            if e["type"] == "references_table" and e["target"] in owners and hit:
                direct[e["source"]] = {"component": e["source"], "via": e, "confidence": "references_this_table"}
            if e["type"] == "shares_table" and hit:
                for k in (e["source"], e["target"]):
                    if k not in owners:
                        direct[k] = {"component": k, "via": e, "confidence": "defines_the_same_table"}
        changed = {"table": table}
    if not owners:
        return {"error": f"{next(iter(changed.values()))!r} is not in commit {snap[1][:12]} of {repository!r}",
                "code": "NOT_FOUND"}
    if component is not None:
        for e in edges:
            if e["target"] in owners:
                direct.setdefault(e["source"], {"component": e["source"], "via": e, "confidence": e["type"]})
            if e["type"] == "shares_table" and e["source"] in owners:
                direct.setdefault(e["target"], {"component": e["target"], "via": e, "confidence": e["type"]})
    seen = set(owners) | set(direct)
    frontier, indirect = list(direct), []
    for dist in range(2, depth + 1):
        nxt = []
        for k in frontier:
            for e in edges:
                if e["target"] == k and e["source"] not in seen and e["type"] != "shares_table":
                    seen.add(e["source"])
                    nxt.append(e["source"])
                    indirect.append({"component": e["source"], "distance": dist, "depends_on": k, "type": e["type"]})
        frontier = nxt
    return {"repository": repository, "commit": snap[1], "changed": changed, "owners": owners,
            "direct": sorted(direct.values(), key=lambda d: d["component"]), "indirect": indirect,
            "classification": "machine_generated", "note": INFERRED_NOTE + " Unknown callers (outside the snapshot, "
            "or configured at run time) are not visible here."}
