"""Regression test proposals for findings (plan F8-07).

For each finding of an audit run the module writes one proposal to `audit.audit_test_cases` with status `proposed`.
A proposal says what a test should check, which recorded frame shows the problem (locator and SHA-256 of the frame, not
its content), which test cases of the reference process cover the same message (tools/ev_process_tests.py, F6-06) and
which OCA test cases those link to through shared requirement ids. Nothing is run: running, accepting and implementing a
test stays with a person and the CI/CD of the system under audit. The module writes only to the `audit` schema.
"""
from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]

# what a test should assert, per rule of evplatform/audit/rules.py
EXPECTATIONS = {
    "frame": "every frame sent is a valid OCPP-J frame: [2, id, action, payload], [3, id, payload] or "
             "[4, id, code, description, details]",
    "unknown_action": "the action {message} is one the protocol version defines, or the frame is not sent",
    "required": "{message} contains the required field {path}",
    "type": "{message} field {path} has the type and the values the definition allows",
    "schema": "{message} validates against the official JSON schema at {path}",
    "direction": "{message} is sent only in the direction the protocol defines",
    "unanswered": "every {message} call gets a response (CallResult or CallError) with the same message id",
    "orphan_response": "no response is sent without an earlier call with the same message id",
    "sequence": "the messages of process {process} follow one of its variants",
    "tx_event_type": "the first TransactionEvent of a transaction is Started, the last Ended, all others Updated",
    "tx_id_reuse": "a transactionId is never used again, also after a reboot, repair or firmware update",
    "tx_seqno": "every seqNo between Started and Ended of a transaction is sent, and Ended has the greater seqNo",
    "tx_seqno_duplicate": "seqNo grows by 1 after each TransactionEvent; a retry repeats the same message",
    "tx16_stop_id": "StopTransaction carries the transactionId received in the StartTransaction.conf",
    "tx_retry_interval": "after a TransactionEvent the CSMS failed to process, the station waits "
                         "MessageAttemptIntervalTransactionEvent times the preceding transmissions before resending it",
    "tx_retry_attempts": "a failing TransactionEvent is sent at most MessageAttemptsTransactionEvent times, then discarded",
    "tx_offline_flag": "every TransactionEvent of an event that occurred while the station was offline is sent with "
                       "offline set to true after the connection is restored",
    "tx_offline_drop": "a station that drops queued Updated messages while offline drops intermediate messages first, "
                       "never the first queued messages and never by no longer queueing",
    "tx16_order": "transaction-related messages (StartTransaction, StopTransaction, MeterValues) are delivered in "
                  "chronological order; a new one waits until the queue is empty",
    "tx16_retry_interval": "a transaction-related message the Central System failed to process is resent after "
                           "TransactionMessageRetryInterval times the preceding transmissions",
    "tx16_retry_attempts": "a failing transaction-related message is sent at most TransactionMessageAttempts times",
    "tx16_retry_missing": "a failing transaction-related message is resent until TransactionMessageAttempts is reached "
                          "before the next one",
    "boot_pending_call": "while the registration is Pending the station sends no CALL but BootNotification unless "
                         "the CSMS asked with TriggerMessage, GetBaseReport or GetReport",
    "boot_pending_error": "while the registration is Pending the CSMS answers such a CALL with CALLERROR SecurityError",
    "boot_rejected_call": "after a Rejected registration the station sends nothing until the retry interval has passed",
    "boot_rejected_csms_call": "after rejecting the registration the CSMS initiates no message",
    "boot_rejected_error": "after rejecting the registration the CSMS answers a station message with CALLERROR "
                           "SecurityError",
    "boot_pending_remote": "while the registration is Pending a remote start or stop of a transaction is refused "
                           "(OCPP 2.x: the station answers Rejected; OCPP 1.6: the Central System does not send it)",
    "boot_in_flight": "between a BootNotification and its Accepted or Pending response the station sends no other "
                      "request, also no queued one",
    "boot_no_status": "after an Accepted BootNotification the station reports the state of each connector",
    "boot_early_retry": "while not Accepted the station sends the next BootNotification only after the interval, "
                        "unless asked with TriggerMessage",
    "meter_ended_missing": "the Ended TransactionEvent carries every measurand of SampledDataTxEndedMeasurands with "
                           "context Transaction.End",
    "meter_periodic_gap": "with SampledDataTxUpdatedInterval > 0 the station sends an Updated TransactionEvent with "
                          "triggerReason MeterValuePeriodic at every interval while online",
    "meter_value_window": "several meterValue elements in a Started or Updated event all lie within the sampling "
                          "interval before the event timestamp",
    "meter_register_decrease": "the \".Register\" values of one transaction never decrease in time (unless the meter "
                               "was replaced)",
    "clock_sync": "with Heartbeat as time source, the station sets its clock to the currentTime of the "
                  "BootNotificationResponse and its messages carry that time",
    "tx_retry_missing": "a failing TransactionEvent is resent until MessageAttemptsTransactionEvent is reached before "
                        "the station goes on with the next one",
    "remote_start_trigger": "the first transaction event after an accepted RequestStartTransaction has triggerReason "
                            "RemoteStart",
    "remote_start_id": "the first transaction event after an accepted RequestStartTransaction carries its "
                       "remoteStartId in transactionInfo",
    "remote_start_token": "the transaction started after an accepted remote start uses the idToken (1.6: idTag) of "
                          "the request",
    "remote_start_unavailable": "a RequestStartTransaction for an EVSE that is Unavailable or Faulted is answered "
                                "Rejected",
    "remote_stop_answer": "a remote stop is answered Accepted for an active transaction and Rejected for one that "
                          "is not active",
    "remote_stop_trigger": "after an accepted RequestStopTransaction the transaction sends an event with "
                           "triggerReason RemoteStop, and an Ended event with that trigger has stoppedReason Remote",
    "remote_stop_missing": "after an accepted RemoteStopTransaction the station stops the transaction and sends "
                           "StopTransaction.req",
    "reserve_answer": "a ReserveNow for an EVSE (1.6: connector) that is Faulted, Unavailable, Occupied or Reserved is "
                      "answered Faulted, Unavailable or Occupied respectively, or Rejected",
    "reserve_status": "after an accepted ReserveNow for an Available EVSE the station reports its connectors as "
                      "Reserved",
    "reserve_id_missing": "a transaction started for the reserved idToken (1.6: idTag) carries the reservationId",
    "reserve_not_removed": "when a reserved EVSE becomes Faulted or Unavailable the station sends "
                           "ReservationStatusUpdate Removed",
    "availability_answer": "a ChangeAvailability to the state the target is already in is answered Accepted",
    "availability_scheduled": "a ChangeAvailability to Inoperative while a transaction runs on the target is answered "
                              "Scheduled",
    "availability_status": "after an accepted availability change the station reports the new state of the changed "
                           "connectors",
    "reset_answer": "a Reset while a transaction runs is answered Scheduled when OnIdle and Accepted or Rejected when "
                    "Immediate",
    "reset_tx_end": "after an accepted Immediate reset each running transaction ends with triggerReason ResetCommand "
                    "and stoppedReason ImmediateReset (1.6: a soft reset sends StopTransaction.req before the reboot)",
    "trigger_order": "the station sends the TriggerMessage response before the requested message",
    "trigger_boot": "a TriggerMessage for BootNotification after an Accepted BootNotification is answered Rejected",
    "trigger_missing": "a message the station accepted to send with TriggerMessage is sent",
    "deauth_stop": "a transaction stopped because the CSMS did not accept its idToken ends with triggerReason "
                   "Deauthorized and stoppedReason DeAuthorized",
    "variables_count": "GetVariables and SetVariables are answered with one result for every requested element",
    "variables_match": "every result names a requested component and variable with the requested attributeType "
                       "(Actual when the request has none)",
    "variables_value": "a GetVariableResult with UnknownComponent, UnknownVariable or NotSupportedAttributeType "
                       "carries no attributeValue",
    "report_request_id": "every NotifyReport for a GetBaseReport carries its requestId",
    "report_not_supported": "after a GetBaseReport answered NotSupported the station sends no NotifyReport for it",
    "firmware_request_id": "a FirmwareStatusNotification other than Idle carries the requestId of the update",
    "firmware_trigger": "a triggered FirmwareStatusNotification is Idle after Installed, else the last sent status",
    "config_keys": "GetConfiguration.conf lists every requested key in configurationKey or unknownKey and no other",
    "config_answer": "ChangeConfiguration of an unknown key is answered NotSupported and of a readonly key Rejected",
}
NOTE = ("A proposal, not a test: a person confirms it, writes the test in the system under audit and runs it in its "
        "CI/CD. OCA test cases are linked through the reference process and shared requirement ids, an inference to "
        "check.")


