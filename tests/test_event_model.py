"""Tests of the common event model and correlation (evplatform/events/model.py, plan F7-06). All data is synthetic."""
import json
import os
import re
import sys
import unittest
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from evplatform.events import model as ev  # noqa: E402
from evplatform.privacy.masking import Masker  # noqa: E402

try:
    import psycopg
    from evplatform.db import migrate as mg
    from evplatform.events import store as st
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")

KEY = b"e" * 32


def masker(env="test"):
    return Masker(KEY, env)


START_201 = [2, "m-1", "TransactionEvent", {"eventType": "Started", "seqNo": 0, "timestamp": "2026-03-01T10:00:00Z",
                                            "triggerReason": "Authorized", "idToken": {"idToken": "04A1B2C3", "type": "ISO14443"},
                                            "transactionInfo": {"transactionId": "TX-42"}, "evse": {"id": 1, "connectorId": 2}}]


class Adapters(unittest.TestCase):
    def test_ocpp_call_and_its_response(self):
        n = ev.Normalizer(masker(), "csms")
        call = n.ocpp(START_201, station="CP-1", ts="2026-03-01T10:00:00Z", direction="to_csms")[0]
        self.assertEqual((call.event_type, call.frame_type, call.station), ("TransactionEvent", "CALL", "CP-1"))
        self.assertEqual((call.keys["evse_id"], call.keys["connector_id"], call.keys["message_id"]), ("1", "2", "m-1"))
        self.assertTrue(call.keys["transaction_id"].startswith("correlation:"))   # pseudonym, never the value
        resp = n.ocpp([3, "m-1", {}], station="CP-1", ts="2026-03-01T10:00:01Z", direction="to_station")[0]
        self.assertEqual((resp.event_type, resp.frame_type), ("TransactionEvent.response", "CALLRESULT"))
        err = n.ocpp([4, "m-9", "InternalError", "", {}], station="CP-1")[0]
        self.assertEqual(err.event_type, "unknown.error")                         # no request seen: not guessed
        dumped = json.dumps([e.as_dict() for e in (call, resp, err)])
        for raw in ("TX-42", "04A1B2C3"):
            self.assertNotIn(raw, dumped)

    def test_ocpp_16_keys(self):
        n = ev.Normalizer(masker(), "csms")
        e = n.ocpp([2, "a", "StopTransaction", {"transactionId": 17, "meterStop": 10, "timestamp": "x"}], station="CP-2")[0]
        self.assertIn("transaction_id", e.keys)
        e = n.ocpp([2, "b", "StatusNotification", {"connectorId": 1, "status": "Charging", "errorCode": "NoError"}], station="CP-2")[0]
        self.assertEqual(e.keys["connector_id"], "1")
        self.assertNotIn("evse_id", e.keys)                                      # a 1.6 connector is not an EVSE

    def test_json_log_with_aliases_nested_keys_and_an_embedded_frame(self):
        n = ev.Normalizer(masker(), "gateway")
        line = json.dumps({"@timestamp": "2026-03-01T11:00:00+01:00", "level": "INFO", "event": "ocpp.in",
                           "message": "received from user anna@example.com",
                           "ctx": {"chargeBoxId": "CP-1", "x-correlation-id": "corr-1"},
                           "payload": json.dumps(START_201)})
        out = n.json_log(line)
        self.assertEqual(len(out), 2)
        log, frame = out
        self.assertEqual((log.event_type, log.event_time, log.level, log.station), ("ocpp.in", "2026-03-01T10:00:00Z", "info", "CP-1"))
        self.assertNotIn("anna@example.com", log.message)
        self.assertEqual(frame.event_type, "TransactionEvent")
        self.assertEqual(frame.keys["correlation_id"], log.keys["correlation_id"])  # inherited from the record
        self.assertEqual(frame.station, "CP-1")

    def test_text_line_with_a_pattern(self):
        n = ev.Normalizer(masker(), "billing")
        rx = re.compile(r"^(?P<time>\S+) (?P<level>\w+) (?P<type>[\w.]+) cdr=(?P<cdr_id>\S+) tx=(?P<transaction_id>\S+)")
        e = n.text_line("2026-03-01T12:00:00Z INFO cdr.created cdr=CDR-9 tx=TX-42", rx)[0]
        self.assertEqual((e.event_type, e.level), ("cdr.created", "info"))
        self.assertEqual(set(e.keys), {"cdr_id", "transaction_id"})
        self.assertEqual(n.text_line("garbage", rx), [])
        self.assertEqual(n.rejected[-1]["reason"], "the line does not match the pattern")

    def test_rejections_and_times(self):
        n = ev.Normalizer(masker(), "x")
        self.assertEqual(n.ocpp("not json"), [])
        self.assertEqual(n.ocpp([9, "a", {}]), [])
        self.assertEqual(n.json_log("[1, 2]"), [])
        self.assertEqual(len(n.rejected), 3)
        self.assertTrue(all(r["line_sha256"] is None or len(r["line_sha256"]) == 64 for r in n.rejected))
        self.assertEqual(ev._time(1772359200), "2026-03-01T10:00:00Z")
        self.assertEqual(ev._time(1772359200000), "2026-03-01T10:00:00Z")
        self.assertIsNone(ev._time("2026-03-01T10:00:00"))                    # no zone: cannot be ordered
        self.assertIsNone(ev._time("yesterday"))

    def test_no_masker_no_events(self):
        with self.assertRaises(TypeError):
            ev.Normalizer(None, "x")


