"""Impact analysis from a change of a standard to records, processes, tests and components (plan F9-01).

The change is either the latest comparison of an ingested document (`ops.jobs` of type `ingest.compare`, its section
diff) or a list of locators given by a person. From it, deterministically and without a model:

1. direct: records whose source tags cite a changed, removed, added or renumbered section, its parent or its child
   (the same rule as `ev_related_requirements`, evplatform/ingest/sections.py `impact`);
2. derived: records that use a directly affected record through the explicit references of the index build
   (`knowledge.entity_refs`, followed backwards: a process that uses a changed message), up to `depth` steps;
3. processes: the affected records of kind `process`, with the reason;
4. tests: OCA test cases linked to an affected requirement (`process.requirement_test_links`, with the link status);
5. components: components linked to an affected requirement or process (`process.*_component_links`). There are none
   until the architecture is indexed (phase 7); the result says so instead of guessing.

Every item is a candidate for a re-check by a person, not a proof that it changed. Rejected links are left out.

    python -m evplatform.knowledge.impact 201-P2 [--locator B01.FR.01 ...] [--depth 2]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

from evplatform.ingest import queries
from evplatform.ingest import sections as sec

MAX_DEPTH = 3
MAX_LOCATORS = 50
MAX_ITEMS = 500

WALK_IN = """
WITH RECURSIVE b AS (SELECT id FROM knowledge.index_builds WHERE status = 'current'),
start AS (
  SELECT e.id, e.kind || ':' || e.key AS origin FROM knowledge.entities e JOIN b ON e.build_id = b.id
  WHERE (e.kind || ':' || e.key) = ANY(%(starts)s)),
walk(id, depth, via) AS (
  SELECT id, 0, origin FROM start
  UNION
  SELECT r.from_entity, w.depth + 1, w.via
  FROM walk w JOIN knowledge.entity_refs r ON r.to_entity = w.id JOIN b ON r.build_id = b.id
  WHERE w.depth < %(depth)s)
SELECT e.kind, e.key, e.title, min(w.depth), array_agg(DISTINCT w.via ORDER BY w.via)
FROM walk w JOIN knowledge.entities e ON e.id = w.id
WHERE w.depth > 0
GROUP BY e.kind, e.key, e.title
ORDER BY min(w.depth), e.kind COLLATE "C", e.key COLLATE "C"
LIMIT %(limit)s
"""

TESTS = """
SELECT r.req_key, l.test_ref, l.link_status, t.title
FROM process.requirement_test_links l
JOIN knowledge.requirements r ON r.id = l.requirement_id
JOIN knowledge.entities e ON e.id = r.entity_id
JOIN knowledge.index_builds b ON b.id = e.build_id AND b.status = 'current'
LEFT JOIN knowledge.entities t ON t.build_id = b.id AND t.kind = 'test_case'
  AND 'oca:' || t.key = l.test_ref