def _tools() -> None:
    tools = str(ROOT / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)


def _process_cases(process: str | None, protocol: str | None, message: str | None, root: Path) -> list[dict]:
    """Test cases of the reference process whose steps carry `message` (all cases when no message is known)."""
    if not process:
        return []
    _tools()
    import ev_process_tests as ept

    res = ept.cmd_process_test_cases(process, root=root)
    if "error" in res:
        return []
    full = f"{protocol}/{message}" if protocol and message else None
    out = []
    for c in res["test_cases"]:
        if full and not any(full in s.get("messages", []) for s in c["steps"]):
            continue
        out.append({"id": c["id"], "title": c.get("title"),
                    "related_oca_test_cases": [{"id": o["id"], "source": o["source"]}
                                               for o in c.get("related_oca_test_cases") or []]})
    return out


def propose(finding: dict, scope: dict | None = None, root: Path = ROOT) -> dict:
    """The test definition proposed for one finding. `finding` has finding_key, title, classification and evidence
    (dicts with evidence_type, source_ref, locator, excerpt_hash); `scope` is the scope of its audit run."""
    scope = scope or {}
    rule = str(finding.get("finding_key") or "").split(":", 1)[0]
    log = next((e for e in finding.get("evidence") or [] if e.get("evidence_type") == "log"), None)
    ref = (log or {}).get("source_ref") or {}
    standard = [e["source_ref"]["tag"] for e in finding.get("evidence") or []
                if e.get("evidence_type") == "standard" and (e.get("source_ref") or {}).get("tag")]
    protocol, process = scope.get("protocol"), scope.get("process")
    message, path = ref.get("message"), ref.get("path")
    if rule in EXPECTATIONS:
        expect = EXPECTATIONS[rule].format(message=message or "the message", path=path or "(see the finding)",
                                           process=process or "(none given)")
    else:
        expect = f"the condition of the finding no longer holds: {finding.get('title')}"
    cases = _process_cases(process, protocol, message if rule != "sequence" else None, root)
    oca = {o["id"]: o for c in cases for o in c["related_oca_test_cases"]}
    return {
        "kind": "regression",
        "finding_key": finding.get("finding_key"),
        "rule": rule or None,
        "protocol": protocol,
        "process": process,
        "message": message,
        "path": path,
        "expect": expect,
        "observed_in": ({"trace": ref.get("trace"), "station": ref.get("station"), "locator": log.get("locator"),
                         "frame_sha256": log.get("excerpt_hash")} if log else None),
        "standard": standard,
        "process_test_cases": [{"id": c["id"], "title": c["title"]} for c in cases],
        "oca_test_cases": sorted(oca.values(), key=lambda o: o["id"]),
        "execution": "not run here; a person and the CI/CD of the system under audit",
        "note": NOTE,
    }


