"""CDR checks and reconciliation of OCPI CDRs with OCPP transactions (F8-03, F7-11).

Sections checked in the text of OCPI 2.3.0 on 2026-12-09:

- `cdr_session_dimension`: CURRENT, ENERGY_EXPORT, ENERGY_IMPORT and the other values marked "Session Only" SHALL
  only be used in Sessions [OCPI230 §10.4.3].
- `cdr_id_length`: a CDR id is unique per country_code and party_id, at most 39 characters; normal (non-credit)
  CDRs SHALL only have an id of at most 36 [OCPI230 §10.3.1].

The source states no rule that the energy or the times of a CDR equal those of the OCPP transaction, nor that
total_energy equals the sum of the ENERGY dimensions of its charging periods. It defines the fields:
total_energy "Total energy charged, in kWh" [OCPI230 §10.3.1]; ENERGY "Total amount of energy (dis-)charged during
this ChargingPeriod", in kWh [OCPI230 §10.4.3]; meterStart and meterStop are the meter value in Wh [16 §6.45]
[16 §6.49]; "Register" values of a transaction increase monotonically [201-P2 J02.FR.16]. The rules below are
therefore derived (**Wniosek**), carry confidence 0.5 and run only with a tolerance from the caller:

- `cdr_energy_periods`: total_energy differs from the sum of the ENERGY dimensions by more than `energy_tolerance_wh`.
- `cdr_energy_meter`: total_energy differs from the register difference of the linked OCPP transaction (last minus
  first Energy.Active.Import.Register value without phase) by more than `energy_tolerance_wh`.
- `cdr_time_window`: the Started (1.6: StartTransaction) or Ended (StopTransaction) time of the linked transaction
  lies outside the CDR start_date_time to end_date_time by more than `time_tolerance_s`; a CDR may start earlier
  (reservation) and end later (parking) [OCPI230 §10.3.1], so only a transaction outside the CDR is reported.

OCPI 2.2.1 has the same id rule and the same Session Only values in the same sections ([OCPI221 §10.3.1]
[OCPI221 §10.4.3], checked on 2026-12-09); with `version` "2.2.1" the findings carry OCPI221 tags.

Nothing in the standards links an OCPP transactionId to an OCPI session or CDR id: the caller gives the links.
"""
from __future__ import annotations

from typing import Any

from evplatform.audit import rules
from evplatform.roaming import exchange

# CdrDimensionType values marked "Session Only" [OCPI230 §10.4.3], read in the text on 2026-12-09
SESSION_ONLY = ("CURRENT", "ENERGY_EXPORT", "ENERGY_IMPORT", "POWER", "STATE_OF_CHARGE")
DERIVED = "Wniosek (derived): the source defines the fields but states no equality"


def _cdrs(records: list, endpoints: list | None) -> list[tuple[int, dict]]:
    """(record index, CDR) of POST to a CDRs Receiver and of GET responses of a CDRs Sender."""
    eps, out = exchange._endpoints(endpoints), []
    for i, r in enumerate(records if isinstance(records, list) else []):
        if not isinstance(r, dict) or not isinstance(r.get("url"), str):
            continue
        route = exchange._route(r["url"], eps)
        if not route or route[0] != "cdrs":
            continue
        method = str(r.get("method", "")).upper()
        if method == "POST" and route[1] == "RECEIVER" and isinstance(r.get("request"), dict):
            out.append((i, r["request"]))
        elif method == "GET" and isinstance(r.get("response"), dict):
            data = r["response"].get("data")
            for c in data if isinstance(data, list) else [data] if isinstance(data, dict) else []:
                if isinstance(c, dict):
                    out.append((i, c))
    return out


