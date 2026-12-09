"""Deterministic audit rules for a recorded OCPP message trace (plan F8-02; specification 03 section 8, step 3).

The rules use the knowledge base only (`knowledge/messages`, `knowledge/types`, `knowledge/processes`), which is
checked against the official JSON schemas by `tools/schema_check.py`. No model is involved: a model may later point at
places and describe them, never decide compliance.

Rules:
- `frame`: a frame that is not an OCPP-J CALL, CALLRESULT or CALLERROR;
- `unknown_action`: a CALL whose action the base does not know for the protocol (the base may be incomplete, so this is
  a potential issue);
- `required`: a required field is missing (also in nested objects whose type the base describes);
- `type`: a value of the wrong JSON type, an enumeration value outside the values of the base, or a string longer than
  the limit of its type;
- `direction`: a message sent by the party that should receive it (only when the trace gives the direction);
- `unanswered`, `orphan_response`: a CALL without a response in the trace, or a response without its CALL;
- `sequence`: with `process`, the order of the process messages matches no variant of the reference process (the
  automaton of F6-03, conditions not evaluated);
- transaction lifecycle (F8-03, OCPP 2.0.1 and 2.1, the same text in 21-P2 with its own sections, from the TransactionEvent calls of the trace, per station and
  transactionId): `tx_event_type`, a Started after other events of the transaction or an event after its Ended
  [201-P2 Messages §1.60.1]; `tx_id_reuse`, a Started for a transactionId that already ended [201-P2 E01.FR.08];
  `tx_seqno`, for a transaction with Started (seqNo a) and Ended (seqNo o) in the trace, o not greater than a or a seqNo
  between them missing [201-P2 E §1.3.2]; `tx_seqno_duplicate`, two different messages with one seqNo
  [201-P2 E §1.3.2.1]. The same message repeated with the same seqNo is counted as a retry, not a finding. A transaction
  whose Started or Ended is not in the trace is reported as partial and its numbering is not checked;
- OCPP 1.6 (F8-03): `tx16_stop_id`, a StopTransaction.req whose transactionId is not one the Central System gave in a
  StartTransaction.conf of the trace, while a transaction started in the trace is still open [16 §6.49]; the 1.6 text
  states no uniqueness of transactionId, so reuse is not checked;
- retry of transaction-related messages (F8-03, OCPP 2.0.1 and 2.1 E13), only when the caller gives the values of
  MessageAttemptsTransactionEvent (`attempts`) and MessageAttemptIntervalTransactionEvent (`interval`, seconds) the
  station used, and frames carry a time (`ts`: ISO 8601 or epoch seconds). A transmission fails when the CSMS answers
  with a CALLERROR, or when the same message is sent again without a response (the failure is then counted from the
  request plus `message_timeout`, when given). Repeated transmissions are the same TransactionEvent payload from the
  same station. `tx_retry_interval`: a resend earlier than `interval` times the number of preceding transmissions
  [201-P2 E13.FR.03]; `tx_retry_attempts`: more transmissions than `attempts` [201-P2 E13.FR.04]; `tx_retry_missing`:
  a CALLERROR before `attempts` is reached and the station goes on with another TransactionEvent without resending
  [201-P2 E13.FR.02]. A message still failing at the end of the trace is not judged. One second of tolerance is allowed
  for clocks and logging. Without the values the result says that the retry rules were not checked;
- offline transactions (F8-03, OCPP 2.0.1 and 2.1), when the trace holds connection events (`{"event": "disconnected" |
  "connected", "ts": ..., "station"?: ...}`): `tx_offline_flag`, a TransactionEvent whose `timestamp` lies in a
  window without connection and that does not carry `offline` true [201-P2 E04.FR.03]. Frames sent inside such a
  window are counted as an inconsistency of the trace, not reported as a finding. `tx_offline_drop`: a station that
  is offline and low on memory MAY leave out queued Updated messages [201-P2 E12.FR.04], and then SHALL leave out intermediate
  messages first, not from the start and not by no longer adding messages to the queue [201-P2 E12.FR.05]. The queue
  of a transaction in a window runs from the seqNo after the last event before the window to the seqNo before the
  first event after it (or the Ended event in the window), at least three positions; a missing first or last
  position is reported (confidence 0.5: the trace shows neither the memory state nor that the gap was a drop);
- meter values (F8-03 and F6-06, OCPP 2.0.1 and 2.1), when the caller gives `meter` {"updated_interval":
  SampledDataTxUpdatedInterval in seconds, "ended_measurands": SampledDataTxEndedMeasurands, "tolerance"?: seconds,
  default 1}: `meter_ended_missing`, an Ended TransactionEvent without each configured measurand with context
  Transaction.End [201-P2 E06.FR.11] (an absent context is Sample.Periodic and an absent measurand
  Energy.Active.Import.Register [201-P2 Datatypes §2.41]); `meter_value_window`, a Started or Updated event with several
  meterValue elements, one of them outside (event timestamp - interval, event timestamp] [201-P2 J02.FR.10];
  `meter_periodic_gap`, two consecutive meter samples of a transaction (Started, MeterValuePeriodic Updated, Ended)
  further apart than the interval [201-P2 J02.FR.11], not judged when the gap overlaps a window without connection,
  where Updated messages may be dropped [201-P2 J02.FR.12]; once per transaction, confidence 0.5;
- register values (F8-03, OCPP 2.0.1, 2.1 and 1.6, no configuration needed): `meter_register_decrease`, a ".Register"
  sampled value of a transaction lower than an earlier one (by sample timestamp) of the same measurand, phase and
  location [201-P2 J02.FR.16] [16 §7.31]; values in Wh or varh after unit and multiplier [201-P2 Datatypes §2.49]
  [16 §7.45]; in 1.6 also meterStart and meterStop [16 §6.45] [16 §6.49], counted as Energy.Active.Import.Register
  without phase and location; once per transaction, confidence 0.7 (2.0.1 and 2.1 allow a decrease after a meter
  replacement, which the trace does not show);
- registration (OCPP 2.0.1, 2.1 and 1.6), per station. From a BootNotification until its response,
  `boot_in_flight`: another station CALL [201-P2 B01.FR.08] [16 §4.2]. After a BootNotificationResponse until the
  next one: while Pending, `boot_pending_call`: a station CALL other than BootNotification before the CSMS sent
  TriggerMessage, GetBaseReport or GetReport [201-P2 B02.FR.02] (1.6: TriggerMessage only [16 §4.2]),
  `boot_pending_error`: the CSMS answers such a call with anything but CALLERROR SecurityError [201-P2 B02.FR.09],
  `boot_pending_remote`: the station answers RequestStartTransaction or RequestStopTransaction with a status other
  than Rejected [201-P2 B02.FR.05] (1.6: the Central System sends RemoteStartTransaction or RemoteStopTransaction
  [16 §4.2]); while Rejected, `boot_rejected_csms_call`: a CSMS CALL [201-P2 B03.FR.03], `boot_rejected_error`: a
  station CALL answered with anything but CALLERROR SecurityError [201-P2 B03.FR.07], and with frame times
  `boot_rejected_call`: any station message other than BootNotification before the interval of the response has
  passed [201-P2 B03.FR.02] [16 §4.2]; while not Accepted, with frame times, `boot_early_retry`: a BootNotification
  before the interval without a TriggerMessage [201-P2 B02.FR.04]; after Accepted, `boot_no_status`: the station
  sends other messages but no StatusNotification [201-P2 B01.FR.05] (2.1: or NotifyEvent with AvailabilityState
  [21-P2 B01.FR.05]); the number of connectors is not known, so one is enough (confidence 0.5). An interval of 0
  lets the station choose its wait and is not judged;
- OCPP 1.6 transaction-related messages (StartTransaction, StopTransaction, MeterValues with a transactionId):
  `tx16_order`, a message timestamped earlier than one sent before it by the same station: new messages wait until
  the queue is empty, so delivery is chronological [16 §3.7]; with `retry` (TransactionMessageAttempts and
  TransactionMessageRetryInterval) the retry rules of E13 as `tx16_retry_interval`, `tx16_retry_attempts` and
  `tx16_retry_missing` [16 §3.7.1], with confidence 0.5 because that section says SHOULD;
- remote start and stop (OCPP 2.0.1 and 2.1, F01 and F03; 1.6 §5.11 and §5.12), per station. The transaction event
  of an accepted RequestStartTransaction is the first one for the transactionId of the response [201-P2 F01.FR.13],
  else the first Started event (or one carrying the remoteStartId) on the requested EVSE (confidence 0.6 without an
  EVSE or transactionId): `remote_start_trigger`, its triggerReason is not RemoteStart [201-P2 F01.FR.19];
  `remote_start_id`, it lacks the remoteStartId of the request [201-P2 F01.FR.25]; `remote_start_token`, it carries an
  idToken other than the one of the request [201-P2 F01.FR.04] (an absent idToken may follow later and is not
  judged); `remote_start_unavailable`, Accepted while every connector of the requested EVSE last reported Unavailable
  or Faulted in the trace [201-P2 F01.FR.23]; `remote_stop_answer`, Rejected for a transaction active in the trace
  [201-P2 F03.FR.07] (not judged when a later Ended of it is flagged offline; confidence 0.7) or Accepted for one that
  already ended in the trace [201-P2 F03.FR.08]; `remote_stop_trigger`, after Accepted the transaction ends without an
  event with triggerReason RemoteStop [201-P2 F03.FR.02], or an Ended event with triggerReason RemoteStop has a
  stoppedReason other than Remote [201-P2 F03.FR.03]. A transaction the trace does not show is not judged. OCPP 1.6:
  `remote_start_token`, the StartTransaction.req after an accepted RemoteStartTransaction.req (on its connector, if
  given; else confidence 0.5) uses another idTag [16 §5.11]; `remote_stop_answer`, Accepted for a transaction whose
  StopTransaction.req is already in the trace, and `remote_stop_missing`, Accepted and the station sends later messages
  but no StopTransaction.req for it (confidence 0.5) [16 §5.12];
- reservations and availability (OCPP 2.0.1 and 2.1, H01, G03 for an EVSE or connector, G04 for the station; 1.6
  §5.13 and §5.2), per station, from the states StatusNotification (2.x also NotifyEvent AvailabilityState) reported
  in the trace. `reserve_answer`: a ReserveNow for an EVSE whose connectors all last reported Reserved or Occupied,
  Faulted, or Unavailable is not answered Occupied [201-P2 H01.FR.11], Faulted [201-P2 H01.FR.12] or Unavailable
  [201-P2 H01.FR.14] (Rejected is allowed, reservations may be switched off [201-P2 H01.FR.01]; a request whose id
  replaces an open reservation is not judged [201-P2 H01.FR.02]; 1.6: a Reserved, Faulted or Unavailable connector
  [16 §5.13]); `reserve_status`, an accepted reservation of an Available EVSE, later station messages and no
  connector of it reported Reserved [201-P2 H01.FR.23] (confidence 0.5); `reserve_id_missing`, the transaction started
  for the reserved idToken before expiry carries no reservationId [201-P2 H01.FR.15] (confidence 0.7; 1.6: the
  StartTransaction.req, [16 §5.13]); `reserve_not_removed`, a reserved EVSE becomes Faulted or Unavailable and no
  ReservationStatusUpdate Removed follows in the trace [201-P2 H01.FR.16] [201-P2 H01.FR.17] (confidence 0.5);
  `availability_answer`, a ChangeAvailability to the state the target already has in the trace is not answered
  Accepted [201-P2 G03.FR.03] [201-P2 G04.FR.04]; `availability_scheduled`, Inoperative requested while a
  transaction runs on the target and answered Accepted instead of Scheduled [201-P2 G03.FR.05] [201-P2 G04.FR.06];
  `availability_status`, an accepted change, later station messages and no status report for the target
  [201-P2 G03.FR.04] [201-P2 G04.FR.05] (confidence 0.5); 1.6: the same three [16 §5.2]. Faulted counts as already
  inoperative only for reservations; states the trace does not show are not judged;
- reset, trigger message and deauthorisation (OCPP 2.0.1 and 2.1, B12, F06, E05; 1.6 §5.14 and §5.17), per station:
  `reset_answer`, a Reset while a transaction runs on its target in the trace answered Accepted when OnIdle
  [201-P2 B12.FR.01] or Scheduled when Immediate [201-P2 B12.FR.02] (Rejected is allowed [201-P2 B12.FR.10]);
  `reset_tx_end`, after an accepted Immediate reset a running transaction ends without triggerReason ResetCommand and
  stoppedReason ImmediateReset [201-P2 B12.FR.04] [201-P2 B12.FR.08] (1.6: after an accepted soft reset the station
  sends BootNotification before StopTransaction.req for a running transaction, confidence 0.7 [16 §5.14]; a hard
  reset need not stop transactions); `trigger_order`, the requested message sent before the TriggerMessage response
  [201-P2 F06.FR.04] [16 §5.17] (confidence 0.5: it may be a message of normal operation); `trigger_boot`, a trigger
  for BootNotification not answered Rejected after an Accepted BootNotification [201-P2 F06.FR.17];
  `trigger_missing`, an accepted trigger whose message never follows while the station sends others
  [201-P2 F06.FR.10] (confidence 0.5; a TransactionEvent only with a running transaction; a message of normal
  operation counts, so triggerReason Trigger is not required); `deauth_stop`, a transaction whose idToken the CSMS did
  not accept in a TransactionEventResponse ends with only one of triggerReason Deauthorized and stoppedReason
  DeAuthorized [201-P2 E05.FR.10] (confidence 0.7; StopTxOnInvalidId and TxStopPoint are not in the trace, so an end
  without either is not judged);
- device model, firmware and configuration (OCPP 2.0.1 and 2.1, B05, B06, B07, L01; 1.6 §5.3 and §5.8), from the
  request and response alone (their fields are checked by the required and type rules): `variables_count`, a response with another number of results than requested
  elements [201-P2 B05.FR.01] [201-P2 B06.FR.01]; `variables_match`, a result whose component and variable the request
  does not hold [201-P2 B05.FR.02] [201-P2 B06.FR.02] or whose attributeType differs from the request
  [201-P2 B05.FR.03] [201-P2 B06.FR.03], Actual when the request has none [201-P2 B05.FR.12] [201-P2 B06.FR.11] (an
  absent attributeType is Actual [201-P2 Datatypes §2.25]); `variables_value`, an attributeValue with UnknownComponent,
  UnknownVariable or NotSupportedAttributeType [201-P2 B06.FR.06] [201-P2 B06.FR.07] [201-P2 B06.FR.08];
  `report_not_supported`, a NotifyReport with the requestId of a GetBaseReport answered NotSupported
  [201-P2 B07.FR.05]; `report_request_id`, a NotifyReport whose requestId no GetBaseReport or GetReport of the trace
  has while an accepted GetBaseReport waits for its report [201-P2 B07.FR.04] (confidence 0.7);
  `firmware_request_id`, a FirmwareStatusNotification other than Idle without requestId [201-P2 L01.FR.20];
  `firmware_trigger`, the notification after an accepted trigger is not Idle after Installed [201-P2 L01.FR.25]
  (confidence 0.7) or not the last sent status [201-P2 L01.FR.26] (confidence 0.5: progress may have moved on); 1.6:
  `config_keys`, GetConfiguration.conf with keys the request did not ask for (confidence 0.8) or requested keys in
  neither list (confidence 0.5, the station MAY limit the number) [16 §5.8], `config_answer`, ChangeConfiguration of a
  key earlier listed as unknown not answered NotSupported, or of a readonly key answered Accepted or RebootRequired
  [16 §5.3] (confidence 0.7);
- clock synchronisation (F8-03, OCPP 2.0.1 and 2.1), when the caller gives `clock` {"time_source": the TimeSource list
  of the station, "tolerance": seconds} with Heartbeat as the first time source, and frames carry a time: `clock_sync`,
  a station message whose `timestamp` differs by more than the tolerance from the currentTime of the
  BootNotificationResponse carried forward by the frame times [201-P2 B01.FR.06]. Messages flagged offline and
  identical resends are skipped; the source gives no tolerance, so the caller does. Reported once per station;
- `schema`: when the official JSON schemas of the protocol are in the local cache (`tools/schema_check.py extract`) and
  the `jsonschema` package is installed, the payload is validated against them and this rule replaces `required` and
  `type` for that message. Without them the result says that the schemas were not used.

Every finding is a `potential_issue`: the base may be wrong and a trace may be cut, so a reviewer decides (F8-05). A
finding cites the section of the source when the message definition of the base is `verified` or `official` and names
one, and the transaction rules cite the sections above. Findings start with severity `informational` (a reviewer sets
it) and status `open`. Evidence is the frame index and the SHA-256 of
the canonical frame; payload values are not copied, except a wrong enumeration value.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from evplatform.audit import findings as fm

ROOT = Path(__file__).resolve().parents[2]
RULES = ("frame", "unknown_action", "required", "type", "schema", "direction", "unanswered", "orphan_response",
         "sequence", "tx_event_type", "tx_id_reuse", "tx_seqno", "tx_seqno_duplicate", "tx16_stop_id",
         "tx_retry_interval", "tx_retry_attempts", "tx_retry_missing", "tx_offline_flag", "tx_offline_drop",
         "clock_sync", "meter_ended_missing", "meter_periodic_gap", "meter_value_window", "meter_register_decrease",
         "tx16_order", "tx16_retry_interval", "tx16_retry_attempts", "tx16_retry_missing",
         "boot_pending_call", "boot_pending_error", "boot_rejected_call", "boot_rejected_csms_call",
         "boot_rejected_error", "boot_early_retry", "boot_pending_remote", "boot_in_flight", "boot_no_status",
         "remote_start_trigger", "remote_start_id", "remote_start_token", "remote_start_unavailable",
         "remote_stop_answer", "remote_stop_trigger", "remote_stop_missing",
         "reserve_answer", "reserve_status", "reserve_id_missing", "reserve_not_removed",
         "availability_answer", "availability_scheduled", "availability_status",
         "reset_answer", "reset_tx_end", "trigger_order", "trigger_boot", "trigger_missing", "deauth_stop",
         "variables_count", "variables_match", "variables_value", "report_request_id", "report_not_supported",
         "firmware_request_id", "firmware_trigger", "config_keys", "config_answer")
# sections checked in the text of 201-P2 (OCPP 2.0.1 Edition 4, Part 2) on 2026-12-07
TX_TAGS = {"tx_event_type": "[201-P2 Messages §1.60.1]", "tx_id_reuse": "[201-P2 E01.FR.08]",
           "tx_seqno": "[201-P2 E §1.3.2]", "tx_seqno_duplicate": "[201-P2 E §1.3.2.1]",
           "tx16_stop_id": "[16 §6.49]",
           # 16 §3.7 and §3.7.1 (transaction-related messages), checked in the text on 2026-12-08
           "tx16_order": "[16 §3.7]", "tx16_retry_interval": "[16 §3.7.1]", "tx16_retry_attempts": "[16 §3.7.1]",
           "tx16_retry_missing": "[16 §3.7.1]"}                      # 16: OCPP 1.6 Edition 2, checked on 2026-12-07
# the same requirements in OCPP 2.1 Edition 2, Part 2, checked in its text on 2026-12-07
TX_TAGS_21 = {"tx_event_type": "[21-P2 Messages §1.84.1]", "tx_id_reuse": "[21-P2 E01.FR.08]",
              "tx_seqno": "[21-P2 E §1.3.2]", "tx_seqno_duplicate": "[21-P2 E §1.3.2.1]"}
TX_PROTOCOLS = {"ocpp-2.0.1": TX_TAGS, "ocpp-2.1": TX_TAGS_21}
# E13 requirements, checked in the text of 201-P2 and 21-P2 on 2026-12-08 (the same wording in both)
RETRY_TAGS = {"ocpp-2.0.1": {"tx_retry_missing": "[201-P2 E13.FR.02]", "tx_retry_interval": "[201-P2 E13.FR.03]",
                             "tx_retry_attempts": "[201-P2 E13.FR.04]"},
              "ocpp-2.1": {"tx_retry_missing": "[21-P2 E13.FR.02]", "tx_retry_interval": "[21-P2 E13.FR.03]",
                           "tx_retry_attempts": "[21-P2 E13.FR.04]"}}
RETRY_TOLERANCE = 1.0
RETRY_E13 = {"message": "TransactionEvent", "attempts_key": "MessageAttemptsTransactionEvent",
             "interval_key": "MessageAttemptIntervalTransactionEvent", "confidence": (0.9, 0.7, 0.7),
             "rules": {"attempts": "tx_retry_attempts", "interval": "tx_retry_interval", "missing": "tx_retry_missing"}}
# OCPP 1.6 transaction-related messages [16 §3.7.1]: the wording is SHOULD, so the findings carry a lower confidence
RETRY_16 = {"message": "transaction-related message", "attempts_key": "TransactionMessageAttempts",
            "interval_key": "TransactionMessageRetryInterval", "confidence": (0.5, 0.5, 0.5),
            "rules": {"attempts": "tx16_retry_attempts", "interval": "tx16_retry_interval",
                      "missing": "tx16_retry_missing"}}
# offline flag [E04.FR.03] and clock synchronisation [B01.FR.06], checked in 201-P2 and 21-P2 on 2026-12-08;
# order of dropped offline messages [E12.FR.05], checked in both texts on 2026-12-08 (the same wording)
STATE_TAGS = {"ocpp-2.0.1": {"tx_offline_flag": "[201-P2 E04.FR.03]", "tx_offline_drop": "[201-P2 E12.FR.05]",
                             "clock_sync": "[201-P2 B01.FR.06]"},
              "ocpp-2.1": {"tx_offline_flag": "[21-P2 E04.FR.03]", "tx_offline_drop": "[21-P2 E12.FR.05]",
                           "clock_sync": "[21-P2 B01.FR.06]"}}
# meter values [E06.FR.11], [J02.FR.10], [J02.FR.11]; the defaults of SampledValueType [Datatypes §2.41] (2.1: §2.87);
# checked in 201-P2 and 21-P2 on 2026-12-08 (the same wording)
METER_TAGS = {"ocpp-2.0.1": {"meter_ended_missing": "[201-P2 E06.FR.11]", "meter_periodic_gap": "[201-P2 J02.FR.11]",
                             "meter_value_window": "[201-P2 J02.FR.10]"},
              "ocpp-2.1": {"meter_ended_missing": "[21-P2 E06.FR.11]", "meter_periodic_gap": "[21-P2 J02.FR.11]",
                           "meter_value_window": "[21-P2 J02.FR.10]"}}
DEFAULT_CONTEXT, DEFAULT_MEASURAND = "Sample.Periodic", "Energy.Active.Import.Register"
# "Register" values of one transaction MUST be monotonically increasing in time, except on meter replacement
# [201-P2 J02.FR.16] [21-P2 J02.FR.16]; the 1.6 text [16 §7.31] has no such exception. meterStart and meterStop
# are the meter value in Wh [16 §6.45] [16 §6.49]. Unit "Wh" by default, multiplier an exponent of 10 with
# default 0 [201-P2 Datatypes §2.49] [21-P2 Datatypes §2.112] [16 §7.45]. Checked in the texts on 2026-12-09.
REGISTER_TAGS = {"ocpp-2.0.1": "[201-P2 J02.FR.16]", "ocpp-2.1": "[21-P2 J02.FR.16]", "ocpp-1.6": "[16 §7.31]"}
REGISTER_UNITS = {"Wh": 1.0, "kWh": 1000.0, "varh": 1.0, "kvarh": 1000.0}
METER_TOLERANCE = 1.0
OFFLINE_QUEUE_MIN = 3
# registration status after BootNotification: B02 (Pending) and B03 (Rejected), checked in 201-P2 and 21-P2 on
# 2026-12-08 (the same wording); OCPP 1.6 states only the Rejected silence as SHALL [16 §4.2]
BOOT_TAGS = {
    "ocpp-2.0.1": {"boot_pending_call": "[201-P2 B02.FR.02]", "boot_pending_error": "[201-P2 B02.FR.09]",
                   "boot_early_retry": "[201-P2 B02.FR.04]", "boot_rejected_call": "[201-P2 B03.FR.02]",
                   "boot_rejected_csms_call": "[201-P2 B03.FR.03]", "boot_rejected_error": "[201-P2 B03.FR.07]",
                   "boot_pending_remote": "[201-P2 B02.FR.05]", "boot_in_flight": "[201-P2 B01.FR.08]",
                   "boot_no_status": "[201-P2 B01.FR.05]"},
    "ocpp-2.1": {"boot_pending_call": "[21-P2 B02.FR.02]", "boot_pending_error": "[21-P2 B02.FR.09]",
                 "boot_early_retry": "[21-P2 B02.FR.04]", "boot_rejected_call": "[21-P2 B03.FR.02]",
                 "boot_rejected_csms_call": "[21-P2 B03.FR.03]", "boot_rejected_error": "[21-P2 B03.FR.07]",
                 "boot_pending_remote": "[21-P2 B02.FR.05]", "boot_in_flight": "[21-P2 B01.FR.08]",
                 "boot_no_status": "[21-P2 B01.FR.05]"},
    # 16 §4.2 (checked 2026-12-08): no other request before Accepted or Pending, while Pending no request unless
    # asked with TriggerMessage, no RemoteStart/StopTransaction from the Central System, silence after Rejected
    "ocpp-1.6": {"boot_rejected_call": "[16 §4.2]", "boot_pending_call": "[16 §4.2]",
                 "boot_pending_remote": "[16 §4.2]", "boot_in_flight": "[16 §4.2]"}}
# calls of the CSMS that allow a station call while Pending: B02.FR.02; 16 §4.2 names TriggerMessage only
BOOT_INSTRUCTIONS = {"ocpp-2.0.1": ("TriggerMessage", "GetBaseReport", "GetReport"),
                     "ocpp-2.1": ("TriggerMessage", "GetBaseReport", "GetReport"), "ocpp-1.6": ("TriggerMessage",)}
PENDING_REMOTE = {"ocpp-2.0.1": ("RequestStartTransaction", "RequestStopTransaction"),
                  "ocpp-2.1": ("RequestStartTransaction", "RequestStopTransaction"),
                  "ocpp-1.6": ("RemoteStartTransaction", "RemoteStopTransaction")}
# remote start (F01) and remote stop (F03), checked in 201-P2 and 21-P2 on 2026-12-08 (the same wording);
# OCPP 1.6 Remote Start Transaction [16 §5.11] and Remote Stop Transaction [16 §5.12], checked on 2026-12-08
REMOTE_TAGS = {
    "ocpp-2.0.1": {"remote_start_trigger": "[201-P2 F01.FR.19]", "remote_start_id": "[201-P2 F01.FR.25]",
                   "remote_start_token": "[201-P2 F01.FR.04]", "remote_start_unavailable": "[201-P2 F01.FR.23]",
                   "remote_stop_accept": "[201-P2 F03.FR.07]", "remote_stop_reject": "[201-P2 F03.FR.08]",
                   "remote_stop_updated": "[201-P2 F03.FR.02]", "remote_stop_ended": "[201-P2 F03.FR.03]"},
    "ocpp-2.1": {"remote_start_trigger": "[21-P2 F01.FR.19]", "remote_start_id": "[21-P2 F01.FR.25]",
                 "remote_start_token": "[21-P2 F01.FR.04]", "remote_start_unavailable": "[21-P2 F01.FR.23]",
                 "remote_stop_accept": "[21-P2 F03.FR.07]", "remote_stop_reject": "[21-P2 F03.FR.08]",
                 "remote_stop_updated": "[21-P2 F03.FR.02]", "remote_stop_ended": "[21-P2 F03.FR.03]"},
    "ocpp-1.6": {"remote_start_token": "[16 §5.11]", "remote_stop_reject": "[16 §5.12]",
                 "remote_stop_missing": "[16 §5.12]"}}
INOPERATIVE = ("Unavailable", "Faulted")
# reservation (H01) and availability (G03 for an EVSE or connector, G04 for the station), checked in 201-P2 and 21-P2
# on 2026-12-08 (the same wording); OCPP 1.6 Reserve Now [16 §5.13] and Change Availability [16 §5.2]
STATION_SECTIONS = {
    "reserve_answer:Occupied": "H01.FR.11", "reserve_answer:Faulted": "H01.FR.12",
    "reserve_answer:Unavailable": "H01.FR.14", "reserve_status": "H01.FR.23", "reserve_id_missing": "H01.FR.15",
    "reserve_not_removed:Faulted": "H01.FR.16", "reserve_not_removed:Unavailable": "H01.FR.17",
    "availability_answer:evse": "G03.FR.03", "availability_answer:station": "G04.FR.04",
    "availability_scheduled:evse": "G03.FR.05", "availability_scheduled:station": "G04.FR.06",
    "availability_status:evse": "G03.FR.04", "availability_status:station": "G04.FR.05"}
STATION_DOCS = {"ocpp-2.0.1": "201-P2", "ocpp-2.1": "21-P2"}
# reset with a transaction (B12), trigger message (F06) and deauthorisation (E05), checked in 201-P2 and 21-P2 on
# 2026-12-08 (the same wording); OCPP 1.6 Reset [16 §5.14] and Trigger Message [16 §5.17]
CONTROL_SECTIONS = {"reset_answer:OnIdle": "B12.FR.01", "reset_answer:Immediate": "B12.FR.02",
                    "reset_tx_end:station": "B12.FR.04", "reset_tx_end:evse": "B12.FR.08",
                    "trigger_order": "F06.FR.04", "trigger_boot": "F06.FR.17", "trigger_missing": "F06.FR.10",
                    "deauth_stop": "E05.FR.10"}
CONTROL_16 = {"reset_tx_end": "[16 §5.14]", "trigger_order": "[16 §5.17]"}
# device model and firmware: B05 (SetVariables), B06 (GetVariables), B07 (GetBaseReport), L01 (firmware status),
# checked in 201-P2 and 21-P2 on 2026-12-08 (the same wording); OCPP 1.6 Change Configuration [16 §5.3] and Get
# Configuration [16 §5.8]
DEVICE_SECTIONS = {"variables_count:SetVariables": "B05.FR.01", "variables_count:GetVariables": "B06.FR.01",
                   "variables_match:SetVariables": "B05.FR.02", "variables_match:GetVariables": "B06.FR.02",
                   "variables_type:SetVariables": "B05.FR.03", "variables_type:GetVariables": "B06.FR.03",
                   "variables_actual:SetVariables": "B05.FR.12", "variables_actual:GetVariables": "B06.FR.11",
                   "variables_value:UnknownComponent": "B06.FR.06", "variables_value:UnknownVariable": "B06.FR.07",
                   "variables_value:NotSupportedAttributeType": "B06.FR.08",
                   "report_request_id": "B07.FR.04", "report_not_supported": "B07.FR.05",
                   "firmware_request_id": "L01.FR.20", "firmware_trigger:Installed": "L01.FR.25",
                   "firmware_trigger:other": "L01.FR.26"}
DEVICE_16 = {"config_keys": "[16 §5.8]", "config_answer": "[16 §5.3]"}
VARIABLE_LISTS = {"GetVariables": ("getVariableData", "getVariableResult"),
                  "SetVariables": ("setVariableData", "setVariableResult")}
# MessageTriggerEnumType [201-P2 Enumerations §3.54]: the Sign... values trigger a SignCertificate
TRIGGERED = {"SignChargingStationCertificate": "SignCertificate", "SignV2GCertificate": "SignCertificate",
             "SignCombinedCertificate": "SignCertificate"}
STATION_16 = {"reserve": "[16 §5.13]", "availability": "[16 §5.2]"}
TX16_MESSAGES = ("StartTransaction", "StopTransaction", "MeterValues")   # transaction-related messages [16 §3.7]          # below three queued messages there is no intermediate message to drop first
CONNECTION_EVENTS = ("disconnected", "connected")
PROTOCOLS = ("ocpp-1.6", "ocpp-2.0.1", "ocpp-2.1")
SCHEMA_DOCS = {"ocpp-1.6": "S16", "ocpp-2.0.1": "201-P3", "ocpp-2.1": "21-P3"}     # registry ids of the schema sets
MAX_FRAMES = 2000
MAX_DEPTH = 6
ASSUMPTIONS = [
    "Field definitions, required flags, enumeration values and length limits are those of knowledge/; a type the base "
    "does not describe is not checked.",
    "In the sequence rule a message may repeat within its step; steps without messages may be skipped; messages that "
    "the process does not use are ignored; variant conditions are not evaluated.",
    "Transaction rules (OCPP 2.0.1) follow the trace order for event types and check seqNo only for a transaction "
    "whose Started and Ended are both in the trace; a repeated identical message is a retry.",
    "Retry rules (E13) use the attempts and interval the caller gives (the values the station had); a repeated "
    "transmission is the same TransactionEvent payload of the same station; a failure is a CALLERROR or a resend "
    "without a response; one second of tolerance; a message still failing at the end of the trace is not judged.",
    "Findings start as potential_issue with severity informational and status open; a reviewer decides.",
]


def _model(root: Path) -> dict:
    import sys
    tools = str(root / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import ev_kb_model
    return ev_kb_model.load_model(root)


def _schemas(root: Path, protocol: str) -> tuple[dict, Any]:
    """(schemas by title, validator factory) of the local official set, or ({}, None)."""
    try:
        import jsonschema
    except ImportError:
        return {}, None
    import sys
    tools = str(root / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import schema_check
    return schema_check.load_sets(root).get(protocol, {}), jsonschema.validators.validator_for


def _sha(frame: Any) -> str:
    return hashlib.sha256(json.dumps(frame, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def _base_type(t: str) -> tuple[str, bool, int | None]:
    """'AdditionalInfoType (0..*)' -> ('AdditionalInfoType', True, None); 'string[0..36]' -> ('string', False, 36)."""
    t = str(t or "").strip()
    many = bool(re.search(r"\((?:0|1)\.\.\*\)", t))
    limit = None
    m = re.search(r"\[0\.\.(\d+)\]", t) or re.search(r"CiString(\d+)Type", t)
    if m:
        limit = int(m.group(1))
    name = re.split(r"[\s\[(]", t, maxsplit=1)[0]
    return name, many, limit


class Checker:
    def __init__(self, protocol: str, root: Path = ROOT, model: dict | None = None):
        if protocol not in PROTOCOLS:
            raise ValueError(f"protocol must be one of {', '.join(PROTOCOLS)}")
        self.protocol, self.model = protocol, model or _model(root)
        self.messages = {k.split("/", 1)[1]: v for k, v in self.model["messages"].items() if k.startswith(protocol + "/")}
        self.types = {k.split("/", 1)[1]: v for k, v in self.model["types"].items() if k.startswith(protocol + "/")}
        self.unchecked_types: set[str] = set()

    # ---- message definitions -------------------------------------------------------------------------------------
    def response_of(self, action: str) -> str | None:
        m = self.messages.get(action) or {}
        exp = m.get("expected_response")
        if exp:
            return str(exp).split("/", 1)[-1]
        for name in (action + "Response", action + "Conf"):
            if name in self.messages:
                return name
        return None

    def tag_of(self, message: str) -> str | None:
        m = self.messages.get(message) or {}
        if m.get("confidence") not in ("verified", "official"):
            return None
        return next((t for t in m.get("sources") or [] if fm.TAG.match(str(t))), None)

    # ---- payload -------------------------------------------------------------------------------------------------
    def check_payload(self, fields: list[dict], payload: Any, path: str, statuses: list | None, out: list, depth=0):
        if not isinstance(payload, dict):
            out.append(("type", path or "payload", "is not a JSON object", None))
            return
        for f in fields or []:
            name = f.get("name")
            if not name:
                continue
            p = f"{path}.{name}" if path else name
            if name not in payload:
                if f.get("required"):
                    out.append(("required", p, "is required and missing", None))
                continue
            base, many, limit = _base_type(f.get("type"))
            values = payload[name] if many and isinstance(payload[name], list) else [payload[name]]
            if many and not isinstance(payload[name], list):
                out.append(("type", p, "must be a list", None))
                continue
            for i, v in enumerate(values):
                vp = f"{p}[{i}]" if many else p
                self.check_value(base, limit, v, vp, statuses if name == "status" else None, out, depth)

    def check_value(self, base: str, limit: int | None, v: Any, p: str, statuses: list | None, out: list, depth: int):
        t = self.types.get(base)
        if t and t.get("kind") == "enum" or base.endswith("EnumType") or (statuses and base.endswith("Status")):
            allowed = [str(x.get("value") if isinstance(x, dict) else x) for x in (t or {}).get("values") or []] \
                or [str(x) for x in statuses or []]
            if not isinstance(v, str):
                out.append(("type", p, "must be a string (enumeration)", None))
            elif allowed and v not in allowed:
                out.append(("type", p, "is not a value of " + base, v[:40]))
            elif not allowed:
                self.unchecked_types.add(base)
            return
        if t and t.get("fields") is not None:
            if depth >= MAX_DEPTH:
                return
            self.check_payload(t.get("fields"), v, p, None, out, depth + 1)
            return
        low = base.lower()
        if low == "integer":
            ok = isinstance(v, int) and not isinstance(v, bool)
        elif low in ("decimal", "number"):
            ok = isinstance(v, (int, float)) and not isinstance(v, bool)
        elif low == "boolean":
            ok = isinstance(v, bool)
        elif low == "datetime":
            ok = isinstance(v, str) and _is_datetime(v)
        elif low in ("string", "identifierstring") or low.startswith("cistring") or low == "idtoken":
            ok = isinstance(v, str)
            if ok and limit is not None and len(v) > limit:
                out.append(("type", p, f"is longer than {limit} characters", None))
                return
        else:
            self.unchecked_types.add(base)
            return
        if not ok:
            out.append(("type", p, f"must be {base}", None))


def _is_datetime(v: str) -> bool:
    try:
        dt.datetime.fromisoformat(v.replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


def _time(v: Any) -> float | None:
    """Seconds since the epoch from an ISO 8601 string or a number; None when absent or unreadable."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    if isinstance(v, str):
        try:
            t = dt.datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return None
        return (t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)).timestamp()
    return None