def _findings(conn: Any, audit_run_id: Any) -> tuple[dict, list[dict]]:
    row = conn.execute("SELECT scope FROM audit.audit_runs WHERE id = %s", (audit_run_id,)).fetchone()
    if row is None:
        raise ValueError(f"unknown audit run {audit_run_id}")
    findings = []
    for fid, key, cls, title in conn.execute(
            "SELECT id, finding_key, classification, title FROM audit.audit_findings WHERE audit_run_id = %s "
            "ORDER BY finding_key", (audit_run_id,)).fetchall():
        ev = [{"evidence_type": t, "source_ref": s, "locator": loc, "excerpt_hash": h}
              for t, s, loc, h in conn.execute(
                  "SELECT evidence_type, source_ref, locator, excerpt_hash FROM audit.finding_evidence "
                  "WHERE finding_id = %s ORDER BY evidence_type", (fid,)).fetchall()]
        findings.append({"id": fid, "finding_key": key, "classification": cls, "title": title, "evidence": ev})
    return row[0] or {}, findings


def propose_for_run(conn: Any, audit_run_id: Any, root: Path = ROOT) -> dict:
    """Writes one `proposed` test case per finding of the run that has none yet; returns the proposals."""
    from psycopg.types.json import Jsonb

    scope, findings = _findings(conn, audit_run_id)
    written, skipped = [], 0
    with conn.transaction():
        for f in findings:
            if conn.execute("SELECT 1 FROM audit.audit_test_cases WHERE finding_id = %s", (f["id"],)).fetchone():
                skipped += 1
                continue
            d = propose(f, scope, root)
            tid = uuid.uuid4()
            conn.execute("INSERT INTO audit.audit_test_cases (id, finding_id, test_definition, status) "
                         "VALUES (%s, %s, %s, 'proposed')", (tid, f["id"], Jsonb(d)))
            written.append({"id": str(tid), "finding_id": str(f["id"]), "test_definition": d})
    return {"audit_run_id": str(audit_run_id), "proposed": len(written), "already_proposed": skipped,
            "test_cases": written, "note": NOTE}


def main(argv: list[str] | None = None) -> int:
    import argparse
    import os

    ap = argparse.ArgumentParser(description="Propose regression tests for the findings of an audit run (F8-07).")
    ap.add_argument("audit_run_id")
    ap.add_argument("--db", default=os.environ.get("EV_DB_URL"))
    a = ap.parse_args(argv)
    if not a.db:
        sys.stderr.write("EV_DB_URL is not set\n")
        return 2
    import psycopg
    with psycopg.connect(a.db, autocommit=True) as conn:
        print(json.dumps(propose_for_run(conn, a.audit_run_id), ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
