"""Review of a finding by a person (plan F8-05; specification 03 section 8, step 7).

A reviewer (a user with the role `reviewer`) records a decision with a rationale; the finding status follows it:
`approve` → `confirmed`, `reject` → `rejected`, `needs_more_evidence` → `open`. Migration 0015 enforces the same link
between the latest decision and the status, so no other path can change a status without a review.

There is no MCP tool for this: the tools are read-only until callers have an identity (owner decision D-07, plan F2-11).
Until then the reviewer is named explicitly on the command line, by the identifier of the identity provider.

    python -m evplatform.audit.review FINDING_ID --reviewer EXTERNAL_ID --decision approve --rationale "..."
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from typing import Any

DECISIONS = {"approve": "confirmed", "reject": "rejected", "needs_more_evidence": "open"}
MIN_RATIONALE = 10


class ReviewRefused(ValueError):
    pass


def review(conn: Any, finding_id: Any, reviewer_external_id: str, decision: str, rationale: str) -> dict:
    if decision not in DECISIONS:
        raise ReviewRefused(f"decision {decision!r} is not one of {', '.join(DECISIONS)}")
    rationale = (rationale or "").strip()
    if len(rationale) < MIN_RATIONALE:
        raise ReviewRefused(f"a rationale of at least {MIN_RATIONALE} characters is required")
    user = conn.execute(
        "SELECT u.id FROM iam.users u JOIN iam.user_roles ur ON ur.user_id = u.id JOIN iam.roles r ON r.id = ur.role_id "
        "WHERE u.external_id = %s AND r.name = 'reviewer'", (reviewer_external_id,)).fetchone()
    if user is None:
        raise ReviewRefused(f"{reviewer_external_id!r} is not a user with the role reviewer")
    row = conn.execute("SELECT status, finding_key FROM audit.audit_findings WHERE id = %s", (finding_id,)).fetchone()
    if row is None:
        raise ReviewRefused(f"unknown finding {finding_id}")
    old, key = row
    if old in ("fixed", "accepted_risk"):
        raise ReviewRefused(f"finding {key} is closed ({old}); it is not reviewed again")
    new = DECISIONS[decision]
    rid = uuid.uuid4()
    with conn.transaction():
        conn.execute("INSERT INTO audit.finding_reviews (id, finding_id, reviewer_id, decision, rationale, decided_at) "
                     "VALUES (%s, %s, %s, %s, %s, clock_timestamp())", (rid, finding_id, user[0], decision, rationale))
        conn.execute("UPDATE audit.audit_findings SET status = %s WHERE id = %s", (new, finding_id))
    return {"finding": key, "review_id": str(rid), "decision": decision, "status": {"before": old, "after": new}}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("finding_id")
    ap.add_argument("--reviewer", required=True, help="identifier of the reviewer at the identity provider")
    ap.add_argument("--decision", required=True, choices=sorted(DECISIONS))
    ap.add_argument("--rationale", required=True)
    ap.add_argument("--db", default=os.environ.get("EV_DB_URL"))
    a = ap.parse_args(argv)
    if not a.db:
        sys.stderr.write("EV_DB_URL is not set\n")
        return 2
    import psycopg
    with psycopg.connect(a.db, autocommit=True) as conn:
        try:
            out = review(conn, a.finding_id, a.reviewer, a.decision, a.rationale)
        except ReviewRefused as exc:
            out = {"error": str(exc)}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 1 if "error" in out else 0


if __name__ == "__main__":
    raise SystemExit(main())