def _transactions(trace: list, protocol: str) -> dict[str, dict]:
    """transactionId (as text) -> start and end time and first and last register value in Wh."""
    frames = rules._normalise(trace if isinstance(trace, list) else [])
    calls, outcome, tx20, tx16 = {}, {}, [], []
    for f in frames:
        fr = f["frame"]
        if not (isinstance(fr, list) and len(fr) >= 3 and isinstance(fr[1], str)):
            continue
        f["id"] = fr[1]
        if fr[0] == 2 and len(fr) == 4 and isinstance(fr[3], dict):
            calls[fr[1]] = fr[2]
            if fr[2] == "TransactionEvent":
                tx20.append((f, fr[3]))
            elif fr[2] in rules.TX16_MESSAGES:
                tx16.append((f, fr[2], fr[3]))
        elif fr[0] in (3, 4) and fr[1] in calls:
            outcome.setdefault(fr[1], ("result" if fr[0] == 3 else "error", f))
    out: dict[str, dict] = {}
    if protocol == "ocpp-1.6":
        points = rules._register_points_16(tx16, outcome)
        for f, action, p in tx16:
            tid = None
            if action == "StartTransaction":
                res = outcome.get(f.get("id"))
                ans = res[1]["frame"][2] if res and res[0] == "result" else None
                tid = ans.get("transactionId") if isinstance(ans, dict) else None
                key = "start"
            elif action == "StopTransaction":
                tid, key = p.get("transactionId"), "end"
            if tid is not None and (t := rules._time(p.get("timestamp"))) is not None:
                out.setdefault(str(tid), {})[key] = t
    else:
        points = rules._register_points_20(tx20)
        for f, p in tx20:
            info = p.get("transactionInfo") if isinstance(p.get("transactionInfo"), dict) else {}
            key = {"Started": "start", "Ended": "end"}.get(p.get("eventType"))
            if key and isinstance(info.get("transactionId"), str) and (t := rules._time(p.get("timestamp"))) is not None:
                out.setdefault(info["transactionId"], {}).setdefault(key, t)
    series: dict[str, list] = {}
    for st, tid, t, key, value, f, *_ in points:
        if key[0] == rules.DEFAULT_MEASURAND and key[1] is None:
            series.setdefault(str(tid), []).append((t, f["index"], value))
    for tid, values in series.items():
        values.sort()
        out.setdefault(tid, {}).update(first_wh=values[0][2], last_wh=values[-1][2])
    return out


