"""The finding model of the audit (plan F8-01; specification 01 section 6, specification 03 section 8).

A finding has a classification, a severity and a confidence; severity and confidence are separate dimensions and one is
never computed from the other. Evidence is located (a locator) and hashed (SHA-256 of the excerpt that was seen); the
excerpt itself is not stored. The rules below are the same as those of migration 0015, so a finding is refused before it
reaches the database:

- every piece of evidence has a locator; evidence from the system (code, API, configuration, log, test) has a hash;
  normative evidence (`standard`) names its source tag `[ID locator]`;
- `confirmed_violation` needs supporting evidence from a standard and from the system: missing information is never
  proof of a defect (use `missing_evidence` or `potential_issue`);
- a new finding is `open`; only a person's review moves it on (that is a separate step, F8-05).
"""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Any

CLASSIFICATIONS = ("confirmed_violation", "potential_issue", "design_risk", "missing_evidence", "improvement_opportunity")
SEVERITIES = ("critical", "high", "medium", "low", "informational")
EVIDENCE_LEVELS = ("official", "verified", "observed", "hypothesis")
EVIDENCE_TYPES = ("standard", "code", "api", "configuration", "log", "test", "document")
SYSTEM_EVIDENCE = ("code", "api", "configuration", "log", "test")
SUPPORT = ("supports", "refutes")
STATUSES = ("open", "confirmed", "rejected", "fixed", "accepted_risk")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
TAG = re.compile(r"^\[\S+ [^\]]+\]$")


@dataclass
class Evidence:
    evidence_type: str
    source_ref: dict[str, Any]
    locator: dict[str, Any]
    supports_or_refutes: str = "supports"
    excerpt_hash: str | None = None


@dataclass
class Finding:
    finding_key: str
    classification: str
    severity: str
    confidence: float
    evidence_level: str
    title: str
    description: str
    evidence: list[Evidence] = field(default_factory=list)


def evidence_problems(e: Evidence) -> list[str]:
    out = []
    if e.evidence_type not in EVIDENCE_TYPES:
        out.append(f"evidence_type {e.evidence_type!r} is not one of {', '.join(EVIDENCE_TYPES)}")
    if e.supports_or_refutes not in SUPPORT:
        out.append(f"supports_or_refutes {e.supports_or_refutes!r} is not supports or refutes")
    if not e.locator:
        out.append("evidence has no locator")
    if e.excerpt_hash is not None and not SHA256.match(e.excerpt_hash):
        out.append("excerpt_hash is not a lowercase SHA-256")
    if e.evidence_type in SYSTEM_EVIDENCE and e.excerpt_hash is None:
        out.append(f"{e.evidence_type} evidence has no excerpt_hash")
    if e.evidence_type == "standard" and not TAG.match(str((e.source_ref or {}).get("tag") or "")):
        out.append("standard evidence has no source tag [ID locator] in source_ref.tag")
    return out


def problems(f: Finding) -> list[str]:
    """Every rule the finding breaks; empty when it can be recorded."""
    out = []
    if not f.finding_key or not f.title or not f.description:
        out.append("finding_key, title and description are required")
    if f.classification not in CLASSIFICATIONS:
        out.append(f"classification {f.classification!r} is not one of {', '.join(CLASSIFICATIONS)}")
    if f.severity not in SEVERITIES:
        out.append(f"severity {f.severity!r} is not one of {', '.join(SEVERITIES)}")
    if f.evidence_level not in EVIDENCE_LEVELS:
        out.append(f"evidence_level {f.evidence_level!r} is not one of {', '.join(EVIDENCE_LEVELS)}")
    if isinstance(f.confidence, bool) or not isinstance(f.confidence, (int, float)) or not 0 <= f.confidence <= 1:
        out.append("confidence must be a number from 0 to 1")
    for i, e in enumerate(f.evidence):
        out += [f"evidence {i}: {p}" for p in evidence_problems(e)]
    supporting = {e.evidence_type for e in f.evidence if e.supports_or_refutes == "supports"}
    if f.classification == "confirmed_violation" and not ("standard" in supporting and supporting & set(SYSTEM_EVIDENCE)):
        out.append("confirmed_violation needs supporting evidence from a standard and from the system; without it the "
                   "finding is missing_evidence or potential_issue")
    return out


def record(conn: Any, audit_run_id: Any, f: Finding) -> uuid.UUID:
    """Writes an open finding with its evidence in one transaction; refuses a finding that breaks a rule."""
    bad = problems(f)
    if bad:
        raise ValueError("; ".join(bad))
    from psycopg.types.json import Jsonb

    fid = uuid.uuid4()
    with conn.transaction():
        conn.execute("INSERT INTO audit.audit_findings (id, audit_run_id, finding_key, classification, severity, "
                     "confidence, evidence_level, title, description, status) "
                     "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'open')",
                     (fid, audit_run_id, f.finding_key, f.classification, f.severity, f.confidence, f.evidence_level,
                      f.title, f.description))
        for e in f.evidence:
            conn.execute("INSERT INTO audit.finding_evidence (id, finding_id, evidence_type, source_ref, excerpt_hash, "
                         "locator, supports_or_refutes) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                         (uuid.uuid4(), fid, e.evidence_type, Jsonb(e.source_ref), e.excerpt_hash, Jsonb(e.locator),
                          e.supports_or_refutes))
    return fid
