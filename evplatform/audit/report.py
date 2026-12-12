"""Audit report (plan F8-06): one audit run as JSON, Markdown or PDF.

The report is read from the database and changes nothing. It gives the scope, the code snapshots (commit SHA) and the
protocol versions linked to the run, the coverage summary, every finding with its evidence, its review history and the
proposed regression tests, the documents the base cannot check and the limits of the run. Evidence is reported as
references (locator, SHA-256), never as excerpts of code, logs or standards. PDF output uses the optional package reportlab (evplatform/requirements.txt);
without it, to_pdf raises MissingDependency with the package name and JSON and Markdown work as before.
"""
from __future__ import annotations

import json
import sys
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

SEVERITY_ORDER = ("critical", "high", "medium", "low", "informational")
LIMITATIONS = [
    "A finding is open until a reviewer decides; only findings with the status confirmed were approved by a person.",
    "Rules check against the knowledge base; where the base is wrong or incomplete, so is the rule.",
    "Evidence is listed as references (locator and SHA-256); the report holds no excerpt of code, logs or standards.",
    "Requirements that depend on a document the base cannot check are source_unavailable, never covered.",
    "Proposed regression tests were not run; running them belongs to a person and the CI/CD of the system under audit.",
]


def _plain(v: Any) -> Any:
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, UUID):
        return str(v)
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    return v


def build(conn: Any, audit_run_id: Any) -> dict:
    """The report of one audit run as a plain dict; raises ValueError for an unknown run."""
    row = conn.execute("SELECT r.id, r.audit_type, r.scope, r.status, r.started_at, r.completed_at, u.external_id "
                       "FROM audit.audit_runs r LEFT JOIN iam.users u ON u.id = r.requested_by WHERE r.id = %s",
                       (audit_run_id,)).fetchone()
    if row is None:
        raise ValueError(f"unknown audit run {audit_run_id}")
    rid, atype, scope, status, started, completed, requested_by = row
    if requested_by is None and isinstance(scope, dict) and scope.get("requested_by"):
        # `--by` names no user in iam.users: the run keeps the name only in its scope, so say so instead of "-"
        requested_by = f"{scope['requested_by']} (not a registered user)"
    snapshots = [{"repository": n, "commit_sha": sha, "branch": b, "indexed_at": t}
                 for n, sha, b, t in conn.execute(
                     "SELECT r.name, s.commit_sha, s.branch_name, s.indexed_at FROM audit.audit_run_snapshots a "
                     "JOIN architecture.repository_snapshots s ON s.id = a.snapshot_id "
                     "JOIN architecture.repositories r ON r.id = s.repository_id WHERE a.audit_run_id = %s "
                     "ORDER BY r.name", (rid,)).fetchall()]
    protocols = [{"protocol": n, "version": v, "edition": e, "errata_applied": ea}
                 for n, v, e, ea in conn.execute(
                     "SELECT p.name, v.version_label, v.edition, a.errata_applied "
                     "FROM audit.audit_run_protocol_versions a JOIN knowledge.protocol_versions v "
                     "ON v.id = a.protocol_version_id JOIN knowledge.protocols p ON p.id = v.protocol_id "
                     "WHERE a.audit_run_id = %s ORDER BY p.name, v.version_label", (rid,)).fetchall()]
    coverage_rows = conn.execute(
        "SELECT r.req_key, c.coverage_status, c.evidence FROM audit.requirement_coverage c "
        "JOIN knowledge.requirements r ON r.id = c.requirement_id WHERE c.audit_run_id = %s ORDER BY r.req_key",
        (rid,)).fetchall()
    coverage: dict[str, Any] = {"by_status": {}, "requirements": []}
    unavailable: set[str] = set()
    for key, st, ev in coverage_rows:
        coverage["by_status"][st] = coverage["by_status"].get(st, 0) + 1
        coverage["requirements"].append({"requirement": key, "status": st})
        unavailable.update((ev or {}).get("unavailable") or [])

    findings = []
    for fid, key, cls, sev, conf, level, title, desc, fstatus in conn.execute(
            "SELECT id, finding_key, classification, severity, confidence, evidence_level, title, description, status "
            "FROM audit.audit_findings WHERE audit_run_id = %s", (rid,)).fetchall():
        evidence = [{"type": t, "source_ref": s, "locator": loc, "excerpt_hash": (h or "").strip() or None,
                     "supports_or_refutes": sr}
                    for t, s, loc, h, sr in conn.execute(
                        "SELECT evidence_type, source_ref, locator, excerpt_hash, supports_or_refutes "
                        "FROM audit.finding_evidence WHERE finding_id = %s ORDER BY evidence_type, id",
                        (fid,)).fetchall()]
        reviews = [{"reviewer": u, "decision": d, "rationale": ra, "decided_at": t}
                   for u, d, ra, t in conn.execute(
                       "SELECT u.external_id, r.decision, r.rationale, r.decided_at FROM audit.finding_reviews r "
                       "JOIN iam.users u ON u.id = r.reviewer_id WHERE r.finding_id = %s ORDER BY r.decided_at, r.id",
                       (fid,)).fetchall()]
        tests = [{"status": st, "expect": (d or {}).get("expect"),
                  "oca_test_cases": [o.get("id") for o in (d or {}).get("oca_test_cases") or []]}
                 for st, d in conn.execute("SELECT status, test_definition FROM audit.audit_test_cases "
                                           "WHERE finding_id = %s ORDER BY id", (fid,)).fetchall()]
        remediation = [{"recommendation": r, "status": st} for r, st in conn.execute(
            "SELECT recommendation, status FROM audit.remediation_actions WHERE finding_id = %s ORDER BY id",
            (fid,)).fetchall()]
        findings.append({"key": key, "classification": cls, "severity": sev, "confidence": conf,
                         "evidence_level": level, "status": fstatus, "title": title, "description": desc,
                         "evidence": evidence, "reviews": reviews, "proposed_tests": tests,
                         "remediation": remediation})
    findings.sort(key=lambda f: (SEVERITY_ORDER.index(f["severity"]), f["key"]))

    def count(field: str) -> dict:
        out: dict[str, int] = {}
        for f in findings:
            out[f[field]] = out.get(f[field], 0) + 1
        return out

    standards = sorted({e["source_ref"].get("tag") for f in findings for e in f["evidence"]
                        if e["type"] == "standard" and e["source_ref"].get("tag")})
    limitations = list(LIMITATIONS) + [str(x) for x in (scope or {}).get("assumptions") or []]
    if not snapshots:
        limitations.append("No code snapshot is linked to this run.")
    if not protocols:
        limitations.append("No protocol version is linked to this run; see the scope for the protocol checked.")
    return _plain({
        "audit_run": {"id": rid, "type": atype, "status": status, "requested_by": requested_by,
                      "started_at": started, "completed_at": completed, "scope": scope},
        "snapshots": snapshots,
        "protocol_versions": protocols,
        "summary": {"findings": len(findings), "by_severity": count("severity"),
                    "by_classification": count("classification"), "by_status": count("status"),
                    "awaiting_review": sum(1 for f in findings if f["status"] == "open"),
                    "proposed_tests": sum(len(f["proposed_tests"]) for f in findings)},
        "coverage": coverage if coverage_rows else None,
        "standards_cited": standards,
        "unavailable_documents": sorted(unavailable),
        "findings": findings,
        "limitations": limitations,
    })