class Correlation(unittest.TestCase):
    def test_one_transaction_across_three_sources(self):
        m = masker()
        csms, gw, billing = ev.Normalizer(m, "csms"), ev.Normalizer(m, "gateway"), ev.Normalizer(m, "billing")
        events = []
        events += gw.json_log({"timestamp": "2026-03-01T09:59:59Z", "event": "auth", "correlationId": "corr-1",
                               "chargePointId": "CP-1"})
        events += gw.json_log({"timestamp": "2026-03-01T10:00:00Z", "event": "forward", "correlationId": "corr-1",
                               "transactionId": "TX-42"})                     # bridges the correlation id and the tx
        events += csms.ocpp(START_201, station="CP-1", ts="2026-03-01T10:00:00.5Z")
        events += csms.ocpp([3, "m-1", {}], station="CP-1", ts="2026-03-01T10:00:01Z")
        events += billing.text_line("2026-03-01T12:00:00Z cdr tx=TX-42 cdr=CDR-9",
                                    r"^(?P<time>\S+) (?P<type>\w+) tx=(?P<transaction_id>\S+) cdr=(?P<cdr_id>\S+)")
        # another transaction of the same station must stay apart
        events += csms.ocpp([2, "m-2", "TransactionEvent", {"eventType": "Started", "seqNo": 0, "timestamp": "t",
                                                             "triggerReason": "CablePluggedIn",
                                                             "transactionInfo": {"transactionId": "TX-43"}}],
                            station="CP-1", ts="2026-03-01T13:00:00Z")
        # the same message id on another station is another exchange
        events += csms.ocpp([3, "m-1", {}], station="CP-9", ts="2026-03-01T10:00:02Z")
        chains = ev.correlate(events)
        self.assertEqual(len(chains), 3)
        main = chains[0]
        self.assertEqual(main["sources"], ["billing", "csms", "gateway"])
        self.assertEqual([e["event_type"] for e in main["events"]],
                         ["auth", "forward", "TransactionEvent", "TransactionEvent.response", "cdr"])
        self.assertEqual((main["first"], main["last"]), ("2026-03-01T09:59:59Z", "2026-03-01T12:00:00Z"))
        self.assertEqual(len(main["keys"]["transaction_id"]), 1)
        self.assertNotIn("TX-42", json.dumps(chains))
        other = [c for c in chains if c is not main]
        self.assertTrue(any(c["events"][0].get("station") == "CP-9" for c in other))

    def test_pseudonyms_differ_between_environments(self):
        a = ev.Normalizer(masker("test"), "s").json_log({"transactionId": "TX-1"})[0]
        b = ev.Normalizer(masker("prod"), "s").json_log({"transactionId": "TX-1"})[0]
        self.assertNotEqual(a.keys["transaction_id"], b.keys["transaction_id"])

    def test_reference_row_has_the_columns_of_migration_0006(self):
        e = ev.Normalizer(masker(), "csms").ocpp(START_201, station="CP-1", ts="2026-03-01T10:00:00Z")[0]
        row = ev.reference_row(e, storage_uri="opensearch://idx/doc", redaction_profile="default")
        sql = (ROOT / "evplatform" / "db" / "migrations" / "0006_runtime_and_audit.sql").read_text(encoding="utf-8")
        table = sql[sql.index("CREATE TABLE runtime.event_references"):].split(");", 1)[0]
        for col in row:
            self.assertIn(col, table)
        self.assertEqual(row["transaction_ref"], e.keys["transaction_id"])
        untimed = ev.Normalizer(masker(), "x").ocpp([2, "a", "Heartbeat", {}])[0]
        with self.assertRaises(ValueError):
            ev.reference_row(untimed, storage_uri="u", redaction_profile="p")


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class Store(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "evi_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def test_store_and_chain(self):
        m = masker()
        gw, csms = ev.Normalizer(m, "gateway"), ev.Normalizer(m, "csms")
        events = gw.json_log({"timestamp": "2026-03-01T09:59:59Z", "event": "auth", "correlationId": "corr-1"})
        events += gw.json_log({"timestamp": "2026-03-01T10:00:00Z", "event": "forward", "correlationId": "corr-1",
                               "transactionId": "TX-42"})
        events += csms.ocpp(START_201, station="CP-1", ts="2026-03-01T10:00:01Z")
        events += csms.ocpp([2, "z", "Heartbeat", {}], station="CP-1")                 # no time: not stored
        events += gw.json_log({"timestamp": "2026-03-01T11:00:00Z", "event": "other", "correlationId": "corr-2"})
        uri = lambda e: f"opensearch://watch/{e.source}/{e.line_sha256[:12]}"  # noqa: E731
        with psycopg.connect(self.url, autocommit=True) as c:
            sid = st.log_source(c, "mixed", "json+ocpp", "opensearch://watch")
            self.assertEqual(st.log_source(c, "mixed", "json+ocpp"), sid)
            self.assertEqual(st.store(c, events, sid, storage_uri=uri, redaction_profile="masking-v1"),
                             {"stored": 4, "duplicates": 0, "without_time": 1})
            self.assertEqual(st.store(c, events, sid, storage_uri=uri, redaction_profile="masking-v1")["duplicates"], 4)
            r = st.chain(c, correlation_id=events[0].keys["correlation_id"])        # bridges to the transaction
            self.assertEqual([e["event_type"] for e in r["events"]], ["auth", "forward", "TransactionEvent"])
            dumped = json.dumps(r)
            for raw in ("corr-1", "TX-42"):
                self.assertNotIn(raw, dumped)
            with self.assertRaises(ValueError):
                st.chain(c)


if __name__ == "__main__":
    unittest.main()
