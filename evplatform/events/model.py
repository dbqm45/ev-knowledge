"""A common event model, independent of the log format of a service (plan F7-06; specification 02 section 6,
`runtime.event_references`).

    events = Normalizer(masker, source="csms").ocpp(frame, station="CP-1", ts="...")   # an OCPP-J frame
    events = Normalizer(masker, source="billing").json_log(line_or_dict)               # a JSON log record
    events = Normalizer(masker, source="gw").text_line(line, pattern)                  # a text line, named groups
    chains = correlate(events)

Every adapter gives the same `Event`: time, source, type, station, EVSE and connector, direction, and the correlation keys
`charge_point_id`, `evse_id`, `transaction_id`, `correlation_id`, `message_id`, `session_id`, `cdr_id`. The original line
is kept only as a SHA-256 (it stays in the observability stack, which the event points at). Transaction, correlation,
session and CDR ids are replaced by the keyed pseudonyms of `evplatform/privacy/masking.py` before an event exists, so
the same value correlates within one environment and nothing in the event can be reversed here; a free-text message
passes the masker too. There is no default key: without a masker nothing is normalized.

`correlate` joins events that share a transaction, correlation, session or CDR id into one chain; an OCPP response
joins its request by (station, message id), because a message id is unique only on one connection. A charge point id
alone never joins events: every transaction of a station would merge.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any, Iterable

from evplatform.privacy.masking import Masker

PSEUDONYMIZED = ("transaction_id", "correlation_id", "session_id", "cdr_id")
JOINING = PSEUDONYMIZED                     # the keys that put two events in one chain
KEYS = ("charge_point_id", "evse_id", "connector_id", "transaction_id", "correlation_id", "message_id", "session_id",
        "cdr_id")

# Field names of JSON logs, compared without case, "_", "-" and ".".
ALIASES = {
    "charge_point_id": {"chargepointid", "chargeboxid", "cpid", "stationid", "chargingstationid", "chargerid"},
    "evse_id": {"evseid", "evseuid"},
    "connector_id": {"connectorid"},
    "transaction_id": {"transactionid", "txid", "transactionref"},
    "correlation_id": {"correlationid", "xcorrelationid", "traceid", "requestid", "xrequestid"},
    "message_id": {"messageid", "ocppmessageid", "uniqueid"},
    "session_id": {"sessionid", "ocpisessionid"},
    "cdr_id": {"cdrid", "cdruid"},
}
TIME_KEYS = {"timestamp", "ts", "time", "@timestamp", "eventtime", "datetime"}
TYPE_KEYS = {"event", "eventtype", "type", "action", "operation"}
LEVEL_KEYS = {"level", "severity", "loglevel"}
MESSAGE_KEYS = {"message", "msg", "text"}
MAX_DEPTH = 6


def _norm(key: str) -> str:
    return re.sub(r"[^a-z0-9@]", "", str(key).lower())


ALIAS_OF = {a: k for k, names in ALIASES.items() for a in names}


@dataclasses.dataclass
class Event:
    source: str
    event_type: str
    event_time: str | None
    keys: dict[str, str]
    station: str | None = None
    direction: str | None = None          # to_csms | to_station for OCPP frames
    frame_type: str | None = None         # CALL | CALLRESULT | CALLERROR
    level: str | None = None
    message: str | None = None            # masked
    line_sha256: str | None = None
    position: int = 0                     # order of arrival, for events without time

    def as_dict(self) -> dict:
        return {k: v for k, v in dataclasses.asdict(self).items() if v not in (None, {}, "")}


def _time(value: Any) -> str | None:
    """An ISO 8601 time in UTC, or None. Numbers are epoch seconds, or milliseconds above 10^11."""
    if value is None or value == "":
        return None
    try:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            secs = value / 1000 if value > 1e11 else value
            return datetime.fromtimestamp(secs, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        t = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        if t.tzinfo is None:
            return None                   # a local time without a zone cannot be ordered against other sources
        return t.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except (ValueError, OverflowError, OSError):
        return None


class Normalizer:
    def __init__(self, masker: Masker, source: str):
        if not isinstance(masker, Masker):
            raise TypeError("a Masker with a key per environment is required (evplatform/privacy/masking.py)")
        self.m, self.source = masker, source
        self.position = 0
        self._calls: dict[tuple[str | None, str], str] = {}      # (station, message id) -> action, for responses
        self.rejected: list[dict] = []                             # inputs that are not events, with the reason

    # -- helpers -------------------------------------------------------------------------------------------------------
    def _keys(self, raw: dict[str, Any]) -> dict[str, str]:
        out = {}
        for k, v in raw.items():
            if v is None or v == "" or isinstance(v, (dict, list)):
                continue
            v = str(v)
            out[k] = self.m.pseudonym("correlation", v) if k in PSEUDONYMIZED else v
        return out

    def _event(self, **kw: Any) -> Event:
        self.position += 1
        return Event(source=self.source, position=self.position, **kw)

    def _reject(self, reason: str, line: str | None = None) -> list[Event]:
        self.rejected.append({"source": self.source, "reason": reason,
                              "line_sha256": hashlib.sha256(line.encode()).hexdigest() if line else None})
        return []

    # -- OCPP-J --------------------------------------------------------------------------------------------------------
    def ocpp(self, frame: Any, station: str | None = None, ts: Any = None, direction: str | None = None,
             line: str | None = None) -> list[Event]:
        """One OCPP-J frame: [2, id, action, payload], [3, id, payload] or [4, id, code, description, details]."""
        if isinstance(frame, str):
            line = line or frame
            try:
                frame = json.loads(frame)
            except json.JSONDecodeError:
                return self._reject("not a JSON frame", line)
        if not (isinstance(frame, list) and len(frame) >= 3 and frame[0] in (2, 3, 4) and isinstance(frame[1], str)):
            return self._reject("not an OCPP-J frame", line)
        kind, mid = frame[0], frame[1]
        keys: dict[str, Any] = {"charge_point_id": station, "message_id": mid}
        if kind == 2:
            if not (len(frame) >= 4 and isinstance(frame[2], str) and isinstance(frame[3], dict)):
                return self._reject("a CALL without an action and a payload object", line)
            action, payload = frame[2], frame[3]
            self._calls[(station, mid)] = action
            event_type, frame_type = action, "CALL"
        else:
            action = self._calls.get((station, mid))
            payload = frame[2] if kind == 3 and isinstance(frame[2], dict) else {}
            frame_type = "CALLRESULT" if kind == 3 else "CALLERROR"
            event_type = f"{action or 'unknown'}.{'response' if kind == 3 else 'error'}"
        keys.update(_ocpp_keys(payload))
        return [self._event(event_type=event_type, event_time=_time(ts), keys=self._keys(keys), station=station,
                            direction=direction, frame_type=frame_type,
                            line_sha256=hashlib.sha256((line or json.dumps(frame, sort_keys=True)).encode()).hexdigest())]

    # -- JSON logs -----------------------------------------------------------------------------------------------------
    def json_log(self, record: Any) -> list[Event]:
        """One JSON log record (a dict or its text). Known field names anywhere in it (to a depth of six) give the keys;
        a string that holds an OCPP-J frame also gives the frame's event."""
        line = record if isinstance(record, str) else None
        if isinstance(record, str):
            try:
                record = json.loads(record)
            except json.JSONDecodeError:
                return self._reject("not JSON", line)
        if not isinstance(record, dict):
            return self._reject("a JSON record is not an object", line)
        keys: dict[str, Any] = {}
        found: dict[str, Any] = {}
        frames: list[Any] = []

        def walk(node: Any, depth: int) -> None:
            if depth > MAX_DEPTH:
                return
            if isinstance(node, dict):
                for k, v in node.items():
                    n = _norm(k)
                    if n in ALIAS_OF and not isinstance(v, (dict, list)) and ALIAS_OF[n] not in keys:
                        keys[ALIAS_OF[n]] = v
                    for group, names in (("time", TIME_KEYS), ("type", TYPE_KEYS), ("level", LEVEL_KEYS),
                                         ("message", MESSAGE_KEYS)):
                        if n in names and group not in found and isinstance(v, (str, int, float)) and depth == 0:
                            found[group] = v
                    if isinstance(v, str) and v.startswith("[") and v.rstrip().endswith("]"):
                        frames.append(v)
                    elif isinstance(v, list) and len(v) >= 3 and v and v[0] in (2, 3, 4):
                        frames.append(v)
                    else:
                        walk(v, depth + 1)
            elif isinstance(node, list):
                for v in node:
                    walk(v, depth + 1)
        walk(record, 0)
        raw = line or json.dumps(record, sort_keys=True, default=str)
        message = found.get("message")
        out = [self._event(event_type=str(found.get("type") or "log"), event_time=_time(found.get("time")),
                           keys=self._keys(keys), station=str(keys["charge_point_id"]) if keys.get("charge_point_id") else None,
                           level=str(found["level"]).lower() if "level" in found else None,
                           message=self.m.mask_text(str(message)) if message is not None else None,
                           line_sha256=hashlib.sha256(raw.encode()).hexdigest())]
        for f in frames:
            try:
                frame = json.loads(f) if isinstance(f, str) else f
            except json.JSONDecodeError:
                continue                          # a string in brackets that is not a frame
            if isinstance(frame, list) and len(frame) >= 3 and frame[0] in (2, 3, 4):
                inner = self.ocpp(frame, station=out[0].station, ts=found.get("time"))
                for e in inner:                   # the frame inherits the keys of its log record
                    e.keys = {**out[0].keys, **e.keys}
                out += inner
        return out

    # -- text lines ----------------------------------------------------------------------------------------------------
    def text_line(self, line: str, pattern: re.Pattern | str) -> list[Event]:
        """A text log line read with a pattern of named groups: `time`, `type`, `level`, `message` and any key name of
        KEYS. A line that does not match is rejected, not guessed."""
        rx = re.compile(pattern) if isinstance(pattern, str) else pattern
        m = rx.search(line)
        if not m:
            return self._reject("the line does not match the pattern", line)
        g = {k: v for k, v in m.groupdict().items() if v is not None}
        keys = {k: g[k] for k in KEYS if k in g}
        return [self._event(event_type=g.get("type") or "log", event_time=_time(g.get("time")), keys=self._keys(keys),
                            station=g.get("charge_point_id"), level=g.get("level", "").lower() or None,
                            message=self.m.mask_text(g["message"]) if "message" in g else None,
                            line_sha256=hashlib.sha256(line.encode()).hexdigest())]