def _connection_events(trace: list) -> list[dict]:
    return [{"index": i, "event": item["event"], "ts": _time(item.get("ts", item.get("timestamp"))),
             "station": item.get("station")}
            for i, item in enumerate(trace)
            if isinstance(item, dict) and "frame" not in item and item.get("event") in CONNECTION_EVENTS]


def _normalise(trace: list) -> list[dict]:
    out = []
    for i, item in enumerate(trace):
        if isinstance(item, dict) and "frame" not in item and item.get("event") in CONNECTION_EVENTS:
            continue                                   # a connection event, read by _connection_events
        if isinstance(item, dict) and "frame" in item:
            out.append({"index": i, "frame": item["frame"], "direction": item.get("direction"),
                        "station": item.get("station"), "ts": _time(item.get("ts", item.get("timestamp")))})
        else:
            out.append({"index": i, "frame": item, "direction": None, "station": None, "ts": None})
    return out


def _windows(conn_events: list[dict]) -> list[tuple[Any, float, float]]:
    """The windows without connection: (station or None, start, end), end infinite when not reconnected."""
    windows: list[tuple[Any, float, float]] = []
    open_at: dict[Any, float] = {}
    for e in sorted((e for e in conn_events if e["ts"] is not None), key=lambda e: e["ts"]):
        if e["event"] == "disconnected":
            open_at.setdefault(e["station"], e["ts"])
        elif e["station"] in open_at:
            windows.append((e["station"], open_at.pop(e["station"]), e["ts"]))
    return windows + [(st, start, float("inf")) for st, start in open_at.items()]