WHERE e.kind = 'requirement' AND e.key = ANY(%(reqs)s) AND l.link_status <> 'rejected'
ORDER BY l.test_ref COLLATE "C", r.req_key COLLATE "C"
"""

COMPONENTS = """
SELECT 'requirement', r.req_key, c.name, l.link_status
FROM process.requirement_component_links l JOIN knowledge.requirements r ON r.id = l.requirement_id
JOIN architecture.components c ON c.id = l.component_id
WHERE r.req_key = ANY(%(reqs)s) AND l.link_status <> 'rejected'
UNION ALL
SELECT 'process', p.stable_key, c.name, l.link_status
FROM process.process_component_links l JOIN process.process_versions v ON v.id = l.process_version_id
JOIN process.processes p ON p.id = v.process_id JOIN architecture.components c ON c.id = l.component_id
WHERE p.stable_key = ANY(%(procs)s) AND l.link_status <> 'rejected'
ORDER BY 1, 2, 3
"""


def _latest_compare(conn: Any, document: str, job_id: str | None) -> tuple[dict | None, dict | None]:
    sql = ("SELECT id::text, status, finished_at, result FROM ops.jobs WHERE job_type = 'ingest.compare' "
           "AND payload->>'doc' = %s AND status = 'succeeded' ")
    args: tuple = (document,)
    if job_id:
        sql += "AND id::text = %s "
        args += (job_id,)
    row = conn.execute(sql + "ORDER BY created_at DESC LIMIT 1", args).fetchone()
    if not row:
        return None, None
    jid, status, finished, result = row
    return {"job_id": jid, "finished_at": finished.isoformat() if finished else None}, (result or {}).get("diff") or {}


def analyse(conn: Any, document: str, locators: list[str] | None = None, job_id: str | None = None,
            depth: int = 2) -> dict:
    if not 0 <= depth <= MAX_DEPTH:
        return {"error": f"invalid depth {depth}; use 0 to {MAX_DEPTH}"}
    locators = [str(x).strip() for x in locators or [] if str(x).strip()]
    if len(locators) > MAX_LOCATORS:
        return {"error": f"at most {MAX_LOCATORS} locators"}
    if locators and job_id:
        return {"error": "give either locators or job_id, not both"}
    if locators:
        basis: dict = {"locators": locators}
        diff = sec.Diff(added=[], removed=[], changed=locators, renumbered=[], unchanged=0)
    else:
        run, d = _latest_compare(conn, document, job_id)
        if run is None:
            return {"error": (f"no finished comparison of {document}" + (f" with job id {job_id}" if job_id else "") +
                              "; ingest a new version first or give the changed locators"), "document": document}
        basis = {"ingest_run": run}
        diff = sec.Diff(added=list(d.get("added") or []), removed=list(d.get("removed") or []),
                        changed=list(d.get("changed") or []),
                        renumbered=[tuple(x) for x in d.get("renumbered") or []], unchanged=int(d.get("unchanged") or 0))
    changes = {"added": len(diff.added), "removed": len(diff.removed), "changed": len(diff.changed),
               "renumbered": len(diff.renumbered)}

    hits = sec.impact(diff, document, queries._cited(conn, document))
    direct: dict[tuple, dict] = {}
    for h in hits:
        e = direct.setdefault((h["kind"], h["key"]), {"kind": h["kind"], "key": h["key"], "reasons": []})
        reason = {"cites": h["cites"], "section": h["changed_section"], "change": h["change"], "relation": h["relation"]}
        if reason not in e["reasons"]:
            e["reasons"].append(reason)
    direct_list = sorted(direct.values(), key=lambda r: (r["kind"], r["key"]))

    derived = []
    if direct and depth:
        starts = [f"{k}:{key}" for k, key in direct]
        for kind, key, title, dist, via in conn.execute(WALK_IN, {"starts": starts, "depth": depth,
                                                                  "limit": MAX_ITEMS + 1}).fetchall():
            if (kind, key) in direct:
                continue
            derived.append({"kind": kind, "key": key, "title": title, "depth": dist, "depends_on": list(via)})
    truncated = len(derived) > MAX_ITEMS
    derived = derived[:MAX_ITEMS]

    affected = [(r["kind"], r["key"]) for r in direct_list] + [(r["kind"], r["key"]) for r in derived]
    reqs = sorted({k for kind, k in affected if kind == "requirement"})
    procs = sorted({k for kind, k in affected if kind == "process"})
    processes = []
    for kind, key in affected:
        if kind != "process":
            continue
        if (kind, key) in direct:
            why = "cites a changed section: " + ", ".join(sorted({x["cites"] for x in direct[(kind, key)]["reasons"]}))
        else:
            d = next(d for d in derived if d["kind"] == kind and d["key"] == key)
            why = f"depends on {', '.join(d['depends_on'])} through {d['depth']} reference(s)"
        processes.append({"process": key, "why": why})

    tests: dict[str, dict] = {}
    if reqs:
        for req, ref, status, title in conn.execute(TESTS, {"reqs": reqs}).fetchall():
            t = tests.setdefault(ref, {"test": ref, "title": title, "link_status": status, "requirements": []})
            t["requirements"].append(req)
            if status == "confirmed":
                t["link_status"] = "confirmed"
    components = [{"via": kind, "key": key, "component": name, "link_status": status}
                  for kind, key, name, status in conn.execute(COMPONENTS, {"reqs": reqs, "procs": procs}).fetchall()]
    notes = ["Every item is a candidate for a re-check by a person, not a proof that it changed."]
    if not components:
        notes.append("No component is linked to the affected records: the architecture is not indexed yet (plan phase 7). "
                     "This does not mean that no component is affected.")
    if not hits:
        notes.append("No record of this base cites the changed sections; the base may still not cover them.")
    return {"document": document, "basis": basis, "changes": changes,
            "summary": {"direct": len(direct_list), "derived": len(derived), "processes": len(processes),
                        "requirements": len(reqs), "tests": len(tests), "components": len(components)},
            "direct": direct_list, "derived": derived, "processes": processes,
            "tests": sorted(tests.values(), key=lambda t: t["test"]), "components": components,
            "truncated": truncated, "notes": notes}


JOB_TYPE = "impact.analysis"


def record_pending(conn: Any, limit: int = 20, depth: int = 2) -> dict:
    """Runs `analyse` for every finished document comparison (`ingest.compare` with a section diff) that has no impact
    analysis yet, and stores each result as an `ops.jobs` row `impact.analysis` (payload: the comparison job). Called
    after ingest by the job runner (evplatform/ops/runner.py), so a new version always comes with its impact; a person
    reviews it. Nothing is sent anywhere (notifications are F3-08)."""
    import uuid

    rows = conn.execute(
        "SELECT c.id::text, c.payload->>'doc' FROM ops.jobs c WHERE c.job_type = 'ingest.compare' AND c.status = 'succeeded' "
        "AND c.result ? 'diff' AND NOT EXISTS (SELECT 1 FROM ops.jobs a WHERE a.job_type = %s "
        "AND a.payload->>'compare_job' = c.id::text AND a.status = 'succeeded') ORDER BY c.created_at LIMIT %s",
        (JOB_TYPE, max(1, int(limit)))).fetchall()
    done = []
    for compare_job, doc in rows:
        jid = str(uuid.uuid4())
        conn.execute("INSERT INTO ops.jobs (id, job_type, status, payload, started_at) VALUES (%s, %s, 'running', %s, now())",
                     (jid, JOB_TYPE, json.dumps({"compare_job": compare_job, "doc": doc, "depth": depth})))
        try:
            out = analyse(conn, doc, job_id=compare_job, depth=depth)
            if "error" in out:
                raise ValueError(out["error"])
        except Exception as exc:                       # noqa: BLE001: the row always ends in a terminal status
            conn.execute("UPDATE ops.jobs SET status = 'failed', finished_at = now(), error = %s WHERE id = %s",
                         (f"{type(exc).__name__}: {exc}"[:500], jid))
            done.append({"document": doc, "compare_job": compare_job, "status": "failed"})
            continue
        conn.execute("UPDATE ops.jobs SET status = 'succeeded', finished_at = now(), result = %s WHERE id = %s",
                     (json.dumps(out), jid))
        done.append({"document": doc, "compare_job": compare_job, "status": "succeeded", "summary": out["summary"]})
    return {"analysed": done}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("document")
    ap.add_argument("--locator", action="append", dest="locators")
    ap.add_argument("--job-id")
    ap.add_argument("--depth", type=int, default=2)
    ap.add_argument("--db", default=os.environ.get("EV_DB_URL"))
    a = ap.parse_args(argv)
    if not a.db:
        sys.stderr.write("EV_DB_URL is not set\n")
        return 2
    import psycopg
    with psycopg.connect(a.db, options="-c default_transaction_read_only=on") as conn:
        out = analyse(conn, a.document, a.locators, a.job_id, a.depth)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 1 if "error" in out else 0


if __name__ == "__main__":
    raise SystemExit(main())