def _ocpp_keys(payload: dict) -> dict[str, Any]:
    """Keys of an OCPP payload: transactionId (1.6, top level; 2.x, transactionInfo), the EVSE id (2.x `evse.id`,
    `evseId`) and the 1.6 connectorId."""
    out: dict[str, Any] = {}
    info = payload.get("transactionInfo")
    if isinstance(info, dict) and info.get("transactionId") is not None:
        out["transaction_id"] = info["transactionId"]
    elif payload.get("transactionId") is not None:
        out["transaction_id"] = payload["transactionId"]
    evse = payload.get("evse")
    if isinstance(evse, dict) and evse.get("id") is not None:
        out["evse_id"] = evse["id"]
        if evse.get("connectorId") is not None:
            out["connector_id"] = evse["connectorId"]
    elif payload.get("evseId") is not None:
        out["evse_id"] = payload["evseId"]
    if payload.get("connectorId") is not None and "connector_id" not in out:
        out["connector_id"] = payload["connectorId"]
    return out


def _order(t: str | None) -> datetime:
    """Times compared as instants (as text, `10:00:00.5Z` would sort before `10:00:00Z`); no time sorts first."""
    return datetime.fromisoformat(t.replace("Z", "+00:00")) if t else datetime.min.replace(tzinfo=timezone.utc)


