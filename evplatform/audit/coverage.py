"""Requirement coverage of an audit run (plan F8-04; specification 03 section 8, steps 2 and 6).

For each requirement in scope the evidence a caller collected (code, API, configuration, test, log; the same Evidence
as findings) gives a coverage status, by fixed rules and without a model:

- `source_unavailable`: the requirement depends on a document the base cannot check (`sources/niedostepne.yaml`);
- `missing`: no evidence from the system. This is missing evidence, never a violation: a `missing_evidence` finding;
- `covered`: supporting evidence of the implementation (code, API or configuration) and of its verification (test or
  log), nothing refuting;
- `partial`: supporting evidence of one of the two only, nothing refuting;
- `unknown`: some evidence refutes the requirement. A person decides: a `potential_issue` finding, never a
  `confirmed_violation` (that needs a review and normative evidence, F8-01, F8-05).

Assumption, to be confirmed by a reviewer: automated findings start with severity `informational`; a reviewer sets the
severity. Severity is never derived from confidence.

    python -m evplatform.audit.coverage --topic cold-boot --evidence evidence.yaml
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from pathlib import Path
from typing import Any

from evplatform.audit import findings as fm

IMPLEMENTATION = ("code", "api", "configuration")
VERIFICATION = ("test", "log")
STATUSES = ("covered", "partial", "missing", "unknown", "source_unavailable")
ASSUMPTIONS = ["Automated coverage findings start with severity informational; a reviewer sets the severity.",
               "A requirement that depends on an unavailable document is source_unavailable whatever the evidence."]

REQUIREMENTS = """
SELECT r.req_key, r.topic, r.kind,
       coalesce(array_agg(DISTINCT u.title) FILTER (WHERE u.id IS NOT NULL), '{}')
FROM knowledge.requirements r
JOIN knowledge.entities e ON e.id = r.entity_id
JOIN knowledge.index_builds b ON b.id = e.build_id AND b.status = 'current'
LEFT JOIN knowledge.entity_sources s ON s.entity_id = e.id
LEFT JOIN source.unavailable_documents u ON u.id = s.unavailable_id
WHERE r.status <> 'withdrawn'
  AND (%(topics)s::text[] IS NULL OR r.topic = ANY(%(topics)s::text[]))
  AND (%(keys)s::text[] IS NULL OR r.req_key = ANY(%(keys)s::text[]))
