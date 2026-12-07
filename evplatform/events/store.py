"""Event references in the database (plan F7-06; specification 02 section 6, migration 0006).

    source_id = log_source(conn, "csms", "ocpp-j", "opensearch://watch/csms-*")
    store(conn, events, source_id, storage_uri=lambda e: ..., redaction_profile="masking-v1")
    chain(conn, correlation_id=... | transaction_ref=...)

A row points at the raw line in the observability stack (`storage_uri`); it holds the event type, time, the external id
(the OCPP message id) and the two pseudonymized keys the table has, `correlation_id` and `transaction_ref`. Session and
CDR ids have no column in `runtime.event_references`, so a chain that is joined only by them is found by `correlate`
over the events, not by `chain` over the table. An event without a time is not stored (the column is NOT NULL); the
count is returned. Storing the same event again changes nothing.
"""
from __future__ import annotations

import uuid
from typing import Any, Callable, Iterable

from evplatform.events.model import Event, reference_row


def log_source(conn: Any, name: str, source_type: str, location: str | None = None) -> str:
    row = conn.execute("SELECT id FROM runtime.log_sources WHERE name = %s", (name,)).fetchone()
    if row:
        return str(row[0])
    sid = str(uuid.uuid4())
    conn.execute("INSERT INTO runtime.log_sources (id, name, source_type, location) VALUES (%s, %s, %s, %s)",
                 (sid, name, source_type, location))
    return sid


def store(conn: Any, events: Iterable[Event], source_id: str, *, storage_uri: Callable[[Event], str],
          redaction_profile: str) -> dict:
    stored = duplicates = untimed = 0
    with conn.transaction():
        for e in events:
            if not e.event_time:
                untimed += 1
                continue
            r = reference_row(e, storage_uri=storage_uri(e), redaction_profile=redaction_profile)
            same = conn.execute(
                "SELECT 1 FROM runtime.event_references WHERE log_source_id = %s AND event_type = %s AND event_time = %s "
                "AND external_event_id IS NOT DISTINCT FROM %s AND correlation_id IS NOT DISTINCT FROM %s "
                "AND transaction_ref IS NOT DISTINCT FROM %s AND storage_uri = %s",
                (source_id, r["event_type"], r["event_time"], r["external_event_id"], r["correlation_id"],
                 r["transaction_ref"], r["storage_uri"])).fetchone()
            if same:
                duplicates += 1
                continue
            conn.execute("INSERT INTO runtime.event_references (id, log_source_id, external_event_id, event_type, event_time, "
                         "correlation_id, transaction_ref, storage_uri, redaction_profile) "
                         "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                         (str(uuid.uuid4()), source_id, r["external_event_id"], r["event_type"], r["event_time"],
                          r["correlation_id"], r["transaction_ref"], r["storage_uri"], r["redaction_profile"]))
            stored += 1
    return {"stored": stored, "duplicates": duplicates, "without_time": untimed}


def chain(conn: Any, correlation_id: str | None = None, transaction_ref: str | None = None, limit: int = 1000) -> dict:
    """The references that share the correlation id or the transaction reference, and those reached through the other
    key of a matching row (a row with both keys bridges them), in time order. Values are the pseudonyms."""
    if not (correlation_id or transaction_ref):
        raise ValueError("give a correlation_id or a transaction_ref")
    corr, tx = {correlation_id} - {None}, {transaction_ref} - {None}
    for _ in range(4):                       # a few hops are enough for request -> transaction -> other request
        rows = conn.execute("SELECT DISTINCT correlation_id, transaction_ref FROM runtime.event_references "
                            "WHERE correlation_id = ANY(%s) OR transaction_ref = ANY(%s)", (list(corr), list(tx))).fetchall()
        new_c = {c for c, _ in rows if c} | corr
        new_t = {t for _, t in rows if t} | tx
        if (new_c, new_t) == (corr, tx):
            break
        corr, tx = new_c, new_t
    rows = conn.execute(
        "SELECT r.event_time, r.event_type, r.external_event_id, r.correlation_id, r.transaction_ref, s.name, r.storage_uri "
        "FROM runtime.event_references r JOIN runtime.log_sources s ON s.id = r.log_source_id "
        "WHERE r.correlation_id = ANY(%s) OR r.transaction_ref = ANY(%s) ORDER BY r.event_time, s.name LIMIT %s",
        (list(corr), list(tx), limit)).fetchall()
    return {"correlation_ids": sorted(corr), "transaction_refs": sorted(tx),
            "events": [{"event_time": t.isoformat(), "event_type": et, "external_event_id": x, "correlation_id": c,
                        "transaction_ref": tr, "source": s, "storage_uri": u} for t, et, x, c, tr, s, u in rows]}