def correlate(events: Iterable[Event]) -> list[dict]:
    """Chains of events that share a joining key, or an OCPP request and its response; ordered by time, then arrival."""
    evs = list(events)
    parent = list(range(len(evs)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    first: dict[tuple, int] = {}
    for i, e in enumerate(evs):
        links = [(k, e.keys[k]) for k in JOINING if e.keys.get(k)]
        if e.frame_type and e.keys.get("message_id"):
            links.append(("ocpp", e.station, e.keys["message_id"]))
        for link in links:
            if link in first:
                union(first[link], i)
            else:
                first[link] = i
    groups: dict[int, list[int]] = {}
    for i in range(len(evs)):
        groups.setdefault(find(i), []).append(i)
    chains = []
    for members in groups.values():
        ordered = sorted(members, key=lambda i: (_order(evs[i].event_time), evs[i].position, evs[i].source))
        keys: dict[str, set[str]] = {}
        for i in ordered:
            for k, v in evs[i].keys.items():
                if k != "message_id":
                    keys.setdefault(k, set()).add(v)
        times = [evs[i].event_time for i in ordered if evs[i].event_time]
        chains.append({"keys": {k: sorted(v) for k, v in sorted(keys.items())},
                       "sources": sorted({evs[i].source for i in ordered}),
                       "first": min(times, key=_order) if times else None, "last": max(times, key=_order) if times else None,
                       "untimed": sum(1 for i in ordered if not evs[i].event_time),
                       "events": [evs[i].as_dict() for i in ordered]})
    chains.sort(key=lambda c: (_order(c["first"]), c["events"][0]["position"]))
    for n, c in enumerate(chains, 1):
        c["chain"] = n
    return chains


def reference_row(e: Event, *, storage_uri: str, redaction_profile: str) -> dict:
    """The columns of `runtime.event_references` (migration 0006) for one event; the event points at the raw line in
    the observability stack (`storage_uri`), it never holds it."""
    if not e.event_time:
        raise ValueError("an event reference needs a time with a zone")
    return {"external_event_id": e.keys.get("message_id"), "event_type": e.event_type, "event_time": e.event_time,
            "correlation_id": e.keys.get("correlation_id"), "transaction_ref": e.keys.get("transaction_id"),
            "storage_uri": storage_uri, "redaction_profile": redaction_profile}