def _cell(v: Any) -> str:
    return str(v if v is not None else "").replace("|", "\\|").replace("\n", " ")


def to_markdown(r: dict) -> str:
    run = r["audit_run"]
    s = r["summary"]
    out = [f"# Audit report {run['id']}", "",
           f"- Type: `{run['type']}`", f"- Status: `{run['status']}`",
           f"- Started: {run['started_at'] or '-'}; completed: {run['completed_at'] or '-'}",
           f"- Requested by: {run['requested_by'] or '-'}",
           f"- Scope: `{json.dumps({k: v for k, v in (run['scope'] or {}).items() if k != 'assumptions'}, ensure_ascii=False)[:400]}`",
           ""]
    if r["unavailable_documents"]:
        out += ["**Depends on documents the base cannot check:** " + ", ".join(r["unavailable_documents"]), ""]
    out += ["## Snapshots and standards", ""]
    out += [f"- `{x['repository']}` at `{x['commit_sha']}`" for x in r["snapshots"]] or ["- No code snapshot."]
    out += [f"- {x['protocol']} {x['version']}{' ' + x['edition'] if x['edition'] else ''}"
            f" (errata {'applied' if x['errata_applied'] else 'not applied'})" for x in r["protocol_versions"]]
    if r["standards_cited"]:
        out.append("- Cited: " + ", ".join(r["standards_cited"]))
    out += ["", "## Summary", "",
            f"{s['findings']} findings, {s['awaiting_review']} awaiting review, {s['proposed_tests']} proposed tests.", "",
            "| Severity | Count |", "|---|---|"]
    out += [f"| {k} | {v} |" for k, v in sorted(s["by_severity"].items(), key=lambda x: SEVERITY_ORDER.index(x[0]))]
    out += ["", "| Classification | Count |", "|---|---|"] + [f"| {k} | {v} |"
                                                             for k, v in sorted(s["by_classification"].items())]
    if r["coverage"]:
        out += ["", "## Requirement coverage", "", "| Status | Requirements |", "|---|---|"]
        out += [f"| {k} | {v} |" for k, v in sorted(r["coverage"]["by_status"].items())]
    out += ["", "## Findings", ""]
    if not r["findings"]:
        out.append("No findings.")
    for f in r["findings"]:
        out += [f"### {_cell(f['title'])}", "",
                f"`{f['key']}`: {f['classification']}, severity {f['severity']}, status {f['status']}, "
                f"confidence {f['confidence']}, evidence level {f['evidence_level']}", "", _cell(f["description"]), "",
                "| Evidence | Reference | Locator | SHA-256 | |", "|---|---|---|---|---|"]
        for e in f["evidence"]:
            ref = e["source_ref"].get("tag") or json.dumps(e["source_ref"], ensure_ascii=False, sort_keys=True)
            loc = json.dumps(e["locator"], sort_keys=True, ensure_ascii=False)
            out.append(f"| {e['type']} | {_cell(ref)[:160]} | {_cell(loc)} | "
                       f"{(e['excerpt_hash'] or '-')[:12]} | {e['supports_or_refutes']} |")
        out.append("")
        for v in f["reviews"]:
            out.append(f"- Review {v['decided_at']}: {v['decision']} by {v['reviewer']}: {_cell(v['rationale'])}")
        for t in f["proposed_tests"]:
            oca = f" (OCA: {', '.join(t['oca_test_cases'])})" if t["oca_test_cases"] else ""
            out.append(f"- Proposed test ({t['status']}): {_cell(t['expect'])}{oca}")
        for m in f["remediation"]:
            out.append(f"- Remediation ({m['status']}): {_cell(m['recommendation'])}")
        out.append("")
    out += ["## Limitations", ""] + [f"- {x}" for x in r["limitations"]]
    return "\n".join(out) + "\n"