def reconcile(records: list, endpoints: list | None = None, trace: list | None = None, protocol: str = "ocpp-2.0.1",
              links: list | None = None, energy_tolerance_wh: float | None = None,
              time_tolerance_s: float | None = None, version: str = "2.3.0") -> dict:
    """Findings on the CDRs of an OCPI 2.3.0 exchange and, with `trace` and `links` ([{"transaction_id", "cdr_id"}]),
    their reconciliation with the OCPP transactions. Writes nothing."""
    if not isinstance(records, list):
        return {"error": "the exchange must be a list of records"}
    if version not in exchange.VERSIONS:
        return {"error": f"OCPI version must be one of {', '.join(exchange.VERSIONS)}"}
    doc = exchange.VERSIONS[version]
    if protocol not in rules.PROTOCOLS:
        return {"error": f"protocol must be one of {', '.join(rules.PROTOCOLS)}"}
    tol_e = energy_tolerance_wh if isinstance(energy_tolerance_wh, (int, float)) and not isinstance(
        energy_tolerance_wh, bool) and energy_tolerance_wh >= 0 else None
    tol_t = time_tolerance_s if isinstance(time_tolerance_s, (int, float)) and not isinstance(
        time_tolerance_s, bool) and time_tolerance_s >= 0 else None
    findings: list[dict] = []

    def add(rule, i, cdr, path, what, tag, confidence):
        findings.append({"rule": rule, "record": i, "cdr": cdr.get("id") if isinstance(cdr.get("id"), str) else None,
                         "path": path, "what": what, "source": tag, "confidence": confidence,
                         "classification": "potential_issue"})

    only = set(SESSION_ONLY)
    cdrs = _cdrs(records, endpoints)
    by_id = {}
    for i, c in cdrs:
        if isinstance(c.get("id"), str):
            by_id.setdefault(c["id"], (i, c))
            if len(c["id"]) > 36 and c.get("credit") is not True:
                add("cdr_id_length", i, c, "id", f"has {len(c['id'])} characters; a non-credit CDR id SHALL have "
                    "at most 36", f"[{doc} §10.3.1]", 0.9)
        energy = 0.0
        has_energy = False
        for k, period in enumerate(c.get("charging_periods") or [] if isinstance(c.get("charging_periods"), list) else []):
            for d in period.get("dimensions") or [] if isinstance(period, dict) and isinstance(period.get("dimensions"), list) else []:
                if not isinstance(d, dict):
                    continue
                if d.get("type") in only:
                    add("cdr_session_dimension", i, c, f"charging_periods.{k}.dimensions", f"uses {d['type']}, which "
                        "SHALL only be used in Sessions", f"[{doc} §10.4.3]", 0.9)
                if d.get("type") == "ENERGY" and rules._number(d.get("volume")):
                    energy += d["volume"]
                    has_energy = True
        total = c.get("total_energy")
        if tol_e is not None and has_energy and rules._number(total) and abs(total - energy) * 1000 > tol_e:
            add("cdr_energy_periods", i, c, "total_energy", f"is {total:g} kWh, the ENERGY dimensions of the charging "
                f"periods add up to {energy:g} kWh ({DERIVED})", f"[{doc} §10.4.3]", 0.5)

    linked = 0
    txs = _transactions(trace, protocol) if trace is not None else {}
    for link in links or [] if isinstance(links, list) else []:
        if not isinstance(link, dict):
            continue
        tid, cid = link.get("transaction_id"), link.get("cdr_id")
        if cid not in by_id or tid is None or str(tid) not in txs:
            continue
        linked += 1
        i, c = by_id[cid]
        tx = txs[str(tid)]
        total = c.get("total_energy")
        if tol_e is not None and rules._number(total) and "first_wh" in tx:
            metered = tx["last_wh"] - tx["first_wh"]
            if abs(total * 1000 - metered) > tol_e:
                add("cdr_energy_meter", i, c, "total_energy", f"is {total:g} kWh, the register of transaction {tid} "
                    f"rose by {metered:g} Wh ({DERIVED})", f"[{doc} §10.3.1]", 0.5)
        start, end = rules._time(c.get("start_date_time")), rules._time(c.get("end_date_time"))
        if tol_t is not None and start is not None and end is not None:
            for key, label in (("start", "starts"), ("end", "ends")):
                t = tx.get(key)
                if t is not None and not (start - tol_t <= t <= end + tol_t):
                    add("cdr_time_window", i, c, f"{key}_date_time", f"does not cover transaction {tid}, which "
                        f"{label} outside the CDR period ({DERIVED})", f"[{doc} §10.3.1]", 0.5)
    counts: dict[str, int] = {}
    for f in findings:
        counts[f["rule"]] = counts.get(f["rule"], 0) + 1
    return {"cdrs": len(cdrs), "linked": linked, "transactions": len(txs), "findings": findings, "by_rule": counts,
            "energy_tolerance_wh": tol_e, "time_tolerance_s": tol_t,
            "not_checked": [x for x, v in (("energy (give energy_tolerance_wh)", tol_e),
                                           ("times (give time_tolerance_s)", tol_t)) if v is None],
            "assumptions": ["The standards do not link an OCPP transaction to an OCPI CDR: the links are the caller's.",
                            "The energy and time rules are derived (Wniosek), not stated by the source; confidence 0.5.",
                            "The register difference uses Energy.Active.Import.Register without phase, and in OCPP 1.6 "
                            "meterStart and meterStop.", "Findings start as potential_issue; a reviewer decides."]}
