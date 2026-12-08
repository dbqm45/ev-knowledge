"""The library of company processes in the database (plan F6-01; specification 02 section 6, `process` schema).

    import_version(conn, key, name, domain, text, fmt, actor)   a new `draft` version (never overwrites an older one)
    set_status(conn, version_id, to, actor)                     draft -> review -> approved -> retired
    versions(conn, key)                                         the versions of one process, newest first
    compare_with_reference(conn, version_id, reference)         the step comparison of F6-03 for a stored version

Rules:
- a process of the library has `scope = 'company'`; a key of a reference process is refused;
- the domain is a key of `taxonomy.domains` (from `taxonomy/taxonomy.yaml`);
- a definition with the same structure as the latest version is not stored again (UNCHANGED);
- `approved` needs a user with the role `reviewer` (who holds it is decision D-07), and the previously approved version
  of the process becomes `retired`; `review` can go back to `draft`; `retired` is final;
- the stored definition is the parsed graph plus who imported it, when, the format and the SHA-256 of the input text.
"""
from __future__ import annotations

import hashlib
import json
import sys
import uuid
from pathlib import Path
from typing import Any

from evplatform.ingest.pipeline import is_reviewer
from evplatform.process import compare as cmp
from evplatform.process import definition as pdef

ROOT = Path(__file__).resolve().parent.parent.parent
TRANSITIONS = {"draft": {"review", "retired"}, "review": {"draft", "approved", "retired"}, "approved": {"retired"},
               "retired": set()}


class LibraryError(ValueError):
    pass


def _graph_json(g: dict) -> dict:
    return {**g, "transitions": [list(t) for t in g["transitions"]]}


def _graph_from_json(d: dict) -> dict:
    return {**d, "transitions": [tuple(t) for t in d["transitions"]]}


def import_version(conn: Any, key: str, name: str, domain: str, text: str, fmt: str, actor: str,
                   owner_team: str | None = None) -> dict:
    if not actor or not actor.strip():
        raise LibraryError("an import needs the person who makes it (actor)")
    graph = pdef.parse(text, fmt)
    if conn.execute("SELECT 1 FROM taxonomy.domains WHERE key = %s", (domain,)).fetchone() is None:
        raise LibraryError(f"domain {domain!r} is not a key of taxonomy/taxonomy.yaml")
    row = conn.execute("SELECT id, scope FROM process.processes WHERE stable_key = %s", (key,)).fetchone()
    if row and row[1] != "company":
        raise LibraryError(f"{key!r} is a reference process; company processes need their own key")
    with conn.transaction():
        if row is None:
            pid = str(uuid.uuid4())
            conn.execute("INSERT INTO process.processes (id, stable_key, name, domain, scope, owner_team) "
                         "VALUES (%s, %s, %s, %s, 'company', %s)", (pid, key, name, domain, owner_team))
        else:
            pid = str(row[0])
        last = conn.execute("SELECT id, version, definition FROM process.process_versions WHERE process_id = %s "
                            "ORDER BY version DESC LIMIT 1", (pid,)).fetchone()
        structure = pdef.digest(graph)
        if last and last[2].get("_meta", {}).get("structure") == structure:
            return {"status": "UNCHANGED", "version_id": str(last[0]), "version": last[1]}
        version = (last[1] + 1) if last else 1
        vid = str(uuid.uuid4())
        meta = {"imported_by": actor.strip(), "format": fmt, "input_sha256": hashlib.sha256(text.encode()).hexdigest(),
                "structure": structure}
        conn.execute("INSERT INTO process.process_versions (id, process_id, version, status, definition) "
                     "VALUES (%s, %s, %s, 'draft', %s)", (vid, pid, version, json.dumps({**_graph_json(graph), "_meta": meta})))
    return {"status": "DRAFT", "version_id": vid, "version": version, "steps": len(graph["steps"]),
            "transitions": len(graph["transitions"])}