class MissingDependency(RuntimeError):
    """An optional package needed for one output format is not installed."""


def _esc(v: Any) -> str:
    from xml.sax.saxutils import escape
    return escape(str(v if v is not None else ""))


def to_pdf(r: dict) -> bytes:
    """The report as PDF bytes; the same content as to_markdown. Raises MissingDependency without reportlab."""
    try:
        from io import BytesIO

        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.lib.units import mm
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except ImportError as e:  # pragma: no cover - depends on the environment
        raise MissingDependency("PDF output needs the package reportlab (pip install reportlab); "
                                "JSON and Markdown output work without it") from e
    st = getSampleStyleSheet()
    small = st["BodyText"].clone("small", fontSize=7.5, leading=9)
    run, s = r["audit_run"], r["summary"]
    story: list[Any] = []

    def para(text: str, style: Any = None) -> None:
        story.append(Paragraph(text, style or st["BodyText"]))

    def table(rows: list[list[Any]], widths: list[float] | None = None) -> None:
        data = [[Paragraph(_esc(c), small) for c in row] for row in rows]
        t = Table(data, colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8e8e8")),
                               ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        story.append(t)
        story.append(Spacer(1, 3 * mm))

    para(f"Audit report {_esc(run['id'])}", st["Title"])
    scope = {k: v for k, v in (run["scope"] or {}).items() if k != "assumptions"}
    for label, value in (("Type", run["type"]), ("Status", run["status"]),
                         ("Started", run["started_at"] or "-"), ("Completed", run["completed_at"] or "-"),
                         ("Requested by", run["requested_by"] or "-"),
                         ("Scope", json.dumps(scope, ensure_ascii=False)[:400])):
        para(f"<b>{label}:</b> {_esc(value)}")
    if r["unavailable_documents"]:
        para("<b>Depends on documents the base cannot check:</b> " + _esc(", ".join(r["unavailable_documents"])))
    para("Snapshots and standards", st["Heading2"])
    table([["Repository", "Commit SHA", "Branch"]]
          + [[x["repository"], x["commit_sha"], x["branch"] or "-"] for x in r["snapshots"]]
          if r["snapshots"] else [["No code snapshot."]])
    if r["protocol_versions"]:
        table([["Protocol", "Version", "Edition", "Errata"]]
              + [[x["protocol"], x["version"], x["edition"] or "-",
                  "applied" if x["errata_applied"] else "not applied"] for x in r["protocol_versions"]])
    if r["standards_cited"]:
        para("<b>Cited:</b> " + _esc(", ".join(r["standards_cited"])))
    para("Summary", st["Heading2"])
    para(f"{s['findings']} findings, {s['awaiting_review']} awaiting review, {s['proposed_tests']} proposed tests.")
    table([["Severity", "Count"]] + [[k, v] for k, v in sorted(s["by_severity"].items(),
                                                              key=lambda x: SEVERITY_ORDER.index(x[0]))])
    table([["Classification", "Count"]] + [[k, v] for k, v in sorted(s["by_classification"].items())])
    if r["coverage"]:
        para("Requirement coverage", st["Heading2"])
        table([["Status", "Requirements"]] + [[k, v] for k, v in sorted(r["coverage"]["by_status"].items())])
    para("Findings", st["Heading2"])
    if not r["findings"]:
        para("No findings.")
    for f in r["findings"]:
        para(_esc(f["title"]), st["Heading3"])
        para(f"<font name='Courier'>{_esc(f['key'])}</font>: {_esc(f['classification'])}, severity "
             f"{_esc(f['severity'])}, status {_esc(f['status'])}, confidence {_esc(f['confidence'])}, "
             f"evidence level {_esc(f['evidence_level'])}")
        para(_esc(f["description"]))
        if f["evidence"]:
            table([["Evidence", "Reference", "Locator", "SHA-256", ""]]
                  + [[e["type"],
                      (e["source_ref"].get("tag") or json.dumps(e["source_ref"], ensure_ascii=False,
                                                                 sort_keys=True))[:160],
                      json.dumps(e["locator"], sort_keys=True, ensure_ascii=False)[:200],
                      (e["excerpt_hash"] or "-")[:12], e["supports_or_refutes"]] for e in f["evidence"]],
                  [22 * mm, 55 * mm, 55 * mm, 22 * mm, 20 * mm])
        for v in f["reviews"]:
            para(f"Review {_esc(v['decided_at'])}: {_esc(v['decision'])} by {_esc(v['reviewer'])}: "
                 f"{_esc(v['rationale'])}")
        for t in f["proposed_tests"]:
            oca = f" (OCA: {', '.join(t['oca_test_cases'])})" if t["oca_test_cases"] else ""
            para(f"Proposed test ({_esc(t['status'])}): {_esc(t['expect'])}{_esc(oca)}")
        for m in f["remediation"]:
            para(f"Remediation ({_esc(m['status'])}): {_esc(m['recommendation'])}")
    para("Limitations", st["Heading2"])
    for x in r["limitations"]:
        para("&bull; " + _esc(x))
    buf = BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, title=f"Audit report {run['id']}", invariant=1,
                      leftMargin=15 * mm, rightMargin=15 * mm).build(story)
    return buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    import argparse
    import os

    ap = argparse.ArgumentParser(description="Report of one audit run as JSON, Markdown or PDF (F8-06).")
    ap.add_argument("audit_run_id")
    ap.add_argument("--format", choices=("json", "markdown", "pdf"), default="markdown")
    ap.add_argument("--out", help="file to write; required for pdf, the other formats print to stdout without it")
    ap.add_argument("--db", default=os.environ.get("EV_DB_URL"))
    a = ap.parse_args(argv)
    if a.format == "pdf" and not a.out:
        sys.stderr.write("--format pdf needs --out FILE\n")
        return 2
    if not a.db:
        sys.stderr.write("EV_DB_URL is not set\n")
        return 2
    import psycopg
    with psycopg.connect(a.db, autocommit=True) as conn:
        r = build(conn, a.audit_run_id)
    if a.format == "pdf":
        try:
            data = to_pdf(r)
        except MissingDependency as e:
            sys.stderr.write(f"{e}\n")
            return 3
        with open(a.out, "wb") as fh:
            fh.write(data)
        print(f"wrote {a.out} ({len(data)} bytes)")
        return 0
    text = json.dumps(r, ensure_ascii=False, indent=2) if a.format == "json" else to_markdown(r)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            fh.write(text)
        return 0
    print(text, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
