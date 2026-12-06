#!/usr/bin/env python3
"""OCPP 1.6J charge point simulator for testing a Central System (CSMS). Standard library only (+ ocpp_ws.py here).

  python3 charge_sim.py <ws[s]://endpoint> --id CP001 [--scenario boot|heartbeat|charge|remote|offline|lost-start]
      [--connectors 1] [--id-tag SIMTAG01] [--meter-samples 3] [--meter-interval 60] [--energy-step-wh 500]
      [--heartbeats 2] [--boot-attempts 3] [--remote-wait 120] [--offline-at before-start|during-charging]
      [--authorize-remote] [--timeout 30] [--max-wait S] [--connect-retries 0]
      [--auth-key-env VAR [--auth-key-hex]] [--cafile ca.pem] [--log frames.jsonl] [--json] [--quiet]

Network: only the given endpoint. The connection URL is <endpoint>/<percent-encoded id> [J16 §3.1.1], subprotocol
ocpp1.6 [J16 §3.1.2]. Every frame is printed (">>" sent, "<<" received) and, with --log, written as JSON Lines
{"ts", "cp", "dir": "cp>csms"|"csms>cp", "frame"}: the input format of
skills/ev-evse-diagnostics-expert/scripts/ocpp_log_analyze.py.

Scenarios (all start with BootNotification; after Accepted: StatusNotification for connector 0 and every connector
[16E §3.22]):
  boot        BootNotification only; Pending: no own requests, answers CSMS requests, new BootNotification after
              `interval`; Rejected: silent until `interval` expires, no answers to CSMS requests [16 §4.2]
  heartbeat   boot + --heartbeats Heartbeat.req spaced by the interval from BootNotification.conf [16 §4.2] [16 §4.6]
  charge      local session: Preparing → Authorize → StartTransaction → Charging → MeterValues → StopTransaction
              → Finishing → Available; transitions from the table [16 §4.9] (B6 [16E §3.20]); Charging is reported
              only after StartTransaction.conf (order of [16 §3.4])
  remote      waits for RemoteStartTransaction [16 §5.11], charges, waits for RemoteStopTransaction [16 §5.12]
  offline     the transaction messages are queued while offline and delivered in order after reconnecting, without a new
              BootNotification [16 §3.7] [J16 §5.4]; only the current status is reported afterwards [16 §4.9]
  lost-start  StartTransaction.req never delivered: MeterValues and StopTransaction carry transactionId = -1 and the
              Central System SHALL answer as if the id were valid [16E §3.18] [16E §3.54]

Checks of the Central System (deviations): CALLRESULT/CALLERROR framing and error codes [J16 §4.2.3], required fields
and enumerations of the responses [16 §6.2] [16 §6.4] [16 §6.30] [16 §6.46] [16 §6.50] [16 §7.2] [16 §7.38],
interval as integer [J16E §2.4], no extra fields [J16E §3.2], ISO 8601 times [16E §3.10], response within --timeout,
CALLERROR to transaction messages [16 §3.7.1] [J16E §3.3], requests while Pending/Rejected [16 §4.2],
TriggerMessage(BootNotification) after Accepted [16E §3.40], RemoteStart/Stop payloads [16 §6.33] [16 §6.35].

Waiting: intervals from the Central System are respected; --max-wait shortens every wait (test runs) and each shortened
wait is reported as a tool note, because waiting less than `interval` breaks [16 §4.2] (SHOULD NOT).

Exit codes: 0 scenario completed, no deviations; 1 deviations of the Central System found; 2 usage error;
3 connection or handshake failure (TCP/TLS, HTTP 401/404, no subprotocol agreed [J16 §3.2]); 4 scenario not
completed without deviations (e.g. never Accepted, idTag not accepted, no RemoteStartTransaction in time).
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import os
import sys
import time
from pathlib import Path

_spec = importlib.util.spec_from_file_location("ocpp_ws", Path(__file__).with_name("ocpp_ws.py"))
ocpp_ws = importlib.util.module_from_spec(_spec)
sys.modules.setdefault("ocpp_ws", ocpp_ws)
_spec.loader.exec_module(ocpp_ws)

SCENARIOS = ("boot", "heartbeat", "charge", "remote", "offline", "lost-start")

# ---- status model [16 §4.9] ----------------------------------------------------------------------------------------
STATUSES = ("Available", "Preparing", "Charging", "SuspendedEV", "SuspendedEVSE", "Finishing", "Reserved",
            "Unavailable", "Faulted")
_LETTER = {s: "ABCDEFGHI"[i] for i, s in enumerate(STATUSES)}
_NUMBER = {s: i + 1 for i, s in enumerate(STATUSES)}
# rows of the transition table [16 §4.9]; B6 also in [16E §3.20]
TRANSITIONS = {
    "Available": {"Preparing", "Charging", "SuspendedEV", "SuspendedEVSE", "Reserved", "Unavailable", "Faulted"},
    "Preparing": {"Available", "Charging", "SuspendedEV", "SuspendedEVSE", "Finishing", "Faulted"},
    "Charging": {"Available", "SuspendedEV", "SuspendedEVSE", "Finishing", "Unavailable", "Faulted"},
    "SuspendedEV": {"Available", "Charging", "SuspendedEVSE", "Finishing", "Unavailable", "Faulted"},
    "SuspendedEVSE": {"Available", "Charging", "SuspendedEV", "Finishing", "Unavailable", "Faulted"},
    "Finishing": {"Available", "Preparing", "Unavailable", "Faulted"},
    "Reserved": {"Available", "Preparing", "Unavailable", "Faulted"},
    "Unavailable": {"Available", "Preparing", "Charging", "SuspendedEV", "SuspendedEVSE", "Faulted"},
    "Faulted": set(STATUSES[:8]),  # I1–I8: back to the pre-fault state
}
CONNECTOR0 = {"Available", "Unavailable", "Faulted"}  # connectorId 0 [16 §4.9]


def transition_code(old: str, new: str) -> str:
    return f"{_LETTER[old]}{_NUMBER[new]}"


def transition_allowed(connector: int, old: str | None, new: str) -> bool:
    if new not in STATUSES:
        return False
    if connector == 0:
        return new in CONNECTOR0
    return old is None or old == new or new in TRANSITIONS[old]


# ---- response rules -----------------------------------------------------------------------------------------------
AUTH_STATUS = {"Accepted", "Blocked", "Expired", "Invalid", "ConcurrentTx"}  # [16 §7.2]
REG_STATUS = {"Accepted", "Pending", "Rejected"}  # [16 §7.38]
RESPONSE_FIELDS = {  # allowed fields; required ones marked True
    "BootNotification": ({"status": True, "currentTime": True, "interval": True}, "[16 §6.4]"),
    "Authorize": ({"idTagInfo": True}, "[16 §6.2]"),
    "StartTransaction": ({"idTagInfo": True, "transactionId": True}, "[16 §6.46]"),
    "StopTransaction": ({"idTagInfo": False}, "[16 §6.50]"),
    "Heartbeat": ({"currentTime": True}, "[16 §6.30]"),
    "StatusNotification": ({}, "[16 §6.48]"),
    "MeterValues": ({}, "[16 §6.32]"),
}
# rule saying the Central System SHALL / SHOULD answer the request
ANSWER_RULE = {"BootNotification": "[16 §4.2]", "Authorize": "[16 §4.1]", "StartTransaction": "[16 §4.8]",
               "StopTransaction": "[16 §4.10]", "Heartbeat": "[16 §4.6]", "StatusNotification": "[16 §4.9]",
               "MeterValues": "[16 §4.7]"}
TX_ACTIONS = {"StartTransaction", "StopTransaction", "MeterValues"}  # transaction-related [16 §3.7]
KNOWN_CS_ACTIONS = {"CancelReservation", "ChangeAvailability", "ChangeConfiguration", "ClearCache",
                    "ClearChargingProfile", "DataTransfer", "GetCompositeSchedule", "GetConfiguration",
                    "GetDiagnostics", "GetLocalListVersion", "RemoteStartTransaction", "RemoteStopTransaction",
                    "ReserveNow", "Reset", "SendLocalList", "SetChargingProfile", "TriggerMessage",
                    "UnlockConnector", "UpdateFirmware"}  # Central System → Charge Point [16 §3.3]
MESSAGE_TRIGGER = {"BootNotification", "DiagnosticsStatusNotification", "FirmwareStatusNotification", "Heartbeat",
                   "MeterValues", "StatusNotification"}  # [16 §7.32]
LOST = -1  # transactionId for a never delivered StartTransaction [16E §3.18]


def parse_time(value) -> bool:
    """ISO 8601 with optional fractions and offset [16E §3.10]."""
    if not isinstance(value, str) or "T" not in value:
        return False
    try:
        dt.datetime.fromisoformat(value.replace("Z", "+00:00").replace("z", "+00:00"))
        return True
    except ValueError:
        return False


def is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def check_response(action: str, payload: dict) -> list[tuple[str, str]]:
    """Deviations of a CALLRESULT payload from the 1.6 rules implemented here."""
    out: list[tuple[str, str]] = []
    spec = RESPONSE_FIELDS.get(action)
    if spec is None:
        return out
    fields, tag = spec
    for name, required in fields.items():
        if required and name not in payload:
            out.append((tag, f"{action}.conf: required field {name!r} missing"))
    extra = sorted(set(payload) - set(fields))
    if extra:
        out.append(("[J16E §3.2]", f"{action}.conf: fields not defined for the message: {extra}"))
    if "currentTime" in payload and not parse_time(payload["currentTime"]):
        out.append(("[16E §3.10]", f"{action}.conf: currentTime {payload['currentTime']!r} is not ISO 8601"))
    if action == "BootNotification":
        if "status" in payload and payload["status"] not in REG_STATUS:
            out.append(("[16 §7.38]", f"BootNotification.conf: status {payload['status']!r} not in {sorted(REG_STATUS)}"))
        if "interval" in payload and not is_int(payload["interval"]):
            out.append(("[J16E §2.4]", f"BootNotification.conf: interval {payload['interval']!r} must be an integer"))
    if "idTagInfo" in payload:
        info = payload["idTagInfo"]
        if not isinstance(info, dict):
            out.append(("[16 §7.27]", f"{action}.conf: idTagInfo must be an object"))
        else:
            if info.get("status") not in AUTH_STATUS:
                out.append(("[16 §7.2]", f"{action}.conf: idTagInfo.status {info.get('status')!r} not in "
                                         f"{sorted(AUTH_STATUS)}"))
            if "expiryDate" in info and not parse_time(info["expiryDate"]):
                out.append(("[16E §3.10]", f"{action}.conf: idTagInfo.expiryDate is not ISO 8601"))
            extra = sorted(set(info) - {"status", "expiryDate", "parentIdTag"})
            if extra:
                out.append(("[J16E §3.2]", f"{action}.conf: idTagInfo fields not defined: {extra}"))
    if action == "StartTransaction" and "transactionId" in payload and not is_int(payload["transactionId"]):
        out.append(("[16 §6.46]", f"StartTransaction.conf: transactionId {payload['transactionId']!r} must be an integer"))
    return out


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class ScenarioIncomplete(Exception):
    pass


class Station:
    def __init__(self, args, out=None):
        self.a = args
        self.out = out or sys.stdout
        self.identity = args.id
        self.url = ocpp_ws.connection_url(args.endpoint, args.id)
        self.ocpp: ocpp_ws.OcppJ | None = None
        self.online = False
        self.registration: str | None = None
        self.deviations: list[tuple[str, str]] = []
        self.notes: list[str] = []
        self.status: dict[int, str | None] = {c: None for c in range(args.connectors + 1)}
        self.reported: dict[int, str | None] = dict(self.status)
        self.config = {  # minimal configuration answered to GetConfiguration [16 §9.1]
            "HeartbeatInterval": ["false", "0"], "TransactionMessageAttempts": ["false", "3"],
            "TransactionMessageRetryInterval": ["false", "60"],
            "AuthorizeRemoteTxRequests": ["false", "true" if args.authorize_remote else "false"],
            "StopTransactionOnInvalidId": ["true", "true"], "NumberOfConnectors": ["true", str(args.connectors)],
            "MeterValueSampleInterval": ["false", str(args.meter_interval)],
            "SupportedFeatureProfiles": ["true", "Core,RemoteTrigger"]}
        self.queue: list[dict] = []
        self.tx_ids: dict[int, int | None] = {}  # local ref → transactionId from the Central System (or LOST)
        self.tx_seq = 0
        self.meter_wh = args.meter_start
        self.remote_start: dict | None = None
        self.remote_stop: int | None = None
        self.active_ref: int | None = None  # local ref of the ongoing transaction
        self.start_sample: dict | None = None
        self.deferred: list = []
        self._in_deferred = False
        self.boot_requested = False
        self.log_file = open(args.log, "a", encoding="utf-8") if args.log else None

    # ---- output
    def say(self, text: str) -> None:
        if not self.a.quiet:
            print(text, file=self.out, flush=True)

    def note(self, text: str) -> None:
        self.notes.append(text)
        self.say(f"   note: {text}")

    def dev(self, tag: str, text: str) -> None:
        self.deviations.append((tag, text))
        self.say(f"!! deviation {tag}: {text}")

    def frame_log(self, direction: str, text: str) -> None:
        ts = now_iso()
        self.say(f"{ts} {'>>' if direction == 'out' else '<<'} {text}")
        if self.log_file:
            try:
                frame = json.loads(text)
            except ValueError:
                frame = text
            self.log_file.write(json.dumps({"ts": ts, "cp": self.identity,
                                            "dir": "cp>csms" if direction == "out" else "csms>cp",
                                            "frame": frame}, ensure_ascii=False) + "\n")
            self.log_file.flush()

    # ---- connection
    def connect(self) -> None:
        auth = None
        if self.a.auth_key_env:
            raw = os.environ.get(self.a.auth_key_env)
            if raw is None:
                raise SystemExit(f"environment variable {self.a.auth_key_env} is not set")
            password = bytes.fromhex(raw) if self.a.auth_key_hex else raw.encode("utf-8")
            auth = (self.identity, password)
            if self.url.startswith("ws://"):
                self.note("Basic auth over ws:// (security profile 1) only for trusted networks [SWP4 A00.FR.201]")
        ctx = ocpp_ws.client_ssl_context(self.a.cafile) if self.url.startswith("wss://") else None
        delay = 1.0
        for attempt in range(self.a.connect_retries + 1):
            try:
                ws = ocpp_ws.connect(self.url, timeout=self.a.timeout, auth=auth, ssl_context=ctx)
                break
            except ocpp_ws.SubprotocolRejected:
                raise
            except ocpp_ws.HandshakeError as exc:
                retryable = exc.status in (None, 404)
                if attempt >= self.a.connect_retries or not retryable:
                    raise
                self.note(f"connection failed ({exc}); retry with back-off [J16E §3.4]")
                self.sleep(delay, "connection back-off")
                delay *= 2
        self.say(f"== connected {self.url} subprotocol={ws.subprotocol}")
        self.ocpp = ocpp_ws.OcppJ(ws, self.on_call, self.frame_log, self.dev, timeout=self.a.timeout)
        self.online = True

    def disconnect(self) -> None:
        if self.ocpp:
            self.ocpp.ws.close()
        self.online = False

    # ---- time
    def _capped(self, seconds: float, why: str) -> float:
        if self.a.max_wait is not None and seconds > self.a.max_wait:
            self.note(f"wait for {why} shortened from {seconds:g} s to {self.a.max_wait:g} s (--max-wait)")
            return self.a.max_wait
        return seconds

    def sleep(self, seconds: float, why: str) -> None:
        time.sleep(self._capped(seconds, why))

    def wait(self, seconds: float, why: str, until=None, cap: bool = True) -> bool:
        """Serve Central System requests for `seconds` (capped by --max-wait when `cap`); stop early on until()."""
        if cap:
            seconds = self._capped(seconds, why)
        deadline = time.monotonic() + seconds
        while True:
            self.run_deferred()
            if until is not None and until():
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            if not self.online:
                time.sleep(min(remaining, 0.05))
                continue
            self.ocpp.serve_until(remaining, lambda: bool(self.deferred) or (until is not None and until()))

    def run_deferred(self) -> None:
        if self._in_deferred:
            return
        self._in_deferred = True
        try:
            while self.deferred and self.online:
                self.deferred.pop(0)()
        finally:
            self._in_deferred = False

    # ---- requests
    def request(self, action: str, payload: dict, triggered: bool = False):
        """Non-transaction request; returns the CALLRESULT payload or None."""
        if action != "BootNotification" and self.registration != "Accepted" and not triggered:
            raise RuntimeError(f"{action} before Accepted is not allowed [16 §4.2]")
        try:
            reply = self.ocpp.call(action, payload)
        except ocpp_ws.CallTimeout:
            self.dev(ANSWER_RULE.get(action, "[J16 §4.1.1]"), f"no response to {action}.req within {self.a.timeout:g} s")
            return None
        if reply[0] == "error":
            self.dev(ANSWER_RULE.get(action, "[J16 §4.2.3]"),
                     f"{action}.req answered with CALLERROR {reply[1]} instead of {action}.conf")
            return None
        for tag, text in check_response(action, reply[1]):
            self.dev(tag, text)
        self.run_deferred()
        return reply[1]

    def send_status(self, connector: int, status: str, error_code: str = "NoError", info: str | None = None,
                    triggered: bool = False) -> None:
        old = self.status[connector]
        if not transition_allowed(connector, old, status):
            raise RuntimeError(f"simulator bug: transition {old}→{status} on connector {connector} is not in the "
                               "table [16 §4.9]")
        if old is not None and old != status and connector > 0:
            self.say(f"   status connector {connector}: {old} → {status} ({transition_code(old, status)})")
        self.status[connector] = status
        if not self.online:
            return  # reported after reconnecting if still current [16 §4.9]
        payload = {"connectorId": connector, "errorCode": error_code, "status": status, "timestamp": now_iso()}
        if info:
            payload["info"] = info
        self.request("StatusNotification", payload, triggered=triggered)
        self.reported[connector] = status

    # ---- boot
    def boot(self) -> bool:
        payload = {"chargePointVendor": self.a.vendor, "chargePointModel": self.a.model,
                   "firmwareVersion": "charge_sim"}
        for attempt in range(1, self.a.boot_attempts + 1):
            self.boot_requested = False
            conf = self.request("BootNotification", payload)
            if conf is None or conf.get("status") not in REG_STATUS:
                self.registration = None
                self.wait(self.a.boot_retry, "BootNotification retry (no valid answer)")
                continue
            self.registration = conf["status"]
            interval = conf.get("interval") if is_int(conf.get("interval")) else 0
            if self.registration == "Accepted":
                if interval > 0:
                    self.config["HeartbeatInterval"][1] = str(interval)
                else:
                    self.note("Accepted with interval 0: HeartbeatInterval left unchanged (not defined in [16 §4.2])")
                for c in range(self.a.connectors + 1):  # [16E §3.22]
                    self.send_status(c, self.status[c] or "Available")
                return True
            if interval == 0:  # the charge point chooses the interval itself [16 §4.2]
                interval = self.a.boot_retry
            self.say(f"== registration {self.registration}; next BootNotification after {interval} s [16 §4.2]")
            if attempt < self.a.boot_attempts:
                self.wait(interval, f"BootNotification interval ({self.registration})",
                          until=lambda: self.boot_requested)
        return False

    # ---- transactions
    def new_tx(self) -> int:
        self.tx_seq += 1
        return self.tx_seq

    def send_tx(self, action: str, payload: dict, ref: int):
        """Transaction-related message: queued while offline or while the queue is not empty [16 §3.7]."""
        entry = {"action": action, "payload": payload, "ref": ref}
        if not self.online or self.queue:
            self.queue.append(entry)
            self.say(f"   queued {action} (queue length {len(self.queue)}) [16 §3.7]")
            return None
        return self.deliver_tx(entry)

    def deliver_tx(self, entry: dict):
        action, payload, ref = entry["action"], dict(entry["payload"]), entry["ref"]
        if action != "StartTransaction":
            tx = self.tx_ids.get(ref)
            payload["transactionId"] = LOST if tx is None else tx
            if payload["transactionId"] == LOST:
                self.note(f"{action} with transactionId = -1: no StartTransaction.conf received [16E §3.18]")
        attempts = int(self.config["TransactionMessageAttempts"][1])
        retry = int(self.config["TransactionMessageRetryInterval"][1])
        for n in range(1, attempts + 1):
            try:
                reply = self.ocpp.call(action, payload)
            except ocpp_ws.CallTimeout:
                self.dev(ANSWER_RULE[action], f"no response to {action}.req (attempt {n}/{attempts})")
                reply = None
            if reply is not None and reply[0] == "result":
                for tag, text in check_response(action, reply[1]):
                    self.dev(tag, text)
                if action == "StartTransaction":
                    tx = reply[1].get("transactionId")
                    self.tx_ids[ref] = tx if is_int(tx) else LOST
                self.run_deferred()
                return reply[1]
            if reply is not None:
                if payload.get("transactionId") == LOST:
                    self.dev("[16E §3.18]", f"{action}.req with transactionId -1 answered with CALLERROR {reply[1]}; "
                                            "the Central System SHALL respond as if the id were valid")
                else:
                    self.dev(ANSWER_RULE[action], f"{action}.req answered with CALLERROR {reply[1]}: failure to "
                                                  f"process the message [J16E §3.3] (attempt {n}/{attempts})")
            if n < attempts:  # wait interval × number of preceding transmissions [16 §3.7.1]
                self.wait(retry * n, f"TransactionMessageRetryInterval × {n}")
        self.note(f"{action} discarded after {attempts} failed attempts [16 §3.7.1]")
        if action == "StartTransaction":
            self.tx_ids[ref] = LOST
        return None

    def flush_queue(self) -> None:
        while self.queue and self.online:
            self.deliver_tx(self.queue.pop(0))

    def meter_payload(self, connector: int, context: str = "Sample.Periodic") -> dict:
        return {"connectorId": connector, "meterValue": [self.sample(context)]}

    def sample(self, context: str) -> dict:
        return {"timestamp": now_iso(), "sampledValue": [{"value": str(self.meter_wh), "context": context,
                                                          "measurand": "Energy.Active.Import.Register",
                                                          "unit": "Wh"}]}  # Wh [16 §7.43]

    def start_tx(self, connector: int, id_tag: str, lost: bool = False):
        """StartTransaction; returns (ref, idTagInfo.status or None when queued/lost)."""
        ref = self.new_tx()
        payload = {"connectorId": connector, "idTag": id_tag, "meterStart": self.meter_wh, "timestamp": now_iso()}
        self.start_sample = self.sample("Transaction.Begin")
        if lost:
            self.say("   StartTransaction.req not delivered (simulated, all attempts failed) [16E §3.18]")
            self.tx_ids[ref] = LOST
            return ref, None
        conf = self.send_tx("StartTransaction", payload, ref)
        if conf is None:
            return ref, None
        info = conf.get("idTagInfo") if isinstance(conf.get("idTagInfo"), dict) else {}
        return ref, info.get("status")

    def charge_samples(self, connector: int, ref: int, count: int, until=None) -> None:
        for _ in range(count):
            if until is not None and until():
                return
            self.wait(self.a.meter_interval, "MeterValueSampleInterval", until=until)
            if until is not None and until():
                return
            self.meter_wh += self.a.energy_step_wh
            self.send_tx("MeterValues", self.meter_payload(connector), ref)

    def stop_tx(self, ref: int, id_tag: str | None, reason: str) -> None:
        payload = {"meterStop": self.meter_wh, "timestamp": now_iso(), "reason": reason,
                   "transactionData": [self.start_sample, self.sample("Transaction.End")]}
        if id_tag:
            payload["idTag"] = id_tag  # SHALL be sent when known [16 §6.49]
        self.send_tx("StopTransaction", payload, ref)

    # ---- requests from the Central System
    def on_call(self, action: str, p: dict, mid: str):
        if self.registration == "Rejected":
            self.dev("[16 §4.2]", f"{action}.req sent while Rejected: the Central System SHOULD NOT initiate "
                                  "messages; the charge point SHALL NOT respond")
            return None
        handler = getattr(self, "cs_" + action, None)
        if handler is not None:
            return handler(p)
        if action in KNOWN_CS_ACTIONS:
            return ("error", "NotSupported", f"{action} not supported by the simulator")
        return ("error", "NotImplemented", f"unknown action {action}")

    def _pending_block(self, action: str):
        if self.registration == "Pending":
            self.dev("[16 §4.2]", f"{action}.req while Pending is not allowed")
            return ("result", {"status": "Rejected"})
        return None

    def cs_RemoteStartTransaction(self, p: dict):
        if "idTag" not in p:
            self.dev("[16 §6.33]", "RemoteStartTransaction.req without required idTag")
            return ("error", "ProtocolError", "idTag missing")
        if not isinstance(p["idTag"], str) or len(p["idTag"]) > 20:
            self.dev("[16 §6.33]", "RemoteStartTransaction.req idTag must be IdToken (string, max 20)")
            return ("error", "TypeConstraintViolation", "idTag")
        c = p.get("connectorId")
        if c is not None and not is_int(c):
            return ("error", "TypeConstraintViolation", "connectorId must be an integer")
        if c is not None and c <= 0:
            self.dev("[16 §6.33]", f"RemoteStartTransaction.req connectorId {c}: SHALL be > 0")
            return ("error", "PropertyConstraintViolation", "connectorId SHALL be > 0")
        if "chargingProfile" in p:
            prof = p["chargingProfile"]
            if not isinstance(prof, dict) or prof.get("chargingProfilePurpose") != "TxProfile":
                self.dev("[16 §6.33]", "RemoteStartTransaction.req chargingProfile purpose MUST be TxProfile")
            self.note("chargingProfile ignored: the simulator has no Smart Charging [16 §5.11]")
        blocked = self._pending_block("RemoteStartTransaction")
        if blocked:
            return blocked
        connector = c or 1  # without connectorId the charge point chooses [16 §5.11]
        free = connector <= self.a.connectors and self.status.get(connector) == "Available" and self.remote_start is None
        if not free or self.a.scenario != "remote":
            return ("result", {"status": "Rejected"})
        self.remote_start = {"connector": connector, "idTag": p["idTag"]}
        return ("result", {"status": "Accepted"})

    def cs_RemoteStopTransaction(self, p: dict):
        tx = p.get("transactionId")
        if tx is None:
            self.dev("[16 §6.35]", "RemoteStopTransaction.req without required transactionId")
            return ("error", "ProtocolError", "transactionId missing")
        if not is_int(tx):
            self.dev("[16 §6.35]", "RemoteStopTransaction.req transactionId must be an integer")
            return ("error", "TypeConstraintViolation", "transactionId must be an integer")
        blocked = self._pending_block("RemoteStopTransaction")
        if blocked:
            return blocked
        if self.active_ref is not None and self.tx_ids.get(self.active_ref) == tx and self.remote_stop is None:
            self.remote_stop = tx
            return ("result", {"status": "Accepted"})
        return ("result", {"status": "Rejected"})  # no ongoing transaction with this id [16E §3.33]

    def cs_GetConfiguration(self, p: dict):
        keys = p.get("key")
        names = list(self.config) if not keys else keys
        known = [{"key": k, "readonly": self.config[k][0] == "true", "value": self.config[k][1]}
                 for k in names if k in self.config]
        out = {"configurationKey": known}
        unknown = [k for k in names if k not in self.config]
        if unknown:
            out["unknownKey"] = unknown
        return ("result", out)

    def cs_ChangeConfiguration(self, p: dict):
        key, value = p.get("key"), p.get("value")
        if not isinstance(key, str) or not isinstance(value, str):
            return ("error", "ProtocolError", "key and value are required strings")
        if key not in self.config:
            return ("result", {"status": "NotSupported"})
        if self.config[key][0] == "true":
            return ("result", {"status": "Rejected"})
        if key != "AuthorizeRemoteTxRequests" and not value.lstrip("-").isdigit():
            return ("result", {"status": "Rejected"})
        self.config[key][1] = value
        return ("result", {"status": "Accepted"})

    def cs_ClearCache(self, p: dict):
        return ("result", {"status": "Rejected"})  # no Authorization Cache [16E §3.23]

    def cs_DataTransfer(self, p: dict):
        return ("result", {"status": "UnknownVendorId"})

    def cs_TriggerMessage(self, p: dict):
        what = p.get("requestedMessage")
        if what not in MESSAGE_TRIGGER:
            return ("error", "PropertyConstraintViolation", "requestedMessage not in MessageTrigger")
        c = p.get("connectorId")
        if c is not None and (not is_int(c) or c <= 0):
            self.dev("[16 §6.51]", f"TriggerMessage.req connectorId {c!r}: SHALL be > 0 when present")
            return ("error", "PropertyConstraintViolation", "connectorId > 0")
        if what == "BootNotification":
            if self.registration == "Accepted":
                self.dev("[16E §3.40]", "TriggerMessage(BootNotification) after BootNotification.conf(Accepted)")
                return ("result", {"status": "Rejected"})  # RECOMMENDED [16E §3.35]
            self.boot_requested = True
            return ("result", {"status": "Accepted"})
        if what == "Heartbeat":
            self.deferred.append(lambda: self.request("Heartbeat", {}, triggered=True))
            return ("result", {"status": "Accepted"})
        if what == "StatusNotification":
            targets = [c] if c else list(range(self.a.connectors + 1))
            for t in targets:
                if t <= self.a.connectors:
                    self.deferred.append(lambda t=t: self.send_status(t, self.status[t] or "Available",
                                                                       triggered=True))
            return ("result", {"status": "Accepted"})
        return ("result", {"status": "NotImplemented"})

    # ---- scenarios
    def run(self) -> bool:
        self.connect()
        if not self.boot():
            raise ScenarioIncomplete(f"not Accepted after {self.a.boot_attempts} BootNotification attempts")
        getattr(self, "sc_" + self.a.scenario.replace("-", "_"))()
        self.wait(self.a.linger, "final serve period", cap=False)
        return True

    def sc_boot(self) -> None:
        pass

    def sc_heartbeat(self) -> None:
        interval = int(self.config["HeartbeatInterval"][1]) or self.a.boot_retry
        for _ in range(self.a.heartbeats):
            self.wait(interval, "HeartbeatInterval")
            self.request("Heartbeat", {})

    def _local_session(self, connector: int, id_tag: str, lost: bool = False) -> None:
        self.send_status(connector, "Preparing")  # A2: plug inserted
        if self.online:
            conf = self.request("Authorize", {"idTag": id_tag})  # energy only after authorization [16 §4.1]
            status = (conf or {}).get("idTagInfo", {}).get("status") if isinstance((conf or {}).get("idTagInfo"),
                                                                                    dict) else None
            if status != "Accepted":
                self.send_status(connector, "Available")  # B1: usage ended
                raise ScenarioIncomplete(f"idTag {id_tag} not accepted by Authorize.conf: {status}")
        else:
            self.note("offline: idTag treated as locally authorized (LocalAuthorizeOffline) [16 §9.1.12]")
        ref, status = self.start_tx(connector, id_tag, lost=lost)
        self.active_ref = ref
        if status not in (None, "Accepted"):  # [16E §3.17], StopTransactionOnInvalidId = true
            self.stop_tx(ref, id_tag, "DeAuthorized")
            self.send_status(connector, "Finishing")
            self.send_status(connector, "Available")
            self.active_ref = None
            raise ScenarioIncomplete(f"StartTransaction.conf idTagInfo.status {status}: stopped with DeAuthorized")
        self.send_status(connector, "Charging")  # B3, after StartTransaction [16 §3.4]
        self.charge_samples(connector, ref, self.a.meter_samples)
        self.stop_tx(ref, id_tag, "Local")  # same idTag: no Authorize.req for stopping [16 §4.1]
        self.send_status(connector, "Finishing")  # C6
        self.send_status(connector, "Available")  # F1
        self.active_ref = None

    def sc_charge(self) -> None:
        self._local_session(1, self.a.id_tag)

    def sc_lost_start(self) -> None:
        self._local_session(1, self.a.id_tag, lost=True)

    def sc_offline(self) -> None:
        if self.a.offline_at == "before-start":
            self.say("== going offline")
            self.disconnect()
            self._local_session(1, self.a.id_tag)
        else:
            connector, id_tag = 1, self.a.id_tag
            self.send_status(connector, "Preparing")
            conf = self.request("Authorize", {"idTag": id_tag})
            ref, status = self.start_tx(connector, id_tag)
            if status != "Accepted":
                raise ScenarioIncomplete(f"StartTransaction not accepted: {status} ({conf})")
            self.active_ref = ref
            self.send_status(connector, "Charging")
            self.say("== going offline")
            self.disconnect()
            self.charge_samples(connector, ref, self.a.meter_samples)
            self.stop_tx(ref, id_tag, "Local")
            self.send_status(connector, "Finishing")
            self.send_status(connector, "Available")
            self.active_ref = None
        self.say(f"== reconnecting (no BootNotification [J16 §5.4]); queue length {len(self.queue)}")
        self.connect()
        self.flush_queue()  # chronological order [16 §3.7]
        for c in range(self.a.connectors + 1):  # current status if it changed while offline [16 §4.9]
            if self.status[c] != self.reported[c]:
                self.send_status(c, self.status[c])

    def sc_remote(self) -> None:
        self.say(f"== waiting up to {self.a.remote_wait} s for RemoteStartTransaction.req")
        if not self.wait(self.a.remote_wait, "RemoteStartTransaction", until=lambda: self.remote_start is not None,
                         cap=False):
            raise ScenarioIncomplete("no RemoteStartTransaction.req received")
        connector, id_tag = self.remote_start["connector"], self.remote_start["idTag"]
        self.send_status(connector, "Preparing")  # A2: receipt of RemoteStartTransaction.req
        if self.config["AuthorizeRemoteTxRequests"][1] == "true":  # [16 §5.11]
            conf = self.request("Authorize", {"idTag": id_tag})
            info = (conf or {}).get("idTagInfo")
            if not isinstance(info, dict) or info.get("status") != "Accepted":
                self.send_status(connector, "Available")
                raise ScenarioIncomplete("remote idTag not accepted by Authorize.conf")
        ref, status = self.start_tx(connector, id_tag)
        self.active_ref = ref
        if status != "Accepted":
            self.stop_tx(ref, id_tag, "DeAuthorized")  # [16E §3.17]
            self.send_status(connector, "Finishing")
            self.send_status(connector, "Available")
            self.active_ref = None
            raise ScenarioIncomplete(f"StartTransaction.conf idTagInfo.status {status}")
        self.send_status(connector, "Charging")
        self.say(f"== charging, transactionId {self.tx_ids.get(ref)}; waiting for RemoteStopTransaction.req")
        deadline = time.monotonic() + self.a.remote_wait
        while self.remote_stop is None and time.monotonic() < deadline:
            self.charge_samples(connector, ref, 1, until=lambda: self.remote_stop is not None)
        reason = "Remote" if self.remote_stop is not None else "Local"
        self.stop_tx(ref, id_tag, reason)
        self.send_status(connector, "Finishing")  # C6
        self.send_status(connector, "Available")  # F1
        self.active_ref = None
        if self.remote_stop is None:
            raise ScenarioIncomplete("no RemoteStopTransaction.req received; transaction stopped locally")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="OCPP 1.6J charge point simulator for CSMS tests",
                                formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    p.add_argument("endpoint", help="OCPP-J endpoint URL of the Central System (ws:// or wss://), without the id")
    p.add_argument("--id", required=True, help="charge point identity (appended to the URL, percent-encoded)")
    p.add_argument("--scenario", choices=SCENARIOS, default="charge")
    p.add_argument("--connectors", type=int, default=1)
    p.add_argument("--vendor", default="EVI-Sim")
    p.add_argument("--model", default="charge_sim")
    p.add_argument("--id-tag", default="SIMTAG01")
    p.add_argument("--meter-start", type=int, default=1000, help="Wh")
    p.add_argument("--meter-samples", type=int, default=3)
    p.add_argument("--meter-interval", type=float, default=60.0, help="s between MeterValues")
    p.add_argument("--energy-step-wh", type=int, default=500)
    p.add_argument("--heartbeats", type=int, default=2)
    p.add_argument("--boot-attempts", type=int, default=3)
    p.add_argument("--boot-retry", type=float, default=60.0, help="own wait when interval = 0 or no answer (s)")
    p.add_argument("--remote-wait", type=float, default=120.0)
    p.add_argument("--offline-at", choices=("before-start", "during-charging"), default="before-start")
    p.add_argument("--authorize-remote", action="store_true", help="AuthorizeRemoteTxRequests = true")
    p.add_argument("--timeout", type=float, default=30.0, help="response timeout (s), tool default")
    p.add_argument("--max-wait", type=float, default=None, help="cap every wait (s) for quick test runs")
    p.add_argument("--linger", type=float, default=0.0, help="serve CSMS requests this long at the end (s)")
    p.add_argument("--connect-retries", type=int, default=0)
    p.add_argument("--auth-key-env", help="environment variable with the Basic auth password (AuthorizationKey)")
    p.add_argument("--auth-key-hex", action="store_true", help="the password is hex: send the decoded bytes")
    p.add_argument("--cafile", help="CA bundle for wss://")
    p.add_argument("--log", help="append frames as JSON Lines")
    p.add_argument("--json", action="store_true", help="summary as JSON")
    p.add_argument("--quiet", action="store_true", help="no frame log on stdout")
    return p


def main(argv=None, out=None) -> int:
    out = out or sys.stdout
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    if args.connectors < 1 or args.meter_samples < 0 or args.boot_attempts < 1:
        print("error: --connectors and --boot-attempts must be ≥ 1, --meter-samples ≥ 0", file=sys.stderr)
        return 2
    try:
        station = Station(args, out=out)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    completed, failure, connection_error = False, None, None
    try:
        completed = station.run()
    except ScenarioIncomplete as exc:
        failure = str(exc)
    except ocpp_ws.HandshakeError as exc:
        connection_error = str(exc)
    except ocpp_ws.ConnectionClosed as exc:
        connection_error = f"connection lost: {exc}"
    except SystemExit as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    finally:
        station.disconnect()
        if station.log_file:
            station.log_file.close()
    if connection_error:
        code, verdict = 3, "BRAK POŁĄCZENIA"
    elif station.deviations:
        code, verdict = 1, f"ODCHYLENIA ({len(station.deviations)})"
    elif not completed:
        code, verdict = 4, "NIEUKOŃCZONY"
    else:
        code, verdict = 0, "OK"
    summary = {"scenario": args.scenario, "url": station.url, "completed": completed, "failure": failure,
               "connection_error": connection_error, "registration": station.registration,
               "deviations": [{"rule": t, "text": x} for t, x in station.deviations], "notes": station.notes,
               "verdict": verdict, "exit_code": code}
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2), file=out)
    else:
        print(f"Scenariusz: {args.scenario} — {'ukończony' if completed else 'nieukończony'}"
              + (f" ({failure})" if failure else ""), file=out)
        if connection_error:
            print(f"Połączenie: {connection_error}", file=out)
        for t, x in station.deviations:
            print(f"- {t} {x}", file=out)
        for x in station.notes:
            print(f"  uwaga: {x}", file=out)
        print(f"Werdykt: {verdict}", file=out)
    return code


if __name__ == "__main__":
    import sys as _sys
    for _stream in (_sys.stdin, _sys.stdout, _sys.stderr):   # Windows: konsola/rura bywa w cp125x, a narzędzia mówią UTF-8
        if _stream is not None and hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