def _sampled(p: dict) -> list[tuple[float | None, list[dict]]]:
    """(timestamp, sampledValue list) of each meterValue element of a TransactionEvent payload."""
    out = []
    for mv in p.get("meterValue") or [] if isinstance(p.get("meterValue"), list) else []:
        if isinstance(mv, dict):
            values = [v for v in mv.get("sampledValue") or [] if isinstance(v, dict)]
            out.append((_time(mv.get("timestamp")), values))
    return out


def _meter(events: list[tuple[dict, dict]], conn_events: list[dict], add: Any, tags: dict, meter: dict) -> dict:
    """Meter value rules over the TransactionEvents, given the SampledDataCtrlr configuration of the station
    (see the module docstring)."""
    interval, ended = meter.get("updated_interval"), meter.get("ended_measurands")
    tol = meter.get("tolerance")
    tol = float(tol) if isinstance(tol, (int, float)) and not isinstance(tol, bool) and tol >= 0 else METER_TOLERANCE
    if not (isinstance(interval, (int, float)) and not isinstance(interval, bool) and interval > 0):
        interval = None
    ended = [m for m in ended if isinstance(m, str) and m] if isinstance(ended, list) else []
    if interval is None and not ended:
        return {"checked": False, "reason": "give `meter` {\"updated_interval\": SampledDataTxUpdatedInterval in "
                "seconds, \"ended_measurands\": SampledDataTxEndedMeasurands} to check the meter value rules"}
    windows = _windows(conn_events)
    by_tx: dict[tuple, list] = {}
    seen: set[str] = set()
    for f, p in events:
        info = p.get("transactionInfo") if isinstance(p.get("transactionInfo"), dict) else {}
        body = _sha([f.get("station"), p])
        if not isinstance(info.get("transactionId"), str) or body in seen:
            continue                                   # an identical resend is a retry, not a new event
        seen.add(body)
        by_tx.setdefault((f.get("station"), info["transactionId"]), []).append((f, p))
    res = {"checked": True, "updated_interval": interval, "ended_measurands": ended, "tolerance": tol,
           "ended_checked": 0, "ended_missing": 0, "periodic_gaps": 0, "values_outside_window": 0}
    for (station, _), evs in by_tx.items():
        if ended:
            for f, p in evs:
                if p.get("eventType") != "Ended":
                    continue
                res["ended_checked"] += 1
                present = {v.get("measurand", DEFAULT_MEASURAND) for _, values in _sampled(p) for v in values
                           if v.get("context", DEFAULT_CONTEXT) == "Transaction.End"}
                missing = [m for m in ended if m not in present]
                if missing:
                    res["ended_missing"] += 1
                    add("meter_ended_missing", f, "TransactionEvent", "meterValue", "is Ended without the configured "
                        f"measurand(s) {', '.join(missing)} with context Transaction.End", tag=tags["meter_ended_missing"],
                        confidence=0.7)
        if interval is None:
            continue
        for f, p in evs:                               # J02.FR.10: several meterValue elements in Started or Updated
            ts, mvs = _time(p.get("timestamp")), _sampled(p)
            if p.get("eventType") not in ("Started", "Updated") or len(mvs) < 2 or ts is None:
                continue
            outside = [t for t, _ in mvs if t is None or not (ts - interval - tol < t <= ts + tol)]
            if outside:
                res["values_outside_window"] += 1
                add("meter_value_window", f, "TransactionEvent", "meterValue", f"has {len(outside)} of {len(mvs)} "
                    f"meterValue elements outside the sampling interval before its timestamp ({interval:g} s)",
                    tag=tags["meter_value_window"], confidence=0.7)
        points = sorted(((t, f, p.get("eventType")) for f, p in evs
                         if (t := _time(p.get("timestamp"))) is not None
                         and (p.get("eventType") in ("Started", "Ended") or p.get("triggerReason") == "MeterValuePeriodic")),
                        key=lambda x: (x[0], x[1]["index"]))
        for (a, _, ea), (b, fb, eb) in zip(points, points[1:]):
            if ea == "Ended" or eb == "Started":
                continue
            if b - a <= interval + tol:
                continue
            if any((st is None or st == station) and wa < b and a < wb for st, wa, wb in windows):
                continue                               # offline: Updated messages may be dropped (J02.FR.12)
            res["periodic_gaps"] += 1
            add("meter_periodic_gap", fb, "TransactionEvent", "timestamp", f"follows the previous meter sample after "
                f"{b - a:.0f} s, longer than SampledDataTxUpdatedInterval ({interval:g} s) with no "
                "MeterValuePeriodic event between", tag=tags["meter_periodic_gap"], confidence=0.5)
            break                                      # once per transaction
    return res


def _register_value(v: dict) -> tuple[tuple, float] | None:
    """(measurand, phase, location) and the value in Wh or varh of a "Register" sampled value, else None."""
    measurand = v.get("measurand", DEFAULT_MEASURAND)
    if not (isinstance(measurand, str) and measurand.endswith(".Register")):
        return None
    raw = v.get("value")
    try:
        value = float(raw) if not isinstance(raw, bool) else None
    except (TypeError, ValueError):
        value = None
    unit, mult = v.get("unit", "Wh"), 0                              # OCPP 1.6 SampledValue
    if isinstance(v.get("unitOfMeasure"), dict):                     # OCPP 2.0.1 and 2.1 SampledValueType
        unit, mult = v["unitOfMeasure"].get("unit", "Wh"), v["unitOfMeasure"].get("multiplier", 0)
    if value is None or unit not in REGISTER_UNITS or isinstance(mult, bool) or not isinstance(mult, int):
        return None
    return (measurand, v.get("phase"), v.get("location")), value * REGISTER_UNITS[unit] * 10 ** mult


