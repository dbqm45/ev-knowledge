"""Synthetic traces and defects for measuring the audit rules (plan F8-08).

A clean trace is built from a variant of a reference process: every OCPP message of its steps becomes a frame whose
payload holds the required fields of the knowledge base with a valid value (the first enumeration value, a sample of
the type). Defects are injected one at a time into a clean trace, each with the rules expected to report it. The values
are placeholders; nothing here is data of a person or a station.

Precision matters more than recall at the start (specification 03 section 8): `evaluate` counts every finding on a clean
trace as a false alarm and every finding of an unexpected rule on a defective trace as a false positive.

    python -m evplatform.audit.synthetic [--protocol ocpp-2.0.1] [--json]
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
from pathlib import Path
from typing import Any

from evplatform.audit import rules

SAMPLES = {"integer": 1, "decimal": 1.5, "number": 1.5, "boolean": True, "datetime": "2026-01-01T00:00:00Z"}
DEFECTS = ("drop_required", "bad_enum", "wrong_type", "unanswered", "orphan_response", "reversed", "direction",
           "tx_seqno_gap", "tx_restart", "tx16_wrong_stop_id", "tx_retry_early",
           "tx_offline_unflagged", "tx_offline_drop_head", "clock_off", "meter_ended_dropped",
           "meter_periodic_missing", "meter_value_outside", "boot_pending_talk", "boot_rejected_talk",
           "tx16_out_of_order", "boot_status_dropped", "remote_start_no_trigger", "remote_start_wrong_id",
           "remote_start_wrong_token", "remote_start_unavailable", "remote_stop_rejected", "remote_stop_after_end",
           "remote_stop_no_trigger", "remote_stop_missing", "reserve_wrong_answer", "reserve_not_reported",
           "reserve_kept", "reserve_id_dropped", "availability_already", "availability_not_scheduled",
           "availability_unreported", "reset_onidle_accepted", "reset_tx_not_reset", "trigger_early",
           "trigger_boot_accepted", "trigger_unsent", "deauth_mismatch", "variables_wrong_count",
           "variables_wrong_type", "variables_value_kept", "report_after_not_supported", "firmware_no_request_id",
           "firmware_trigger_stale", "config_extra_key", "config_readonly_changed", "meter_register_down")
# rules a defect may legitimately trigger; the first is the one it must trigger
EXPECTED = {
    "drop_required": ("required",),
    "bad_enum": ("type",),
    "wrong_type": ("type", "remote_start_id"),       # a remoteStartId of the wrong type no longer matches
    "unanswered": ("unanswered", "sequence", "boot_in_flight"),       # a BootNotification without its response
    "orphan_response": ("orphan_response", "unanswered", "sequence", "boot_in_flight"),
    "reversed": ("sequence", "tx_event_type", "tx_id_reuse", "remote_start_trigger", "remote_start_id"),
    "direction": ("direction",),
    "tx_seqno_gap": ("tx_seqno",),
    "tx_restart": ("tx_id_reuse", "sequence", "remote_start_trigger", "remote_start_id"),   # Started after a remote start
    "tx16_wrong_stop_id": ("tx16_stop_id",),
    "tx_retry_early": ("tx_retry_interval", "sequence"),
    "tx_offline_unflagged": ("tx_offline_flag",),
    "tx_offline_drop_head": ("tx_offline_drop", "tx_seqno", "sequence"),
    "clock_off": ("clock_sync",),
    "meter_ended_dropped": ("meter_ended_missing",),
    "meter_periodic_missing": ("meter_periodic_gap",),
    "meter_value_outside": ("meter_value_window",),
    "boot_pending_talk": ("boot_pending_call", "boot_pending_error"),
    "boot_rejected_talk": ("boot_rejected_call", "boot_rejected_error", "boot_rejected_csms_call",
                           "boot_early_retry"),
    "tx16_out_of_order": ("tx16_order", "sequence"),
    "boot_status_dropped": ("boot_no_status", "sequence"),
    # the remote defects add a remote start or stop exchange, which the reference process may not hold
    "remote_start_no_trigger": ("remote_start_trigger", "sequence"),
    "remote_start_wrong_id": ("remote_start_id", "sequence"),
    "remote_start_wrong_token": ("remote_start_token", "sequence"),
    "remote_start_unavailable": ("remote_start_unavailable", "sequence"),
    "remote_stop_rejected": ("remote_stop_answer", "sequence"),
    "remote_stop_after_end": ("remote_stop_answer", "sequence", "unanswered"),
    "remote_stop_no_trigger": ("remote_stop_trigger", "sequence"),
    "remote_stop_missing": ("remote_stop_missing", "sequence", "tx16_stop_id"),
    # the reservation and availability defects add exchanges for EVSE (1.6: connector) 9, which the trace does not use
    "reserve_wrong_answer": ("reserve_answer", "sequence"),
    "reserve_not_reported": ("reserve_status", "sequence"),
    "reserve_kept": ("reserve_not_removed", "sequence"),
    "reserve_id_dropped": ("reserve_id_missing", "sequence"),
    "availability_already": ("availability_answer", "sequence"),
    "availability_not_scheduled": ("availability_scheduled", "sequence"),
    "availability_unreported": ("availability_status", "sequence"),
    "reset_onidle_accepted": ("reset_answer", "sequence"),
    "reset_tx_not_reset": ("reset_tx_end", "sequence", "boot_no_status"),     # 1.6: the reboot is a BootNotification
    "trigger_early": ("trigger_order", "sequence"),
    "trigger_boot_accepted": ("trigger_boot", "sequence"),
    "trigger_unsent": ("trigger_missing", "sequence"),
    "deauth_mismatch": ("deauth_stop", "sequence"),
    "variables_wrong_count": ("variables_count", "sequence"),
    "variables_wrong_type": ("variables_match", "sequence"),
    "variables_value_kept": ("variables_value", "sequence"),
    "report_after_not_supported": ("report_not_supported", "sequence"),
    "firmware_no_request_id": ("firmware_request_id", "sequence"),
    "firmware_trigger_stale": ("firmware_trigger", "sequence"),
    "config_extra_key": ("config_keys", "sequence"),
    "config_readonly_changed": ("config_answer", "sequence"),
    "meter_register_down": ("meter_register_decrease",),
}
# the station configuration the retry rules are given in the evaluation (placeholder values, E13)
RETRY = {"attempts": 3, "interval": 30}
CLOCK = {"time_source": ["Heartbeat"], "tolerance": 5}
METER = {"updated_interval": 60, "ended_measurands": ["Energy.Active.Import.Register"]}


class Builder:
    def __init__(self, ck: rules.Checker):
        self.ck = ck

    def value(self, ftype: str, depth: int = 0) -> Any:
        base, many, limit = rules._base_type(ftype)
        t = self.ck.types.get(base)
        if base.lower().startswith("cistring"):
            v: Any = "x"
        elif t and t.get("values"):
            first = t["values"][0]
            v = str(first.get("value") if isinstance(first, dict) else first)
        elif t and t.get("fields") is not None and depth < rules.MAX_DEPTH:
            v = self.payload(t.get("fields"), None, depth + 1)
        elif base.lower() in SAMPLES:
            v = SAMPLES[base.lower()]
        elif base.endswith("Type") or base.endswith("Status"):
            v = {} if not base.endswith("EnumType") else "Unknown"
        else:
            v = "x" if limit is None else "x"[:limit]
        return [v] if many else v

    def payload(self, fields: list[dict] | None, statuses: list | None, depth: int = 0) -> dict:
        out = {}
        for f in fields or []:
            if not f.get("required"):
                continue
            if f.get("name") == "status" and statuses:
                out["status"] = str(statuses[0])
            else:
                out[f["name"]] = self.value(f.get("type"), depth)
        return out


def clean_trace(ck: rules.Checker, process: dict, variant: dict) -> list[dict]:
    b = Builder(ck)
    steps = {s["id"]: s for s in process.get("steps") or []}
    frames: list[dict] = []
    pending: dict[str, list[str]] = {}    # response message name -> message ids of the open calls, oldest first
    n = 0
    for sid in variant.get("sequence") or []:
        for full in steps.get(sid, {}).get("messages") or []:
            proto, _, name = full.partition("/")
            if proto != ck.protocol or name not in ck.messages:
                continue
            m = ck.messages[name]
            to = "to_csms" if m.get("sender") == "evse" else "to_station"
            if m.get("role") == "response":
                mid = pending[name].pop(0) if pending.get(name) else None
                if mid is not None:
                    frames.append({"frame": [3, mid, b.payload(m.get("fields"), m.get("statuses"))], "direction": to})
                continue
            n += 1
            mid = f"m{n}"
            frames.append({"frame": [2, mid, name, b.payload(m.get("fields"), m.get("statuses"))], "direction": to})
            resp = ck.response_of(name)
            if resp:
                # answer at once unless the same step or a later step lists the response
                later = [x for x in (variant.get("sequence") or [])[(variant.get("sequence") or []).index(sid):]]
                if any(f"{ck.protocol}/{resp}" in (steps.get(x, {}).get("messages") or []) for x in later):
                    pending.setdefault(resp, []).append(mid)
                else:
                    rm = ck.messages.get(resp) or {}
                    frames.append({"frame": [3, mid, b.payload(rm.get("fields"), rm.get("statuses"))],
                                   "direction": "to_station" if to == "to_csms" else "to_csms"})
    for resp, mids in pending.items():                 # close calls whose response step the variant does not reach
        rm = ck.messages.get(resp) or {}
        for mid in mids:
            frames.append({"frame": [3, mid, b.payload(rm.get("fields"), rm.get("statuses"))], "direction": None})
    _number_transactions(frames)
    _remote_starts(frames)
    if ck.protocol != "ocpp-1.6":                  # 1.6 FirmwareStatusNotification has only a status
        _firmware_requests(frames)
    return frames


def _firmware_requests(frames: list[dict]) -> None:
    """A FirmwareStatusNotification other than Idle carries the requestId of the update (201-P2 L01.FR.20)."""
    rid = next((f["frame"][3].get("requestId") for f in frames if f["frame"][0] == 2
                and f["frame"][2] in ("UpdateFirmware", "PublishFirmware") and isinstance(f["frame"][3], dict)), 1)
    for f in frames:
        fr = f["frame"]
        if fr[0] == 2 and fr[2] == "FirmwareStatusNotification" and isinstance(fr[3], dict) \
                and fr[3].get("status") != "Idle":
            fr[3]["requestId"] = rid if rid is not None else 1


def _remote_starts(frames: list[dict]) -> None:
    """The first Started event after an accepted RequestStartTransaction is the remote start: triggerReason
    RemoteStart, the remoteStartId and the idToken of the request (201-P2 F01.FR.19, F01.FR.25, F01.FR.04)."""
    answers = {f["frame"][1]: f["frame"][2] for f in frames if f["frame"][0] == 3 and isinstance(f["frame"][2], dict)}
    for i, f in enumerate(frames):
        fr = f["frame"]
        if fr[0] != 2 or fr[2] != "RequestStartTransaction" or (answers.get(fr[1]) or {}).get("status") != "Accepted":
            continue
        event = next((x["frame"][3] for x in frames[i + 1:] if x["frame"][0] == 2 and x["frame"][2] == "TransactionEvent"
                      and x["frame"][3].get("eventType") == "Started"), None)
        if event is not None:
            _as_remote_start(event, fr[3])


def _as_remote_start(event: dict, request: dict) -> None:
    event["triggerReason"] = "RemoteStart"
    event["transactionInfo"] = dict(event.get("transactionInfo") or {}, remoteStartId=request.get("remoteStartId"))
    event["idToken"] = copy.deepcopy(request.get("idToken"))


def _number_transactions(frames: list[dict]) -> None:
    """One transaction per trace: Started, Updated ..., Ended, seqNo from 0 (201-P2 Messages §1.60.1, E §1.3.2.1)."""
    tx = [f["frame"][3] for f in frames if f["frame"][0] == 2 and f["frame"][2] == "TransactionEvent"]
    for k, p in enumerate(tx):
        p["eventType"] = "Started" if k == 0 else "Ended" if k == len(tx) - 1 else "Updated"
        p["seqNo"] = k
        info = p.get("transactionInfo") if isinstance(p.get("transactionInfo"), dict) else {}
        p["transactionInfo"] = dict(info, transactionId="tx-1")
        if p["eventType"] == "Ended":                  # the configured end value (201-P2 E06.FR.11; METER)
            p["meterValue"] = [{"timestamp": p.get("timestamp") or "2026-01-01T00:00:00Z",
                                "sampledValue": [{"value": 1.5, "context": "Transaction.End"}]}]


def _stamp(payload: Any) -> float | None:
    return rules._time(payload.get("timestamp")) if isinstance(payload, dict) else None


def _iso(t: float) -> str:
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat()


def _calls(trace: list[dict]) -> list[int]:
    return [i for i, f in enumerate(trace) if f["frame"][0] == 2]


def _register_defect(t: list[dict], tx: list[dict]) -> list[dict] | None:
    """A register value that goes down within a transaction ([201-P2 J02.FR.16], [16 §7.31])."""
    calls = {f["frame"][2]: f for f in t if f["frame"][0] == 2 and isinstance(f["frame"][3], dict)}
    start, stop = calls.get("StartTransaction"), calls.get("StopTransaction")
    if start and stop:                                 # OCPP 1.6: the earlier reading is the higher one
        answer = next((f for f in t if f["frame"][0] == 3 and f["frame"][1] == start["frame"][1]), None)
        tx_id = answer["frame"][2].get("transactionId") if answer and isinstance(answer["frame"][2], dict) else None
        if tx_id is None or stop["frame"][3].get("transactionId") != tx_id:
            return None
        a, b = _stamp(start["frame"][3]), _stamp(stop["frame"][3])
        if a is None or b is None:
            return None
        first_start = a <= b
        start["frame"][3]["meterStart"], stop["frame"][3]["meterStop"] = (1000, 1) if first_start else (1, 1000)
        return t
    ends = [f for f in tx if f["frame"][3].get("eventType") == "Ended"]
    starts = [f for f in tx if f["frame"][3].get("eventType") == "Started"]
    if not ends or not starts:
        return None
    mv = ends[0]["frame"][3].get("meterValue") or []
    end_t = rules._time(mv[0].get("timestamp")) if mv and isinstance(mv[0], dict) else None
    if end_t is None:
        return None
    starts[0]["frame"][3]["meterValue"] = [{"timestamp": _iso(end_t - 10),
                                            "sampledValue": [{"value": 1000.0, "context": "Transaction.Begin"}]}]
    return t


def inject(ck: rules.Checker, trace: list[dict], defect: str) -> list[dict] | None:
    """A copy of `trace` with one defect, or None when the trace has no place for it."""
    t = copy.deepcopy(trace)
    tx = [f for f in t if f["frame"][0] == 2 and f["frame"][2] == "TransactionEvent"
          and isinstance(f["frame"][3], dict) and "seqNo" in f["frame"][3]]
    if defect.startswith("remote_"):
        return _remote_defect(ck, t, tx, defect)
    if defect.startswith(("reserve_", "availability_")):
        return _station_defect(ck, t, tx, defect)
    if defect.startswith(("reset_", "trigger_", "deauth_")):
        return _control_defect(ck, t, tx, defect)
    if defect.startswith(("variables_", "report_", "firmware_", "config_")):
        head = _device_defect(ck.protocol, defect)
        return head + t if head else None
    if defect == "tx16_wrong_stop_id":
        stop = next((f for f in t if f["frame"][0] == 2 and f["frame"][2] == "StopTransaction"
                     and isinstance(f["frame"][3], dict)), None)
        started = any(f["frame"][0] == 2 and f["frame"][2] == "StartTransaction" for f in t)
        if stop is None or not started:
            return None
        stop["frame"][3]["transactionId"] = (stop["frame"][3].get("transactionId") or 0) + 1
        return t
    if defect == "tx_offline_unflagged":
        stamps = [_stamp(f["frame"][3]) for f in tx]
        stamps = [s for s in stamps if s is not None]
        if not stamps:
            return None
        lo, hi = min(stamps) - 60, max(stamps) + 60      # the connection was down while the events occurred
        return [{"event": "disconnected", "ts": lo}, {"event": "connected", "ts": hi}] + t
    if defect == "tx_offline_drop_head":
        if len(tx) < 2 or tx[0]["frame"][3].get("eventType") != "Started":
            return None
        start = tx[0]
        ans = next((f for f in t if f["frame"][0] == 3 and f["frame"][1] == start["frame"][1]), None)
        if ans is None:
            return None
        base = 1_765_000_000                           # a fixed time: Started online, three queued, the rest online
        start["frame"][3]["timestamp"] = _iso(base)
        for k, f in enumerate(tx[1:]):
            f["frame"][3]["seqNo"] += 3
            f["frame"][3]["timestamp"] = _iso(base + 2000 + k)
        queued = []
        for q in (2, 3):                               # seqNo 1, the first queued message, was dropped
            call, reply = copy.deepcopy(start), copy.deepcopy(ans)
            call["frame"][1] = reply["frame"][1] = f"queued-{q}"
            call["frame"][3].update(eventType="Updated", seqNo=q, offline=True, timestamp=_iso(base + 100 * q))
            queued += [call, reply]
        at = t.index(ans) + 1
        return ([{"event": "disconnected", "ts": base + 50}, {"event": "connected", "ts": base + 1000}]
                + t[:at] + queued + t[at:])
    if defect in ("meter_ended_dropped", "meter_periodic_missing", "meter_value_outside"):
        ends = [f for f in tx if f["frame"][3].get("eventType") == "Ended"]
        starts = [f for f in tx if f["frame"][3].get("eventType") == "Started"]
        if not ends or not starts:
            return None
        base, step = 1_765_000_000, METER["updated_interval"]
        if defect == "meter_ended_dropped":
            ends[0]["frame"][3].pop("meterValue", None)
            return t
        if defect == "meter_periodic_missing":       # no periodic sample for three intervals after Started
            for f in tx:
                f["frame"][3]["timestamp"] = _iso(base if f is starts[0] else base + 3 * step)
            return t
        for f in tx:                                   # every event at one time: no periodic gap
            f["frame"][3]["timestamp"] = _iso(base)
        p = starts[0]["frame"][3]                      # two samples, the first two intervals before the event
        p["meterValue"] = [{"timestamp": _iso(base - 2 * step), "sampledValue": [{"value": 1.5}]},
                           {"timestamp": _iso(base), "sampledValue": [{"value": 1.5}]}]
        return t
    if defect == "meter_register_down":
        return _register_defect(t, tx)
    if defect in ("boot_pending_talk", "boot_rejected_talk"):
        boot = next((f for f in t if f["frame"][0] == 2 and f["frame"][2] == "BootNotification"), None)
        answer = boot and next((f for f in t if f["frame"][0] == 3 and f["frame"][1] == boot["frame"][1]), None)
        if not answer or not isinstance(answer["frame"][2], dict):
            return None
        at = t.index(answer)
        talk = next((f for f in t[at + 1:] if f["frame"][0] == 2 and f["frame"][2] != "BootNotification"
                     and (ck.messages.get(f["frame"][2]) or {}).get("sender") == "evse"), None)
        if talk is None:
            return None
        for i, f in enumerate(t):                      # a time on every frame, one second apart
            f["ts"] = i
        t[at + 1:] = [f for f in t[at + 1:] if not (f["frame"][0] == 2 and f["frame"][2] in rules.BOOT_INSTRUCTIONS[ck.protocol])]
        status = "Pending" if defect == "boot_pending_talk" else "Rejected"
        answer["frame"][2].update(status=status, interval=300)   # the station talks anyway
        return t
    if defect == "boot_status_dropped":
        if "boot_no_status" not in rules.BOOT_TAGS[ck.protocol]:
            return None
        ids = {f["frame"][1] for f in t if f["frame"][0] == 2 and f["frame"][2] == "StatusNotification"}
        if not ids or not any(f["frame"][0] == 2 and f["frame"][2] == "BootNotification" for f in t):
            return None
        out = [f for f in t if f["frame"][1] not in ids]           # the station never reports its connectors
        return out if any(f["frame"][0] == 2 and f["frame"][2] not in ("BootNotification",) for f in out) else None
    if defect == "tx16_out_of_order":
        if ck.protocol != "ocpp-1.6":
            return None
        rel = [f for f in t if f["frame"][0] == 2 and f["frame"][2] in ("StartTransaction", "StopTransaction")
               and isinstance(f["frame"][3], dict)]
        if len(rel) < 2:
            return None
        rel[0]["frame"][3]["timestamp"] = "2026-01-01T10:00:00Z"
        rel[-1]["frame"][3]["timestamp"] = "2026-01-01T09:00:00Z"     # the stop is stamped before the start
        return t
    if defect == "clock_off":
        boot = next((f for f in t if f["frame"][0] == 2 and f["frame"][2] == "BootNotification"), None)
        answer = boot and next((f for f in t if f["frame"][0] == 3 and f["frame"][1] == boot["frame"][1]), None)
        if not answer or not isinstance(answer["frame"][2], dict) or "currentTime" not in answer["frame"][2]:
            return None
        anchor = rules._time(answer["frame"][2]["currentTime"])
        later = [f for f in t[t.index(answer) + 1:] if f["frame"][0] == 2 and isinstance(f["frame"][3], dict)
                 and isinstance(f["frame"][3].get("timestamp"), str)
                 and (ck.messages.get(f["frame"][2]) or {}).get("sender") == "evse"]
        if anchor is None or not later:
            return None
        for f in t:
            f["ts"] = anchor                           # all frames at the CSMS time: no drift
        later[0]["frame"][3]["timestamp"] = dt.datetime.fromtimestamp(anchor + 3600, dt.timezone.utc).isoformat()
        return t
    if defect == "tx_retry_early":
        if not tx:
            return None
        for i, f in enumerate(t):                      # a time on every frame, 100 s apart
            f["ts"] = i * 100
        first = tx[0]
        ans = next((f for f in t if f["frame"][0] == 3 and f["frame"][1] == first["frame"][1]), None)
        if ans is None:
            return None
        resend, answer = copy.deepcopy(first), copy.deepcopy(ans)
        resend["frame"][1] = answer["frame"][1] = "retry"
        ans["frame"] = [4, first["frame"][1], "InternalError", "", {}]   # the CSMS fails to process it
        resend["ts"], answer["ts"] = ans["ts"] + 5, ans["ts"] + 6       # resent after 5 s, not 30 s
        at = t.index(ans) + 1
        return t[:at] + [resend, answer] + t[at:]
    if defect == "tx_seqno_gap":
        if len(tx) < 2:
            return None
        tx[-1]["frame"][3]["seqNo"] += 1               # the Ended event skips a number
        return t
    if defect == "tx_restart":
        if len(tx) < 2:
            return None
        call = copy.deepcopy(tx[0])
        call["frame"][1] = "restart"
        answer = next(copy.deepcopy(f) for f in t if f["frame"][0] == 3 and f["frame"][1] == tx[0]["frame"][1])
        answer["frame"][1] = "restart"
        return t + [call, answer]                      # a new Started with the transactionId that ended
    if defect in ("drop_required", "bad_enum", "wrong_type"):
        for i, f in enumerate(t):
            fr = f["frame"]
            if fr[0] == 3:
                call = next((x["frame"] for x in t if x["frame"][0] == 2 and x["frame"][1] == fr[1]), None)
                name = ck.response_of(call[2]) if call else None
            else:
                name = fr[2]
            m = ck.messages.get(name or "") or {}
            payload = fr[3] if fr[0] == 2 else fr[2]
            for fd in m.get("fields") or []:
                key = fd.get("name")
                if not fd.get("required") or key not in payload:
                    continue
                base, many, _ = rules._base_type(fd.get("type"))
                ty = ck.types.get(base) or {}
                if defect == "drop_required":
                    del payload[key]
                    return t
                if defect == "bad_enum" and not many and (ty.get("values") or (key == "status" and m.get("statuses"))):
                    payload[key] = "NotAValueOfTheEnumeration"
                    return t
                if defect == "wrong_type" and not many and base.lower() in ("integer", "boolean", "datetime"):
                    payload[key] = [] if base.lower() != "integer" else "one"
                    return t
        return None
    if defect == "unanswered":
        idx = next((i for i, f in enumerate(t) if f["frame"][0] == 3), None)
        if idx is None:
            return None
        del t[idx]
        return t
    if defect == "orphan_response":
        idx = next((i for i, f in enumerate(t) if f["frame"][0] == 3), None)
        if idx is None:
            return None
        t[idx]["frame"][1] = "no-such-call"
        return t
    if defect == "reversed":
        # reverse the order of the exchanges (a call with its response stays together)
        exchanges: list[list[dict]] = []
        for f in t:
            if f["frame"][0] == 2:
                exchanges.append([f])
            else:
                owner = next((e for e in exchanges if e[0]["frame"][1] == f["frame"][1]), None)
                (owner if owner is not None else exchanges[-1]).append(f)
        names = [e[0]["frame"][2] for e in exchanges]
        if names == names[::-1]:                       # the reversed order of calls is the same order
            return None
        return [f for e in reversed(exchanges) for f in e]
    if defect == "direction":
        for f in t:
            if f["frame"][0] == 2 and f.get("direction"):
                f["direction"] = "to_station" if f["direction"] == "to_csms" else "to_csms"
                return t
        return None
    raise ValueError(f"unknown defect {defect}")


def _exchange(mid: str, action: str, payload: dict, answer: dict, to: str) -> list[dict]:
    back = "to_csms" if to == "to_station" else "to_station"
    return [{"frame": [2, mid, action, payload], "direction": to}, {"frame": [3, mid, answer], "direction": back}]


def _remote_defect(ck: rules.Checker, t: list[dict], tx: list[dict], defect: str) -> list[dict] | None:
    """Remote start and stop defects: an exchange is added where the trace has none (see EXPECTED)."""
    if ck.protocol == "ocpp-1.6":
        return _remote_defect_16(t, defect)
    if defect == "remote_stop_missing":
        return None
    started = next((f for f in tx if f["frame"][3].get("eventType") == "Started"), None)
    ended = next((f for f in tx if f["frame"][3].get("eventType") == "Ended"), None)
    if started is None or ended is None or started is ended:
        return None
    tid = (started["frame"][3].get("transactionInfo") or {}).get("transactionId")
    if defect.startswith("remote_stop_"):
        at = t.index(ended) + (2 if defect == "remote_stop_after_end" else 0)
        answer = "Rejected" if defect == "remote_stop_rejected" else "Accepted"
        if defect == "remote_stop_no_trigger":          # the Ended event ignores the accepted stop
            ended["frame"][3]["triggerReason"] = "Authorized"
        return t[:at] + _exchange("remote-stop", "RequestStopTransaction", {"transactionId": tid},
                                  {"status": answer}, "to_station") + t[at:]
    request = {"remoteStartId": 7, "idToken": {"idToken": "remote", "type": "Central"}}
    added: list[dict] = []
    if defect == "remote_start_unavailable":
        request["evseId"] = 1
        added = _exchange("status-1", "StatusNotification", {"timestamp": "2026-01-01T00:00:00Z",
                          "connectorStatus": "Unavailable", "evseId": 1, "connectorId": 1}, {}, "to_csms")
    at = t.index(started)
    t = t[:at] + added + _exchange("remote-start", "RequestStartTransaction", request, {"status": "Accepted"},
                                   "to_station") + t[at:]
    # earlier accepted remote starts of the clean trace are answered Rejected, so the added one is the open one
    for f in t[:at]:
        if f["frame"][0] == 2 and f["frame"][2] == "RequestStartTransaction":
            for x in t:
                if x["frame"][0] == 3 and x["frame"][1] == f["frame"][1]:
                    x["frame"][2]["status"] = "Rejected"
    event = started["frame"][3]
    _as_remote_start(event, request)
    if defect == "remote_start_no_trigger":
        event["triggerReason"] = "Authorized"
    elif defect == "remote_start_wrong_id":
        event["transactionInfo"]["remoteStartId"] = 8
    elif defect == "remote_start_wrong_token":
        event["idToken"]["idToken"] = "another"
    return t


def _remote_defect_16(t: list[dict], defect: str) -> list[dict] | None:
    start = next((f for f in t if f["frame"][0] == 2 and f["frame"][2] == "StartTransaction"
                  and isinstance(f["frame"][3], dict)), None)
    conf = start and next((f for f in t if f["frame"][0] == 3 and f["frame"][1] == start["frame"][1]
                           and isinstance(f["frame"][2], dict)), None)
    stop = next((f for f in t if f["frame"][0] == 2 and f["frame"][2] == "StopTransaction"
                 and isinstance(f["frame"][3], dict)), None)
    if not conf or stop is None or t.index(stop) < t.index(conf):
        return None
    tid = conf["frame"][2].get("transactionId")
    stop["frame"][3]["transactionId"] = tid
    if defect == "remote_start_wrong_token":
        at = t.index(start)
        return t[:at] + _exchange("remote-start", "RemoteStartTransaction",
                                  {"idTag": "another", "connectorId": start["frame"][3].get("connectorId")},
                                  {"status": "Accepted"}, "to_station") + t[at:]
    if defect == "remote_stop_after_end":
        reply = next((f for f in t if f["frame"][0] == 3 and f["frame"][1] == stop["frame"][1]), stop)
        at = t.index(reply) + 1
        return t[:at] + _exchange("remote-stop", "RemoteStopTransaction", {"transactionId": tid},
                                  {"status": "Accepted"}, "to_station") + t[at:]
    if defect == "remote_stop_missing":                  # accepted, then the station talks but never stops
        at = t.index(stop)
        rest = [f for f in t[at:] if f["frame"][1] != stop["frame"][1]]
        if not any(f["frame"][0] == 2 and f.get("direction") == "to_csms" for f in rest):
            return None
        return t[:at] + _exchange("remote-stop", "RemoteStopTransaction", {"transactionId": tid},
                                  {"status": "Accepted"}, "to_station") + rest
    return None


def _status(mid: str, value: str, v16: bool, where: int = 9) -> list[dict]:
    payload = ({"connectorId": where, "errorCode": "NoError", "status": value} if v16 else
               {"timestamp": "2026-01-01T00:00:00Z", "connectorStatus": value, "evseId": where, "connectorId": 1})
    return _exchange(mid, "StatusNotification", payload, {}, "to_csms")


def _station_defect(ck: rules.Checker, t: list[dict], tx: list[dict], defect: str) -> list[dict] | None:
    """Reservation and availability defects (see EXPECTED); EVSE or connector 9 keeps them apart from the trace."""
    v16 = ck.protocol == "ocpp-1.6"
    token = {"idToken": "reserved", "type": "ISO14443"}
    expiry = "2099-01-01T00:00:00Z"

    def reserve(where: Any, answer: str, tag: Any = None) -> list[dict]:
        req = ({"connectorId": where, "expiryDate": expiry, "idTag": tag or "reserved", "reservationId": 5} if v16 else
               dict({"id": 5, "expiryDateTime": expiry, "idToken": tag or token},
                    **({"evseId": where} if where is not None else {})))
        return _exchange("reserve", "ReserveNow", req, {"status": answer}, "to_station")

    def change(where: Any, answer: str) -> list[dict]:
        req = {"connectorId": where, "type": "Inoperative"} if v16 else \
            {"operationalStatus": "Inoperative", "evse": {"id": where}}
        return _exchange("availability", "ChangeAvailability", req, {"status": answer}, "to_station")

    talks = any(f["frame"][0] == 2 and f.get("direction") == "to_csms" for f in t)
    head: list[dict] | None = None
    if defect == "reserve_wrong_answer":
        head = _status("st-9", "Faulted", v16) + reserve(9, "Accepted")
    elif defect == "reserve_not_reported" and not v16 and talks:
        head = _status("st-9", "Available", v16) + reserve(9, "Accepted")
    elif defect == "reserve_kept" and not v16:
        head = (_status("st-9", "Available", v16) + reserve(9, "Accepted") + _status("st-9r", "Reserved", v16)
                + _status("st-9u", "Unavailable", v16))
    elif defect == "availability_already":
        head = _status("st-9", "Unavailable", v16) + change(9, "Rejected")
    elif defect == "availability_unreported" and talks:
        head = _status("st-9", "Available", v16) + change(9, "Accepted")
    if head is not None:
        return head + t
    if defect == "reserve_id_dropped":
        if v16:
            start = next((f for f in t if f["frame"][0] == 2 and f["frame"][2] == "StartTransaction"
                          and isinstance(f["frame"][3], dict)), None)
            if start is None:
                return None
            start["frame"][3].pop("reservationId", None)
            at = t.index(start)
            return t[:at] + reserve(start["frame"][3].get("connectorId"), "Accepted", start["frame"][3].get("idTag")) + t[at:]
        started = next((f for f in tx if f["frame"][3].get("eventType") == "Started"), None)
        if started is None or any("reservationId" in f["frame"][3] for f in tx):
            return None
        own = started["frame"][3].setdefault("idToken", copy.deepcopy(token))
        at = t.index(started)
        return t[:at] + reserve(None, "Accepted", copy.deepcopy(own)) + t[at:]
    if defect == "availability_not_scheduled":
        if v16:
            start = next((f for f in t if f["frame"][0] == 2 and f["frame"][2] == "StartTransaction"
                          and isinstance(f["frame"][3], dict)), None)
            conf = start and next((f for f in t if f["frame"][0] == 3 and f["frame"][1] == start["frame"][1]
                                   and isinstance(f["frame"][2], dict) and "transactionId" in f["frame"][2]), None)
            if not conf:
                return None
            at = t.index(conf) + 1
            return t[:at] + change(start["frame"][3].get("connectorId"), "Accepted") + t[at:]
        started = next((f for f in tx if f["frame"][3].get("eventType") == "Started"), None)
        reply = started and next((f for f in t if f["frame"][0] == 3 and f["frame"][1] == started["frame"][1]), None)
        if not reply or any(f["frame"][3].get("eventType") == "Ended" and t.index(f) < t.index(reply) for f in tx):
            return None
        started["frame"][3]["evse"] = {"id": 9}
        at = t.index(reply) + 1
        return t[:at] + change(9, "Accepted") + t[at:]
    return None


def _control_defect(ck: rules.Checker, t: list[dict], tx: list[dict], defect: str) -> list[dict] | None:
    """Reset, trigger and deauthorisation defects (see EXPECTED)."""
    v16 = ck.protocol == "ocpp-1.6"

    def trigger(message: str, answer: str) -> list[dict]:
        return _exchange("trigger", "TriggerMessage", {"requestedMessage": message}, {"status": answer}, "to_station")
    if defect == "trigger_early":
        ask = trigger("Heartbeat", "Accepted")
        return ask[:1] + _exchange("triggered", "Heartbeat", {}, {"currentTime": "2026-01-01T00:00:00Z"},
                                   "to_csms") + ask[1:] + t
    if defect == "trigger_unsent":
        if v16 or any(f["frame"][0] == 2 and f["frame"][2] == "LogStatusNotification" for f in t) \
                or not any(f["frame"][0] == 2 and f.get("direction") == "to_csms" for f in t):
            return None
        return trigger("LogStatusNotification", "Accepted") + t
    if defect == "trigger_boot_accepted":
        boot = next((f for f in t if f["frame"][0] == 2 and f["frame"][2] == "BootNotification"), None)
        reply = boot and next((f for f in t if f["frame"][0] == 3 and f["frame"][1] == boot["frame"][1]
                               and isinstance(f["frame"][2], dict)), None)
        if v16 or not reply or reply["frame"][2].get("status") != "Accepted":
            return None
        at = t.index(reply) + 1
        return t[:at] + trigger("BootNotification", "Accepted") + t[at:]
    if v16:
        if defect != "reset_tx_not_reset":
            return None
        start = next((f for f in t if f["frame"][0] == 2 and f["frame"][2] == "StartTransaction"), None)
        conf = start and next((f for f in t if f["frame"][0] == 3 and f["frame"][1] == start["frame"][1]
                               and isinstance(f["frame"][2], dict) and "transactionId" in f["frame"][2]), None)
        if not conf:
            return None
        at = t.index(conf) + 1                         # a soft reset, then the reboot before any StopTransaction
        stop_ids = {f["frame"][1] for f in t if f["frame"][0] == 2 and f["frame"][2] == "StopTransaction"}
        rest = [f for f in t[at:] if f["frame"][1] not in stop_ids]
        return (t[:at] + _exchange("reset", "Reset", {"type": "Soft"}, {"status": "Accepted"}, "to_station")
                + _exchange("reboot", "BootNotification", {"chargePointModel": "x", "chargePointVendor": "x"},
                            {"currentTime": "2026-01-01T00:00:00Z", "interval": 300, "status": "Accepted"}, "to_csms")
                + rest)
    started = next((f for f in tx if f["frame"][3].get("eventType") == "Started"), None)
    ended = next((f for f in tx if f["frame"][3].get("eventType") == "Ended"), None)
    if started is None or ended is None or started is ended:
        return None
    at = t.index(ended)
    if defect == "reset_onidle_accepted":
        return t[:at] + _exchange("reset", "Reset", {"type": "OnIdle"}, {"status": "Accepted"}, "to_station") + t[at:]
    if defect == "reset_tx_not_reset":                 # the Ended event keeps the trigger of the clean trace
        return t[:at] + _exchange("reset", "Reset", {"type": "Immediate"}, {"status": "Accepted"}, "to_station") + t[at:]
    if defect == "deauth_mismatch":
        reply = next((f for f in t if f["frame"][0] == 3 and f["frame"][1] == started["frame"][1]
                      and isinstance(f["frame"][2], dict)), None)
        if reply is None:
            return None
        reply["frame"][2]["idTokenInfo"] = {"status": "Invalid"}
        ended["frame"][3]["triggerReason"] = "Deauthorized"     # without stoppedReason DeAuthorized
        ended["frame"][3]["transactionInfo"].pop("stoppedReason", None)
        return t
    return None


def _device_defect(protocol: str, defect: str) -> list[dict] | None:
    """Device model, firmware and configuration defects (see EXPECTED): exchanges added at the start of the trace."""
    def cv(**extra: Any) -> dict:
        return dict({"component": {"name": "OCPPCommCtrlr"}, "variable": {"name": "HeartbeatInterval"}}, **extra)

    def firmware(mid: str, status: str, rid: Any = 7) -> list[dict]:
        payload = dict({"status": status}, **({"requestId": rid} if rid is not None else {}))
        return _exchange(mid, "FirmwareStatusNotification", payload, {}, "to_csms")
    if protocol == "ocpp-1.6":
        kv = {"key": "HeartbeatInterval", "readonly": True, "value": "60"}
        if defect == "config_extra_key":
            return _exchange("config", "GetConfiguration", {"key": ["HeartbeatInterval"]},
                             {"configurationKey": [dict(kv, readonly=False), dict(kv, key="Extra")]}, "to_station")
        if defect == "config_readonly_changed":
            return (_exchange("config", "GetConfiguration", {"key": ["HeartbeatInterval"]}, {"configurationKey": [kv]},
                              "to_station")
                    + _exchange("change", "ChangeConfiguration", {"key": "HeartbeatInterval", "value": "30"},
                                {"status": "Accepted"}, "to_station"))
        return None
    if defect == "variables_wrong_count":
        return _exchange("variables", "GetVariables", {"getVariableData": [cv(), cv(variable={"name": "Other"})]},
                         {"getVariableResult": [cv(attributeStatus="Accepted", attributeValue="60")]}, "to_station")
    if defect == "variables_wrong_type":
        return _exchange("variables", "SetVariables", {"setVariableData": [cv(attributeType="Target",
                                                                              attributeValue="60")]},
                         {"setVariableResult": [cv(attributeStatus="Accepted")]}, "to_station")
    if defect == "variables_value_kept":
        return _exchange("variables", "GetVariables", {"getVariableData": [cv()]},
                         {"getVariableResult": [cv(attributeStatus="UnknownComponent", attributeValue="")]},
                         "to_station")
    if defect == "report_after_not_supported":
        return (_exchange("report", "GetBaseReport", {"requestId": 3, "reportBase": "FullInventory"},
                          {"status": "NotSupported"}, "to_station")
                + _exchange("notify", "NotifyReport", {"requestId": 3, "generatedAt": "2026-01-01T00:00:00Z",
                                                       "seqNo": 0}, {}, "to_csms"))
    if defect == "firmware_no_request_id":
        return firmware("fw", "Downloading", None)
    if defect == "firmware_trigger_stale":
        return (firmware("fw-1", "Installed") + _exchange("trigger", "TriggerMessage",
                                                          {"requestedMessage": "FirmwareStatusNotification"},
                                                          {"status": "Accepted"}, "to_station")
                + firmware("fw-2", "Installed"))
    return None


def _variant_holds(process: dict, variant: dict, protocol: str) -> bool:
    """False when a step of the variant declares OCPP versions other than `protocol` only (for example the 2.0.1
    payment card step of a process that also lists 2.1): such a variant does not exist in that version."""
    steps = {s["id"]: s for s in process.get("steps") or []}
    for sid in variant.get("sequence") or []:
        ocpp = [x for x in steps.get(sid, {}).get("protocols") or [] if x.startswith("ocpp-")]
        if ocpp and protocol not in ocpp:
            return False
    return True


def evaluate(protocol: str = "ocpp-2.0.1", root: Path = rules.ROOT) -> dict:
    """Runs the rules (definitions of the base only, so the result does not depend on a local schema copy) over the
    clean and defective traces of every process variant that has messages of `protocol`."""
    ck = rules.Checker(protocol, root)
    model = ck.model
    clean = defective = false_alarms = 0
    tp = fp = 0
    detected = {d: [0, 0] for d in DEFECTS}           # defect -> [detected, injected]
    alarms: list[dict] = []
    misses: list[dict] = []
    for pid, p in sorted(model["processes"].items()):
        for v in p.get("variants") or []:
            if not _variant_holds(p, v, protocol):
                continue
            trace = clean_trace(ck, p, v)
            if not _calls(trace):
                continue
            clean += 1
            res = rules.audit_trace(trace, protocol, pid, f"{pid}.{v['id']}", root, model, use_schemas=False,
                                    retry=RETRY, clock=CLOCK, meter=METER)
            for f in res["findings"]:
                false_alarms += 1
                fp += 1
                alarms.append({"case": f"{pid}.{v['id']}", "finding": f.title})
            steps = {s["id"]: s for s in p.get("steps") or []}
            ordered = sum(1 for sid in v.get("sequence") or []
                          if any(x.startswith(protocol + "/") and (ck.messages.get(x.split("/", 1)[1]) or {}).get("role")
                                 != "response" for x in steps.get(sid, {}).get("messages") or []))
            for d in DEFECTS:
                if d == "reversed" and ordered < 2:     # messages of one step have no order in the base
                    continue
                bad = inject(ck, trace, d)
                if bad is None:
                    continue
                defective += 1
                detected[d][1] += 1
                res = rules.audit_trace(bad, protocol, pid, f"{pid}.{v['id']}.{d}", root, model, use_schemas=False,
                                        retry=RETRY, clock=CLOCK, meter=METER)
                found = {f.finding_key.split(":", 1)[0] for f in res["findings"]}
                for f in res["findings"]:
                    if f.finding_key.split(":", 1)[0] in EXPECTED[d]:
                        tp += 1
                    else:
                        fp += 1
                        alarms.append({"case": f"{pid}.{v['id']}.{d}", "finding": f.title})
                # a reversed trace may still be a valid order of another variant; the rules then report that the
                # trace no longer matches the variant it was built from, which counts as detection
                lost = d == "reversed" and v["id"] not in (res["sequence"] or {}).get("matches", [v["id"]])
                if EXPECTED[d][0] in found or lost:
                    detected[d][0] += 1
                else:
                    misses.append({"case": f"{pid}.{v['id']}", "defect": d})
    total = tp + fp
    injected = sum(x[1] for x in detected.values())
    return {"protocol": protocol, "clean_traces": clean, "defective_traces": defective,
            "false_alarms_on_clean_traces": false_alarms,
            "precision": round(tp / total, 4) if total else None,
            "recall": round(sum(x[0] for x in detected.values()) / injected, 4) if injected else None,
            "by_defect": {d: {"detected": a, "injected": b} for d, (a, b) in detected.items()},
            "false_positives": alarms[:50], "misses": misses[:50],
            "note": ("Synthetic traces built from the knowledge base: they measure the rules against the base, not the "
                     "base against the standard; values are placeholders.")}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--protocol", default="ocpp-2.0.1", choices=rules.PROTOCOLS)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    r = evaluate(a.protocol)
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        print(f"{r['protocol']}: {r['clean_traces']} clean and {r['defective_traces']} defective traces; "
              f"precision {r['precision']}, recall {r['recall']}, false alarms on clean traces "
              f"{r['false_alarms_on_clean_traces']}")
        for d, x in r["by_defect"].items():
            print(f"  {d}: {x['detected']}/{x['injected']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
