"""OCPI audits for the audit worker (plan F5-07a, F7-11, F8-03): a recorded OCPI exchange and the reconciliation of its
CDRs with an OCPP trace, as findings of the common model (evplatform/audit/findings.py).

    AUDIT_TYPES = ("ocpi_exchange", "cdr_reconciliation")
    audit_input(audit_type, data, scope, name, root) -> {"findings": [Finding], "by_rule": {...}} or {"error": ...}

The rules are those of `evplatform.roaming.exchange.audit_exchange` and `evplatform.roaming.reconcile.reconcile`; this
module only turns their findings into `Finding` objects. Each finding has the source tag of its rule as standard
evidence and the record (or OCPP frame) as log evidence: a locator and the SHA-256 of the record, never the record, so
tokens in a recorded exchange do not reach the database. A rule never confirms a violation by itself; every finding
starts as the classification its rule gives (potential_issue) and waits for a reviewer.

Input of an OCPI audit (JSON object):
    ocpi_exchange       {"records": [...], "endpoints": [...]}
    cdr_reconciliation  {"records": [...], "endpoints": [...], "frames": [...], "links": [{"transaction_id", "cdr_id"}]}
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from evplatform.audit import findings as fm

AUDIT_TYPES = ("ocpi_exchange", "cdr_reconciliation")
OCPI_PROTOCOLS = {"ocpi-2.3.0": "2.3.0", "ocpi-2.2.1": "2.2.1"}
RULE_MODULES = {"ocpi_exchange": "evplatform/roaming/exchange.py", "cdr_reconciliation": "evplatform/roaming/reconcile.py"}


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def to_findings(result: dict, records: list, audit_type: str, protocol: str, name: str) -> list[fm.Finding]:
    """Findings of the common model from the finding dicts of the roaming rules."""
    out: list[fm.Finding] = []
    for f in result.get("findings") or []:
        rule, i, path = f.get("rule") or "rule", f.get("record"), f.get("path") or ""
        rec = records[i] if isinstance(i, int) and 0 <= i < len(records) else None
        what = str(f.get("what") or "")
        where = f"record {i}" if isinstance(i, int) else "the exchange"
        if f.get("cdr"):
            where += f" (CDR {f['cdr']})"
        evidence = [fm.Evidence("log", {"trace": name, "rule": rule, "message": None, "path": path, "station": None},
                                {"record": i, "path": path} if isinstance(i, int) else {"path": path or "exchange"},
                                "supports", _sha(rec if rec is not None else {"record": i, "path": path}))]
        tag = f.get("source")
        if isinstance(tag, str) and tag:
            evidence.insert(0, fm.Evidence("standard", {"tag": tag, "rule": rule, "protocol": protocol},
                                           {"section": tag.strip("[]").split(" ", 1)[-1]}))
        text = f"{path} {what}".strip()
        out.append(fm.Finding(
            finding_key=f"{rule}:{name}:{i if isinstance(i, int) else '-'}:{path}"[:200],
            classification=f.get("classification") or "potential_issue", severity="informational",
            confidence=float(f.get("confidence", 0.9)), evidence_level="observed", title=f"{rule}: {text}"[:200],
            description=(f"{where.capitalize()} of {name}: {text}. Rule {rule} of {RULE_MODULES[audit_type]} "
                         f"against {protocol}.")[:2000],
            evidence=evidence))
    return out


def audit_input(audit_type: str, data: Any, scope: dict, name: str, root: Path) -> dict:
    """Runs the rules of `audit_type` over the parsed input `data`; the scope gives the OCPI protocol and options."""
    from evplatform.roaming import exchange, reconcile
    if audit_type not in AUDIT_TYPES:
        return {"error": f"unknown OCPI audit type {audit_type!r}"}
    protocol = scope.get("protocol")
    version = OCPI_PROTOCOLS.get(protocol)
    if version is None:
        return {"error": f"an OCPI audit needs the protocol {' or '.join(OCPI_PROTOCOLS)}, not {protocol!r}"}
    if not isinstance(data, dict) or not isinstance(data.get("records"), list):
        return {"error": 'the input must be a JSON object with a list "records"'}
    records = data["records"]
    if audit_type == "ocpi_exchange":
        result = exchange.audit_exchange(records, data.get("endpoints"), root, version=version)
    else:
        opt = scope.get("options") or {}
        result = reconcile.reconcile(records, data.get("endpoints"), data.get("frames"),
                                     opt.get("ocpp_protocol") or "ocpp-2.0.1", data.get("links"),
                                     opt.get("energy_tolerance_wh"), opt.get("time_tolerance_s"), version)
    if "error" in result:
        return {"error": result["error"]}
    return {"findings": to_findings(result, records, audit_type, protocol, name), "by_rule": result.get("by_rule", {}),
            "not_checked": result.get("not_checked", [])}