def _register(points: list[tuple], add: Any, tag: str) -> dict:
    """meter_register_decrease over (station, transactionId, time, key, value, frame, action, path) points: a
    register value of a transaction lower than an earlier one of the same measurand, phase and location."""
    by_tx: dict[tuple, list] = {}
    for p in points:
        by_tx.setdefault((p[0], p[1], p[3]), []).append(p)
    res = {"checked": True, "series": len(by_tx), "decreases": 0}
    flagged: set[tuple] = set()
    for key, series in by_tx.items():
        top = None
        for _, tx, t, (measurand, _, _), value, f, action, path in sorted(series, key=lambda x: (x[2], x[5]["index"])):
            if top is not None and value < top[0] - 1e-6 and key[:2] not in flagged:
                flagged.add(key[:2])                                 # once per transaction
                res["decreases"] += 1
                add("meter_register_decrease", f, action, path, f"has {measurand} {value:g} Wh(varh) in transaction "
                    f"{tx}, lower than {top[0]:g} at frame {top[1]}: register values of a transaction must not "
                    "decrease (unless the meter was replaced)", tag=tag, confidence=0.7)
            if top is None or value > top[0]:
                top = (value, f["index"])
    return res


def _register_points_20(events: list[tuple[dict, dict]]) -> list[tuple]:
    """Register points of the TransactionEvents of OCPP 2.0.1 and 2.1 (identical resends once)."""
    out, seen = [], set()
    for f, p in events:
        info = p.get("transactionInfo") if isinstance(p.get("transactionInfo"), dict) else {}
        body = _sha([f.get("station"), p])
        if not isinstance(info.get("transactionId"), str) or body in seen:
            continue
        seen.add(body)
        for i, (t, values) in enumerate(_sampled(p)):
            for v in values:
                rv = _register_value(v)
                if rv is not None and t is not None:
                    out.append((f.get("station"), info["transactionId"], t, rv[0], rv[1], f, "TransactionEvent",
                                f"meterValue.{i}"))
    return out


def _register_points_16(events: list[tuple[dict, str, dict]], outcome: dict) -> list[tuple]:
    """Register points of OCPP 1.6: meterStart (with the transactionId of the answer), MeterValues with a
    transactionId, StopTransaction meterStop and transactionData. meterStart and meterStop count as
    Energy.Active.Import.Register with no phase and location given."""
    out, seen = [], set()
    plain = (DEFAULT_MEASURAND, None, None)
    for f, action, p in events:
        body = _sha([f.get("station"), action, p])
        if body in seen:
            continue
        seen.add(body)
        st, t = f.get("station"), _time(p.get("timestamp"))
        if action == "StartTransaction":
            res = outcome.get(f.get("id"))
            answer = res[1]["frame"][2] if res and res[0] == "result" and len(res[1]["frame"]) > 2 else None
            tx = answer.get("transactionId") if isinstance(answer, dict) else None
            if tx is not None and t is not None and _number(p.get("meterStart")):
                out.append((st, tx, t, plain, float(p["meterStart"]), f, action, "meterStart"))
            continue
        tx = p.get("transactionId")
        if tx is None:
            continue
        if action == "StopTransaction" and t is not None and _number(p.get("meterStop")):
            out.append((st, tx, t, plain, float(p["meterStop"]), f, action, "meterStop"))
        field = "transactionData" if action == "StopTransaction" else "meterValue"
        for i, mv in enumerate(p.get(field) or [] if isinstance(p.get(field), list) else []):
            if not isinstance(mv, dict) or (mt := _time(mv.get("timestamp"))) is None:
                continue
            for v in mv.get("sampledValue") or [] if isinstance(mv.get("sampledValue"), list) else []:
                rv = _register_value(v) if isinstance(v, dict) else None
                if rv is not None:
                    out.append((st, tx, mt, rv[0], rv[1], f, action, f"{field}.{i}"))
    return out


def _offline(events: list[tuple[dict, dict]], frames: list[dict], conn_events: list[dict], add: Any,
             tags: dict) -> dict:
    """tx_offline_flag over the windows without connection that the trace states (see the module docstring)."""
    if not conn_events:
        return {"checked": False, "reason": "the trace holds no connection events (disconnected, connected)"}
    windows = _windows(conn_events)

    def offline_at(station: Any, t: float | None) -> bool:
        return t is not None and any((st is None or st == station) and a <= t < b for st, a, b in windows)

    flagged = 0
    for f, p in events:
        if offline_at(f.get("station"), _time(p.get("timestamp"))) and p.get("offline") is not True:
            flagged += 1
            add("tx_offline_flag", f, "TransactionEvent", "offline", "occurred while the station was offline "
                "(connection events of the trace) and is not flagged offline", tag=tags["tx_offline_flag"],
                confidence=0.7)
    sent = sum(1 for f in frames if offline_at(f.get("station"), f.get("ts")))
    queues, drops = _offline_drops(events, windows, add, tags)
    return {"checked": True, "windows": len(windows), "not_flagged": flagged, "frames_sent_while_offline": sent,
            "queues_checked": queues, "drops_out_of_order": drops}


def _offline_drops(events: list[tuple[dict, dict]], windows: list[tuple[Any, float, float]], add: Any,
                   tags: dict) -> tuple[int, int]:
    """tx_offline_drop: the order in which queued Updated messages were dropped (see the module docstring)."""
    by_tx: dict[tuple, list] = {}
    for f, p in events:
        info = p.get("transactionInfo") if isinstance(p.get("transactionInfo"), dict) else {}
        sq, t = p.get("seqNo"), _time(p.get("timestamp"))
        if isinstance(info.get("transactionId"), str) and isinstance(sq, int) and not isinstance(sq, bool) \
                and t is not None:
            by_tx.setdefault((f.get("station"), info["transactionId"]), []).append((f, sq, t, p.get("eventType")))
    queues = drops = 0
    for (station, _), evs in by_tx.items():
        present = {sq for _, sq, _, _ in evs}
        for st, a, b in windows:
            if st is not None and st != station:
                continue
            before = [sq for _, sq, t, _ in evs if t < a]
            inside = [(f, sq, et) for f, sq, t, et in evs if a <= t < b]
            after = sorted((sq, f) for f, sq, t, _ in evs if t >= b)
            low = max(before) if before else min((sq for _, sq, et in inside if et == "Started"), default=None)
            ended = [(sq, f) for f, sq, et in inside if et == "Ended"]
            high = after[0] if after else (min(ended) if ended else None)
            if low is None or high is None or high[0] - low - 1 < OFFLINE_QUEUE_MIN:
                continue
            queues += 1
            first, last = low + 1, high[0] - 1
            where = [w for w, gone in (("the first", first not in present), ("the last", last not in present)) if gone]
            if where:
                drops += 1
                add("tx_offline_drop", high[1], "TransactionEvent", f"seqNo {first}-{last}",
                    f"misses {' and '.join(where)} of the messages queued while offline (seqNo {first} to {last}); "
                    "if the station dropped them, it dropped from the "
                    + ("start" if first not in present else "end") + " of the queue, not intermediate messages first",
                    tag=tags["tx_offline_drop"], confidence=0.5)
    return queues, drops


def _clock(boots: list[tuple[dict, dict]], calls: list[tuple[dict, str, Any]], add: Any, tags: dict,
           clock: dict) -> dict:
    """clock_sync after a BootNotificationResponse (see the module docstring). `boots`: (response frame, payload);
    `calls`: (frame, action, payload) of the station, in trace order."""
    sources, tol = clock.get("time_source"), clock.get("tolerance")
    if not (isinstance(sources, list) and sources and isinstance(tol, (int, float)) and tol >= 0):
        return {"checked": False, "reason": "give time_source (the TimeSource list) and tolerance (seconds)"}
    if sources[0] != "Heartbeat":
        return {"checked": False, "reason": "B01.FR.06 applies when the station uses Heartbeat for time "
                                            f"synchronisation; its first time source is {sources[0]}"}
    anchors: dict[Any, tuple[float, float, int]] = {}
    for f, p in boots:
        c = _time(p.get("currentTime")) if isinstance(p, dict) else None
        if c is not None and f.get("ts") is not None:
            anchors[f.get("station")] = (c, f["ts"], f["index"])
    if not anchors:
        return {"checked": False, "reason": "no BootNotificationResponse with currentTime and a frame time"}
    seen: set[str] = set()
    reported: set[Any] = set()
    compared = 0
    for f, action, p in calls:
        a = anchors.get(f.get("station"))
        stamp = _time(p.get("timestamp")) if isinstance(p, dict) and isinstance(p.get("timestamp"), str) else None
        if a is None or f["index"] < a[2] or f.get("ts") is None or stamp is None or p.get("offline") is True:
            continue
        body = _sha([f.get("station"), action, p])
        if body in seen:
            continue                                   # an identical resend keeps the time of the event
        seen.add(body)
        compared += 1
        drift = stamp - (a[0] + (f["ts"] - a[1]))
        if abs(drift) > tol and f.get("station") not in reported:
            reported.add(f.get("station"))
            add("clock_sync", f, action, "timestamp", f"is {drift:+.0f} s from the CSMS time given in the "
                f"BootNotificationResponse (tolerance {tol} s)", tag=tags["clock_sync"], confidence=0.5)
    return {"checked": True, "compared": compared, "stations_off": len(reported)}


def _retries(events: list[tuple[dict, dict]], outcome: dict, add: Any, tags: dict, retry: dict,
             spec: dict | None = None) -> dict:
    """E13 rules over the TransactionEvent calls, or with `spec` = RETRY_16 the OCPP 1.6 rules over the
    transaction-related messages (see the module docstring). `outcome` maps a message id to
    ("error" | "result", frame of the response)."""
    spec = spec or RETRY_E13
    msg, akey, ikey, conf = spec["message"], spec["attempts_key"], spec["interval_key"], spec["confidence"]
    r_att, r_int, r_mis = (spec["rules"][k] for k in ("attempts", "interval", "missing"))
    attempts, interval = retry.get("attempts"), retry.get("interval")
    timeout = retry.get("message_timeout")
    if not (isinstance(attempts, int) and attempts >= 1 and isinstance(interval, (int, float)) and interval >= 0):
        return {"checked": False, "reason": f"give attempts ({akey}) and interval ({ikey}) to check the "
                                            "retry rules"}
    groups: dict[tuple, list[dict]] = {}
    order: list[tuple] = []
    for f, p in events:
        key = (f.get("station"), _sha([f["frame"][2], p]))
        if key not in groups:
            order.append(key)
        groups.setdefault(key, []).append(f)
    by_station: dict[Any, list[tuple[int, tuple]]] = {}
    for key in order:
        by_station.setdefault(key[0], []).append((groups[key][0]["index"], key))
    no_time = 0
    retried = 0
    for n_msg, key in enumerate(order, 1):
        sends = groups[key]
        done = next((i for i, f in enumerate(sends) if outcome.get(f.get("id"), (None,))[0] == "result"), None)
        if done is not None:
            sends = sends[:done + 1]                   # transmissions until the CSMS accepted it
        label = f"message {n_msg}"
        retried += len(sends) > 1
        if len(sends) > attempts:
            add(r_att, sends[attempts], sends[0]["frame"][2], label,
                f"is sent {len(sends)} times; {akey} is {attempts}", tag=tags[r_att], confidence=conf[0])
        for k in range(1, len(sends)):
            prev, nxt = sends[k - 1], sends[k]
            kind, resp = outcome.get(prev.get("id"), (None, None))
            if kind == "result":
                continue                               # accepted: the next one is not a retry of a failure
            if kind == "error":
                failed_at = resp.get("ts") if resp.get("ts") is not None else prev.get("ts")
            else:
                failed_at = prev.get("ts") + (timeout or 0) if prev.get("ts") is not None else None
            if failed_at is None or nxt.get("ts") is None:
                no_time += 1
                continue
            wait = nxt["ts"] - failed_at
            need = interval * k
            if wait + RETRY_TOLERANCE < need:
                add(r_int, nxt, nxt["frame"][2], label, f"is resent after {wait:.0f} s; "
                    f"{ikey} {interval} s times {k} preceding transmission(s) is "
                    f"{need:.0f} s", tag=tags[r_int], confidence=conf[1])
        last = sends[-1]
        kind, _ = outcome.get(last.get("id"), (None, None))
        if kind == "error" and len(sends) < attempts:
            later = [i for i, k2 in by_station.get(key[0], []) if i > last["index"] and k2 != key]
            if later:
                add(r_mis, last, last["frame"][2], label, f"failed (CALLERROR) at transmission "
                    f"{len(sends)} of {attempts}, and the station went on with another {msg} without "
                    "resending it", tag=tags[r_mis], confidence=conf[2])
    return {"checked": True, "attempts": attempts, "interval": interval, "message_timeout": timeout,
            "messages": len(order), "resent": retried, "intervals_without_time": no_time}


DIRECTIONS = {"to_csms": ("evse", "csms"), "to_station": ("csms", "evse")}


def sequence_match(model: dict, process: str, names: list[str]) -> dict:
    """Does the order of the process messages in `names` match a variant? Each variant is a chain of steps; a message
    keeps the current step (repetition) or moves to the next step that has messages of the traced protocol. All
    possible positions are tracked, so a message listed in several steps is not a problem. A step with messages
    cannot be skipped; a step without them can."""
    p = model["processes"].get(process)
    if p is None:
        return {"error": f"unknown process {process!r}"}
    protos = {n.split("/", 1)[0] for n in names}
    steps = {s["id"]: s for s in p.get("steps") or []}

    def is_response(m: str) -> bool:
        return (model["messages"].get(m) or {}).get("role") == "response"

    def msgs(step: dict) -> set[str]:
        return {m for m in step.get("messages") or [] if m.split("/", 1)[0] in protos and not is_response(m)}
    used = {m for s in steps.values() for m in msgs(s)}
    seen = [n for n in names if n in used]
    results = []
    for v in p.get("variants") or []:
        chain = [msgs(steps[s]) for s in v.get("sequence") or [] if s in steps]
        chain = [m for m in chain if m]                     # steps without messages of the protocol may be skipped
        states, deviation = {-1}, None
        for k, n in enumerate(seen):
            nxt = {i for i in states if i >= 0 and n in chain[i]} | \
                  {i + 1 for i in states if i + 1 < len(chain) and n in chain[i + 1]}
            if not nxt:
                deviation = {"at": k, "message": n, "reason": "not expected after the previous messages"}
                break
            states = nxt
        if deviation:
            results.append({"variant": v["id"], "status": "deviates", "deviation": deviation})
        else:
            done = len(chain) - 1 in states or not chain
            results.append({"variant": v["id"], "status": "complete" if done else "incomplete"})
    ok = [r for r in results if r["status"] != "deviates"]
    return {"process": process, "messages_of_the_process": len(seen), "ignored": len(names) - len(seen),
            "matches": [r["variant"] for r in ok], "variants": results}


