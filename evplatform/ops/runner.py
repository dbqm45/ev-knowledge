"""One run of the platform's scheduled work (plan F3-09, SP-18): the single entry point for a scheduler.

    EV_DB_URL=postgresql://... python -m evplatform.ops.runner [--sync-due HOURS] [--no-sync] [--max-audits N]
                                                               [--budget SECONDS] [--dry-run]

In phase 10 an EventBridge Scheduler rule starts this as an ECS task (RunTask); locally it runs from cron or by hand.
One run does, in order, each step on its own (a failing step is recorded and the next one still runs):

  1. close runs left `running` by a crash (every job ends in a terminal status, F3-10);
  2. source sync of the sources not checked for `--sync-due` hours (default 24; `evplatform.ingest.sync`);
  3. impact analysis of every new document comparison (F9-01; `evplatform.knowledge.impact.record_pending`);
  4. queued and interrupted audit runs, up to `--max-audits` and within `--budget` seconds (`evplatform.audit.worker`);
  5. each finished audit run compared with the previous run of the same scope (F9-02, `evplatform.ops.risks`):
     new findings and problems back after a rejection are stored for the monthly report and the Audit runs view;
  6. a report of what waits for a person: sources `needs_human`, candidate versions, failed extractions, audit runs
     awaiting review. Nothing is decided here.

Two runs never overlap: a run that finds another one holding the lock ends at once (`skipped`). Every run is one
`ops.jobs` row `ops.run` with the result of each step. A queue (SQS) is not needed for this; it comes only if the load
asks for it (F3-09).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import uuid
from typing import Any, Callable

JOB_TYPE = "ops.run"
LOCK = 0x45565255                                   # pg advisory lock key of the runner ("EVRU")


def _step(results: dict, name: str, fn: Callable[[], Any]) -> None:
    t = time.monotonic()
    try:
        results[name] = {"status": "succeeded", "result": fn()}
    except Exception as exc:                         # noqa: BLE001: one failing step does not stop the others
        results[name] = {"status": "failed", "error": f"{type(exc).__name__}: {str(exc)[:300]}"}
    results[name]["seconds"] = round(time.monotonic() - t, 2)


def waiting_for_a_person(conn: Any) -> dict:
    one = lambda sql: conn.execute(sql).fetchone()[0]          # noqa: E731
    return {
        "sources_needs_human": one("SELECT count(*) FROM source.sources WHERE sync_status = 'needs_human'"),
        "candidate_versions": one("SELECT count(*) FROM source.source_versions WHERE status IN ('candidate', 'verified')"),
        "failed_extractions": one("SELECT count(*) FROM ops.jobs j WHERE j.job_type = 'ingest.extract' AND j.status = 'failed' "
                                  "AND NOT EXISTS (SELECT 1 FROM ops.jobs r WHERE r.job_type = j.job_type "
                                  "AND r.status = 'succeeded' AND r.payload->>'retry_of' = j.id::text)"),
        "audits_awaiting_review": one("SELECT count(*) FROM audit.audit_runs WHERE status = 'awaiting_review'"),
    }


def run(conn: Any, *, sync_due: float | None = 24.0, max_audits: int = 5, budget: float = 600.0,
        transport: Any = None, pause: float = 1.0, dry_run: bool = False) -> dict:
    """One run; `sync_due=None` skips the source sync. `transport` is the fetcher transport (tests give a fake one)."""
    from evplatform.audit import worker
    from evplatform.ingest import sync
    from evplatform.knowledge import impact
    from evplatform.ops import risks

    if not conn.execute("SELECT pg_try_advisory_lock(%s)", (LOCK,)).fetchone()[0]:
        return {"status": "skipped", "reason": "another run holds the lock"}
    try:
        if dry_run:
            return {"status": "dry_run",
                    "would_sync": [k for _, k in sync.select_sources(conn, None, sync_due)] if sync_due is not None else [],
                    "waiting_for_a_person": waiting_for_a_person(conn)}
        job_id = str(uuid.uuid4())
        conn.execute("INSERT INTO ops.jobs (id, job_type, status, payload, started_at) VALUES (%s, %s, 'running', %s, now())",
                     (job_id, JOB_TYPE, json.dumps({"sync_due": sync_due, "max_audits": max_audits, "budget": budget})))
        start, steps = time.monotonic(), {}
        _step(steps, "close_interrupted", lambda: {"closed": sync.close_interrupted(conn)})
        if sync_due is not None:
            kw = {"transport": transport} if transport is not None else {}
            _step(steps, "source_sync", lambda: sync.sync(conn, due_hours=sync_due, pause=pause, **kw))
        _step(steps, "impact", lambda: impact.record_pending(conn))

        def audits() -> dict:
            done = []
            while len(done) < max_audits and time.monotonic() - start < budget:
                out = worker.run(conn)
                if out["status"] == "idle":
                    break
                done.append(out)
            return {"runs": done, "stopped_by": "budget" if time.monotonic() - start >= budget else
                    "max_audits" if len(done) >= max_audits else "idle"}
        _step(steps, "audits", audits)
        _step(steps, "regression", lambda: risks.record_pending(conn))
        _step(steps, "waiting_for_a_person", lambda: waiting_for_a_person(conn))
        failed = [k for k, v in steps.items() if v["status"] == "failed"]
        status = "failed" if failed else "succeeded"
        conn.execute("UPDATE ops.jobs SET status = %s, finished_at = now(), result = %s, error = %s WHERE id = %s",
                     (status, json.dumps(steps, default=str), ("failed steps: " + ", ".join(failed)) if failed else None, job_id))
        return {"status": status, "job_id": job_id, "steps": steps}
    finally:
        conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK,))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default=os.environ.get("EV_DB_URL"))
    ap.add_argument("--sync-due", type=float, default=24.0, help="check sources not checked for this many hours")
    ap.add_argument("--no-sync", action="store_true")
    ap.add_argument("--max-audits", type=int, default=5)
    ap.add_argument("--budget", type=float, default=600.0, help="seconds for the audit step")
    ap.add_argument("--dry-run", action="store_true", help="list what would run; change nothing")
    a = ap.parse_args(argv)
    if not a.url:
        ap.error("give --url or set EV_DB_URL")
    import psycopg
    with psycopg.connect(a.url, autocommit=True) as conn:
        out = run(conn, sync_due=None if a.no_sync else a.sync_due, max_audits=a.max_audits, budget=a.budget,
                  dry_run=a.dry_run)
    print(json.dumps(out, indent=2, default=str))
    return 1 if out["status"] == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
