"""The audit worker (plan F5-07a, variant B of decision D-01): an audit is an asynchronous job with checkpoints that ends
with a person, never with an automatic verdict.

    python -m evplatform.audit.worker create TRACE.json --protocol ocpp-2.0.1 [--process cold-boot] --by USER
    python -m evplatform.audit.worker create EXCHANGE.json --type ocpi_exchange --protocol ocpi-2.3.0 --by USER
    python -m evplatform.audit.worker create EXCHANGE.json --type cdr_reconciliation --protocol ocpi-2.3.0
        [--ocpp-protocol ocpp-2.0.1] [--energy-tolerance-wh 10] [--time-tolerance-s 60] --by USER
    python -m evplatform.audit.worker run [--run ID]          one queued or interrupted run (or the given one)
    python -m evplatform.audit.worker status ID
    python -m evplatform.audit.worker cancel ID --by USER
    python -m evplatform.audit.worker complete ID --by REVIEWER

Lifecycle of `audit.audit_runs`: queued → running → awaiting_review → completed (or failed, cancelled).
- `create` stores the scope and a pointer to the input (its path and SHA-256), not the input: a trace can hold tokens.
  Audit types: `message_trace` (OCPP frames, evplatform/audit/rules.py), `ocpi_exchange` and `cdr_reconciliation`
  (a recorded OCPI exchange and its CDRs against an OCPP trace, evplatform/audit/roaming_audit.py).
- `run` claims one run (several workers never take the same one), checks that the input still has its SHA-256, runs the
  deterministic rules, writes the findings in batches and records a checkpoint after each batch.
  A run that stopped half way (the process died) continues from its checkpoint; a finding already written is not
  written twice. Regression test proposals are added (F8-07). The run ends in `awaiting_review`.
- The queue and the checkpoints live in `audit.audit_runs` (migration 0017): audit code writes only to `audit`.
- `complete` needs a user with the role `reviewer` and no finding left `open`: every finding was reviewed (F8-05).
The MCP tools stay read-only: they can show a run (`ev_audit_status`), not start one.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import uuid
from collections import Counter
from pathlib import Path
from typing import Any, Callable

from evplatform.audit import findings as fm
from evplatform.audit import rules

BATCH = 50
STALE = "1 hour"                                  # a running audit with no checkpoint for this long was interrupted


class WorkerError(ValueError):
    pass


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def create(conn: Any, trace_path: Path, protocol: str, *, process: str | None = None, requested_by: str | None = None,
           audit_type: str = "message_trace", options: dict | None = None) -> dict:
    from evplatform.audit import roaming_audit as ra
    if audit_type == "message_trace":
        if protocol not in rules.PROTOCOLS:
            raise WorkerError(f"unknown protocol {protocol!r}: {', '.join(rules.PROTOCOLS)}")
    elif audit_type in ra.AUDIT_TYPES:
        if protocol not in ra.OCPI_PROTOCOLS:
            raise WorkerError(f"an OCPI audit needs the protocol {' or '.join(ra.OCPI_PROTOCOLS)}, not {protocol!r}")
        if process:
            raise WorkerError("an OCPI audit has no reference process")
        if (options or {}).get("ocpp_protocol") not in (None, *rules.PROTOCOLS):
            raise WorkerError(f"unknown OCPP protocol {options['ocpp_protocol']!r}: {', '.join(rules.PROTOCOLS)}")
    else:
        raise WorkerError(f"unknown audit type {audit_type!r}: message_trace, {', '.join(ra.AUDIT_TYPES)}")
    path = Path(trace_path).resolve()
    if not path.is_file():
        raise WorkerError(f"{path.name}: no such file")
    user = None
    if requested_by:
        row = conn.execute("SELECT id FROM iam.users WHERE external_id = %s", (requested_by,)).fetchone()
        user = row[0] if row else None
    run_id = str(uuid.uuid4())
    scope = {"protocol": protocol, "process": process, "input": {"path": str(path), "name": path.name, "sha256": _sha(path)},
             "requested_by": requested_by}
    opts = {k: v for k, v in (options or {}).items() if v is not None}
    if opts and audit_type == "cdr_reconciliation":
        scope["options"] = opts
    conn.execute("INSERT INTO audit.audit_runs (id, audit_type, scope, status, requested_by) "
                 "VALUES (%s, %s, %s, 'queued', %s)", (run_id, audit_type, json.dumps(scope), user))
    return {"audit_run_id": run_id, "status": "queued"}


def _claim(conn: Any, run_id: str | None) -> tuple | None:
    """A queued run, or a running one with no checkpoint for STALE (interrupted). Locked so two workers never take the
    same run."""
    where = "id = %s" if run_id else (f"(status = 'queued' OR (status = 'running' AND "
                                      f"coalesce(heartbeat_at, started_at) < now() - interval '{STALE}'))")
    args: tuple = (run_id,) if run_id else ()
    return conn.execute(f"SELECT id, status, scope, checkpoint, audit_type FROM audit.audit_runs WHERE {where} "
                        "ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED", args).fetchone()


def _checkpoint(conn: Any, rid: Any, state: dict) -> None:
    conn.execute("UPDATE audit.audit_runs SET checkpoint = %s, heartbeat_at = now() WHERE id = %s", (json.dumps(state), rid))


def run(conn: Any, run_id: str | None = None, root: Path = rules.ROOT, *, batch: int = BATCH, use_schemas: bool = True,
        after_batch: Callable[[dict], None] | None = None) -> dict:
    """Processes one run to `awaiting_review`. `after_batch` is called after each checkpoint (tests use it to stop);
    `use_schemas=False` checks against the definitions of the base only, as `rules.audit_trace` does."""
    with conn.transaction():
        row = _claim(conn, run_id)
        if row is None:
            return {"status": "idle", "note": "no queued or interrupted audit run"}
        rid, status, scope, state, audit_type = row
        if status not in ("queued", "running"):
            raise WorkerError(f"run {rid} is {status}; only a queued or interrupted run is processed")
        conn.execute("UPDATE audit.audit_runs SET status = 'running', started_at = coalesce(started_at, now()), "
                     "heartbeat_at = now() WHERE id = %s", (rid,))
    state = dict(state or {"stage": "input", "written": 0})
    state["resumed"] = state.get("stage") != "input"
    try:
        inp = scope["input"]
        path = Path(inp["path"])
        if not path.is_file() or _sha(path) != inp["sha256"]:
            raise WorkerError(f"the input {inp['name']} is missing or changed since the run was created (SHA-256)")
        data = json.loads(path.read_text(encoding="utf-8"))
        if audit_type == "message_trace":
            result = rules.audit_trace(data, scope["protocol"], scope.get("process"), inp["name"], root,
                                       use_schemas=use_schemas)
        else:
            from evplatform.audit import roaming_audit as ra
            result = ra.audit_input(audit_type, data, scope, inp["name"], root)
        if "error" in result:
            raise WorkerError(result["error"])
        found = result["findings"]
        have = Counter(k for (k,) in conn.execute("SELECT finding_key FROM audit.audit_findings WHERE audit_run_id = %s",
                                                  (rid,)).fetchall())
        have -= Counter(f.finding_key for f in found[:state.get("written", 0)])   # those before the checkpoint
        state.update({"stage": "findings", "total": len(found), "by_rule": result["by_rule"]})
        for i in range(state.get("written", 0), len(found), batch):
            for f in found[i:i + batch]:
                if have[f.finding_key]:                 # written before an interruption: not written twice
                    have[f.finding_key] -= 1
                else:
                    fm.record(conn, rid, f)
            state["written"] = min(i + batch, len(found))
            _checkpoint(conn, rid, state)
            if after_batch:
                after_batch(state)
        state["stage"] = "proposals"
        _checkpoint(conn, rid, state)
        from evplatform.audit import regression
        state["proposals"] = regression.propose_for_run(conn, rid, root).get("proposed", 0)
        state["stage"] = "awaiting_review"
        conn.execute("UPDATE audit.audit_runs SET status = 'awaiting_review', checkpoint = %s, heartbeat_at = now() "
                     "WHERE id = %s", (json.dumps(state), rid))
    except WorkerError as exc:
        _fail(conn, rid, state, str(exc))
        return {"audit_run_id": str(rid), "status": "failed", "error": str(exc)}
    except Exception as exc:
        _fail(conn, rid, state, f"{type(exc).__name__}: {exc}")
        raise
    return {"audit_run_id": str(rid), "status": "awaiting_review", "findings": state["total"],
            "resumed": state["resumed"], "proposals": state["proposals"]}


def _fail(conn: Any, rid: Any, state: dict, error: str) -> None:
    conn.execute("UPDATE audit.audit_runs SET status = 'failed', completed_at = now(), error = %s, checkpoint = %s "
                 "WHERE id = %s", (error[:500], json.dumps(state), rid))


def status(conn: Any, run_id: str) -> dict:
    try:
        run_id = str(uuid.UUID(str(run_id)))
    except ValueError:
        return {"error": f"{str(run_id)[:40]!r} is not an audit run id (a UUID)", "code": "NOT_FOUND"}
    row = conn.execute("SELECT status, audit_type, scope, started_at, completed_at, heartbeat_at, checkpoint, error "
                       "FROM audit.audit_runs WHERE id = %s", (run_id,)).fetchone()
    if row is None:
        return {"error": f"no audit run {run_id}", "code": "NOT_FOUND"}
    st, typ, scope, started, done, beat, res, err = row
    counts = dict(conn.execute("SELECT status, count(*) FROM audit.audit_findings WHERE audit_run_id = %s GROUP BY status",
                               (run_id,)).fetchall())
    inp = {k: v for k, v in scope.get("input", {}).items() if k != "path"}       # no local paths in a result
    return {"audit_run_id": run_id, "run_status": st, "audit_type": typ,
            "scope": {"protocol": scope.get("protocol"), "process": scope.get("process"), "input": inp},
            "started_at": started.isoformat() if started else None, "completed_at": done.isoformat() if done else None,
            "heartbeat_at": beat.isoformat() if beat else None, "checkpoint": res, "error": err,
            "findings_by_status": counts,
            "next_step": {"queued": "a worker runs it", "running": "a worker is running it (or resumes it)",
                          "awaiting_review": "a reviewer decides every open finding, then completes the run",
                          "completed": None, "failed": "see error", "cancelled": None}.get(st)}


def recent(conn: Any, limit: int = 20) -> list[dict]:
    """The newest audit runs with their state and findings by review status (the reports page, F5-14a); reads only."""
    rows = conn.execute(
        "SELECT r.id, r.audit_type, r.status, r.scope, r.created_at, r.completed_at, r.error, "
        "coalesce((SELECT jsonb_object_agg(s, n) FROM (SELECT status s, count(*) n FROM audit.audit_findings f "
        "WHERE f.audit_run_id = r.id GROUP BY status) x), '{}') "
        "FROM audit.audit_runs r ORDER BY r.created_at DESC LIMIT %s", (max(1, min(int(limit), 100)),)).fetchall()
    return [{"audit_run_id": str(i), "audit_type": t, "run_status": st, "protocol": sc.get("protocol"),
             "process": sc.get("process"), "input": (sc.get("input") or {}).get("name") or sc.get("trace"),
             "created_at": c.isoformat() if c else None, "completed_at": d.isoformat() if d else None,
             "error": e, "findings_by_status": f} for i, t, st, sc, c, d, e, f in rows]


def cancel(conn: Any, run_id: str, actor: str) -> dict:
    if not actor or not actor.strip():
        raise WorkerError("a cancellation needs the person who makes it")
    row = conn.execute("UPDATE audit.audit_runs SET status = 'cancelled', completed_at = now(), error = %s WHERE id = %s "
                       "AND status IN ('queued', 'running', 'awaiting_review') RETURNING id",
                       (f"cancelled by {actor.strip()}", run_id)).fetchone()
    if row is None:
        raise WorkerError(f"run {run_id} is not queued, running or awaiting review; it cannot be cancelled")
    return {"audit_run_id": run_id, "status": "cancelled"}


def complete(conn: Any, run_id: str, actor: str) -> dict:
    from evplatform.ingest.pipeline import is_reviewer
    if not is_reviewer(conn, actor or ""):
        raise WorkerError("completing an audit needs a user with the role 'reviewer'")
    with conn.transaction():
        row = conn.execute("SELECT status FROM audit.audit_runs WHERE id = %s FOR UPDATE", (run_id,)).fetchone()
        if row is None or row[0] != "awaiting_review":
            raise WorkerError(f"run {run_id} is not awaiting review ({row[0] if row else 'not found'})")
        open_n = conn.execute("SELECT count(*) FROM audit.audit_findings WHERE audit_run_id = %s AND status = 'open'",
                              (run_id,)).fetchone()[0]
        if open_n:
            raise WorkerError(f"{open_n} findings are still open: each needs a review decision first (F8-05)")
        conn.execute("UPDATE audit.audit_runs SET status = 'completed', completed_at = now() WHERE id = %s", (run_id,))
    return {"audit_run_id": run_id, "status": "completed"}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default=os.environ.get("EV_DB_URL"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create")
    c.add_argument("trace", type=Path)
    c.add_argument("--type", default="message_trace", choices=("message_trace", "ocpi_exchange", "cdr_reconciliation"))
    c.add_argument("--protocol", required=True, help="ocpp-1.6, ocpp-2.0.1, ocpp-2.1; ocpi-2.3.0 or ocpi-2.2.1 for OCPI")
    c.add_argument("--process")
    c.add_argument("--ocpp-protocol", help="cdr_reconciliation: the protocol of the OCPP frames (default ocpp-2.0.1)")
    c.add_argument("--energy-tolerance-wh", type=float)
    c.add_argument("--time-tolerance-s", type=float)
    c.add_argument("--by", required=True)
    r = sub.add_parser("run")
    r.add_argument("--run")
    for name in ("status", "cancel", "complete"):
        p = sub.add_parser(name)
        p.add_argument("id")
        if name != "status":
            p.add_argument("--by", required=True)
    a = ap.parse_args(argv)
    if not a.url:
        ap.error("give --url or set EV_DB_URL")
    import psycopg
    with psycopg.connect(a.url, autocommit=True) as conn:
        try:
            out = {"create": lambda: create(conn, a.trace, a.protocol, process=a.process, requested_by=a.by,
                                            audit_type=a.type,
                                            options={"ocpp_protocol": a.ocpp_protocol,
                                                     "energy_tolerance_wh": a.energy_tolerance_wh,
                                                     "time_tolerance_s": a.time_tolerance_s}),
                   "run": lambda: run(conn, a.run),
                   "status": lambda: status(conn, a.id),
                   "cancel": lambda: cancel(conn, a.id, a.by),
                   "complete": lambda: complete(conn, a.id, a.by)}[a.cmd]()
        except WorkerError as exc:
            print(json.dumps({"error": str(exc)}))
            return 1
    print(json.dumps(out, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