def _transactions(events: list[tuple[dict, dict]], add: Any, tags: dict = TX_TAGS) -> dict:
    """Transaction lifecycle rules over the TransactionEvent calls, in trace order (see the module docstring)."""
    by_tx: dict[tuple, dict] = {}
    for f, p in events:
        tid = (p.get("transactionInfo") or {}).get("transactionId") if isinstance(p.get("transactionInfo"), dict) \
            else None
        et, sq = p.get("eventType"), p.get("seqNo")
        if not isinstance(tid, str) or et not in ("Started", "Updated", "Ended"):
            continue                                   # the required and type rules report such a message
        t = by_tx.setdefault((f.get("station"), tid), {"n": len(by_tx) + 1, "events": [], "started": None,
                                                        "ended": None, "seq": {}, "retries": 0, "last": None})
        label = f"transaction {t['n']}"
        body = _sha(p)
        if body == t["last"]:                          # the last message again: a retry (E13), not a new event
            t["retries"] += 1
            continue
        t["last"] = body
        if et == "Started" and t["ended"] is not None:
            add("tx_id_reuse", f, "TransactionEvent", label, "starts again with the transactionId of a transaction "
                "that already ended", tag=tags["tx_id_reuse"])
        elif et == "Started" and t["events"]:
            add("tx_event_type", f, "TransactionEvent", label, "is Started after other events of the transaction",
                tag=tags["tx_event_type"])
        elif t["ended"] is not None:
            add("tx_event_type", f, "TransactionEvent", label, f"is {et} after the Ended event of the transaction",
                tag=tags["tx_event_type"])
        if et == "Started" and t["started"] is None:
            t["started"] = (f, sq)
        if et == "Ended" and t["ended"] is None:
            t["ended"] = (f, sq)
        t["events"].append(f)
        if isinstance(sq, int) and not isinstance(sq, bool):
            if sq in t["seq"] and t["seq"][sq] != body:
                add("tx_seqno_duplicate", f, "TransactionEvent", label, f"repeats seqNo {sq} with a different "
                    "message", tag=tags["tx_seqno_duplicate"])
            elif sq not in t["seq"]:
                t["seq"][sq] = body
    complete = 0
    for t in by_tx.values():
        if not (t["started"] and t["ended"]):
            continue
        complete += 1
        (_, a), (fe, o) = t["started"], t["ended"]
        if not all(isinstance(x, int) and not isinstance(x, bool) for x in (a, o)):
            continue
        label = f"transaction {t['n']}"
        if o <= a:
            add("tx_seqno", fe, "TransactionEvent", label, f"ends with seqNo {o}, not greater than the seqNo {a} of "
                "Started", tag=tags["tx_seqno"])
            continue
        missing = [n for n in range(a + 1, o) if n not in t["seq"]]
        if missing:
            shown = ", ".join(str(n) for n in missing[:10]) + (" ..." if len(missing) > 10 else "")
            add("tx_seqno", fe, "TransactionEvent", label, f"misses seqNo {shown} between Started ({a}) and Ended "
                f"({o}): not sent by the station or not in the trace", tag=tags["tx_seqno"], confidence=0.7)
    return {"transactions": len(by_tx), "complete_in_trace": complete, "partial": len(by_tx) - complete,
            "retries": sum(t["retries"] for t in by_tx.values())}


def _transactions_16(events: list[tuple[str, dict, Any]], add: Any) -> dict:
    """OCPP 1.6: a stop must carry a transactionId given in a StartTransaction.conf (see the module docstring)."""
    given: list[Any] = []
    open_ids: list[Any] = []
    stops = 0
    for kind, f, tid in events:
        if not (isinstance(tid, int) and not isinstance(tid, bool)):
            continue                                   # the required and type rules report it
        if kind == "start":
            given.append(tid)
            open_ids.append(tid)
            continue
        stops += 1
        if tid in open_ids:
            open_ids.remove(tid)
        elif tid not in given and open_ids:
            add("tx16_stop_id", f, "StopTransaction", "transactionId", "stops a transactionId that no "
                "StartTransaction.conf of the trace gave, while a transaction started in the trace is open (it may "
                "have started before the trace)", tag=TX_TAGS["tx16_stop_id"], confidence=0.5)
    return {"transactions_started": len(given), "stops": stops, "open_at_end": len(open_ids)}


def _sender(f: dict, action: str | None, ck: "Checker") -> str | None:
    """'station' or 'csms' for a CALL: the direction of the frame, else the sender of the message in the base."""
    if f.get("direction") in DIRECTIONS:
        return "station" if f["direction"] == "to_csms" else "csms"
    who = (ck.messages.get(action or "") or {}).get("sender")
    return {"evse": "station", "csms": "csms"}.get(who)


def _boot(frames: list[dict], outcome: dict, ck: "Checker", add: Any, tags: dict) -> dict:
    """Registration rules around BootNotification (see the module docstring)."""
    boot_calls = {f["frame"][1] for f in frames if isinstance(f["frame"], list) and len(f["frame"]) == 4
                  and f["frame"][0] == 2 and f["frame"][2] == "BootNotification"}
    instructions = BOOT_INSTRUCTIONS.get(ck.protocol, ())
    state: dict[Any, dict] = {}                        # station → {"status", "interval", "at", "instructed", ...}
    in_flight: dict[Any, str] = {}                     # station → id of a BootNotification without a response yet
    res = {"responses": 0, "not_accepted": 0, "without_time": 0, "accepted_without_status": 0}
    for f in frames:
        fr, st = f["frame"], f.get("station")
        if not (isinstance(fr, list) and len(fr) >= 3 and isinstance(fr[1], str)):
            continue
        if fr[0] in (3, 4) and in_flight.get(st) == fr[1]:
            in_flight.pop(st)
        if fr[0] == 3 and fr[1] in boot_calls and isinstance(fr[2], dict):
            res["responses"] += 1
            status, interval = fr[2].get("status"), fr[2].get("interval")
            state[st] = {"status": status, "at": f.get("ts"), "instructed": False, "frame": f,
                         "status_sent": False, "later_calls": 0,
                         "interval": interval if isinstance(interval, (int, float)) and not isinstance(interval, bool)
                         else None}
            res["not_accepted"] += status != "Accepted"
            continue
        action = fr[2] if fr[0] == 2 and len(fr) == 4 and isinstance(fr[2], str) else None
        who = _sender(f, action, ck) if action else ("station" if f.get("direction") == "to_csms" else
                                                    "csms" if f.get("direction") == "to_station" else None)
        if action and who == "station":
            if action == "BootNotification":
                in_flight[st] = fr[1]
            elif st in in_flight and "boot_in_flight" in tags:
                add("boot_in_flight", f, action, None, "is sent while the BootNotification of the station has no "
                    "Accepted or Pending response yet", tag=tags["boot_in_flight"])
        s = state.get(st)
        if s is None:
            continue
        if s["status"] == "Accepted":
            if action and who == "station" and action != "BootNotification":
                if action == "StatusNotification" or (action == "NotifyEvent" and ck.protocol == "ocpp-2.1"
                                                      and _availability_event(fr[3])):
                    s["status_sent"] = True
                else:
                    s["later_calls"] += 1
            continue
        if s["status"] not in ("Pending", "Rejected"):
            continue
        if action and who == "csms":
            if action in instructions:
                s["instructed"] = True
            if s["status"] == "Rejected" and "boot_rejected_csms_call" in tags:
                add("boot_rejected_csms_call", f, action, None, "is sent by the CSMS after it rejected the "
                    "BootNotification of the station", tag=tags["boot_rejected_csms_call"])
            if s["status"] == "Pending" and action in PENDING_REMOTE.get(ck.protocol, ()) \
                    and "boot_pending_remote" in tags:
                if ck.protocol == "ocpp-1.6":
                    add("boot_pending_remote", f, action, None, "is sent by the Central System while the "
                        "registration is Pending", tag=tags["boot_pending_remote"])
                else:
                    kind, resp = outcome.get(fr[1], (None, None))
                    answer = resp["frame"][2] if kind == "result" and isinstance(resp["frame"][2], dict) else None
                    if answer is not None and answer.get("status") != "Rejected":
                        add("boot_pending_remote", resp, action, "status", "is answered by the station with "
                            "a status other than Rejected while the registration is Pending",
                            value=answer.get("status"), tag=tags["boot_pending_remote"])
            continue
        if who != "station":
            continue
        ts, waited = f.get("ts"), None
        if ts is not None and s["at"] is not None and s["interval"]:
            waited = ts - s["at"]
        early = waited is not None and waited + RETRY_TOLERANCE < s["interval"]
        if action == "BootNotification":
            if early and not s["instructed"] and "boot_early_retry" in tags:
                add("boot_early_retry", f, action, None, f"is sent again {waited:.0f} s after a {s['status']} response "
                    f"with interval {s['interval']} s, without a TriggerMessage", tag=tags["boot_early_retry"])
            continue
        if s["status"] == "Rejected":
            if waited is None and s["interval"]:
                res["without_time"] += 1
            elif early:
                add("boot_rejected_call", f, action or "response", None, f"is sent {waited:.0f} s after the "
                    f"BootNotification was rejected, before the retry interval of {s['interval']} s",
                    tag=tags["boot_rejected_call"])
        if action is None:
            continue
        if s["status"] == "Pending" and not s["instructed"] and "boot_pending_call" in tags:
            add("boot_pending_call", f, action, None, "is sent while the registration is Pending, without "
                + ("a TriggerMessage" if ck.protocol == "ocpp-1.6" else "a TriggerMessage, GetBaseReport or GetReport")
                + " from the CSMS", tag=tags["boot_pending_call"])
        rule = {"Pending": "boot_pending_error", "Rejected": "boot_rejected_error"}[s["status"]]
        if rule in tags and (s["status"] == "Rejected" or not s["instructed"]):
            kind, resp = outcome.get(fr[1], (None, None))
            code = resp["frame"][2] if kind == "error" and len(resp["frame"]) > 2 else None
            if kind is not None and code != "SecurityError":
                add(rule, resp, action, None, f"is answered by the CSMS with "
                    f"{'CALLERROR ' + str(code) if kind == 'error' else 'a CALLRESULT'}, not CALLERROR SecurityError, "
                    f"while the registration is {s['status']}", tag=tags[rule])
    if "boot_no_status" in tags:
        for s in state.values():
            if s["status"] == "Accepted" and not s["status_sent"] and s["later_calls"]:
                res["accepted_without_status"] += 1
                add("boot_no_status", s["frame"], "BootNotification", None, "is Accepted, and the station sends "
                    f"{s['later_calls']} other message(s) in the trace but no "
                    + ("StatusNotification or NotifyEvent with AvailabilityState" if ck.protocol == "ocpp-2.1"
                       else "StatusNotification") + " for its connectors", tag=tags["boot_no_status"], confidence=0.5)
    return res


def _number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _remote(frames: list[dict], protocol: str, ck: "Checker", add: Any, tags: dict) -> dict:
    """Remote start and stop rules (see the module docstring), per station, in the order of the trace."""
    v16 = protocol == "ocpp-1.6"
    start_msg, stop_msg = ("RemoteStartTransaction", "RemoteStopTransaction") if v16 else \
        ("RequestStartTransaction", "RequestStopTransaction")
    calls: dict[str, tuple[str, dict]] = {}
    # transactions of the trace: (station, transactionId) -> "active" | "ended", and an Ended flagged offline later
    later_offline_end: set[tuple[Any, Any]] = set()
    if not v16:
        for f in frames:
            fr = f["frame"]
            if isinstance(fr, list) and len(fr) == 4 and fr[0] == 2 and fr[2] == "TransactionEvent" \
                    and isinstance(fr[3], dict) and fr[3].get("eventType") == "Ended" and fr[3].get("offline") is True:
                later_offline_end.add((f.get("station"), (fr[3].get("transactionInfo") or {}).get("transactionId")))
    tx_state: dict[tuple[Any, Any], str] = {}
    status: dict[tuple[Any, Any], dict] = {}           # (station, evseId) -> {connectorId: connectorStatus}
    starts: list[dict] = []                            # accepted remote starts waiting for their transaction event
    stops: list[dict] = []                             # accepted remote stops waiting for the stop
    res = {"starts": 0, "stops": 0, "starts_unmatched": 0, "stops_unmatched": 0}
    for f in frames:
        fr, st = f["frame"], f.get("station")
        if not (isinstance(fr, list) and len(fr) >= 3 and isinstance(fr[1], str)):
            continue
        if fr[0] == 2 and len(fr) == 4 and isinstance(fr[2], str) and isinstance(fr[3], dict):
            action, p = fr[2], fr[3]
            calls[fr[1]] = (action, p)
            if action == "StatusNotification" and not v16 and p.get("evseId") is not None:
                status.setdefault((st, p.get("evseId")), {})[p.get("connectorId")] = p.get("connectorStatus")
            elif action == "TransactionEvent" and not v16:
                _remote_event(f, p, st, starts, stops, tx_state, add, tags)
            elif action == "StartTransaction" and v16:
                waiting = next((s for s in starts if s["station"] == st and not s["done"]
                                and s["connector"] in (None, p.get("connectorId"))), None)
                if waiting is not None:
                    waiting["done"] = True
                    if p.get("idTag") != waiting["token"]:
                        add("remote_start_token", f, action, "idTag", "is not the idTag of the accepted "
                            "RemoteStartTransaction.req before it", tag=tags["remote_start_token"],
                            confidence=0.8 if waiting["connector"] is not None else 0.5)
            elif action == "StopTransaction" and v16:
                tx_state[(st, p.get("transactionId"))] = "ended"
                for s in stops:
                    if s["station"] == st and s["tx"] == p.get("transactionId"):
                        s["done"] = True
            if v16 and _sender(f, action, ck) == "station":
                for s in stops:
                    s["later_calls"] += s["station"] == st and not s["done"]
            continue
        if fr[0] != 3 or fr[1] not in calls or not isinstance(fr[2], dict):
            continue
        action, req = calls[fr[1]]
        answer = fr[2].get("status")
        if action == "StartTransaction" and v16 and fr[2].get("transactionId") is not None:
            tx_state[(st, fr[2]["transactionId"])] = "active"
        elif action == start_msg and answer == "Accepted":
            res["starts"] += 1
            evse = req.get("connectorId") if v16 else req.get("evseId")
            seen = status.get((st, evse)) or {}
            if not v16 and evse is not None and seen and all(x in INOPERATIVE for x in seen.values()):
                add("remote_start_unavailable", f, action + "Response", "status", "is Accepted although the "
                    f"EVSE {evse} last reported {'/'.join(sorted(set(seen.values())))} in the trace (Rejected is "
                    "required)", value=answer, tag=tags["remote_start_unavailable"])
            token = req.get("idTag") if v16 else req.get("idToken")
            starts.append({"station": st, "connector": evse, "token": token, "id": req.get("remoteStartId"),
                           "tx": fr[2].get("transactionId"), "done": False})
        elif action == stop_msg and answer in ("Accepted", "Rejected"):
            res["stops"] += 1
            key = (st, req.get("transactionId"))
            known = tx_state.get(key)
            if known == "ended" and answer == "Accepted":
                add("remote_stop_answer", f, action + ("Conf" if v16 else "Response"), "status", "is Accepted for a "
                    "transaction that already ended in the trace (Rejected is required)", value=answer,
                    tag=tags["remote_stop_reject"], confidence=0.8)
            elif known == "active" and answer == "Rejected" and not v16 and key not in later_offline_end:
                add("remote_stop_answer", f, action + "Response", "status", "is Rejected for a transaction that is "
                    "active in the trace (Accepted is required)", value=answer, tag=tags["remote_stop_accept"],
                    confidence=0.7)
            elif known == "active" and answer == "Accepted":
                stops.append({"station": st, "tx": req.get("transactionId"), "frame": f, "done": False,
                              "later_calls": 0})
    res["starts_unmatched"] = sum(not s["done"] for s in starts)
    res["stops_unmatched"] = sum(not s["done"] for s in stops)
    if v16:
        for s in stops:
            if not s["done"] and s["later_calls"]:
                add("remote_stop_missing", s["frame"], "RemoteStopTransactionConf", "status", "is Accepted, and the "
                    f"station sends {s['later_calls']} later message(s) but no StopTransaction.req for the "
                    "transaction", tag=tags["remote_stop_missing"], confidence=0.5)
    return res


