"""New risks between audit runs (plan F9-02): each finished run compared with the previous run of the same scope.

The job runner calls `record_pending` after the audit step. For every run that ended (`awaiting_review` or `completed`)
and has no comparison yet, it finds the previous finished run with the same scope key and stores the result of
`evplatform.audit.compare.compare` as one `ops.jobs` row `audit.regression` (payload: the two run ids; result: the
summary, the new signatures and the signatures that stay although a reviewer rejected them before). A run with no
earlier run of its scope gets a row with `previous: null`, so it is not compared again.

The scope key is the audit type plus the protocol, the reference process and the repository or component of the scope
(the input file is not part of it: the same check on a new trace is the same scope). Runs of other scopes are never
compared. Nothing is sent: the monthly report and the Audit runs view read these rows; notifications wait for F3-08.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any

JOB_TYPE = "audit.regression"
FINISHED = ("awaiting_review", "completed")
KEY_FIELDS = ("protocol", "process", "repository", "component")


def scope_key(audit_type: str, scope: dict | None) -> str:
    scope = scope or {}
    return json.dumps([audit_type] + [scope.get(k) for k in KEY_FIELDS])


def record_pending(conn: Any, limit: int = 50) -> dict:
    from evplatform.audit import compare

    pending = conn.execute(
        "SELECT r.id, r.audit_type, r.scope, r.created_at FROM audit.audit_runs r WHERE r.status = ANY(%s) "
        "AND NOT EXISTS (SELECT 1 FROM ops.jobs j WHERE j.job_type = %s AND j.payload->>'later' = r.id::text) "
        "ORDER BY r.created_at LIMIT %s", (list(FINISHED), JOB_TYPE, max(1, int(limit)))).fetchall()
    done = []
    for rid, atype, scope, created in pending:
        key = scope_key(atype, scope)
        previous = None
        for pid, ptype, pscope in conn.execute(
                "SELECT id, audit_type, scope FROM audit.audit_runs WHERE status = ANY(%s) AND audit_type = %s "
                "AND created_at < %s AND id <> %s ORDER BY created_at DESC LIMIT 200",
                (list(FINISHED), atype, created, rid)).fetchall():
            if scope_key(ptype, pscope) == key:
                previous = pid
                break
        if previous is None:
            result: dict[str, Any] = {"previous": None, "note": "No earlier finished run of this scope."}
        else:
            c = compare.compare(conn, previous, rid)
            result = {"previous": str(previous), "summary": c["summary"],
                      "new": [{"signature": e["signature"], "title": e["title"], "later": e["later"]} for e in c["new"]],
                      "stays_after_rejection": [e["signature"] for e in c["stays"]
                                                if "reject" in e.get("earlier_decisions", [])],
                      "notes": c["notes"]}
        conn.execute("INSERT INTO ops.jobs (id, job_type, status, payload, result, started_at, finished_at) "
                     "VALUES (%s, %s, 'succeeded', %s, %s, now(), now())",
                     (str(uuid.uuid4()), JOB_TYPE, json.dumps({"later": str(rid), "scope_key": key}),
                      json.dumps(result)))
        done.append({"audit_run_id": str(rid), "previous": result["previous"],
                     "new": len(result.get("new", []))})
    return {"compared": done}


def for_runs(conn: Any, run_ids: list[str]) -> dict[str, dict]:
    """The stored comparison of each run (by its id), for the Audit runs view."""
    if not run_ids:
        return {}
    rows = conn.execute("SELECT payload->>'later', result FROM ops.jobs WHERE job_type = %s "
                        "AND payload->>'later' = ANY(%s)", (JOB_TYPE, list(run_ids))).fetchall()
    return {r: res for r, res in rows}


def between(conn: Any, start: datetime, end: datetime) -> list[dict]:
    """Comparisons stored in [start, end) that found new signatures or problems back after a rejection."""
    out = []
    for later, res, created in conn.execute(
            "SELECT payload->>'later', result, created_at FROM ops.jobs WHERE job_type = %s AND created_at >= %s "
            "AND created_at < %s ORDER BY created_at", (JOB_TYPE, start, end)).fetchall():
        if res.get("previous") and (res.get("new") or res.get("stays_after_rejection")):
            out.append({"audit_run_id": later, "previous": res["previous"], "new": res.get("new", []),
                        "stays_after_rejection": res.get("stays_after_rejection", []),
                        "compared_at": created.isoformat()})
    return out
