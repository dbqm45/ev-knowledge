"""Synthetic OCPI exchanges and defects for measuring the OCPI audit rules (plan F8-03, F8-08).

The OCPP counterpart is evplatform/audit/synthetic.py. A clean exchange is a set of scenarios between a CPO and an
eMSP (a Token, Session, Tariff and CDR pushed, a Token updated, a StartSession command with its result, a
credentials registration, a real-time authorization, a GET of an unknown object). The bodies hold the required fields
of the message cards in knowledge/messages/ocpi-<version>, each with a placeholder of its type. Defects are injected
one at a time, each with the rules expected to report it; the first is the one it must trigger.

The CDR reconciliation is measured the same way on a CDR linked to an OCPP transaction (1.6, 2.0.1 and 2.1), with an
energy and a time tolerance so the derived rules run.

    python -m evplatform.roaming.synthetic [--json]

Every finding on a clean exchange counts as a false alarm; a finding of an unexpected rule on a defective exchange as a
false positive; a finding whose source tag is not of the OCPI version checked as a tag mismatch. The values are
placeholders; nothing here is data of a person, a party or a station.
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
from typing import Any

from evplatform.audit import rules
from evplatform.roaming import exchange, reconcile

VERSIONS = tuple(exchange.VERSIONS)                     # 2.3.0, 2.2.1
OCPP = ("ocpp-1.6", "ocpp-2.0.1", "ocpp-2.1")
TOLERANCE = {"energy_tolerance_wh": 10, "time_tolerance_s": 60}
NOW = "2026-01-01T10:00:00Z"
OK = {"status_code": 1000, "status_message": "Success", "timestamp": NOW}

EXCHANGE_DEFECTS = ("drop_required", "method_na", "content_type", "envelope_timestamp", "envelope_status",
                    "unknown_status_code", "custom_code_standard_module", "http_error_success_code",
                    "http_error_reached_ocpi", "patch_last_updated", "not_a_record")
EXPECTED = {
    "drop_required": ("ocpi_required",),
    "method_na": ("ocpi_method",),
    "content_type": ("ocpi_content_type",),
    "envelope_timestamp": ("ocpi_envelope",),
    "envelope_status": ("ocpi_envelope",),
    "unknown_status_code": ("ocpi_status_code",),
    "custom_code_standard_module": ("ocpi_status_code",),
    "http_error_success_code": ("ocpi_http_status",),
    "http_error_reached_ocpi": ("ocpi_http_status",),
    "patch_last_updated": ("ocpi_patch_last_updated",),
    "not_a_record": ("ocpi_record",),
}
CDR_DEFECTS = ("cdr_id_long", "cdr_session_dimension", "cdr_total_vs_periods", "cdr_total_vs_meter",
               "cdr_tx_before_cdr")
EXPECTED_CDR = {
    "cdr_id_long": ("cdr_id_length",),
    "cdr_session_dimension": ("cdr_session_dimension",),
    "cdr_total_vs_periods": ("cdr_energy_periods", "cdr_energy_meter"),   # total_energy no longer fits the meter
    "cdr_total_vs_meter": ("cdr_energy_meter",),
    "cdr_tx_before_cdr": ("cdr_time_window",),
}


def _sample(field: dict) -> Any:
    """A placeholder of the type of a field of a message card."""
    t = str(field.get("type") or "").lower()
    if t.startswith("datetime"):
        return NOW
    if t.startswith(("int", "number", "decimal")):
        return 1
    if t.startswith("boolean"):
        return True
    if "[" in t or "co najmniej" in t or "at least" in t:
        return [{}]
    if t.startswith(("cistring", "string", "url")):
        return "X1"
    return {}


def _body(messages: dict, name: str, **over) -> dict:
    """The required fields of the card `name` with placeholders, then the overrides."""
    out = {f["name"]: _sample(f) for f in (messages.get(name) or {}).get("fields") or [] if f.get("required")}
    out.update(over)
    return out


def _cdr(messages: dict, **over) -> dict:
    periods = [{"start_date_time": "2026-01-01T10:00:00Z", "dimensions": [{"type": "ENERGY", "volume": 5.0}]}]
    return _body(messages, "PostCdr", id="CDR1", start_date_time="2026-01-01T10:00:00Z",
                 end_date_time="2026-01-01T11:00:00Z", total_energy=5.0, charging_periods=periods, **over)


def scenarios(version: str, root: Path = rules.ROOT, model: dict | None = None) -> tuple[list, dict[str, list]]:
    """(endpoints, {scenario: records}) of a clean exchange of OCPI `version`."""
    protocol = f"ocpi-{version}"
    messages = {k.split("/", 1)[1]: v for k, v in (model or rules._model(root))["messages"].items()
                if k.startswith(protocol + "/")}
    cpo, msp = f"https://cpo.example/ocpi/{version}", f"https://msp.example/ocpi/{version}"
    endpoints = [{"identifier": m, "role": "RECEIVER", "url": f"{cpo}/{m}"}
                 for m in ("tokens", "commands", "locations")] + \
                [{"identifier": m, "role": "RECEIVER", "url": f"{msp}/{m}"} for m in ("sessions", "cdrs", "tariffs")] + \
                [{"identifier": "tokens", "role": "SENDER", "url": f"{msp}/tokens"},
                 {"identifier": "credentials", "role": "SENDER", "url": f"{cpo}/credentials"}]
    json_h = {"Content-Type": "application/json"}
    token_url = f"{cpo}/tokens/NL/XYZ/T1"
    put = lambda url, msg: {"method": "PUT", "url": url, "request": _body(messages, msg), "status": 200,  # noqa: E731
                            "response": OK, "headers": json_h}
    start = _body(messages, "StartSession", response_url="https://msp.example/cb/1")
    out = {
        "token_push": [put(token_url, "PutToken"),
                       {"method": "PATCH", "url": token_url, "request": {"valid": False, "last_updated": NOW},
                        "status": 200, "response": OK, "headers": json_h},
                       {"method": "GET", "url": token_url, "status": 200, "response": dict(OK, data={})}],
        "session_push": [put(f"{msp}/sessions/NL/CPO/S1", "PutSession")],
        "tariff_push": [put(f"{msp}/tariffs/NL/CPO/TA1", "PutTariff")],
        "cdr_push": [{"method": "POST", "url": f"{msp}/cdrs", "request": _cdr(messages), "status": 201,
                      "response": OK, "headers": json_h}],
        "start_session": [{"method": "POST", "url": f"{cpo}/commands/START_SESSION", "request": start, "status": 200,
                           "response": dict(OK, data=_body(messages, "CommandResponse", result="ACCEPTED")),
                           "headers": json_h},
                          {"method": "POST", "url": "https://msp.example/cb/1",
                           "request": _body(messages, "CommandResult", result="ACCEPTED"), "status": 200,
                           "response": OK, "headers": json_h}],
        "credentials": [{"method": "POST", "url": f"{cpo}/credentials", "request": _body(messages, "PostCredentials"),
                         "status": 200, "response": dict(OK, data=_body(messages, "PostCredentials")),
                         "headers": json_h}],
        "authorize": [{"method": "POST", "url": f"{msp}/tokens/T1/authorize", "status": 200,
                       "response": dict(OK, data=_body(messages, "AuthorizationInfo", allowed="ALLOWED"))}],
        "unknown_object": [{"method": "GET", "url": f"{cpo}/locations/NL/CPO/L404", "status": 404,
                            "response": dict(OK, status_code=2004, status_message="Unknown Location")}],
    }
    return endpoints, out


def _required_drops(records: list) -> list[tuple[int, str, str]]:
    """(record, body path, field) for every field of the request and response bodies of a scenario: each was put
    there as a required field of its card."""
    out = []
    for i, r in enumerate(records):
        for where, body in (("request", r.get("request")), ("response.data", (r.get("response") or {}).get("data"))):
            if isinstance(body, dict):
                for f in body:
                    out.append((i, where, f))
    return out


def inject(records: list, defect: str) -> list[list]:
    """Defective copies of a scenario for `defect` (none when it does not apply)."""
    out: list[list] = []

    def each(cond, change):
        for i, r in enumerate(records):
            if cond(r):
                bad = copy.deepcopy(records)
                change(bad[i])
                out.append(bad)

    body = lambda r: r["method"] in ("POST", "PUT", "PATCH") and r.get("request") is not None  # noqa: E731
    if defect == "drop_required":
        for i, where, f in _required_drops(records):
            if where == "request" and records[i]["method"] == "PATCH":
                continue                                    # a PATCH carries only what changes
            bad = copy.deepcopy(records)
            target = bad[i]["request"] if where == "request" else bad[i]["response"]["data"]
            if not target:
                continue
            del target[f]
            out.append(bad)
    elif defect == "method_na":
        each(lambda r: "/tokens/" in r["url"] and r["method"] == "PUT", lambda r: r.update(method="DELETE"))
    elif defect == "content_type":
        each(lambda r: body(r) and "headers" in r, lambda r: r.update(headers={"Content-Type": "text/plain"}))
    elif defect == "envelope_timestamp":
        each(lambda r: isinstance(r.get("response"), dict), lambda r: r["response"].pop("timestamp"))
    elif defect == "envelope_status":
        each(lambda r: isinstance(r.get("response"), dict), lambda r: r["response"].update(status_code="1000"))
    elif defect == "unknown_status_code":
        each(lambda r: isinstance(r.get("response"), dict), lambda r: r["response"].update(status_code=2042))
    elif defect == "custom_code_standard_module":
        each(lambda r: isinstance(r.get("response"), dict) and r["response"].get("status_code") == 1000,
             lambda r: r["response"].update(status_code=1901))
    elif defect == "http_error_success_code":
        each(lambda r: isinstance(r.get("response"), dict) and r["response"].get("status_code") == 1000,
             lambda r: r.update(status=500))
    elif defect == "http_error_reached_ocpi":
        each(lambda r: r["method"] != "GET" and isinstance(r.get("response"), dict)
             and r["response"].get("status_code") == 1000,
             lambda r: (r.update(status=400), r["response"].update(status_code=2001, data=None)))
    elif defect == "patch_last_updated":
        each(lambda r: r["method"] == "PATCH", lambda r: r["request"].pop("last_updated"))
    elif defect == "not_a_record":
        each(lambda r: True, lambda r: r.pop("url"))
    return out


def _tx_trace(protocol: str, start: str, end: str, first_wh: float, last_wh: float) -> list[dict]:
    """An OCPP transaction T1 (1.6: id 1) with its register at start and end."""
    if protocol == "ocpp-1.6":
        return [{"frame": [2, "a", "StartTransaction", {"connectorId": 1, "idTag": "X1", "meterStart": first_wh,
                                                         "timestamp": start}]},
                {"frame": [3, "a", {"transactionId": 1, "idTagInfo": {"status": "Accepted"}}]},
                {"frame": [2, "b", "StopTransaction", {"transactionId": 1, "meterStop": last_wh, "timestamp": end}]},
                {"frame": [3, "b", {}]}]
    out = []
    for mid, event, seq, ts, wh in (("a", "Started", 0, start, first_wh), ("b", "Ended", 1, end, last_wh)):
        out += [{"frame": [2, mid, "TransactionEvent", {
            "eventType": event, "seqNo": seq, "timestamp": ts, "triggerReason": "Authorized",
            "transactionInfo": {"transactionId": "T1"},
            "meterValue": [{"timestamp": ts, "sampledValue": [{"value": wh}]}]}]}, {"frame": [3, mid, {}]}]
    return out


def reconciliation_case(version: str, protocol: str, defect: str | None, root: Path = rules.ROOT,
                        model: dict | None = None) -> dict:
    """The input of a CDR reconciliation: a CDR of 5 kWh from 10:00 to 11:00 and a transaction from 10:05 to 10:50
    whose register rose by 5000 Wh; `defect` changes one of them."""
    messages = {k.split("/", 1)[1]: v for k, v in (model or rules._model(root))["messages"].items()
                if k.startswith(f"ocpi-{version}/")}
    cdr = _cdr(messages)
    start, last = "2026-01-01T10:05:00Z", 6000
    if defect == "cdr_id_long":
        cdr["id"] = "C" * 37
    elif defect == "cdr_session_dimension":
        cdr["charging_periods"][0]["dimensions"].append({"type": "STATE_OF_CHARGE", "volume": 80})
    elif defect == "cdr_total_vs_periods":
        cdr["total_energy"] = 7.0
    elif defect == "cdr_total_vs_meter":
        last = 8000
    elif defect == "cdr_tx_before_cdr":
        start = "2026-01-01T09:30:00Z"
    tid = "1" if protocol == "ocpp-1.6" else "T1"
    return {"records": [{"method": "POST", "url": f"https://msp.example/ocpi/{version}/cdrs", "request": cdr,
                         "status": 201, "response": OK}],
            "endpoints": [{"identifier": "cdrs", "role": "RECEIVER", "url": f"https://msp.example/ocpi/{version}/cdrs"}],
            "frames": _tx_trace(protocol, start, "2026-01-01T10:50:00Z", 1000, last),
            "links": [{"transaction_id": tid, "cdr_id": cdr["id"]}]}


class _Score:
    def __init__(self, defects: tuple):
        self.clean = self.defective = self.false_alarms = self.tp = self.fp = self.tag_mismatch = 0
        self.detected = {d: [0, 0] for d in defects}
        self.alarms: list[dict] = []
        self.misses: list[dict] = []

    def tags(self, findings: list[dict], doc: str) -> None:
        self.tag_mismatch += sum(1 for f in findings if not str(f.get("source") or "").startswith(f"[{doc} "))

    def clean_run(self, case: str, findings: list[dict], doc: str) -> None:
        self.clean += 1
        self.tags(findings, doc)
        for f in findings:
            self.false_alarms += 1
            self.fp += 1
            self.alarms.append({"case": case, "finding": f"{f['rule']}: {f['path']} {f['what']}"})

    def defect_run(self, case: str, defect: str, findings: list[dict], expected: tuple, doc: str) -> None:
        self.defective += 1
        self.detected[defect][1] += 1
        self.tags(findings, doc)
        for f in findings:
            if f["rule"] in expected:
                self.tp += 1
            else:
                self.fp += 1
                self.alarms.append({"case": f"{case}.{defect}", "finding": f"{f['rule']}: {f['path']} {f['what']}"})
        if expected[0] in {f["rule"] for f in findings}:
            self.detected[defect][0] += 1
        else:
            self.misses.append({"case": case, "defect": defect})

    def result(self) -> dict:
        total = self.tp + self.fp
        injected = sum(x[1] for x in self.detected.values())
        return {"clean": self.clean, "defective": self.defective, "false_alarms_on_clean": self.false_alarms,
                "precision": round(self.tp / total, 4) if total else None,
                "recall": round(sum(x[0] for x in self.detected.values()) / injected, 4) if injected else None,
                "tag_mismatches": self.tag_mismatch,
                "by_defect": {d: {"detected": a, "injected": b} for d, (a, b) in self.detected.items()},
                "false_positives": self.alarms[:50], "misses": self.misses[:50]}


def evaluate(root: Path = rules.ROOT) -> dict:
    """Runs the exchange rules over the scenarios of both OCPI versions and the reconciliation over a CDR linked to a
    transaction of each OCPP version, clean and with each defect."""
    model = rules._model(root)
    ex, cd = _Score(EXCHANGE_DEFECTS), _Score(CDR_DEFECTS)
    for version in VERSIONS:
        doc = exchange.VERSIONS[version]
        endpoints, cases = scenarios(version, root, model)
        for name, records in cases.items():
            case = f"{version}.{name}"
            ex.clean_run(case, exchange.audit_exchange(records, endpoints, root, model, version)["findings"], doc)
            for d in EXCHANGE_DEFECTS:
                for bad in inject(records, d):
                    res = exchange.audit_exchange(bad, endpoints, root, model, version)
                    ex.defect_run(case, d, res["findings"], EXPECTED[d], doc)
        for protocol in OCPP:
            case = f"{version}.{protocol}"
            for d in (None, *CDR_DEFECTS):
                inp = reconciliation_case(version, protocol, d, root, model)
                res = reconcile.reconcile(inp["records"], inp["endpoints"], inp["frames"], protocol, inp["links"],
                                          TOLERANCE["energy_tolerance_wh"], TOLERANCE["time_tolerance_s"], version)
                if res["linked"] != 1:
                    cd.misses.append({"case": case, "defect": d or "clean", "note": "CDR not linked to the transaction"})
                if d is None:
                    cd.clean_run(case, res["findings"], doc)
                else:
                    cd.defect_run(case, d, res["findings"], EXPECTED_CDR[d], doc)
    return {"versions": list(VERSIONS), "ocpp_protocols": list(OCPP), "exchange": ex.result(),
            "cdr_reconciliation": cd.result(), "tolerance": TOLERANCE,
            "note": ("Synthetic exchanges built from the knowledge base: they measure the rules against the base, not "
                     "the base against the standard; values are placeholders.")}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    r = evaluate()
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0
    for part in ("exchange", "cdr_reconciliation"):
        x = r[part]
        print(f"{part}: {x['clean']} clean and {x['defective']} defective cases; precision {x['precision']}, "
              f"recall {x['recall']}, false alarms on clean cases {x['false_alarms_on_clean']}, "
              f"tag mismatches {x['tag_mismatches']}")
        for d, v in x["by_defect"].items():
            print(f"  {d}: {v['detected']}/{v['injected']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