def _remote_event(f: dict, p: dict, st: Any, starts: list[dict], stops: list[dict],
                  tx_state: dict[tuple[Any, Any], str], add: Any, tags: dict) -> None:
    """A TransactionEvent against the accepted remote starts and stops of its station (OCPP 2.0.1 and 2.1)."""
    info = p.get("transactionInfo") if isinstance(p.get("transactionInfo"), dict) else {}
    tid, kind = info.get("transactionId"), p.get("eventType")
    evse = p.get("evse", {}).get("id") if isinstance(p.get("evse"), dict) else None
    for s in starts:
        if s["station"] != st or s["done"]:
            continue
        if s["tx"] is not None:
            match = tid == s["tx"]                     # the transaction named in the response [F01.FR.13]
        else:
            match = (kind == "Started" or (s["id"] is not None and info.get("remoteStartId") == s["id"])) \
                and (s["connector"] is None or evse is None or evse == s["connector"])
        if not match:
            continue
        s["done"] = True
        sure = 0.9 if s["tx"] is not None or s["connector"] is not None else 0.6
        if p.get("triggerReason") != "RemoteStart":
            add("remote_start_trigger", f, "TransactionEvent", "triggerReason", "is not RemoteStart in the first "
                "transaction event after an accepted RequestStartTransaction", value=p.get("triggerReason"),
                tag=tags["remote_start_trigger"], confidence=sure)
        if s["id"] is not None and info.get("remoteStartId") != s["id"]:
            add("remote_start_id", f, "TransactionEvent", "transactionInfo.remoteStartId", "does not carry the "
                "remoteStartId of the accepted RequestStartTransaction", tag=tags["remote_start_id"],
                confidence=sure if s["tx"] is not None else 0.6)
        token = p.get("idToken")
        if isinstance(token, dict) and isinstance(s["token"], dict) and \
                (token.get("idToken"), token.get("type")) != (s["token"].get("idToken"), s["token"].get("type")):
            add("remote_start_token", f, "TransactionEvent", "idToken", "is not the idToken of the accepted "
                "RequestStartTransaction", tag=tags["remote_start_token"], confidence=sure)
        break
    for s in stops:
        if s["station"] != st or s["done"] or tid != s["tx"]:
            continue
        if p.get("triggerReason") == "RemoteStop":
            s["done"] = True
        elif kind == "Ended":
            s["done"] = True
            add("remote_stop_trigger", f, "TransactionEvent", "triggerReason", "ends a transaction after an accepted "
                "RequestStopTransaction without any event with triggerReason RemoteStop", value=p.get("triggerReason"),
                tag=tags["remote_stop_updated"], confidence=0.7)
    if kind == "Ended" and p.get("triggerReason") == "RemoteStop" and info.get("stoppedReason") != "Remote":
        add("remote_stop_trigger", f, "TransactionEvent", "transactionInfo.stoppedReason", "is not Remote in an Ended "
            "event with triggerReason RemoteStop (an absent value means Local)", value=info.get("stoppedReason"),
            tag=tags["remote_stop_ended"])
    if tid is not None:
        tx_state[(st, tid)] = "ended" if kind == "Ended" or tx_state.get((st, tid)) == "ended" else "active"


def _station_tag(protocol: str, key: str) -> str:
    if protocol == "ocpp-1.6":
        return STATION_16[key.split("_", 1)[0]]
    return f"[{STATION_DOCS[protocol]} {STATION_SECTIONS[key]}]"


def _station_state(frames: list[dict], protocol: str, ck: "Checker", add: Any) -> dict:
    """Reservation and availability rules (see the module docstring), per station, in the order of the trace."""
    v16 = protocol == "ocpp-1.6"
    tag = lambda key: _station_tag(protocol, key)               # noqa: E731
    calls: dict[str, tuple[str, dict]] = {}
    status: dict[tuple[Any, Any], dict] = {}         # (station, evse; 1.6: connector) -> {connector: status}
    tx_where: dict[tuple[Any, Any], Any] = {}        # active transaction -> evse (1.6: connector), None if unknown
    tx_reserved: set[tuple[Any, Any]] = set()        # transactions that carried a reservationId
    starts16: dict[str, dict] = {}                   # StartTransaction call id -> payload
    reservations: list[dict] = []
    changes: list[dict] = []                         # accepted availability changes waiting for a status report
    candidates: list[tuple[dict, dict, Any]] = []    # (reservation, frame, transactionId) for reserve_id_missing
    res = {"reservations": 0, "availability_changes": 0}
    operative_16 = ("Available", "Preparing", "Charging", "SuspendedEVSE", "SuspendedEV", "Finishing", "Reserved")

    def known(st: Any, evse: Any, connector: Any = None) -> list:
        if evse is None:
            return [x for (s2, _), m in status.items() if s2 == st for x in m.values()]
        m = status.get((st, evse)) or {}
        if connector is not None:
            return [m[connector]] if connector in m else []
        return list(m.values())

    def reported(st: Any, evse: Any, value: Any, at: dict) -> None:
        for c in changes:
            if not c["done"] and c["station"] == st and (c["evse"] is None or c["evse"] == evse):
                c["done"] = True
        for r in reservations:
            if r["station"] != st or r["evse"] != evse or r["done"]:
                continue
            if value == "Reserved":
                r["expect_reserved"] = False
            elif not v16 and r["remove"] is None and known(st, evse) and all(x in INOPERATIVE for x in known(st, evse)):
                t, end = _time((at["frame"][3] or {}).get("timestamp")), r["expiry"]
                if t is None or end is None or t <= end:
                    r["remove"] = (at, value)

    for f in frames:
        fr, st = f["frame"], f.get("station")
        if not (isinstance(fr, list) and len(fr) >= 3 and isinstance(fr[1], str)):
            continue
        if fr[0] == 2 and len(fr) == 4 and isinstance(fr[2], str) and isinstance(fr[3], dict):
            action, p = fr[2], fr[3]
            calls[fr[1]] = (action, p)
            if _sender(f, action, ck) == "station":
                for x in reservations + changes:
                    x["later"] += x["station"] == st
            if action == "StatusNotification":
                evse = p.get("connectorId") if v16 else p.get("evseId")
                value = p.get("status") if v16 else p.get("connectorStatus")
                if evse is not None and not (v16 and evse == 0):
                    status.setdefault((st, evse), {})[p.get("connectorId")] = value
                    reported(st, evse, value, f)
            elif action == "NotifyEvent" and not v16:
                for e in p.get("eventData") or []:
                    if isinstance(e, dict) and (e.get("variable") or {}).get("name") == "AvailabilityState":
                        where = ((e.get("component") or {}).get("evse") or {})
                        reported(st, where.get("id"), e.get("actualValue"), f)
            elif action == "ReservationStatusUpdate":
                for r in reservations:
                    if r["station"] == st and r["id"] == p.get("reservationId"):
                        r["done"] = True
                        r["removed"] = p.get("reservationUpdateStatus") == "Removed"
            elif action == "TransactionEvent" and not v16:
                info = p.get("transactionInfo") if isinstance(p.get("transactionInfo"), dict) else {}
                key = (st, info.get("transactionId"))
                if isinstance(p.get("evse"), dict) and p["evse"].get("id") is not None:
                    tx_where[key] = p["evse"]["id"]
                else:
                    tx_where.setdefault(key, None)
                if p.get("eventType") == "Ended":
                    tx_where.pop(key, None)
                if p.get("reservationId") is not None:
                    tx_reserved.add(key)
                    for r in reservations:
                        if r["station"] == st and r["id"] == p.get("reservationId"):
                            r["done"] = True
                token = p.get("idToken")
                for r in reservations:
                    if r["station"] != st or r["done"] or not isinstance(token, dict) or not isinstance(r["token"], dict):
                        continue
                    t = _time(p.get("timestamp"))
                    if (token.get("idToken"), token.get("type")) == (r["token"].get("idToken"), r["token"].get("type")) \
                            and (r["evse"] is None or tx_where.get(key) in (None, r["evse"])) \
                            and (t is None or r["expiry"] is None or t <= r["expiry"]):
                        r["done"] = True
                        candidates.append((r, f, key))
                        break
            elif action == "StartTransaction" and v16:
                starts16[fr[1]] = p
                for r in reservations:
                    t = _time(p.get("timestamp"))
                    if r["station"] == st and not r["done"] and p.get("idTag") == r["token"] \
                            and r["evse"] in (0, p.get("connectorId")) \
                            and (t is None or r["expiry"] is None or t <= r["expiry"]):
                        r["done"] = True
                        if p.get("reservationId") != r["id"]:
                            add("reserve_id_missing", f, action, "reservationId", "is not the reservationId of the "
                                "reservation accepted for this idTag", tag=tag("reserve_id_missing"), confidence=0.8)
                        break
            elif action == "StopTransaction" and v16:
                tx_where = {k: v for k, v in tx_where.items() if k != (st, p.get("transactionId"))}
            continue
        if fr[0] != 3 or fr[1] not in calls or not isinstance(fr[2], dict):
            continue
        action, req = calls[fr[1]]
        answer = fr[2].get("status")
        if action == "StartTransaction" and v16 and fr[2].get("transactionId") is not None:
            tx_where[(st, fr[2]["transactionId"])] = req.get("connectorId")
        elif action == "ReserveNow":
            _reserve_now(f, st, req, answer, v16, reservations, known, add, tag, res)
        elif action == "ChangeAvailability":
            _change_availability(f, st, req, answer, v16, operative_16, tx_where, changes, known, add, tag, res)
    for r, f, key in candidates:
        if key not in tx_reserved:
            add("reserve_id_missing", f, "TransactionEvent", "reservationId", "is missing: the transaction of the "
                "reserved idToken carries no reservationId in the trace", tag=tag("reserve_id_missing"), confidence=0.7)
    for r in reservations:
        if r["expect_reserved"] and not r["done"] and r["later"]:
            add("reserve_status", r["frame"], "ReserveNowResponse", "status", "is Accepted for an Available EVSE, and "
                f"the station sends {r['later']} later message(s) but reports no connector of it as Reserved",
                tag=tag("reserve_status"), confidence=0.5)
        if r["remove"] is not None and not r.get("removed"):
            at, value = r["remove"]
            add("reserve_not_removed", at, "StatusNotification", None, f"reports the reserved EVSE {r['evse']} as "
                f"{value}, and the trace holds no ReservationStatusUpdate Removed for reservation {r['id']}",
                tag=tag(f"reserve_not_removed:{value}"), confidence=0.5)
    for c in changes:
        if not c["done"] and c["later"]:
            add("availability_status", c["frame"], "ChangeAvailability" + ("Conf" if v16 else "Response"), "status",
                f"is Accepted and changes the availability, and the station sends {c['later']} later message(s) but "
                "no StatusNotification" + ("" if v16 else " or NotifyEvent AvailabilityState") + " for it",
                tag=tag("availability_status:" + c["scope"]), confidence=0.5)
    res["reservations_open"] = sum(not r["done"] for r in reservations)
    return res


def _reserve_now(f: dict, st: Any, req: dict, answer: Any, v16: bool, reservations: list[dict], known: Any,
                 add: Any, tag: Any, res: dict) -> None:
    rid = req.get("reservationId") if v16 else req.get("id")
    evse = req.get("connectorId") if v16 else req.get("evseId")
    replaced = any(r["station"] == st and r["id"] == rid and not r["done"] for r in reservations)
    seen = known(st, evse) if evse not in (None, 0) else []
    expect = None
    if seen and not replaced:                         # a reservation with the same id is replaced [H01.FR.02]
        busy = ("Reserved",) if v16 else ("Reserved", "Occupied")
        for want, group in (("Occupied", busy), ("Faulted", ("Faulted",)), ("Unavailable", ("Unavailable",))):
            if all(x in group for x in seen):
                expect = want
    if expect and answer not in (expect, "Rejected"):  # Rejected: reservations may be switched off [H01.FR.01]
        add("reserve_answer", f, "ReserveNow" + ("Conf" if v16 else "Response"), "status", f"is not {expect}: "
            f"the targeted {'connector' if v16 else 'EVSE'} {evse} last reported {'/'.join(sorted(set(seen)))}",
            value=answer, tag=tag(f"reserve_answer:{expect}"))
    if answer != "Accepted":
        return
    res["reservations"] += 1
    for r in reservations:
        if r["station"] == st and r["id"] == rid:
            r["done"] = True
    reservations.append({"station": st, "id": rid, "evse": evse, "frame": f, "done": False, "later": 0,
                         "token": req.get("idTag") if v16 else req.get("idToken"), "remove": None,
                         "expiry": _time(req.get("expiryDate") if v16 else req.get("expiryDateTime")),
                         "expect_reserved": not v16 and evse is not None and bool(seen)
                         and all(x == "Available" for x in seen)})


def _change_availability(f: dict, st: Any, req: dict, answer: Any, v16: bool, operative_16: tuple,
                         tx_where: dict, changes: list[dict], known: Any, add: Any, tag: Any, res: dict) -> None:
    if v16:
        kind, evse, connector = req.get("type"), req.get("connectorId"), None
        evse = None if evse == 0 else evse
    else:
        where = req.get("evse") if isinstance(req.get("evse"), dict) else {}
        kind, evse, connector = req.get("operationalStatus"), where.get("id"), where.get("connectorId")
    scope = "station" if evse is None else "evse"
    seen = known(st, evse, connector)
    response = "ChangeAvailability" + ("Conf" if v16 else "Response")
    operative = (lambda x: x in operative_16) if v16 else (lambda x: x not in INOPERATIVE)
    already = bool(seen) and ((kind == "Inoperative" and all(x == "Unavailable" for x in seen))
                              or (kind == "Operative" and all(operative(x) for x in seen)))
    if already:
        if answer != "Accepted":
            add("availability_answer", f, response, "status", f"is not Accepted although the target is already "
                f"{kind} in the trace", value=answer, tag=tag("availability_answer:" + scope), confidence=0.7)
        return
    busy = [k for k, w in tx_where.items() if k[0] == st and (evse is None or w == evse)]
    if kind == "Inoperative" and busy and answer == "Accepted":
        add("availability_scheduled", f, response, "status", "is Accepted although a transaction is in progress "
            "on the target in the trace (Scheduled is required)", value=answer,
            tag=tag("availability_scheduled:" + scope), confidence=0.7)
        return
    if answer == "Accepted" and seen and not busy:
        res["availability_changes"] += 1
        changes.append({"station": st, "evse": evse, "scope": scope, "frame": f, "done": False, "later": 0})


