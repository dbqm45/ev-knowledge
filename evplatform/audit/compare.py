"""Comparison of two audit runs (plan F9-02, local part): what is new, what is gone and what stays.

Findings are matched by a signature, not by row: for a message trace the rule, the message and the field path of the log
evidence (so the same problem in another trace or at another frame is the same signature); for any other finding its
`finding_key`. For each signature the result gives the number of findings in each run, the statuses in the later run and
the last review decision in the earlier run, so a reviewer sees a problem already rejected or confirmed before. For
requirement coverage it lists the requirements whose status changed. The module only reads.

Scheduling runs, notifying and choosing the components to audit belong to the platform deployment (phase 10, F3-08).
"""
from __future__ import annotations

import json
import sys
from typing import Any


def _run(conn: Any, run_id: Any) -> dict:
    row = conn.execute("SELECT id, audit_type, scope, started_at FROM audit.audit_runs WHERE id = %s",
                       (run_id,)).fetchone()
    if row is None:
        raise ValueError(f"unknown audit run {run_id}")
    return {"id": str(row[0]), "type": row[1], "scope": row[2] or {}, "started_at": row[3]}


def _signatures(conn: Any, run_id: Any) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    rows = conn.execute(
        "SELECT f.id, f.finding_key, f.status, f.title, "
        "       (SELECT e.source_ref FROM audit.finding_evidence e WHERE e.finding_id = f.id AND e.evidence_type = 'log' "
        "        ORDER BY e.id LIMIT 1), "
        "       (SELECT r.decision FROM audit.finding_reviews r WHERE r.finding_id = f.id "
        "        ORDER BY r.decided_at DESC, r.id DESC LIMIT 1) "
        "FROM audit.audit_findings f WHERE f.audit_run_id = %s ORDER BY f.finding_key", (run_id,)).fetchall()
    for fid, key, status, title, log, decision in rows:
        if log and log.get("rule"):
            sig = ":".join(str(x) for x in (log.get("rule"), log.get("message") or "", log.get("path") or ""))
        else:
            sig = key
        out.setdefault(sig, []).append({"status": status, "title": title, "decision": decision})
    return out


def _coverage(conn: Any, run_id: Any) -> dict[str, str]:
    return {k: s for k, s in conn.execute(
        "SELECT r.req_key, c.coverage_status FROM audit.requirement_coverage c JOIN knowledge.requirements r "
        "ON r.id = c.requirement_id WHERE c.audit_run_id = %s", (run_id,)).fetchall()}


def compare(conn: Any, earlier: Any, later: Any) -> dict:
    a, b = _run(conn, earlier), _run(conn, later)
    sa, sb = _signatures(conn, earlier), _signatures(conn, later)

    def entry(sig: str) -> dict:
        before, after = sa.get(sig, []), sb.get(sig, [])
        e: dict[str, Any] = {"signature": sig, "title": (after or before)[0]["title"], "earlier": len(before),
                             "later": len(after)}
        if after:
            e["later_statuses"] = sorted({x["status"] for x in after})
        decisions = [x["decision"] for x in before if x["decision"]]
        if decisions:
            e["earlier_decisions"] = sorted(set(decisions))
        return e

    new = [entry(s) for s in sorted(set(sb) - set(sa))]
    gone = [entry(s) for s in sorted(set(sa) - set(sb))]
    stays = [entry(s) for s in sorted(set(sa) & set(sb))]
    ca, cb = _coverage(conn, earlier), _coverage(conn, later)
    changed = [{"requirement": k, "earlier": ca.get(k), "later": cb.get(k)}
               for k in sorted(set(ca) | set(cb)) if ca.get(k) != cb.get(k)]
    notes = ["A finding that is gone may be fixed, or outside the scope or the input of the later run; check the scopes."]
    if a["type"] != b["type"]:
        notes.append(f"The runs are of different types ({a['type']}, {b['type']}).")
    if a["scope"].get("protocol") != b["scope"].get("protocol"):
        notes.append("The runs check different protocols.")
    return {"earlier": {k: str(v) if k == "started_at" else v for k, v in a.items()},
            "later": {k: str(v) if k == "started_at" else v for k, v in b.items()},
            "summary": {"new": len(new), "gone": len(gone), "stays": len(stays),
                        "stays_after_rejection": sum(1 for e in stays if "reject" in e.get("earlier_decisions", [])),
                        "coverage_changed": len(changed)},
            "new": new, "gone": gone, "stays": stays, "coverage_changes": changed, "notes": notes}


def main(argv: list[str] | None = None) -> int:
    import argparse
    import os

    ap = argparse.ArgumentParser(description="Compare two audit runs (F9-02).")
    ap.add_argument("earlier")
    ap.add_argument("later")
    ap.add_argument("--db", default=os.environ.get("EV_DB_URL"))
    a = ap.parse_args(argv)
    if not a.db:
        sys.stderr.write("EV_DB_URL is not set\n")
        return 2
    import psycopg
    with psycopg.connect(a.db, autocommit=True) as conn:
        print(json.dumps(compare(conn, a.earlier, a.later), ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