GROUP BY r.req_key, r.topic, r.kind
ORDER BY r.topic COLLATE "C", r.req_key COLLATE "C"
"""


def load_requirements(conn: Any, topics: list[str] | None = None, keys: list[str] | None = None) -> list[dict]:
    rows = conn.execute(REQUIREMENTS, {"topics": topics or None, "keys": keys or None}).fetchall()
    return [{"key": k, "topic": t, "kind": kind, "unavailable": sorted(u)} for k, t, kind, u in rows]


def assess(req: dict, evidence: list[fm.Evidence]) -> dict:
    """Coverage of one requirement. Raises ValueError for evidence that breaks the evidence rules."""
    for e in evidence:
        bad = fm.evidence_problems(e)
        if bad:
            raise ValueError(f"{req['key']}: {'; '.join(bad)}")
    system = [e for e in evidence if e.evidence_type in IMPLEMENTATION + VERIFICATION]
    supports = {e.evidence_type for e in system if e.supports_or_refutes == "supports"}
    refutes = [e for e in system if e.supports_or_refutes == "refutes"]
    finding = None
    if req.get("unavailable"):
        status = "source_unavailable"
    elif not system:
        status = "missing"
        finding = fm.Finding(
            finding_key=f"coverage:{req['key']}", classification="missing_evidence", severity="informational",
            confidence=1.0, evidence_level="observed", title=f"No evidence for requirement {req['key']}",
            description=(f"No code, API, configuration, test or log evidence was given for requirement {req['key']} "
                         f"({req.get('kind')}). This is missing evidence, not a violation."),
            evidence=[e for e in evidence if e.evidence_type in ("standard", "document")])
    elif refutes:
        status = "unknown"
        finding = fm.Finding(
            finding_key=f"coverage:{req['key']}", classification="potential_issue", severity="informational",
            confidence=0.5, evidence_level="observed", title=f"Evidence refutes requirement {req['key']}",
            description=(f"{len(refutes)} piece(s) of evidence refute requirement {req['key']}. A person decides whether "
                         "this is a violation."),
            evidence=list(evidence))
    elif supports & set(IMPLEMENTATION) and supports & set(VERIFICATION):
        status = "covered"
    else:
        status = "partial"
    summary = {"evidence": [{"type": e.evidence_type, "supports_or_refutes": e.supports_or_refutes,
                             "source_ref": e.source_ref, "locator": e.locator, "excerpt_hash": e.excerpt_hash}
                            for e in evidence]}
    if req.get("unavailable"):
        summary["unavailable"] = req["unavailable"]
    return {"requirement": req["key"], "status": status, "evidence": summary, "finding": finding}


def record(conn: Any, audit_run_id: Any, assessments: list[dict]) -> dict:
    """Writes the coverage rows and their findings in one transaction; returns the counts."""
    from psycopg.types.json import Jsonb

    counts = {s: 0 for s in STATUSES}
    found = 0
    with conn.transaction():
        for a in assessments:
            rid = conn.execute("SELECT r.id FROM knowledge.requirements r WHERE r.req_key = %s AND r.status <> 'withdrawn' "
                               "ORDER BY r.scope LIMIT 1", (a["requirement"],)).fetchone()
            if rid is None:
                raise ValueError(f"unknown requirement {a['requirement']}")
            conn.execute("INSERT INTO audit.requirement_coverage (audit_run_id, requirement_id, coverage_status, evidence) "
                         "VALUES (%s, %s, %s, %s) ON CONFLICT (audit_run_id, requirement_id) DO UPDATE "
                         "SET coverage_status = EXCLUDED.coverage_status, evidence = EXCLUDED.evidence",
                         (audit_run_id, rid[0], a["status"], Jsonb(a["evidence"])))
            counts[a["status"]] += 1
            if a["finding"] is not None:
                fm.record(conn, audit_run_id, a["finding"])
                found += 1
    return {"coverage": counts, "findings": found}


def _evidence(items: list[dict]) -> list[fm.Evidence]:
    return [fm.Evidence(evidence_type=i.get("type") or i.get("evidence_type"), source_ref=i.get("source_ref") or {},
                        locator=i.get("locator") or {}, supports_or_refutes=i.get("supports_or_refutes", "supports"),
                        excerpt_hash=i.get("excerpt_hash")) for i in items or []]


def run(conn: Any, topics: list[str] | None, keys: list[str] | None, evidence: dict[str, list[dict]]) -> dict:
    """Creates an audit run of type requirement_coverage, assesses every requirement in scope and records the result.
    The run ends in `awaiting_review`: findings wait for a person (F8-05)."""
    reqs = load_requirements(conn, topics, keys)
    if not reqs:
        return {"error": "no requirement in scope"}
    unknown = sorted(set(evidence) - {r["key"] for r in reqs})
    if unknown:
        return {"error": f"evidence for requirements outside the scope: {', '.join(unknown[:10])}"}
    assessments = [assess(r, _evidence(evidence.get(r["key"], []))) for r in reqs]
    from psycopg.types.json import Jsonb
    run_id = uuid.uuid4()
    with conn.transaction():
        conn.execute("INSERT INTO audit.audit_runs (id, audit_type, scope, status, started_at) "
                     "VALUES (%s, 'requirement_coverage', %s, 'running', now())",
                     (run_id, Jsonb({"topics": topics, "requirements": keys})))
        counts = record(conn, run_id, assessments)
        conn.execute("UPDATE audit.audit_runs SET status = 'awaiting_review', completed_at = now() WHERE id = %s",
                     (run_id,))
    return {"audit_run_id": str(run_id), "requirements": len(reqs), **counts, "assumptions": ASSUMPTIONS}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--topic", action="append", dest="topics")
    ap.add_argument("--requirement", action="append", dest="keys")
    ap.add_argument("--evidence", type=Path, help="YAML or JSON: requirement key -> list of evidence")
    ap.add_argument("--db", default=os.environ.get("EV_DB_URL"))
    a = ap.parse_args(argv)
    if not a.db:
        sys.stderr.write("EV_DB_URL is not set\n")
        return 2
    if not (a.topics or a.keys):
        ap.error("give --topic or --requirement")
    evidence: dict = {}
    if a.evidence:
        import yaml
        evidence = yaml.safe_load(a.evidence.read_text(encoding="utf-8")) or {}
    import psycopg
    with psycopg.connect(a.db, autocommit=True) as conn:
        try:
            out = run(conn, a.topics, a.keys, evidence)
        except ValueError as exc:
            out = {"error": str(exc)}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 1 if "error" in out else 0


if __name__ == "__main__":
    raise SystemExit(main())