def _control(frames: list[dict], protocol: str, ck: "Checker", add: Any) -> dict:
    """Reset with a transaction, trigger message and deauthorisation rules (see the module docstring)."""
    v16 = protocol == "ocpp-1.6"

    def tag(key: str) -> str | None:
        if v16:
            return CONTROL_16.get(key.split(":", 1)[0])
        return f"[{STATION_DOCS[protocol]} {CONTROL_SECTIONS[key]}]"
    calls: dict[str, tuple[str, dict, dict]] = {}
    active: dict[tuple[Any, Any], Any] = {}          # (station, transactionId) -> evse (1.6: connector) or None
    resets: list[dict] = []                          # accepted resets waiting for the end of their transactions
    open_triggers: dict[str, dict] = {}              # TriggerMessage id -> trigger, until its response
    triggers: list[dict] = []                        # accepted triggers waiting for the requested message
    boot_status: dict[Any, Any] = {}
    deauth: dict[tuple[Any, Any], dict] = {}         # transaction -> frame of the response with a refused idToken
    res = {"resets": 0, "triggers": 0, "deauthorised": 0}
    for f in frames:
        fr, st = f["frame"], f.get("station")
        if not (isinstance(fr, list) and len(fr) >= 3 and isinstance(fr[1], str)):
            continue
        if fr[0] == 2 and len(fr) == 4 and isinstance(fr[2], str) and isinstance(fr[3], dict):
            action, p = fr[2], fr[3]
            calls[fr[1]] = (action, p, f)
            if action == "TriggerMessage":
                open_triggers[fr[1]] = {"station": st, "message": TRIGGERED.get(p.get("requestedMessage"),
                                                                                p.get("requestedMessage"))}
                continue
            if _sender(f, action, ck) != "station":
                continue
            for t in open_triggers.values():
                if t["station"] == st and t["message"] == action and "trigger_order" not in t:
                    t["trigger_order"] = True
                    add("trigger_order", f, action, None, "is sent before the response to the TriggerMessage that "
                        "requested it", tag=tag("trigger_order"), confidence=0.5)
            for t in triggers:
                if t["station"] == st and not t["done"]:
                    t["done"] = t["message"] == action
                    t["later"] += not t["done"]
            if action == "TransactionEvent" and not v16:
                info = p.get("transactionInfo") if isinstance(p.get("transactionInfo"), dict) else {}
                key = (st, info.get("transactionId"))
                where = p["evse"].get("id") if isinstance(p.get("evse"), dict) else None
                active[key] = where if where is not None else active.get(key)
                if p.get("eventType") == "Ended":
                    active.pop(key, None)
                    _control_ended(f, p, info, key, resets, deauth, add, tag)
            elif action == "StopTransaction" and v16:
                key = (st, p.get("transactionId"))
                active.pop(key, None)
                for r in resets:
                    r["open"].discard(key)
            elif action == "BootNotification" and v16:
                for r in resets:
                    if r["station"] == st and r["open"]:
                        add("reset_tx_end", f, action, None, "is sent after an accepted soft Reset before a "
                            f"StopTransaction.req for {len(r['open'])} ongoing transaction(s)",
                            tag=tag("reset_tx_end"), confidence=0.7)
                        r["open"] = set()
            continue
        if fr[0] not in (3, 4) or fr[1] not in calls:
            continue
        action, req, cf = calls[fr[1]]
        served = action == "TriggerMessage" and "trigger_order" in open_triggers.pop(fr[1], {})
        if fr[0] != 3 or not isinstance(fr[2], dict):
            continue
        answer = fr[2].get("status")
        if action == "BootNotification":
            boot_status[st] = answer
        elif action == "StartTransaction" and v16 and fr[2].get("transactionId") is not None:
            active[(st, fr[2]["transactionId"])] = req.get("connectorId")
        elif action == "TransactionEvent" and not v16:
            status = (fr[2].get("idTokenInfo") or {}).get("status") if isinstance(fr[2].get("idTokenInfo"), dict) else None
            info = req.get("transactionInfo") if isinstance(req.get("transactionInfo"), dict) else {}
            key = (cf.get("station"), info.get("transactionId"))
            if status not in (None, "Accepted") and key in active:
                res["deauthorised"] += 1
                deauth.setdefault(key, f)
        elif action == "Reset":
            _control_reset(f, st, req, answer, v16, active, resets, add, tag, res)
        elif action == "TriggerMessage":
            message = TRIGGERED.get(req.get("requestedMessage"), req.get("requestedMessage"))
            if message == "BootNotification" and not v16 and boot_status.get(st) == "Accepted" \
                    and answer != "Rejected":
                add("trigger_boot", f, "TriggerMessageResponse", "status", "is not Rejected for a BootNotification "
                    "although the last BootNotification of the station was Accepted", value=answer,
                    tag=tag("trigger_boot"))
            elif answer == "Accepted" and not v16 and not served and message in ck.messages \
                    and (message != "TransactionEvent" or any(k[0] == st for k in active)):
                res["triggers"] += 1
                triggers.append({"station": st, "message": message, "frame": f, "done": False, "later": 0})
    for t in triggers:
        if not t["done"] and t["later"]:
            add("trigger_missing", t["frame"], "TriggerMessageResponse", "status", f"is Accepted, and the station "
                f"sends {t['later']} later message(s) but no {t['message']}", tag=tag("trigger_missing"),
                confidence=0.5)
    return res


def _control_reset(f: dict, st: Any, req: dict, answer: Any, v16: bool, active: dict, resets: list[dict],
                   add: Any, tag: Any, res: dict) -> None:
    kind, evse = req.get("type"), req.get("evseId")
    targets = {k for k, w in active.items() if k[0] == st and (evse is None or w == evse)}
    if v16:
        if kind == "Soft" and answer == "Accepted" and targets:
            res["resets"] += 1
            resets.append({"station": st, "open": set(targets)})
        return
    if not targets:
        return
    if kind == "OnIdle" and answer == "Accepted":
        add("reset_answer", f, "ResetResponse", "status", "is Accepted for an OnIdle reset while a transaction is "
            "in progress in the trace (Scheduled is required)", value=answer, tag=tag("reset_answer:OnIdle"),
            confidence=0.8)
    elif kind == "Immediate" and answer == "Scheduled":
        add("reset_answer", f, "ResetResponse", "status", "is Scheduled for an Immediate reset while a transaction "
            "is in progress (Accepted, or Rejected when the station cannot reset now)", value=answer,
            tag=tag("reset_answer:Immediate"), confidence=0.8)
    elif kind == "Immediate" and answer == "Accepted":
        res["resets"] += 1
        resets.append({"station": st, "open": set(targets), "scope": "station" if evse is None else "evse"})


def _control_ended(f: dict, p: dict, info: dict, key: tuple, resets: list[dict], deauth: dict, add: Any,
                   tag: Any) -> None:
    for r in resets:
        if key in r["open"]:
            r["open"].discard(key)
            if p.get("triggerReason") != "ResetCommand" or info.get("stoppedReason") != "ImmediateReset":
                add("reset_tx_end", f, "TransactionEvent", "triggerReason", "ends a transaction after an accepted "
                    "Immediate reset without triggerReason ResetCommand and stoppedReason ImmediateReset",
                    value=p.get("triggerReason"), tag=tag("reset_tx_end:" + r["scope"]), confidence=0.8)
    if key in deauth and (p.get("triggerReason") == "Deauthorized") != (info.get("stoppedReason") == "DeAuthorized"):
        add("deauth_stop", f, "TransactionEvent", "transactionInfo.stoppedReason", "ends a transaction whose idToken "
            "the CSMS did not accept with only one of triggerReason Deauthorized and stoppedReason DeAuthorized",
            value=info.get("stoppedReason"), tag=tag("deauth_stop"), confidence=0.7)


def _cv_key(e: dict) -> tuple:
    """Component and variable of a GetVariableData, SetVariableData or result element (with instance and EVSE)."""
    c = e.get("component") if isinstance(e.get("component"), dict) else {}
    v = e.get("variable") if isinstance(e.get("variable"), dict) else {}
    evse = c.get("evse") if isinstance(c.get("evse"), dict) else {}
    return (c.get("name"), c.get("instance"), evse.get("id"), evse.get("connectorId"), v.get("name"), v.get("instance"))


def _device(frames: list[dict], protocol: str, add: Any) -> dict:
    """Device model, firmware status and configuration rules (see the module docstring)."""
    v16 = protocol == "ocpp-1.6"

    def tag(key: str) -> str:
        if v16:
            return DEVICE_16[key]
        return f"[{STATION_DOCS[protocol]} {DEVICE_SECTIONS[key]}]"
    calls: dict[str, tuple[str, dict]] = {}
    report_ids: set = set()                          # requestId of every GetBaseReport and GetReport of the trace
    not_supported: set = set()
    waiting_reports: set = set()                     # accepted GetBaseReport requestIds without a NotifyReport yet
    last_firmware: dict[Any, Any] = {}
    firmware_triggers: dict[Any, Any] = {}           # station -> the status the triggered notification must carry
    readonly: dict[tuple[Any, Any], bool] = {}
    unknown_keys: set = set()
    res = {"variable_exchanges": 0, "reports": 0, "configuration_exchanges": 0}
    for f in frames:
        fr, st = f["frame"], f.get("station")
        if not (isinstance(fr, list) and len(fr) >= 3 and isinstance(fr[1], str)):
            continue
        if fr[0] == 2 and len(fr) == 4 and isinstance(fr[2], str) and isinstance(fr[3], dict):
            action, p = fr[2], fr[3]
            calls[fr[1]] = (action, p)
            if v16:
                continue
            if action in ("GetBaseReport", "GetReport"):
                report_ids.add((st, p.get("requestId")))
            elif action == "NotifyReport":
                rid = (st, p.get("requestId"))
                if rid in not_supported:
                    add("report_not_supported", f, action, "requestId", "is sent for a GetBaseReport the station "
                        "answered NotSupported", tag=tag("report_not_supported"))
                elif rid not in report_ids and any(w[0] == st for w in waiting_reports):
                    add("report_request_id", f, action, "requestId", "matches no GetBaseReport or GetReport of the "
                        "trace while an accepted GetBaseReport has no NotifyReport yet", tag=tag("report_request_id"),
                        confidence=0.7)
                waiting_reports.discard(rid)
            elif action == "FirmwareStatusNotification":
                status = p.get("status")
                if status != "Idle" and p.get("requestId") is None:
                    add("firmware_request_id", f, action, "requestId", f"is missing with status {status}",
                        tag=tag("firmware_request_id"))
                if st in firmware_triggers:
                    want, key = firmware_triggers.pop(st)
                    if status != want:
                        add("firmware_trigger", f, action, "status", f"is not {want} in the notification sent after "
                            "a TriggerMessage for FirmwareStatusNotification", value=status, tag=tag(key),
                            confidence=0.7 if want == "Idle" else 0.5)
                last_firmware[st] = status
            elif action == "TriggerMessage" and p.get("requestedMessage") == "FirmwareStatusNotification" \
                    and st in last_firmware:
                last = last_firmware[st]
                firmware_triggers[st] = ("Idle", "firmware_trigger:Installed") if last == "Installed" else \
                    (last, "firmware_trigger:other")
            continue
        if fr[0] not in (3, 4) or fr[1] not in calls:
            continue
        action, req = calls[fr[1]]
        if fr[0] == 4:
            if action == "TriggerMessage" and req.get("requestedMessage") == "FirmwareStatusNotification":
                firmware_triggers.pop(st, None)
            continue
        answer = fr[2] if isinstance(fr[2], dict) else {}
        if action == "TriggerMessage" and answer.get("status") != "Accepted":
            if req.get("requestedMessage") == "FirmwareStatusNotification":
                firmware_triggers.pop(st, None)
        elif action in VARIABLE_LISTS and not v16:
            res["variable_exchanges"] += 1
            _variables(f, action, req, answer, add, tag)
        elif action == "GetBaseReport" and not v16:
            res["reports"] += 1
            if answer.get("status") == "NotSupported":
                not_supported.add((st, req.get("requestId")))
            elif answer.get("status") == "Accepted":
                waiting_reports.add((st, req.get("requestId")))
        elif action == "GetConfiguration" and v16:
            res["configuration_exchanges"] += 1
            _configuration(f, st, req, answer, readonly, unknown_keys, add, tag)
        elif action == "ChangeConfiguration" and v16:
            res["configuration_exchanges"] += 1
            key, status = (st, req.get("key")), answer.get("status")
            if key in unknown_keys and status != "NotSupported":
                add("config_answer", f, "ChangeConfigurationConf", "status", "is not NotSupported for a key the "
                    "station listed as unknown in GetConfiguration.conf", value=status, tag=tag("config_answer"),
                    confidence=0.7)
            elif readonly.get(key) is True and status in ("Accepted", "RebootRequired"):
                add("config_answer", f, "ChangeConfigurationConf", "status", "accepts a change of a key the station "
                    "reported as readonly in GetConfiguration.conf (Rejected is required)", value=status,
                    tag=tag("config_answer"), confidence=0.7)
    return res


def _variables(f: dict, action: str, req: dict, answer: dict, add: Any, tag: Any) -> None:
    asked_name, result_name = VARIABLE_LISTS[action]
    asked = [e for e in req.get(asked_name) or [] if isinstance(e, dict)]
    results = [e for e in answer.get(result_name) or [] if isinstance(e, dict)]
    response = action + "Response"
    if len(asked) != len(results):
        add("variables_count", f, response, result_name, f"has {len(results)} element(s) for {len(asked)} requested",
            tag=tag("variables_count:" + action))
    for i, r in enumerate(results):
        same = [e for e in asked if _cv_key(e) == _cv_key(r)]
        where = f"{result_name}.{i}"
        if not same:
            add("variables_match", f, response, where, "names a component and variable the request does not hold",
                tag=tag("variables_match:" + action))
            continue
        kinds = {e.get("attributeType") or "Actual" for e in same}      # absent means Actual [Datatypes §2.25]
        if (r.get("attributeType") or "Actual") not in kinds:
            key = "variables_type:" if any(e.get("attributeType") for e in same) else "variables_actual:"
            add("variables_match", f, response, where + ".attributeType", "is not the attributeType of the request",
                value=r.get("attributeType"), tag=tag(key + action))
        status = r.get("attributeStatus")
        if action == "GetVariables" and status in ("UnknownComponent", "UnknownVariable",
                                                   "NotSupportedAttributeType") and "attributeValue" in r:
            add("variables_value", f, response, where + ".attributeValue", f"is present with attributeStatus "
                f"{status} (it SHALL be omitted)", tag=tag("variables_value:" + status))


def _configuration(f: dict, st: Any, req: dict, answer: dict, readonly: dict, unknown_keys: set, add: Any,
                   tag: Any) -> None:
    pairs = [e for e in answer.get("configurationKey") or [] if isinstance(e, dict)]
    unknown = [k for k in answer.get("unknownKey") or [] if isinstance(k, str)]
    for e in pairs:
        readonly[(st, e.get("key"))] = e.get("readonly")
    unknown_keys.update((st, k) for k in unknown)
    asked = {k for k in req.get("key") or [] if isinstance(k, str)}
    if not asked:
        return                                         # all settings are returned
    given = {e.get("key") for e in pairs} | set(unknown)
    if given - asked:
        add("config_keys", f, "GetConfigurationConf", "configurationKey", f"returns {len(given - asked)} key(s) the "
            "request did not ask for", tag=tag("config_keys"), confidence=0.8)
    if asked - given:
        add("config_keys", f, "GetConfigurationConf", "unknownKey", f"leaves {len(asked - given)} requested key(s) "
            "out of both configurationKey and unknownKey (the station MAY limit the number of keys)",
            tag=tag("config_keys"), confidence=0.5)


def _availability_event(p: Any) -> bool:
    """A NotifyEvent with the variable AvailabilityState [21-P2 B01.FR.05]."""
    data = p.get("eventData") if isinstance(p, dict) else None
    return isinstance(data, list) and any(isinstance(e, dict) and isinstance(e.get("variable"), dict)
                                          and e["variable"].get("name") == "AvailabilityState" for e in data)