def set_status(conn: Any, version_id: str, to: str, actor: str) -> dict:
    row = conn.execute("SELECT v.status, v.process_id, p.scope FROM process.process_versions v "
                       "JOIN process.processes p ON p.id = v.process_id WHERE v.id = %s", (version_id,)).fetchone()
    if row is None:
        raise LibraryError(f"no process version {version_id}")
    current, pid, scope = row
    if scope != "company":
        raise LibraryError("only company processes are managed here")
    if to not in TRANSITIONS.get(current, set()):
        raise LibraryError(f"{current} -> {to} is not allowed (allowed: {sorted(TRANSITIONS.get(current, set()))})")
    if to == "approved" and not is_reviewer(conn, actor or ""):
        raise LibraryError("approval needs a user with the role 'reviewer'")
    retired = []
    with conn.transaction():
        if to == "approved":
            for (old,) in conn.execute("SELECT id FROM process.process_versions WHERE process_id = %s AND status = 'approved'",
                                       (pid,)).fetchall():
                conn.execute("UPDATE process.process_versions SET status = 'retired', valid_to = now() WHERE id = %s", (old,))
                retired.append(str(old))
            conn.execute("UPDATE process.process_versions SET status = 'approved', valid_from = now() WHERE id = %s",
                         (version_id,))
        elif to == "retired":
            conn.execute("UPDATE process.process_versions SET status = 'retired', valid_to = now() WHERE id = %s", (version_id,))
        else:
            conn.execute("UPDATE process.process_versions SET status = %s WHERE id = %s", (to, version_id))
    return {"version_id": version_id, "from": current, "to": to, "retired": retired}


def versions(conn: Any, key: str) -> list[dict]:
    rows = conn.execute("SELECT v.id, v.version, v.status, v.valid_from, v.valid_to, v.definition FROM process.process_versions v "
                        "JOIN process.processes p ON p.id = v.process_id WHERE p.stable_key = %s ORDER BY v.version DESC",
                        (key,)).fetchall()
    return [{"version_id": str(i), "version": n, "status": s, "valid_from": f.isoformat() if f else None,
             "valid_to": t.isoformat() if t else None, "steps": len(d["steps"]), "imported_by": d["_meta"]["imported_by"]}
            for i, n, s, f, t, d in rows]


def compare_with_reference(conn: Any, version_id: str, reference: str, root: Path = ROOT) -> dict:
    row = conn.execute("SELECT definition FROM process.process_versions WHERE id = %s", (version_id,)).fetchone()
    if row is None:
        raise LibraryError(f"no process version {version_id}")
    if str(root / "tools") not in sys.path:
        sys.path.insert(0, str(root / "tools"))
    import ev_kb_model
    ref = ev_kb_model.load_model(root)["processes"].get(reference)
    if ref is None:
        raise LibraryError(f"unknown reference process {reference!r}")
    return cmp.compare(_graph_from_json(row[0]), pdef.of_reference(ref))


def overview(conn: Any, root: Path = ROOT, limit: int = 50) -> list[dict]:
    """Company processes with their versions (newest first) and the F6-04 checks of the newest version, for the site
    (F5-14a); reads only."""
    from evplatform.process import validate as pval
    if str(root / "tools") not in sys.path:
        sys.path.insert(0, str(root / "tools"))
    import ev_kb_model
    model = None
    out = []
    for pid, key, name, domain, team in conn.execute(
            "SELECT id, stable_key, name, domain, owner_team FROM process.processes WHERE scope = 'company' "
            "ORDER BY stable_key LIMIT %s", (max(1, min(int(limit), 200)),)).fetchall():
        rows = conn.execute("SELECT version, status, valid_from, definition FROM process.process_versions "
                            "WHERE process_id = %s ORDER BY version DESC", (pid,)).fetchall()
        check = None
        if rows:
            model = model or ev_kb_model.load_model(root)
            d = rows[0][3]
            check = pval.validate_graph({**d, "transitions": [tuple(t) for t in d["transitions"]]}, model)
            check = {"version": rows[0][0], "summary": check["summary"],
                     "failed": [c["check"] for c in check["checks"] if c["result"] == "fail"]}
        out.append({"process": key, "name": name, "domain": domain, "owner_team": team, "validation": check,
                    "versions": [{"version": v, "status": s, "valid_from": f.isoformat() if f else None,
                                  "steps": len(d["steps"]), "format": d.get("_meta", {}).get("format"),
                                  "imported_by": d.get("_meta", {}).get("imported_by")} for v, s, f, d in rows]})
    return out
