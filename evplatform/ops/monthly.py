"""Monthly report in English (plan F3-08): what changed in one calendar month, read from the database.

    EV_DB_URL=postgresql://... python -m evplatform.ops.monthly [--month YYYY-MM] [--format markdown|json]
                                                                [--out FILE] [--record]

The report covers, for the month (UTC):

  - source checks: sync runs by outcome, and the public sources whose last check needs a person;
  - new document versions fetched, with their status (a candidate is not current until a person approves it);
  - document comparisons with changed sections and the impact analysis (processes, requirements, OCA tests);
  - audit runs created, their findings by severity and review status, and the review decisions taken;
  - new risks: runs whose comparison with the previous run of the same scope (F9-02) found new findings or problems
    back after a rejection;
  - company process versions approved;
  - failed jobs by type;
  - what waits for a person now (the same counts as the job runner).

Only public sources are listed; the report holds counts, keys, version labels and statuses, never document text, code,
logs or finding descriptions. It is not sent anywhere: the channel (Git issue, Jira, e-mail) is not decided yet.
`--record` stores the report as one `ops.jobs` row `report.monthly` so the site and later notifications can read it.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from datetime import datetime, timezone
from typing import Any

JOB_TYPE = "report.monthly"
SEVERITY_ORDER = ("critical", "high", "medium", "low", "informational")


def month_bounds(month: str | None, now: datetime | None = None) -> tuple[datetime, datetime, str]:
    """[start, end) of a month given as YYYY-MM; without one, the previous full month."""
    if month:
        try:
            y, m = (int(x) for x in month.split("-"))
            start = datetime(y, m, 1, tzinfo=timezone.utc)
        except (ValueError, TypeError) as exc:
            raise ValueError(f"month must be YYYY-MM, got {month!r}") from exc
    else:
        now = now or datetime.now(timezone.utc)
        y, m = (now.year, now.month - 1) if now.month > 1 else (now.year - 1, 12)
        start = datetime(y, m, 1, tzinfo=timezone.utc)
    end = datetime(start.year + (start.month == 12), start.month % 12 + 1, 1, tzinfo=timezone.utc)
    return start, end, f"{start.year:04d}-{start.month:02d}"


def _counts(rows: list[tuple]) -> dict:
    return {str(k): int(v) for k, v in rows}


def build(conn: Any, month: str | None = None) -> dict:
    from evplatform.ingest import queries
    from evplatform.ops import risks, runner

    start, end, label = month_bounds(month)
    win = (start, end)
    sync_runs = _counts(conn.execute(
        "SELECT r.status, count(*) FROM ops.source_sync_runs r JOIN source.sources s ON s.id = r.source_id "
        "WHERE s.classification = 'public' AND r.started_at >= %s AND r.started_at < %s GROUP BY 1 ORDER BY 1",
        win).fetchall())
    needs_human = [k for (k,) in conn.execute(
        "SELECT source_key FROM source.sources WHERE classification = 'public' AND sync_status = 'needs_human' "
        "ORDER BY source_key").fetchall()]
    versions = [{"source": k, "version_label": v, "status": st, "fetched_at": f.isoformat()}
                for k, v, st, f in conn.execute(
                    "SELECT s.source_key, v.version_label, v.status, v.fetched_at FROM source.source_versions v "
                    "JOIN source.sources s ON s.id = v.source_id WHERE s.classification = 'public' "
                    "AND v.fetched_at >= %s AND v.fetched_at < %s ORDER BY v.fetched_at, s.source_key", win).fetchall()]
    comparisons = [c for c in queries.recent_changes(conn, 100)
                   if c["created_at"] and start <= datetime.fromisoformat(c["created_at"]) < end]
    comparisons = [{k: c[k] for k in ("document", "source", "version_label", "version_status", "compared", "added",
                                      "removed", "changed", "renumbered", "impact")}
                   | {"records_to_recheck": len(c["records_to_recheck"])} for c in comparisons]
    runs = conn.execute("SELECT audit_type, status, count(*) FROM audit.audit_runs WHERE created_at >= %s "
                        "AND created_at < %s GROUP BY 1, 2 ORDER BY 1, 2", win).fetchall()
    audit_runs: dict[str, dict] = {}
    for t, st, n in runs:
        audit_runs.setdefault(t, {})[st] = n
    sev = _counts(conn.execute(
        "SELECT f.severity, count(*) FROM audit.audit_findings f JOIN audit.audit_runs r ON r.id = f.audit_run_id "
        "WHERE r.created_at >= %s AND r.created_at < %s GROUP BY 1", win).fetchall())
    fstatus = _counts(conn.execute(
        "SELECT f.status, count(*) FROM audit.audit_findings f JOIN audit.audit_runs r ON r.id = f.audit_run_id "
        "WHERE r.created_at >= %s AND r.created_at < %s GROUP BY 1 ORDER BY 1", win).fetchall())
    decisions = _counts(conn.execute(
        "SELECT decision, count(*) FROM audit.finding_reviews WHERE decided_at >= %s AND decided_at < %s "
        "GROUP BY 1 ORDER BY 1", win).fetchall())
    approved = [{"process": k, "version": v} for k, v in conn.execute(
        "SELECT p.stable_key, v.version FROM process.process_versions v JOIN process.processes p ON p.id = v.process_id "
        "WHERE p.scope = 'company' AND v.valid_from >= %s AND v.valid_from < %s ORDER BY p.stable_key, v.version",
        win).fetchall()]
    failed_jobs = _counts(conn.execute(
        "SELECT job_type, count(*) FROM ops.jobs WHERE status = 'failed' AND created_at >= %s AND created_at < %s "
        "GROUP BY 1 ORDER BY 1", win).fetchall())
    return {
        "month": label, "from": start.isoformat(), "to": end.isoformat(),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sources": {"sync_runs": sync_runs, "needs_a_person_now": needs_human},
        "document_versions": versions,
        "comparisons": comparisons,
        "audits": {"runs": audit_runs,
                   "findings_by_severity": dict(sorted(sev.items(), key=lambda x: SEVERITY_ORDER.index(x[0]))),
                   "findings_by_status": fstatus, "review_decisions": decisions},
        "new_risks": risks.between(conn, start, end),
        "company_processes_approved": approved,
        "failed_jobs": failed_jobs,
        "waiting_for_a_person": runner.waiting_for_a_person(conn),
        "notes": ["Counts and keys only: no document text, code, logs or finding descriptions.",
                  "A candidate version is not current until a person approves it.",
                  "Not sent anywhere: the notification channel is not decided yet."],
    }


def _table(head: tuple[str, ...], rows: list[tuple]) -> list[str]:
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    return out + ["| " + " | ".join(str(c if c is not None else "-").replace("|", "\\|") for c in r) + " |" for r in rows]


def to_markdown(r: dict) -> str:
    out = [f"# Monthly report {r['month']}", "", f"Period {r['from']} to {r['to']} (UTC), generated {r['generated_at']}.", ""]
    s = r["sources"]
    out += ["## Sources", ""]
    out += (_table(("Sync outcome", "Runs"), sorted(s["sync_runs"].items())) if s["sync_runs"]
            else ["No source check ran this month."])
    out += ["", "Sources needing a person now: " + (", ".join(s["needs_a_person_now"]) or "none") + ".", ""]
    out += ["## New document versions", ""]
    out += (_table(("Source", "Version", "Status", "Fetched"),
                   [(v["source"], v["version_label"], v["status"], v["fetched_at"][:10]) for v in r["document_versions"]])
            if r["document_versions"] else ["No new version was fetched."])
    out += ["", "## Document comparisons and impact", ""]
    if r["comparisons"]:
        def imp(c: dict) -> str:
            i = c["impact"] or {}
            return (f"{i.get('processes', 0)} processes, {i.get('requirements', 0)} requirements, "
                    f"{i.get('tests', 0)} OCA tests") if c["impact"] else "not analysed yet"
        out += _table(("Document", "Version", "Added", "Removed", "Changed", "Records to re-check", "Impact"),
                      [(c["document"], c["version_label"], c["added"], c["removed"], c["changed"],
                        c["records_to_recheck"], imp(c)) for c in r["comparisons"]])
    else:
        out.append("No document was compared.")
    a = r["audits"]
    out += ["", "## Audits", ""]
    if a["runs"]:
        out += _table(("Audit type", "Status", "Runs"),
                      [(t, st, n) for t, d in sorted(a["runs"].items()) for st, n in sorted(d.items())])
        out += ["", "Findings by severity: " + (", ".join(f"{k} {v}" for k, v in a["findings_by_severity"].items())
                                               or "none") + "."]
        out += ["Findings by review status: " + (", ".join(f"{k} {v}" for k, v in a["findings_by_status"].items())
                                                or "none") + "."]
    else:
        out.append("No audit run was created.")
    out += ["Review decisions this month: " + (", ".join(f"{k} {v}" for k, v in a["review_decisions"].items())
                                              or "none") + ".", ""]
    out += ["## New risks", ""]
    if r["new_risks"]:
        for n in r["new_risks"]:
            items = [f"{x['title']} (`{x['signature']}`)" for x in n["new"]]
            back = n["stays_after_rejection"]
            out.append(f"- Run `{n['audit_run_id']}` against `{n['previous']}`: "
                       + ("new: " + "; ".join(items) if items else "no new finding")
                       + (f"; back after a rejection: {', '.join(f'`{b}`' for b in back)}" if back else "") + ".")
    else:
        out.append("No comparison found a new finding.")
    out += ["", "## Company processes", ""]
    out += ["Approved versions: " + (", ".join(f"{p['process']} v{p['version']}" for p in r["company_processes_approved"])
                                     or "none") + ".", ""]
    out += ["## Job health", ""]
    out += ["Failed jobs: " + (", ".join(f"{k} {v}" for k, v in r["failed_jobs"].items()) or "none") + ".", ""]
    out += ["## Waiting for a person now", ""] + [f"- {k.replace('_', ' ')}: {v}" for k, v in
                                                  r["waiting_for_a_person"].items()]
    out += ["", "## Notes", ""] + [f"- {n}" for n in r["notes"]]
    return "\n".join(out) + "\n"


def record(conn: Any, r: dict) -> str:
    """Store the report as one finished `ops.jobs` row; returns its id."""
    jid = str(uuid.uuid4())
    conn.execute("INSERT INTO ops.jobs (id, job_type, status, payload, result, started_at, finished_at) "
                 "VALUES (%s, %s, 'succeeded', %s, %s, now(), now())",
                 (jid, JOB_TYPE, json.dumps({"month": r["month"]}), json.dumps(r, default=str)))
    return jid


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default=os.environ.get("EV_DB_URL"))
    ap.add_argument("--month", help="YYYY-MM; default: the previous full month")
    ap.add_argument("--format", choices=("markdown", "json"), default="markdown")
    ap.add_argument("--out", help="write to this file instead of stdout")
    ap.add_argument("--record", action="store_true", help="also store the report as an ops.jobs row report.monthly")
    a = ap.parse_args(argv)
    if not a.url:
        ap.error("give --url or set EV_DB_URL")
    import psycopg
    with psycopg.connect(a.url, autocommit=True) as conn:
        try:
            r = build(conn, a.month)
        except ValueError as exc:
            sys.stderr.write(f"{exc}\n")
            return 2
        if a.record:
            record(conn, r)
    text = json.dumps(r, indent=2, default=str) if a.format == "json" else to_markdown(r)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