def _order_16(events: list[tuple[dict, str, dict]], add: Any) -> dict:
    """tx16_order: transaction-related messages in chronological order (see the module docstring)."""
    latest: dict[Any, float] = {}
    seen: set[str] = set()
    checked = late = 0
    for f, action, p in events:
        body = _sha([f.get("station"), action, p])
        if body in seen:
            continue                                   # an identical resend keeps its place in the queue
        seen.add(body)
        if action == "MeterValues":
            stamps = [_time(mv.get("timestamp")) for mv in p.get("meterValue") or [] if isinstance(mv, dict)]
            stamps = [t for t in stamps if t is not None]
            t = max(stamps) if stamps else None
        else:
            t = _time(p.get("timestamp"))
        if t is None:
            continue
        checked += 1
        before = latest.get(f.get("station"))
        if before is not None and t + RETRY_TOLERANCE < before:
            late += 1
            add("tx16_order", f, action, "timestamp", f"is sent after a transaction-related message timestamped "
                f"{before - t:.0f} s later: not in chronological order", tag=TX_TAGS["tx16_order"], confidence=0.7)
        latest[f.get("station")] = max(t, before if before is not None else t)
    return {"checked": checked, "out_of_order": late}


def audit_trace(trace: list, protocol: str, process: str | None = None, trace_name: str = "trace",
                root: Path = ROOT, model: dict | None = None, use_schemas: bool = True,
                retry: dict | None = None, clock: dict | None = None, meter: dict | None = None) -> dict:
    """Findings (findings.Finding) for one trace, with counts and the sequence result; writes nothing."""
    if not isinstance(trace, list):
        return {"error": "the trace must be a list of frames"}
    if len(trace) > MAX_FRAMES:
        return {"error": f"at most {MAX_FRAMES} frames"}
    try:
        ck = Checker(protocol, root, model)
    except ValueError as exc:
        return {"error": str(exc)}
    if process and process not in ck.model["processes"]:
        return {"error": f"unknown process {process!r}"}
    schemas, validator_for = _schemas(root, protocol) if use_schemas else ({}, None)
    import sys
    if str(root / "tools") not in sys.path:
        sys.path.insert(0, str(root / "tools"))
    frames = _normalise(trace)
    conn_events = _connection_events(trace)
    boot_ids: set[str] = set()
    boots: list[tuple[dict, dict]] = []
    station_calls: list[tuple[dict, str, Any]] = []
    out: list[fm.Finding] = []
    calls: dict[str, dict] = {}
    answered: set[str] = set()
    names: list[str] = []

    tx_events: list[tuple[dict, dict]] = []
    tx16: list[tuple[str, dict, Any]] = []          # ("start", frame, transactionId) / ("stop", frame, transactionId)
    tx16_related: list[tuple[dict, str, dict]] = []  # transaction-related calls of OCPP 1.6 [16 §3.7]
    outcome: dict[str, tuple[str, dict]] = {}       # message id -> ("result" | "error", response frame)

    def add(rule, f, message, path, what, value=None, kind=None, confidence=0.9, tag=None):
        if rule == "schema":
            tag = f"[{SCHEMA_DOCS[protocol]} {path.split('|', 1)[0]}.json]"
            path = path.split("|", 1)[1]
        elif not tag:
            tag = ck.tag_of(message) if message and rule in ("required", "type", "direction") else None
        # a rule never confirms a violation by itself: the base may be wrong and the trace incomplete
        classification = kind or "potential_issue"
        evidence = [fm.Evidence("log", {"trace": trace_name, "rule": rule, "message": message, "path": path,
                                        "station": f.get("station")},
                                {"frame": f["index"], "message_id": f.get("id")}, "supports", _sha(f["frame"]))]
        if tag:
            evidence.insert(0, fm.Evidence("standard", {"tag": tag, "message": f"{protocol}/{message}", "rule": rule},
                                           {"section": tag.strip("[]").split(" ", 1)[1]}))
        text = f"{message or 'frame'} {path or ''} {what}".replace("  ", " ").strip()
        if value is not None:
            text += f" ({value!r})"
        out.append(fm.Finding(
            finding_key=f"{rule}:{trace_name}:{f['index']}:{path or message or ''}"[:200],
            classification=classification, severity="informational", confidence=confidence,
            evidence_level="observed", title=f"{rule}: {text}"[:200],
            description=(f"Frame {f['index']} of {trace_name}: {text}. Rule {rule} of evplatform/audit/rules.py "
                         f"against the {protocol} definitions of the knowledge base."),
            evidence=evidence))

    for f in frames:
        fr = f["frame"]
        if not (isinstance(fr, list) and len(fr) >= 3 and fr[0] in (2, 3, 4) and isinstance(fr[1], str)):
            add("frame", f, None, None, "is not an OCPP-J CALL, CALLRESULT or CALLERROR", kind="potential_issue")
            continue
        f["id"] = fr[1]
        if fr[0] == 2:
            if len(fr) != 4 or not isinstance(fr[2], str):
                add("frame", f, None, None, "is not a CALL [2, id, action, payload]", kind="potential_issue")
                continue
            action, payload = fr[2], fr[3]
            calls[fr[1]] = {"action": action, "frame": f}
            if action == "TransactionEvent" and isinstance(payload, dict):
                tx_events.append((f, payload))
            if action == "BootNotification":
                boot_ids.add(fr[1])
            if f.get("direction") != "to_station" and (ck.messages.get(action) or {}).get("sender") == "evse":
                station_calls.append((f, action, payload))
            if action == "StopTransaction" and isinstance(payload, dict):
                tx16.append(("stop", f, payload.get("transactionId")))
            if protocol == "ocpp-1.6" and action in TX16_MESSAGES and isinstance(payload, dict) \
                    and (action != "MeterValues" or payload.get("transactionId") is not None):
                tx16_related.append((f, action, payload))
            names.append(f"{protocol}/{action}")
            m = ck.messages.get(action)
            if m is None:
                add("unknown_action", f, action, None, f"is not a {protocol} message in the base", kind="potential_issue",
                    confidence=0.5)
                continue
            message = action
        else:
            call = calls.get(fr[1])
            if call is None:
                add("orphan_response", f, None, None, "answers no CALL of the trace", kind="potential_issue",
                    confidence=0.5)
                continue
            answered.add(fr[1])
            outcome.setdefault(fr[1], ("result" if fr[0] == 3 else "error", f))
            if fr[0] == 3 and fr[1] in boot_ids:
                boots.append((f, fr[2]))
            if fr[0] == 3 and call["action"] == "StartTransaction" and isinstance(fr[2], dict):
                tx16.append(("start", f, fr[2].get("transactionId")))
            if fr[0] == 4:
                continue
            message = ck.response_of(call["action"])
            if message is None or message not in ck.messages:
                continue
            names.append(f"{protocol}/{message}")
            payload, m = fr[2], ck.messages[message]
        if f.get("direction") in DIRECTIONS and m.get("sender"):
            sender, _ = DIRECTIONS[f["direction"]]
            if m["sender"] != sender:
                add("direction", f, message, None, f"is sent by the {sender}; the base says the {m['sender']} sends it")
        import schema_check
        title = schema_check.schema_title(message, "request" if fr[0] == 2 else "response")
        if title in schemas:
            sch = schemas[title]
            for err in sorted(validator_for(sch)(sch).iter_errors(payload), key=lambda e: list(e.absolute_path)):
                where = ".".join(str(x) for x in err.absolute_path)
                missing = re.match(r"'([^']+)' is a required property", err.message) if err.validator == "required" else None
                if missing:
                    where = f"{where}.{missing.group(1)}" if where else missing.group(1)
                add("schema", f, message, f"{title}|{where}", f"breaks the official schema ({err.validator})")
            continue
        problems: list = []
        ck.check_payload(m.get("fields"), payload, "", m.get("statuses"), problems)
        for rule, path, what, value in problems:
            add(rule, f, message, path, what, value)

    for mid, call in calls.items():
        if mid not in answered and call["action"] in ck.messages:
            add("unanswered", call["frame"], call["action"], None, "has no response in the trace", kind="potential_issue",
                confidence=0.5)

    transactions = _transactions(tx_events, add, TX_PROTOCOLS[protocol]) if protocol in TX_PROTOCOLS else None
    if protocol == "ocpp-1.6":
        transactions = _transactions_16(tx16, add)
        order16 = _order_16(tx16_related, add)
        retries = _retries([(f, p) for f, _, p in tx16_related], outcome, add, TX_TAGS, retry or {}, RETRY_16)
    else:
        retries = _retries(tx_events, outcome, add, RETRY_TAGS[protocol], retry or {})
    if protocol != "ocpp-1.6":
        order16 = {"checked": False, "reason": "the chronological order rule [16 §3.7] is the OCPP 1.6 rule"}
    boot = _boot(frames, outcome, ck, add, BOOT_TAGS[protocol])
    remote = _remote(frames, protocol, ck, add, REMOTE_TAGS[protocol])
    station_state = _station_state(frames, protocol, ck, add)
    control = _control(frames, protocol, ck, add)
    device = _device(frames, protocol, add)
    if protocol in STATE_TAGS:
        offline = _offline(tx_events, frames, conn_events, add, STATE_TAGS[protocol])
        clock_res = _clock(boots, station_calls, add, STATE_TAGS[protocol], clock or {})
    else:
        offline = clock_res = {"checked": False, "reason": f"applies to OCPP 2.0.1 and 2.1, not {protocol}"}
    meter_res = (_meter(tx_events, conn_events, add, METER_TAGS[protocol], meter or {}) if protocol in METER_TAGS
                 else {"checked": False, "reason": f"applies to OCPP 2.0.1 and 2.1, not {protocol}"})
    register = _register(_register_points_16(tx16_related, outcome) if protocol == "ocpp-1.6"
                         else _register_points_20(tx_events), add, REGISTER_TAGS[protocol])

    seq = None
    if process:
        seq = sequence_match(ck.model, process, names)
        if not seq["matches"]:
            first = frames[0] if frames else {"index": 0, "frame": [], "station": None}
            dev = min((v["deviation"] for v in seq["variants"]), key=lambda d: -d["at"], default=None)
            add("sequence", first, None, process, "the order of messages matches no variant of the reference process"
                + (f"; furthest variant stops at message {dev['at']} ({dev['message']}: {dev['reason']})" if dev else ""),
                kind="potential_issue", confidence=0.5)
    counts: dict[str, int] = {}
    for x in out:
        rule = x.finding_key.split(":", 1)[0]
        counts[rule] = counts.get(rule, 0) + 1
    return {"protocol": protocol, "trace": trace_name, "frames": len(frames), "findings": out, "by_rule": counts,
            "sequence": seq, "transactions": transactions, "retries": retries, "offline": offline,
            "clock": clock_res, "meter": meter_res, "register": register, "boot": boot, "remote": remote, "station_state": station_state, "control": control, "device": device, "order": order16, "unchecked_types": sorted(ck.unchecked_types),
            "official_schemas": f"used ({SCHEMA_DOCS[protocol]})" if schemas else
            "not used: no local copy of the official schemas or no jsonschema package; definitions of the base only",
            "assumptions": ASSUMPTIONS}


def as_dict(result: dict) -> dict:
    """The result with findings as plain dicts (for JSON and the MCP tool)."""
    if "error" in result:
        return result
    r = dict(result)
    r["findings"] = [{"key": f.finding_key, "classification": f.classification, "severity": f.severity,
                      "confidence": f.confidence, "title": f.title,
                      "evidence": [{"type": e.evidence_type, "source_ref": e.source_ref, "locator": e.locator,
                                    "excerpt_hash": e.excerpt_hash} for e in f.evidence]} for f in result["findings"]]
    return r


def record(conn: Any, result: dict, process: str | None = None) -> dict:
    """Writes the findings of `audit_trace` as one audit run of type `message_trace`, ending in `awaiting_review`."""
    import uuid

    from psycopg.types.json import Jsonb

    if "error" in result:
        return result
    run_id = uuid.uuid4()
    with conn.transaction():
        conn.execute("INSERT INTO audit.audit_runs (id, audit_type, scope, status, started_at) "
                     "VALUES (%s, 'message_trace', %s, 'running', now())",
                     (run_id, Jsonb({"protocol": result["protocol"], "trace": result["trace"], "process": process,
                                     "frames": result["frames"], "official_schemas": result["official_schemas"]})))
        for f in result["findings"]:
            fm.record(conn, run_id, f)
        conn.execute("UPDATE audit.audit_runs SET status = 'awaiting_review', completed_at = now() WHERE id = %s",
                     (run_id,))
    return {"audit_run_id": str(run_id), "findings": len(result["findings"]), "by_rule": result["by_rule"]}


def main(argv: list[str] | None = None) -> int:
    import argparse
    import os
    import sys

    ap = argparse.ArgumentParser(description="Deterministic audit rules for an OCPP-J trace (F8-02).")
    ap.add_argument("trace", type=Path, help="JSON file: a list of frames or of {frame, direction, station}")
    ap.add_argument("--protocol", required=True, choices=PROTOCOLS)
    ap.add_argument("--process")
    ap.add_argument("--retry-attempts", type=int, help="MessageAttemptsTransactionEvent of the station (E13 rules)")
    ap.add_argument("--retry-interval", type=float, help="MessageAttemptIntervalTransactionEvent in seconds")
    ap.add_argument("--message-timeout", type=float, help="MessageTimeout in seconds (a resend without a response)")
    ap.add_argument("--time-source", help="TimeSource of the station, comma separated (clock rule B01.FR.06)")
    ap.add_argument("--clock-tolerance", type=float, help="seconds of clock difference allowed (clock rule)")
    ap.add_argument("--meter-interval", type=float, help="SampledDataTxUpdatedInterval in seconds (meter rules)")
    ap.add_argument("--ended-measurands", help="SampledDataTxEndedMeasurands, comma separated (meter rules)")
    ap.add_argument("--meter-tolerance", type=float, help="seconds allowed around the interval (default 1)")
    ap.add_argument("--record", action="store_true", help="write an audit run to EV_DB_URL")
    ap.add_argument("--db", default=os.environ.get("EV_DB_URL"))
    a = ap.parse_args(argv)
    retry = {"attempts": a.retry_attempts, "interval": a.retry_interval, "message_timeout": a.message_timeout}
    result = audit_trace(json.loads(a.trace.read_text(encoding="utf-8")), a.protocol, a.process, a.trace.name,
                         retry=retry, clock={"time_source": a.time_source.split(",") if a.time_source else None,
                                             "tolerance": a.clock_tolerance},
                         meter={"updated_interval": a.meter_interval, "tolerance": a.meter_tolerance,
                                "ended_measurands": a.ended_measurands.split(",") if a.ended_measurands else None})
    if a.record and "error" not in result:
        if not a.db:
            sys.stderr.write("EV_DB_URL is not set\n")
            return 2
        import psycopg
        with psycopg.connect(a.db, autocommit=True) as conn:
            print(json.dumps(record(conn, result, a.process), ensure_ascii=False, indent=2))
        return 0
    print(json.dumps(as_dict(result), ensure_ascii=False, indent=2, default=str))
    return 1 if "error" in result else 0


if __name__ == "__main__":
    raise SystemExit(main())
