"""Deterministic rules on OCPP-J traces (plan F8-02) and their measurement on synthetic defects (F8-08).
The rules run on the definitions of the base (use_schemas=False), so the result does not depend on a local copy of the
official schemas; the schema test runs only where that copy and jsonschema are present. The database part runs when
EV_DB_URL is set."""
import os
import sys
import unittest
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from evplatform.audit import findings as fm  # noqa: E402
from evplatform.audit import regression as rg  # noqa: E402
from evplatform.audit import rules  # noqa: E402
from evplatform.audit import synthetic as sy  # noqa: E402

try:
    import psycopg
    from evplatform.db import importer as imp
    from evplatform.db import migrate as mg
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")
MODEL = rules._model(ROOT)

BOOT = [{"frame": [2, "1", "BootNotification", {"reason": "PowerUp",
                                                 "chargingStation": {"model": "M", "vendorName": "V"}}],
         "direction": "to_csms"},
        {"frame": [3, "1", {"currentTime": "2026-01-01T00:00:00Z", "interval": 300, "status": "Accepted"}],
         "direction": "to_station"}]


def run(trace, protocol="ocpp-2.0.1", process=None):
    return rules.audit_trace(trace, protocol, process, "t", ROOT, MODEL, use_schemas=False)


def keys(result):
    return sorted(f.finding_key.split(":", 1)[0] for f in result["findings"])


class Rules(unittest.TestCase):
    def test_clean_exchange_has_no_findings(self):
        r = run(BOOT)
        self.assertEqual(r["findings"], [], [f.title for f in r["findings"]])

    def test_each_rule_fires(self):
        cases = [
            ("frame", [{"frame": [7, "1"]}]),
            ("unknown_action", [{"frame": [2, "1", "NoSuchAction", {}]}]),
            ("required", [{"frame": [2, "1", "BootNotification", {"reason": "PowerUp"}]}, BOOT[1]]),
            ("type", [BOOT[0], {"frame": [3, "1", {"currentTime": "2026-01-01T00:00:00Z", "interval": "often",
                                                   "status": "Accepted"}], "direction": "to_station"}]),
            ("direction", [dict(BOOT[0], direction="to_station"), BOOT[1]]),
            ("unanswered", [BOOT[0]]),
            ("orphan_response", [BOOT[1]]),
        ]
        for rule, trace in cases:
            self.assertIn(rule, keys(run(trace)), rule)

    def test_findings_follow_the_finding_rules(self):
        trace = [{"frame": [2, "1", "BootNotification", {"reason": "Nope"}], "direction": "to_station"}]
        r = run(trace)
        self.assertTrue(r["findings"])
        for f in r["findings"]:
            self.assertEqual(fm.problems(f), [], f.title)
            self.assertNotEqual(f.classification, "confirmed_violation")
            self.assertEqual(f.severity, "informational")

    def test_sequence(self):
        p = MODEL["processes"]["cold-boot"]
        v = p["variants"][0]
        ck = rules.Checker("ocpp-2.0.1", ROOT, MODEL)
        clean = sy.clean_trace(ck, p, v)
        self.assertNotIn("sequence", keys(run(clean, process="cold-boot")))
        self.assertIn(v["id"], run(clean, process="cold-boot")["sequence"]["matches"])

    def test_bad_input(self):
        self.assertIn("error", run("not a list"))
        self.assertIn("error", run([], protocol="ocpp-9"))
        self.assertIn("error", run([], process="no-such-process"))
        self.assertIn("error", run([{"frame": [2, "1", "Heartbeat", {}]}] * (rules.MAX_FRAMES + 1)))

    def test_as_dict_is_plain(self):
        import json
        json.dumps(rules.as_dict(run([BOOT[0]])))


def tx(mid, event, seq, tid="tx-1", trigger="Authorized"):
    return {"frame": [2, mid, "TransactionEvent", {"eventType": event, "seqNo": seq, "timestamp": "2026-01-01T00:00:00Z",
                                                   "triggerReason": trigger, "transactionInfo": {"transactionId": tid}}],
            "direction": "to_csms"}


def ok(mid):
    return {"frame": [3, mid, {}], "direction": "to_station"}


def tx_keys(trace):
    return sorted(k for k in keys(run(trace)) if k.startswith("tx_"))


class Transactions(unittest.TestCase):
    def test_clean_transaction_continuous_numbering_and_retry(self):
        clean = [tx("1", "Started", 5), ok("1"), tx("2", "Updated", 6), ok("2"), tx("3", "Ended", 7), ok("3")]
        self.assertEqual(tx_keys(clean), [])
        r = run(clean)
        self.assertEqual(r["transactions"], {"transactions": 1, "complete_in_trace": 1, "partial": 0, "retries": 0})
        retry = clean[:2] + [tx("2", "Updated", 6), tx("2b", "Updated", 6), ok("2"), ok("2b")] + clean[4:]
        self.assertEqual(tx_keys(retry), [])
        self.assertEqual(run(retry)["transactions"]["retries"], 1)

    def test_rules(self):
        cases = {
            "tx_seqno": [tx("1", "Started", 0), ok("1"), tx("3", "Ended", 2), ok("3")],
            "tx_seqno_duplicate": [tx("1", "Started", 0), ok("1"), tx("2", "Updated", 1), ok("2"),
                                   tx("3", "Updated", 1, trigger="MeterValuePeriodic"), ok("3"),
                                   tx("4", "Ended", 2), ok("4")],
            "tx_event_type": [tx("1", "Started", 0), ok("1"), tx("2", "Ended", 1), ok("2"), tx("3", "Updated", 2),
                              ok("3")],
            "tx_id_reuse": [tx("1", "Started", 0), ok("1"), tx("2", "Ended", 1), ok("2"), tx("3", "Started", 2),
                            ok("3")],
        }
        for rule, trace in cases.items():
            self.assertEqual(tx_keys(trace), [rule], rule)
        f = next(x for x in run(cases["tx_seqno"])["findings"] if x.finding_key.startswith("tx_seqno"))
        self.assertEqual(f.evidence[0].source_ref["tag"], rules.TX_TAGS["tx_seqno"])
        self.assertNotIn("tx-1", f.finding_key + f.title)  # the transaction is numbered, its id is not copied

    def test_partial_transactions_are_not_numbered(self):
        partial = [tx("2", "Updated", 3), ok("2"), tx("3", "Ended", 9), ok("3")]
        self.assertEqual(tx_keys(partial), [])
        self.assertEqual(run(partial)["transactions"]["partial"], 1)
        two = [tx("1", "Started", 0, "a"), ok("1"), tx("2", "Started", 0, "b"), ok("2")]
        self.assertEqual(tx_keys(two), [])

    def test_ocpp_21_cites_its_own_sections(self):
        trace = [tx("1", "Started", 0), ok("1"), tx("3", "Ended", 2), ok("3")]
        r = run(trace, protocol="ocpp-2.1")
        f = next(x for x in r["findings"] if x.finding_key.startswith("tx_seqno"))
        self.assertEqual(f.evidence[0].source_ref["tag"], "[21-P2 E §1.3.2]")
        self.assertEqual(r["transactions"]["complete_in_trace"], 1)


def start16(mid, tid):
    return [{"frame": [2, mid, "StartTransaction", {"connectorId": 1, "idTag": "T", "meterStart": 0,
                                                    "timestamp": "2026-01-01T00:00:00Z"}], "direction": "to_csms"},
            {"frame": [3, mid, {"idTagInfo": {"status": "Accepted"}, "transactionId": tid}], "direction": "to_station"}]


def stop16(mid, tid):
    return [{"frame": [2, mid, "StopTransaction", {"meterStop": 10, "timestamp": "2026-01-01T01:00:00Z",
                                                   "transactionId": tid}], "direction": "to_csms"},
            {"frame": [3, mid, {}], "direction": "to_station"}]


class Transactions16(unittest.TestCase):
    def k(self, trace):
        return sorted(k for k in keys(run(trace, protocol="ocpp-1.6")) if k.startswith("tx"))

    def test_stop_with_the_given_id_is_clean(self):
        self.assertEqual(self.k(start16("1", 7) + stop16("2", 7)), [])
        r = run(start16("1", 7) + stop16("2", 7), protocol="ocpp-1.6")["transactions"]
        self.assertEqual(r, {"transactions_started": 1, "stops": 1, "open_at_end": 0})

    def test_stop_with_another_id_while_one_is_open(self):
        self.assertEqual(self.k(start16("1", 7) + stop16("2", 8)), ["tx16_stop_id"])

    def test_stop_of_a_transaction_started_before_the_trace_is_not_a_finding(self):
        self.assertEqual(self.k(stop16("1", 3)), [])
        self.assertEqual(self.k(start16("1", 7) + stop16("2", 7) + stop16("3", 3)), [])


def tev(mid, ts, seq=3, station="cs1"):
    return {"frame": [2, mid, "TransactionEvent", {"eventType": "Updated", "timestamp": "2026-12-08T10:00:00Z",
                                                   "triggerReason": "MeterValuePeriodic", "seqNo": seq,
                                                   "transactionInfo": {"transactionId": "t1"}}],
            "direction": "to_csms", "station": station, "ts": ts}


def fail(mid, ts):
    return {"frame": [4, mid, "InternalError", "", {}], "direction": "to_station", "station": "cs1", "ts": ts}


def accept(mid, ts):
    return {"frame": [3, mid, {}], "direction": "to_station", "station": "cs1", "ts": ts}


class Retries(unittest.TestCase):
    """E13 retry rules [201-P2 E13.FR.02] to [201-P2 E13.FR.04], with MessageAttempts 3 and MessageAttemptInterval 30."""
    CONF = {"attempts": 3, "interval": 30}

    def keys(self, trace, conf=CONF, protocol="ocpp-2.0.1"):
        r = rules.audit_trace(trace, protocol, None, "t", ROOT, MODEL, use_schemas=False, retry=conf)
        return sorted({f.finding_key.split(":", 1)[0] for f in r["findings"] if f.finding_key.startswith("tx_retry")}), r

    def test_retries_as_the_text_says(self):
        # the example of E13: wait 60 s, resend, wait 120 s, resend; ISO 8601 times work as well as seconds
        good = [tev("a", "2026-12-08T10:00:00Z"), fail("a", "2026-12-08T10:00:01Z"),
                tev("b", "2026-12-08T10:00:31Z"), fail("b", "2026-12-08T10:00:32Z"),
                tev("c", "2026-12-08T10:01:32Z"), accept("c", "2026-12-08T10:01:33Z")]
        found, r = self.keys(good)
        self.assertEqual(found, [])
        self.assertEqual((r["retries"]["checked"], r["retries"]["resent"]), (True, 1))
        self.assertEqual(r["transactions"]["retries"], 2)            # resends are retries, not new events

    def test_each_rule(self):
        early = [tev("a", 0), fail("a", 1), tev("b", 31), fail("b", 32), tev("c", 60), accept("c", 61)]
        self.assertEqual(self.keys(early)[0], ["tx_retry_interval"])          # 28 s, 60 s needed
        too_many = [tev("a", 0), fail("a", 1), tev("b", 40), fail("b", 41), tev("c", 110), fail("c", 111),
                    tev("d", 300), accept("d", 301)]
        self.assertEqual(self.keys(too_many)[0], ["tx_retry_attempts"])
        gave_up = [tev("a", 0), fail("a", 1), tev("n", 5, seq=4), accept("n", 6)]
        self.assertEqual(self.keys(gave_up)[0], ["tx_retry_missing"])
        def no_answer(at):                                                  # failed after MessageTimeout 15 s
            return self.keys([tev("a", 0), tev("b", at), accept("b", at + 1)], {**self.CONF, "message_timeout": 15})[0]
        self.assertEqual(no_answer(40), ["tx_retry_interval"])                  # 25 s after the timeout
        self.assertEqual(no_answer(50), [])                                     # 35 s after the timeout

    def test_not_judged_without_values_time_or_end(self):
        early = [tev("a", 0), fail("a", 1), tev("b", 5), accept("b", 6)]
        found, r = self.keys(early, {})
        self.assertEqual((found, r["retries"]["checked"]), ([], False))
        no_time = [dict(x, ts=None) for x in early]
        found, r = self.keys(no_time)
        self.assertEqual((found, r["retries"]["intervals_without_time"]), ([], 1))
        self.assertEqual(self.keys([tev("a", 0), fail("a", 1)])[0], [])     # still failing at the end of the trace
        r16 = self.keys(early, protocol="ocpp-1.6")[1]["retries"]       # 1.6: the transaction-related messages
        self.assertEqual((r16["checked"], r16["messages"]), (True, 0))        # TransactionEvent is not one of them

    def test_tags_are_the_e13_requirements(self):
        self.assertEqual(rules.RETRY_TAGS["ocpp-2.0.1"]["tx_retry_interval"], "[201-P2 E13.FR.03]")
        _, r = self.keys([tev("a", 0), fail("a", 1), tev("b", 5), accept("b", 6)])
        f = next(x for x in r["findings"] if x.finding_key.startswith("tx_retry_interval"))
        self.assertEqual(f.evidence[0].source_ref["tag"], "[201-P2 E13.FR.03]")


def ev_tx(mid, ts, stamp, seq, offline=None):
    p = {"eventType": "Updated", "timestamp": stamp, "triggerReason": "MeterValuePeriodic", "seqNo": seq,
         "transactionInfo": {"transactionId": "t1"}}
    if offline is not None:
        p["offline"] = offline
    return {"frame": [2, mid, "TransactionEvent", p], "direction": "to_csms", "ts": ts}


def answer(mid, ts):
    return {"frame": [3, mid, {}], "direction": "to_station", "ts": ts}


BOOT_T = [{"frame": [2, "b", "BootNotification", {"reason": "PowerUp",
                                                  "chargingStation": {"model": "M", "vendorName": "V"}}],
           "direction": "to_csms", "ts": "2026-12-08T10:00:00Z"},
          {"frame": [3, "b", {"currentTime": "2026-12-08T10:00:00Z", "interval": 300, "status": "Accepted"}],
           "direction": "to_station", "ts": "2026-12-08T10:00:01Z"}]


def call(mid, action, payload, ts, to="to_csms"):
    return {"frame": [2, mid, action, payload], "direction": to, "ts": ts}


def result(mid, payload, ts, to="to_station"):
    return {"frame": [3, mid, payload], "direction": to, "ts": ts}


def boot(status, interval, ts=0):
    return [call("b", "BootNotification", {"reason": "PowerUp", "chargingStation": {"model": "M", "vendorName": "V"}},
                 ts),
            result("b", {"currentTime": "2026-12-08T10:00:00Z", "interval": interval, "status": status}, ts + 1)]


class Registration(unittest.TestCase):
    """Registration status after BootNotification: B02 (Pending), B03 (Rejected), OCPP 1.6 §4.2."""

    def keys(self, trace, protocol="ocpp-2.0.1"):
        r = rules.audit_trace(trace, protocol, None, "t", ROOT, MODEL, use_schemas=False)
        return sorted({f.finding_key.split(":", 1)[0] for f in r["findings"] if f.finding_key.startswith("boot_")}), r

    def test_pending(self):
        hb = [call("h", "Heartbeat", {}, 10), result("h", {"currentTime": "2026-12-08T10:00:10Z"}, 11)]
        found, r = self.keys(boot("Pending", 60) + hb)
        self.assertEqual(found, ["boot_pending_call", "boot_pending_error"])
        f = next(x for x in r["findings"] if x.finding_key.startswith("boot_pending_error"))
        self.assertEqual(f.evidence[0].source_ref["tag"], "[201-P2 B02.FR.09]")
        refused = [hb[0], {"frame": [4, "h", "SecurityError", "", {}], "direction": "to_station", "ts": 11}]
        self.assertEqual(self.keys(boot("Pending", 60) + refused)[0], ["boot_pending_call"])
        trigger = [call("t", "TriggerMessage", {"requestedMessage": "Heartbeat"}, 5, "to_station"),
                   result("t", {"status": "Accepted"}, 6, "to_csms")]
        self.assertEqual(self.keys(boot("Pending", 60) + trigger + hb)[0], [])           # instructed by the CSMS
        status = [call("n", "StatusNotification", {"timestamp": "2026-12-08T10:00:02Z", "connectorStatus": "Available",
                                                     "evseId": 1, "connectorId": 1}, 2), result("n", {}, 3)]
        self.assertEqual(self.keys(boot("Accepted", 60) + status + hb)[0], [])
        found, r = self.keys(boot("Accepted", 60) + hb)                                # B01.FR.05
        self.assertEqual((found, r["boot"]["accepted_without_status"]), (["boot_no_status"], 1))
        self.assertEqual(self.keys(boot("Accepted", 60))[0], [])                       # nothing else in the trace
        avail = [call("v", "NotifyEvent", {"generatedAt": "2026-12-08T10:00:02Z", "seqNo": 0, "eventData": [
            {"eventId": 1, "timestamp": "2026-12-08T10:00:02Z", "trigger": "Delta", "actualValue": "Available",
             "eventNotificationType": "HardWiredNotification", "component": {"name": "Connector"},
             "variable": {"name": "AvailabilityState"}}]}, 2), result("v", {}, 3)]
        self.assertEqual(self.keys(boot("Accepted", 60) + avail + hb, "ocpp-2.1")[0], [])   # 21-P2 B01.FR.05
        self.assertEqual(self.keys(boot("Accepted", 60) + avail + hb)[0], ["boot_no_status"])
        self.assertEqual(self.keys(boot("Pending", 60) + hb, "ocpp-2.1")[0], ["boot_pending_call", "boot_pending_error"])

    def test_rejected(self):
        hb = [call("h", "Heartbeat", {}, 10), result("h", {"currentTime": "2026-12-08T10:00:10Z"}, 11)]
        found, r = self.keys(boot("Rejected", 300) + hb)
        self.assertEqual(found, ["boot_rejected_call", "boot_rejected_error"])
        self.assertEqual(self.keys(boot("Rejected", 300) + [dict(x, ts=x["ts"] + 400) for x in hb])[0],
                         ["boot_rejected_error"])                                       # after the interval
        csms = [call("g", "GetVariables", {"getVariableData": []}, 20, "to_station")]
        self.assertEqual(self.keys(boot("Rejected", 300) + csms)[0], ["boot_rejected_csms_call"])
        again = [call("b2", "BootNotification", {"reason": "PowerUp",
                                                 "chargingStation": {"model": "M", "vendorName": "V"}}, 10)]
        self.assertEqual(self.keys(boot("Rejected", 300) + again)[0], ["boot_early_retry"])
        self.assertEqual(self.keys(boot("Pending", 300) + again)[0], ["boot_early_retry"])
        self.assertEqual(self.keys(boot("Rejected", 0) + again)[0], [])                 # the station chooses
        no_time = [dict(x, ts=None) for x in hb]
        found, r = self.keys(boot("Rejected", 300) + no_time)
        self.assertEqual((found, r["boot"]["without_time"]), (["boot_rejected_error"], 1))

    def test_in_flight_and_remote_start_while_pending(self):
        req = boot("Accepted", 60)[0]
        found, r = self.keys([req, call("h", "Heartbeat", {}, 1), boot("Accepted", 60)[1]])
        self.assertEqual(found, ["boot_in_flight"])
        f = next(x for x in r["findings"] if x.finding_key.startswith("boot_in_flight"))
        self.assertEqual(f.evidence[0].source_ref["tag"], "[201-P2 B01.FR.08]")
        start = [call("r", "RequestStartTransaction", {"remoteStartId": 1, "idToken": {"idToken": "A", "type": "ISO14443"}},
                      5, "to_station")]
        found, r = self.keys(boot("Pending", 60) + start + [result("r", {"status": "Accepted"}, 6, "to_csms")])
        self.assertEqual(found, ["boot_pending_remote"])
        self.assertEqual(self.keys(boot("Pending", 60) + start + [result("r", {"status": "Rejected"}, 6, "to_csms")])[0],
                         [])                                                             # B02.FR.05

    def test_ocpp16_pending(self):
        b16 = [call("b", "BootNotification", {"chargePointModel": "M", "chargePointVendor": "V"}, 0),
               result("b", {"currentTime": "2026-12-08T10:00:00Z", "interval": 300, "status": "Pending"}, 1)]
        hb = [call("h", "Heartbeat", {}, 10), result("h", {"currentTime": "2026-12-08T10:00:10Z"}, 11)]
        found, r = self.keys(b16 + hb, "ocpp-1.6")
        self.assertEqual(found, ["boot_pending_call"])                                   # no SecurityError rule in 1.6
        self.assertEqual(r["findings"][0].evidence[0].source_ref["tag"], "[16 §4.2]")
        get_report = [call("g", "GetBaseReport", {"requestId": 1, "reportBase": "FullInventory"}, 5, "to_station")]
        self.assertEqual(self.keys(b16 + get_report + hb, "ocpp-1.6")[0], ["boot_pending_call"])   # not in 1.6
        trigger = [call("t", "TriggerMessage", {"requestedMessage": "Heartbeat"}, 5, "to_station")]
        self.assertEqual(self.keys(b16 + trigger + hb, "ocpp-1.6")[0], [])
        remote = [call("r", "RemoteStartTransaction", {"idTag": "A"}, 5, "to_station")]
        self.assertEqual(self.keys(b16 + remote, "ocpp-1.6")[0], ["boot_pending_remote"])

    def test_ocpp16_rejected(self):
        b16 = [call("b", "BootNotification", {"chargePointModel": "M", "chargePointVendor": "V"}, 0),
               result("b", {"currentTime": "2026-12-08T10:00:00Z", "interval": 300, "status": "Rejected"}, 1),
               call("h", "Heartbeat", {}, 10), result("h", {"currentTime": "2026-12-08T10:00:10Z"}, 11)]
        found, r = self.keys(b16, "ocpp-1.6")
        self.assertEqual(found, ["boot_rejected_call"])
        f = next(x for x in r["findings"] if x.finding_key.startswith("boot_rejected_call"))
        self.assertEqual(f.evidence[0].source_ref["tag"], "[16 §4.2]")


class TransactionMessages16(unittest.TestCase):
    """OCPP 1.6 transaction-related messages: chronological order [16 §3.7], retries [16 §3.7.1]."""

    def keys(self, trace, retry=None):
        r = rules.audit_trace(trace, "ocpp-1.6", None, "t", ROOT, MODEL, use_schemas=False, retry=retry)
        return sorted({f.finding_key.split(":", 1)[0] for f in r["findings"] if f.finding_key.startswith("tx16_")}), r

    START = call("s", "StartTransaction", {"connectorId": 1, "idTag": "A", "meterStart": 0,
                                           "timestamp": "2026-12-08T10:00:00Z"}, 0)

    def meter(self, mid, stamp, ts):
        return call(mid, "MeterValues", {"connectorId": 1, "transactionId": 7, "meterValue": [
            {"timestamp": stamp, "sampledValue": [{"value": "1"}]}]}, ts)

    def stop(self, mid, stamp, ts):
        return call(mid, "StopTransaction", {"transactionId": 7, "meterStop": 5, "timestamp": stamp}, ts)

    def test_order(self):
        good = [self.START, result("s", {"transactionId": 7, "idTagInfo": {"status": "Accepted"}}, 1),
                self.meter("m", "2026-12-08T10:05:00Z", 2), result("m", {}, 3),
                self.stop("e", "2026-12-08T10:09:00Z", 4), result("e", {}, 5)]
        found, r = self.keys(good)
        self.assertEqual((found, r["order"]["checked"]), ([], 3))
        late = good[:2] + [self.stop("e", "2026-12-08T10:09:00Z", 2), result("e", {}, 3),
                           self.meter("m", "2026-12-08T10:05:00Z", 4), result("m", {}, 5)]
        found, r = self.keys(late)
        self.assertEqual(found, ["tx16_order"])
        f = next(x for x in r["findings"] if x.finding_key.startswith("tx16_order"))
        self.assertEqual(f.evidence[0].source_ref["tag"], "[16 §3.7]")
        self.assertFalse(rules.audit_trace(good, "ocpp-2.0.1", None, "t", ROOT, MODEL,
                                           use_schemas=False)["order"]["checked"])

    def test_retries(self):
        stop = self.stop("a", "2026-12-08T10:09:00Z", 0)
        early = [stop, {"frame": [4, "a", "InternalError", "", {}], "direction": "to_station", "ts": 1},
                 dict(stop, frame=[2, "b"] + stop["frame"][2:], ts=6), result("b", {}, 7)]
        found, r = self.keys(early, {"attempts": 3, "interval": 60})
        self.assertEqual(found, ["tx16_retry_interval"])
        f = next(x for x in r["findings"] if x.finding_key.startswith("tx16_retry_interval"))
        self.assertEqual((f.evidence[0].source_ref["tag"], f.confidence), ("[16 §3.7.1]", 0.5))
        self.assertIn("TransactionMessageRetryInterval", f.title)
        self.assertFalse(self.keys(early)[1]["retries"]["checked"])


class RemoteControl(unittest.TestCase):
    """Remote start (F01) and stop (F03) of OCPP 2.0.1 and 2.1; OCPP 1.6 §5.11 and §5.12."""
    TOKEN = {"idToken": "remote", "type": "Central"}

    def keys(self, trace, protocol="ocpp-2.0.1"):
        r = rules.audit_trace(trace, protocol, None, "t", ROOT, MODEL, use_schemas=False)
        return sorted({f.finding_key.split(":", 1)[0] for f in r["findings"]
                       if f.finding_key.startswith("remote_")}), r

    def tag(self, r, rule):
        f = next(x for x in r["findings"] if x.finding_key.startswith(rule))
        return f.evidence[0].source_ref["tag"], f.confidence

    def event(self, mid, kind, reason, info=None, token=None, evse=None):
        p = {"eventType": kind, "timestamp": "2026-12-08T10:00:00Z", "triggerReason": reason, "seqNo": 0,
             "transactionInfo": dict({"transactionId": "t1"}, **(info or {}))}
        if token:
            p["idToken"] = token
        if evse:
            p["evse"] = {"id": evse}
        return [call(mid, "TransactionEvent", p, 0), result(mid, {}, 0)]

    def start(self, status="Accepted", evse=None, answer=None):
        req = {"remoteStartId": 7, "idToken": self.TOKEN}
        if evse:
            req["evseId"] = evse
        return [call("rs", "RequestStartTransaction", req, 0, "to_station"),
                result("rs", dict({"status": status}, **(answer or {})), 0, "to_csms")]

    def test_remote_start(self):
        good = self.start() + self.event("e1", "Started", "RemoteStart", {"remoteStartId": 7}, self.TOKEN)
        found, r = self.keys(good)
        self.assertEqual((found, r["remote"]["starts"], r["remote"]["starts_unmatched"]), ([], 1, 0))
        bad = self.start(evse=1) + self.event("e1", "Started", "Authorized", {"remoteStartId": 8},
                                              {"idToken": "other", "type": "Central"})
        found, r = self.keys(bad)
        self.assertEqual(found, ["remote_start_id", "remote_start_token", "remote_start_trigger"])
        self.assertEqual(self.tag(r, "remote_start_trigger"), ("[201-P2 F01.FR.19]", 0.9))
        self.assertEqual(self.tag(r, "remote_start_id")[0], "[201-P2 F01.FR.25]")
        self.assertEqual(self.tag(r, "remote_start_token")[0], "[201-P2 F01.FR.04]")
        self.assertEqual(self.keys(self.start("Rejected") + bad[2:])[0], [])         # no remote start to follow
        later = self.start() + self.event("e1", "Started", "RemoteStart", {"remoteStartId": 7})
        self.assertEqual(self.keys(later)[0], [])          # the idToken may come in a later event [201-P2 E §1.5]
        other = self.start(evse=2) + self.event("e1", "Started", "Authorized", evse=1)
        self.assertEqual(self.keys(other)[0], [])          # a local start on another EVSE
        named = self.start(answer={"transactionId": "t1"}) + self.event("e1", "Updated", "CablePluggedIn")
        self.assertEqual(self.keys(named)[0], ["remote_start_id", "remote_start_trigger"])   # F01.FR.13
        found, r = self.keys(self.start() + self.event("e1", "Started", "Authorized"), "ocpp-2.1")
        self.assertEqual(self.tag(r, "remote_start_trigger"), ("[21-P2 F01.FR.19]", 0.6))

    def test_remote_start_on_an_inoperative_evse(self):
        def status(mid, value, connector=1):
            return [call(mid, "StatusNotification", {"timestamp": "2026-12-08T10:00:00Z", "connectorStatus": value,
                                                     "evseId": 1, "connectorId": connector}, 0), result(mid, {}, 0)]
        found, r = self.keys(status("s1", "Faulted") + self.start(evse=1))
        self.assertEqual(found, ["remote_start_unavailable"])
        self.assertEqual(self.tag(r, "remote_start_unavailable")[0], "[201-P2 F01.FR.23]")
        self.assertEqual(self.keys(status("s1", "Faulted") + self.start("Rejected", evse=1))[0], [])
        mixed = status("s1", "Unavailable") + status("s2", "Available", 2) + self.start(evse=1)
        self.assertEqual(self.keys(mixed)[0], [])          # one connector of the EVSE is still operative
        self.assertEqual(self.keys(status("s1", "Unavailable") + self.start())[0], [])   # no evseId in the request

    def stop(self, status, tx="t1"):
        return [call("st", "RequestStopTransaction", {"transactionId": tx}, 0, "to_station"),
                result("st", {"status": status}, 0, "to_csms")]

    def test_remote_stop(self):
        started = self.event("e1", "Started", "Authorized")
        good = started + self.stop("Accepted") + self.event("e2", "Ended", "RemoteStop", {"stoppedReason": "Remote"})
        found, r = self.keys(good)
        self.assertEqual((found, r["remote"]["stops"], r["remote"]["stops_unmatched"]), ([], 1, 0))
        two_step = (started + self.stop("Accepted") + self.event("e2", "Updated", "RemoteStop")
                    + self.event("e3", "Ended", "EVCommunicationLost", {"stoppedReason": "EVDisconnected"}))
        self.assertEqual(self.keys(two_step)[0], [])       # TxStopPoint EVConnected [201-P2 F03.FR.02]
        found, r = self.keys(started + self.stop("Rejected"))
        self.assertEqual(found, ["remote_stop_answer"])
        self.assertEqual(self.tag(r, "remote_stop_answer"), ("[201-P2 F03.FR.07]", 0.7))
        ended = started + self.event("e2", "Ended", "StopAuthorized") + self.stop("Accepted")
        found, r = self.keys(ended)
        self.assertEqual(self.tag(r, "remote_stop_answer"), ("[201-P2 F03.FR.08]", 0.8))
        self.assertEqual(self.keys(self.stop("Rejected") + self.stop("Accepted"))[0], [])   # unknown transaction
        offline = started + self.stop("Rejected") + self.event("e2", "Ended", "StopAuthorized")
        offline[-2]["frame"][3]["offline"] = True
        self.assertEqual(self.keys(offline)[0], [])        # it had ended while the station was offline
        found, r = self.keys(started + self.stop("Accepted") + self.event("e2", "Ended", "StopAuthorized"))
        self.assertEqual(found, ["remote_stop_trigger"])
        self.assertEqual(self.tag(r, "remote_stop_trigger")[0], "[201-P2 F03.FR.02]")
        found, r = self.keys(started + self.stop("Accepted") + self.event("e2", "Ended", "RemoteStop"))
        self.assertEqual((found, self.tag(r, "remote_stop_trigger")[0]), (["remote_stop_trigger"],
                                                                            "[201-P2 F03.FR.03]"))

    def test_ocpp16(self):
        def start_tx(tag):
            return [call("s", "StartTransaction", {"connectorId": 1, "idTag": tag, "meterStart": 0,
                                                   "timestamp": "2026-12-08T10:00:00Z"}, 0),
                    result("s", {"idTagInfo": {"status": "Accepted"}, "transactionId": 5}, 0)]

        def remote(action, payload, status="Accepted"):
            return [call("r", action, payload, 0, "to_station"), result("r", {"status": status}, 0, "to_csms")]
        stop_tx = [call("p", "StopTransaction", {"meterStop": 1, "timestamp": "2026-12-08T10:00:00Z",
                                                 "transactionId": 5}, 0), result("p", {}, 0)]
        heartbeat = [call("h", "Heartbeat", {}, 0), result("h", {"currentTime": "2026-12-08T10:00:00Z"}, 0)]
        rs = remote("RemoteStartTransaction", {"idTag": "remote", "connectorId": 1})
        self.assertEqual(self.keys(rs + start_tx("remote"), "ocpp-1.6")[0], [])
        found, r = self.keys(rs + start_tx("other"), "ocpp-1.6")
        self.assertEqual((found, self.tag(r, "remote_start_token")), (["remote_start_token"], ("[16 §5.11]", 0.8)))
        stop = remote("RemoteStopTransaction", {"transactionId": 5})
        self.assertEqual(self.keys(start_tx("a") + stop + stop_tx, "ocpp-1.6")[0], [])
        found, r = self.keys(start_tx("a") + stop_tx + stop, "ocpp-1.6")
        self.assertEqual((found, self.tag(r, "remote_stop_answer")), (["remote_stop_answer"], ("[16 §5.12]", 0.8)))
        found, r = self.keys(start_tx("a") + stop + heartbeat, "ocpp-1.6")
        self.assertEqual((found, self.tag(r, "remote_stop_missing")), (["remote_stop_missing"], ("[16 §5.12]", 0.5)))
        self.assertEqual(self.keys(start_tx("a") + stop, "ocpp-1.6")[0], [])      # the trace ends after the answer


class StationState(unittest.TestCase):
    """Reservations (H01) and availability (G03, G04) of OCPP 2.0.1 and 2.1; OCPP 1.6 §5.13 and §5.2."""
    TOKEN = {"idToken": "driver", "type": "ISO14443"}

    def keys(self, trace, protocol="ocpp-2.0.1"):
        r = rules.audit_trace(trace, protocol, None, "t", ROOT, MODEL, use_schemas=False)
        return sorted({f.finding_key.split(":", 1)[0] for f in r["findings"]
                       if f.finding_key.startswith(("reserve_", "availability_"))}), r

    def tag(self, r, rule):
        f = next(x for x in r["findings"] if x.finding_key.startswith(rule))
        return f.evidence[0].source_ref["tag"], f.confidence

    def status(self, mid, value, evse=1, connector=1):
        return [call(mid, "StatusNotification", {"timestamp": "2026-12-08T10:00:00Z", "connectorStatus": value,
                                                 "evseId": evse, "connectorId": connector}, 0), result(mid, {}, 0)]

    def reserve(self, answer, evse=1, rid=5):
        req = {"id": rid, "expiryDateTime": "2026-12-08T12:00:00Z", "idToken": self.TOKEN}
        if evse is not None:
            req["evseId"] = evse
        return [call("rn", "ReserveNow", req, 0, "to_station"), result("rn", {"status": answer}, 0, "to_csms")]

    def heartbeat(self, mid="h"):
        return [call(mid, "Heartbeat", {}, 0), result(mid, {"currentTime": "2026-12-08T10:00:00Z"}, 0)]

    def event(self, mid, kind, extra=None):
        p = dict({"eventType": kind, "timestamp": "2026-12-08T10:30:00Z", "triggerReason": "Authorized", "seqNo": 0,
                  "transactionInfo": {"transactionId": "t1"}}, **(extra or {}))
        return [call(mid, "TransactionEvent", p, 0), result(mid, {}, 0)]

    def test_reserve_answer(self):
        for value, want, sec in (("Faulted", "Faulted", "H01.FR.12"), ("Unavailable", "Unavailable", "H01.FR.14"),
                                 ("Occupied", "Occupied", "H01.FR.11"), ("Reserved", "Occupied", "H01.FR.11")):
            found, r = self.keys(self.status("s", value) + self.reserve("Accepted"))
            self.assertIn("reserve_answer", found, value)
            self.assertEqual(self.tag(r, "reserve_answer"), (f"[201-P2 {sec}]", 0.9))
            self.assertEqual(self.keys(self.status("s", value) + self.reserve(want))[0], [], value)
            self.assertEqual(self.keys(self.status("s", value) + self.reserve("Rejected"))[0], [], value)
        mixed = self.status("s1", "Faulted") + self.status("s2", "Available", connector=2) + self.reserve("Accepted")
        self.assertEqual(self.keys(mixed)[0], [])
        again = self.reserve("Accepted") + self.status("s", "Reserved") + self.reserve("Accepted")
        self.assertEqual(self.keys(again)[0], [])          # the same id replaces the reservation [H01.FR.02]
        found, r = self.keys(self.status("s", "Faulted") + self.reserve("Accepted"), "ocpp-2.1")
        self.assertEqual(self.tag(r, "reserve_answer")[0], "[21-P2 H01.FR.12]")

    def test_reserve_reported_and_removed(self):
        free = self.status("s", "Available") + self.reserve("Accepted")
        self.assertEqual(self.keys(free + self.status("s2", "Reserved") + self.heartbeat())[0], [])
        found, r = self.keys(free + self.heartbeat())
        self.assertEqual((found, self.tag(r, "reserve_status")), (["reserve_status"], ("[201-P2 H01.FR.23]", 0.5)))
        self.assertEqual(self.keys(free)[0], [])            # the trace ends after the answer
        reserved = free + self.status("s2", "Reserved")
        found, r = self.keys(reserved + self.status("s3", "Unavailable") + self.heartbeat())
        self.assertEqual((found, self.tag(r, "reserve_not_removed")[0]), (["reserve_not_removed"],
                                                                            "[201-P2 H01.FR.17]"))
        removed = [call("u", "ReservationStatusUpdate", {"reservationId": 5, "reservationUpdateStatus": "Removed"}, 0),
                   result("u", {}, 0)]
        self.assertEqual(self.keys(reserved + self.status("s3", "Faulted") + removed)[0], [])

    def test_reservation_id_in_the_transaction(self):
        found, r = self.keys(self.reserve("Accepted", evse=None) + self.event("e1", "Started", {"idToken": self.TOKEN}))
        self.assertEqual((found, self.tag(r, "reserve_id_missing")), (["reserve_id_missing"],
                                                                     ("[201-P2 H01.FR.15]", 0.7)))
        good = self.reserve("Accepted", evse=None) + self.event("e1", "Started", {"idToken": self.TOKEN,
                                                                                  "reservationId": 5})
        self.assertEqual(self.keys(good)[0], [])
        other = self.reserve("Accepted", evse=None) + self.event("e1", "Started",
                                                                 {"idToken": {"idToken": "x", "type": "ISO14443"}})
        self.assertEqual(self.keys(other)[0], [])
        late = self.reserve("Accepted", evse=None) + self.event("e1", "Started", {"idToken": self.TOKEN,
                                                                                  "timestamp": "2026-12-08T13:00:00Z"})
        self.assertEqual(self.keys(late)[0], [])            # the reservation had expired

    def change(self, kind, answer, evse=1):
        req = {"operationalStatus": kind}
        if evse is not None:
            req["evse"] = {"id": evse}
        return [call("ca", "ChangeAvailability", req, 0, "to_station"), result("ca", {"status": answer}, 0, "to_csms")]

    def test_availability(self):
        found, r = self.keys(self.status("s", "Unavailable") + self.change("Inoperative", "Rejected"))
        self.assertEqual((found, self.tag(r, "availability_answer")), (["availability_answer"],
                                                                      ("[201-P2 G03.FR.03]", 0.7)))
        found, r = self.keys(self.status("s", "Available") + self.change("Operative", "Scheduled", None))
        self.assertEqual(self.tag(r, "availability_answer")[0], "[201-P2 G04.FR.04]")
        running = self.status("s", "Occupied") + self.event("e1", "Started", {"evse": {"id": 1}})
        found, r = self.keys(running + self.change("Inoperative", "Accepted"))
        self.assertEqual((found, self.tag(r, "availability_scheduled")[0]), (["availability_scheduled"],
                                                                            "[201-P2 G03.FR.05]"))
        self.assertEqual(self.keys(running + self.change("Inoperative", "Scheduled"))[0], [])
        self.assertEqual(self.keys(running + self.change("Inoperative", "Accepted", 2))[0], [])   # another EVSE
        found, r = self.keys(running + self.change("Inoperative", "Accepted", None))
        self.assertEqual(self.tag(r, "availability_scheduled")[0], "[201-P2 G04.FR.06]")
        ended = running + self.event("e2", "Ended") + self.change("Inoperative", "Accepted")
        self.assertEqual(self.keys(ended + self.status("s2", "Unavailable"))[0], [])
        found, r = self.keys(ended + self.heartbeat())
        self.assertEqual((found, self.tag(r, "availability_status")), (["availability_status"],
                                                                      ("[201-P2 G03.FR.04]", 0.5)))
        self.assertEqual(self.keys(self.change("Inoperative", "Accepted") + self.heartbeat())[0], [])   # unknown

    def test_ocpp16(self):
        def status(mid, value, connector=1):
            return [call(mid, "StatusNotification", {"connectorId": connector, "errorCode": "NoError",
                                                     "status": value}, 0), result(mid, {}, 0)]
        reserve = [call("rn", "ReserveNow", {"connectorId": 1, "expiryDate": "2026-12-08T12:00:00Z", "idTag": "a",
                                             "reservationId": 5}, 0, "to_station")]
        found, r = self.keys(status("s", "Faulted") + reserve + [result("rn", {"status": "Accepted"}, 0, "to_csms")],
                             "ocpp-1.6")
        self.assertEqual((found, self.tag(r, "reserve_answer")), (["reserve_answer"], ("[16 §5.13]", 0.9)))
        start = [call("st", "StartTransaction", {"connectorId": 1, "idTag": "a", "meterStart": 0,
                                                "timestamp": "2026-12-08T10:00:00Z"}, 0),
                 result("st", {"idTagInfo": {"status": "Accepted"}, "transactionId": 9}, 0)]
        accepted = reserve + [result("rn", {"status": "Accepted"}, 0, "to_csms")]
        found, r = self.keys(accepted + start, "ocpp-1.6")
        self.assertEqual((found, self.tag(r, "reserve_id_missing")), (["reserve_id_missing"], ("[16 §5.13]", 0.8)))
        start[0]["frame"][3]["reservationId"] = 5
        self.assertEqual(self.keys(accepted + start, "ocpp-1.6")[0], [])

        def change(kind, answer, connector=1):
            return [call("ca", "ChangeAvailability", {"connectorId": connector, "type": kind}, 0, "to_station"),
                    result("ca", {"status": answer}, 0, "to_csms")]
        found, r = self.keys(start + change("Inoperative", "Accepted"), "ocpp-1.6")
        self.assertEqual((found, self.tag(r, "availability_scheduled")), (["availability_scheduled"],
                                                                         ("[16 §5.2]", 0.7)))
        found, _ = self.keys(status("s", "Unavailable") + change("Inoperative", "Rejected"), "ocpp-1.6")
        self.assertEqual(found, ["availability_answer"])
        heartbeat = [call("h", "Heartbeat", {}, 0), result("h", {"currentTime": "2026-12-08T10:00:00Z"}, 0)]
        found, _ = self.keys(status("s", "Available") + change("Inoperative", "Accepted") + heartbeat, "ocpp-1.6")
        self.assertEqual(found, ["availability_status"])


class StationControl(unittest.TestCase):
    """Reset with a transaction (B12), TriggerMessage (F06), deauthorisation (E05); OCPP 1.6 §5.14 and §5.17."""

    def keys(self, trace, protocol="ocpp-2.0.1"):
        r = rules.audit_trace(trace, protocol, None, "t", ROOT, MODEL, use_schemas=False)
        return sorted({f.finding_key.split(":", 1)[0] for f in r["findings"]
                       if f.finding_key.startswith(("reset_", "trigger_", "deauth_"))}), r

    def tag(self, r, rule):
        f = next(x for x in r["findings"] if x.finding_key.startswith(rule))
        return f.evidence[0].source_ref["tag"], f.confidence

    def event(self, mid, kind, reason="Authorized", info=None, evse=None, answer=None):
        p = {"eventType": kind, "timestamp": "2026-12-08T10:00:00Z", "triggerReason": reason, "seqNo": 0,
             "transactionInfo": dict({"transactionId": "t1"}, **(info or {}))}
        if evse:
            p["evse"] = {"id": evse}
        return [call(mid, "TransactionEvent", p, 0), result(mid, answer or {}, 0)]

    def reset(self, kind, answer, evse=None):
        req = dict({"type": kind}, **({"evseId": evse} if evse else {}))
        return [call("r", "Reset", req, 0, "to_station"), result("r", {"status": answer}, 0, "to_csms")]

    def heartbeat(self, mid="h"):
        return [call(mid, "Heartbeat", {}, 0), result(mid, {"currentTime": "2026-12-08T10:00:00Z"}, 0)]

    def test_reset(self):
        started = self.event("e1", "Started", evse=1)
        found, r = self.keys(started + self.reset("OnIdle", "Accepted"))
        self.assertEqual((found, self.tag(r, "reset_answer")), (["reset_answer"], ("[201-P2 B12.FR.01]", 0.8)))
        self.assertEqual(self.keys(started + self.reset("OnIdle", "Scheduled"))[0], [])
        self.assertEqual(self.keys(self.reset("OnIdle", "Accepted"))[0], [])          # no transaction
        self.assertEqual(self.keys(started + self.reset("OnIdle", "Accepted", evse=2))[0], [])   # another EVSE
        found, r = self.keys(started + self.reset("Immediate", "Scheduled"))
        self.assertEqual(self.tag(r, "reset_answer")[0], "[201-P2 B12.FR.02]")
        good = started + self.reset("Immediate", "Accepted") + self.event(
            "e2", "Ended", "ResetCommand", {"stoppedReason": "ImmediateReset"})
        self.assertEqual(self.keys(good)[0], [])
        found, r = self.keys(started + self.reset("Immediate", "Accepted") + self.event("e2", "Ended"))
        self.assertEqual((found, self.tag(r, "reset_tx_end")), (["reset_tx_end"], ("[201-P2 B12.FR.04]", 0.8)))
        found, r = self.keys(started + self.reset("Immediate", "Accepted", evse=1) + self.event(
            "e2", "Ended", "ResetCommand"), "ocpp-2.1")
        self.assertEqual(self.tag(r, "reset_tx_end")[0], "[21-P2 B12.FR.08]")

    def trigger(self, message, answer, mid="tm"):
        return [call(mid, "TriggerMessage", {"requestedMessage": message}, 0, "to_station"),
                result(mid, {"status": answer}, 0, "to_csms")]

    def test_trigger(self):
        early = self.trigger("Heartbeat", "Accepted")
        early = early[:1] + self.heartbeat() + early[1:]
        found, r = self.keys(early)
        self.assertEqual((found, self.tag(r, "trigger_order")), (["trigger_order"], ("[201-P2 F06.FR.04]", 0.5)))
        self.assertEqual(self.keys(self.trigger("Heartbeat", "Accepted") + self.heartbeat())[0], [])
        status = [call("s", "StatusNotification", {"timestamp": "2026-12-08T10:00:00Z", "connectorStatus":
                                                   "Available", "evseId": 1, "connectorId": 1}, 0), result("s", {}, 0)]
        found, r = self.keys(self.trigger("LogStatusNotification", "Accepted") + status)
        self.assertEqual((found, self.tag(r, "trigger_missing")), (["trigger_missing"], ("[201-P2 F06.FR.10]", 0.5)))
        self.assertEqual(self.keys(self.trigger("LogStatusNotification", "Rejected") + status)[0], [])
        self.assertEqual(self.keys(self.trigger("LogStatusNotification", "Accepted"))[0], [])   # trace ends
        self.assertEqual(self.keys(self.trigger("TransactionEvent", "Accepted") + status)[0], [])   # no transaction
        found, r = self.keys(BOOT + self.trigger("BootNotification", "Accepted"))
        self.assertEqual((found, self.tag(r, "trigger_boot")), (["trigger_boot"], ("[201-P2 F06.FR.17]", 0.9)))
        self.assertEqual(self.keys(BOOT + self.trigger("BootNotification", "Rejected"))[0], [])

    def test_deauthorised(self):
        refused = self.event("e1", "Started", answer={"idTokenInfo": {"status": "Invalid"}})
        good = refused + self.event("e2", "Ended", "Deauthorized", {"stoppedReason": "DeAuthorized"})
        self.assertEqual(self.keys(good)[0], [])
        found, r = self.keys(refused + self.event("e2", "Ended", "Deauthorized"))
        self.assertEqual((found, self.tag(r, "deauth_stop")), (["deauth_stop"], ("[201-P2 E05.FR.10]", 0.7)))
        self.assertEqual(self.keys(refused + self.event("e2", "Ended", "EVDeparted"))[0], [])   # StopTxOnInvalidId
        accepted = self.event("e1", "Started", answer={"idTokenInfo": {"status": "Accepted"}})
        self.assertEqual(self.keys(accepted + self.event("e2", "Ended", "Deauthorized"))[0], [])

    def test_ocpp16(self):
        start = [call("st", "StartTransaction", {"connectorId": 1, "idTag": "a", "meterStart": 0,
                                                "timestamp": "2026-12-08T10:00:00Z"}, 0),
                 result("st", {"idTagInfo": {"status": "Accepted"}, "transactionId": 9}, 0)]
        stop = [call("sp", "StopTransaction", {"meterStop": 1, "timestamp": "2026-12-08T10:00:00Z",
                                               "transactionId": 9}, 0), result("sp", {}, 0)]
        boot16 = [call("b", "BootNotification", {"chargePointModel": "M", "chargePointVendor": "V"}, 0),
                  result("b", {"currentTime": "2026-12-08T10:00:00Z", "interval": 300, "status": "Accepted"}, 0)]
        soft = self.reset("Soft", "Accepted")
        self.assertEqual(self.keys(start + soft + stop + boot16, "ocpp-1.6")[0], [])
        found, r = self.keys(start + soft + boot16, "ocpp-1.6")
        self.assertEqual((found, self.tag(r, "reset_tx_end")), (["reset_tx_end"], ("[16 §5.14]", 0.7)))
        self.assertEqual(self.keys(start + self.reset("Hard", "Accepted") + boot16, "ocpp-1.6")[0], [])
        early = self.trigger("Heartbeat", "Accepted")
        found, r = self.keys(early[:1] + self.heartbeat() + early[1:], "ocpp-1.6")
        self.assertEqual((found, self.tag(r, "trigger_order")), (["trigger_order"], ("[16 §5.17]", 0.5)))


class DeviceModel(unittest.TestCase):
    """GetVariables and SetVariables (B05, B06), GetBaseReport (B07), firmware status (L01); OCPP 1.6 §5.3, §5.8."""

    def keys(self, trace, protocol="ocpp-2.0.1"):
        r = rules.audit_trace(trace, protocol, None, "t", ROOT, MODEL, use_schemas=False)
        return sorted({f.finding_key.split(":", 1)[0] for f in r["findings"]
                       if f.finding_key.startswith(("variables_", "report_", "firmware_", "config_"))}), r

    def tag(self, r, rule):
        f = next(x for x in r["findings"] if x.finding_key.startswith(rule))
        return f.evidence[0].source_ref["tag"], f.confidence

    @staticmethod
    def cv(name="OCPPCommCtrlr", variable="HeartbeatInterval", **extra):
        return dict({"component": {"name": name}, "variable": {"name": variable}}, **extra)

    def exchange(self, action, asked, results):
        lists = rules.VARIABLE_LISTS[action]
        return [call("v", action, {lists[0]: asked}, 0, "to_station"),
                result("v", {lists[1]: results}, 0, "to_csms")]

    def test_messages_are_in_the_base(self):
        """The device model and configuration messages have definitions, so their fields are checked (2026-12-09)."""
        for protocol, names in (("ocpp-2.0.1", ("GetVariables", "GetVariablesResponse", "SetVariables",
                                                "SetVariablesResponse", "GetBaseReport", "GetBaseReportResponse",
                                                "GetReport", "GetReportResponse", "NotifyReport",
                                                "NotifyReportResponse")),
                                ("ocpp-2.1", ("GetVariables", "GetVariablesResponse", "SetVariables",
                                              "SetVariablesResponse", "GetBaseReport", "GetBaseReportResponse",
                                              "GetReport", "GetReportResponse", "NotifyReport", "NotifyReportResponse")),
                                ("ocpp-1.6", ("GetConfiguration", "GetConfigurationConf", "ChangeConfiguration",
                                              "ChangeConfigurationConf"))):
            for name in names:
                self.assertIn(f"{protocol}/{name}", MODEL["messages"])
        ok = self.exchange("GetVariables", [self.cv()], [self.cv(attributeStatus="Accepted", attributeValue="60")])
        r = rules.audit_trace(ok, "ocpp-2.0.1", None, "t", ROOT, MODEL, use_schemas=False)
        self.assertEqual([f.finding_key for f in r["findings"]], [])
        missing = rules.audit_trace([call("b", "GetBaseReport", {"requestId": 1}, 0, "to_station"),
                                     result("b", {"status": "Accepted"}, 0, "to_csms")],
                                    "ocpp-2.0.1", None, "t", ROOT, MODEL, use_schemas=False)
        self.assertIn("required", {f.finding_key.split(":", 1)[0] for f in missing["findings"]})
        conf = rules.audit_trace([call("c", "ChangeConfiguration", {"key": "HeartbeatInterval"}, 0, "to_station"),
                                  result("c", {"status": "Accepted"}, 0, "to_csms")],
                                 "ocpp-1.6", None, "t", ROOT, MODEL, use_schemas=False)
        self.assertIn("required", {f.finding_key.split(":", 1)[0] for f in conf["findings"]})

    def test_variables(self):
        ok = self.exchange("GetVariables", [self.cv()], [self.cv(attributeStatus="Accepted", attributeValue="60")])
        self.assertEqual(self.keys(ok)[0], [])
        found, r = self.keys(self.exchange("GetVariables", [self.cv(), self.cv(variable="WebSocketPingInterval")],
                                           [self.cv(attributeStatus="Accepted", attributeValue="60")]))
        self.assertEqual((found, self.tag(r, "variables_count")), (["variables_count"], ("[201-P2 B06.FR.01]", 0.9)))
        found, r = self.keys(self.exchange("SetVariables", [self.cv(attributeValue="60")],
                                           [self.cv(variable="Other", attributeStatus="Accepted")]))
        self.assertEqual((found, self.tag(r, "variables_match")[0]), (["variables_match"], "[201-P2 B05.FR.02]"))
        found, r = self.keys(self.exchange("SetVariables", [self.cv(attributeValue="60", attributeType="Target")],
                                           [self.cv(attributeStatus="Accepted")]))
        self.assertEqual(self.tag(r, "variables_match")[0], "[201-P2 B05.FR.03]")
        found, r = self.keys(self.exchange("GetVariables", [self.cv()], [self.cv(attributeStatus="Accepted",
                                                                                attributeType="Target")]), "ocpp-2.1")
        self.assertEqual(self.tag(r, "variables_match")[0], "[21-P2 B06.FR.11]")
        self.assertEqual(self.keys(self.exchange("GetVariables", [self.cv()], [self.cv(
            attributeStatus="Accepted", attributeType="Actual", attributeValue="60")]))[0], [])   # Actual by default
        found, r = self.keys(self.exchange("GetVariables", [self.cv()], [self.cv(attributeStatus="UnknownVariable",
                                                                                attributeValue="")]))
        self.assertEqual((found, self.tag(r, "variables_value")[0]), (["variables_value"], "[201-P2 B06.FR.07]"))

    def test_reports(self):
        def base(status, rid=3):
            return [call("g", "GetBaseReport", {"requestId": rid, "reportBase": "FullInventory"}, 0, "to_station"),
                    result("g", {"status": status}, 0, "to_csms")]

        def notify(rid, mid="n"):
            return [call(mid, "NotifyReport", {"requestId": rid, "generatedAt": "2026-12-08T10:00:00Z",
                                               "seqNo": 0}, 0), result(mid, {}, 0)]
        self.assertEqual(self.keys(base("Accepted") + notify(3))[0], [])
        found, r = self.keys(base("NotSupported") + notify(3))
        self.assertEqual((found, self.tag(r, "report_not_supported")), (["report_not_supported"],
                                                                       ("[201-P2 B07.FR.05]", 0.9)))
        found, r = self.keys(base("Accepted") + notify(4))
        self.assertEqual((found, self.tag(r, "report_request_id")), (["report_request_id"],
                                                                    ("[201-P2 B07.FR.04]", 0.7)))
        self.assertEqual(self.keys(notify(4))[0], [])      # no GetBaseReport waiting in the trace

    def test_firmware(self):
        def status(value, rid=None, mid="f"):
            p = dict({"status": value}, **({"requestId": rid} if rid is not None else {}))
            return [call(mid, "FirmwareStatusNotification", p, 0), result(mid, {}, 0)]
        found, r = self.keys(status("Downloading"))
        self.assertEqual((found, self.tag(r, "firmware_request_id")), (["firmware_request_id"],
                                                                      ("[201-P2 L01.FR.20]", 0.9)))
        self.assertEqual(self.keys(status("Idle") + status("Downloading", 7, "g"))[0], [])
        trig = [call("t", "TriggerMessage", {"requestedMessage": "FirmwareStatusNotification"}, 0, "to_station"),
                result("t", {"status": "Accepted"}, 0, "to_csms")]
        self.assertEqual(self.keys(status("Installed", 7) + trig + status("Idle", mid="g"))[0], [])
        found, r = self.keys(status("Installed", 7) + trig + status("Installed", 7, "g"))
        self.assertEqual((found, self.tag(r, "firmware_trigger")), (["firmware_trigger"], ("[201-P2 L01.FR.25]", 0.7)))
        found, r = self.keys(status("Downloading", 7) + trig + status("Idle", mid="g"))
        self.assertEqual(self.tag(r, "firmware_trigger"), ("[201-P2 L01.FR.26]", 0.5))
        self.assertEqual(self.keys(trig + status("Idle", mid="g"))[0], [])    # no earlier status in the trace

    def test_ocpp16_configuration(self):
        def get(keys, known, unknown):
            return [call("g", "GetConfiguration", {"key": keys} if keys else {}, 0, "to_station"),
                    result("g", {"configurationKey": known, "unknownKey": unknown}, 0, "to_csms")]

        def change(key, status):
            return [call("c", "ChangeConfiguration", {"key": key, "value": "1"}, 0, "to_station"),
                    result("c", {"status": status}, 0, "to_csms")]
        kv = {"key": "HeartbeatInterval", "readonly": False, "value": "60"}
        self.assertEqual(self.keys(get(["HeartbeatInterval", "X"], [kv], ["X"]), "ocpp-1.6")[0], [])
        self.assertEqual(self.keys(get([], [kv], []), "ocpp-1.6")[0], [])
        found, r = self.keys(get(["HeartbeatInterval"], [kv, dict(kv, key="Other")], []), "ocpp-1.6")
        self.assertEqual((found, self.tag(r, "config_keys")), (["config_keys"], ("[16 §5.8]", 0.8)))
        found, r = self.keys(get(["HeartbeatInterval", "X"], [kv], []), "ocpp-1.6")
        self.assertEqual(self.tag(r, "config_keys"), ("[16 §5.8]", 0.5))
        found, r = self.keys(get(["X"], [], ["X"]) + change("X", "Rejected"), "ocpp-1.6")
        self.assertEqual((found, self.tag(r, "config_answer")), (["config_answer"], ("[16 §5.3]", 0.7)))
        fixed = get(["HeartbeatInterval"], [dict(kv, readonly=True)], [])
        self.assertEqual(self.keys(fixed + change("HeartbeatInterval", "Accepted"), "ocpp-1.6")[0], ["config_answer"])
        self.assertEqual(self.keys(fixed + change("HeartbeatInterval", "Rejected"), "ocpp-1.6")[0], [])


class ConnectionAndClock(unittest.TestCase):
    """Offline flag [201-P2 E04.FR.03] and clock synchronisation [201-P2 B01.FR.06]."""
    DOWN = [{"event": "disconnected", "ts": "2026-12-08T10:00:00Z"},
            {"event": "connected", "ts": "2026-12-08T10:10:00Z"}]

    def check(self, trace, clock=None, protocol="ocpp-2.0.1", meter=None):
        r = rules.audit_trace(trace, protocol, None, "t", ROOT, MODEL, use_schemas=False, clock=clock, meter=meter)
        return sorted({f.finding_key.split(":", 1)[0] for f in r["findings"]} - {"boot_no_status"}), r   # Registration

    def test_offline_flag(self):
        flagged = self.DOWN + [ev_tx("a", "2026-12-08T10:10:05Z", "2026-12-08T10:05:00Z", 1, True),
                               answer("a", "2026-12-08T10:10:06Z")]
        found, r = self.check(flagged)
        self.assertEqual(found, [])
        self.assertEqual(r["offline"], {"checked": True, "windows": 1, "not_flagged": 0, "frames_sent_while_offline": 0,
                                        "queues_checked": 0, "drops_out_of_order": 0})
        self.assertEqual(r["frames"], 2)                                      # connection events are not frames
        bare = self.DOWN + [ev_tx("a", "2026-12-08T10:10:05Z", "2026-12-08T10:05:00Z", 1),
                            answer("a", "2026-12-08T10:10:06Z")]
        found, r = self.check(bare)
        self.assertEqual(found, ["tx_offline_flag"])
        f = next(x for x in r["findings"] if x.finding_key.startswith("tx_offline_flag"))
        self.assertEqual(f.evidence[0].source_ref["tag"], "[201-P2 E04.FR.03]")
        after = self.DOWN + [ev_tx("a", "2026-12-08T10:10:05Z", "2026-12-08T10:10:04Z", 1),
                             answer("a", "2026-12-08T10:10:06Z")]
        self.assertEqual(self.check(after)[0], [])                            # occurred after the reconnection
        sent = self.check([self.DOWN[0], ev_tx("a", "2026-12-08T10:01:00Z", "2026-12-08T10:01:00Z", 1, True),
                           answer("a", "2026-12-08T10:01:01Z")])[1]
        self.assertEqual(sent["offline"]["frames_sent_while_offline"], 2)     # the trace contradicts itself
        self.assertFalse(self.check(bare[2:])[1]["offline"]["checked"])

    def drop_trace(self, kept):
        """seqNo 0 online, 1 to 5 queued while offline (those in `kept` sent), 6 online after the reconnection."""
        out = self.DOWN + [ev_tx("s0", "2026-12-08T09:59:00Z", "2026-12-08T09:59:00Z", 0),
                           answer("s0", "2026-12-08T09:59:01Z")]
        for q in kept:
            out += [ev_tx(f"q{q}", f"2026-12-08T10:10:0{q}Z", f"2026-12-08T10:0{q}:00Z", q, True),
                    answer(f"q{q}", f"2026-12-08T10:10:0{q}Z")]
        return out + [ev_tx("s6", "2026-12-08T10:11:00Z", "2026-12-08T10:11:00Z", 6),
                      answer("s6", "2026-12-08T10:11:01Z")]

    def test_offline_drop_order(self):
        found, r = self.check(self.drop_trace([1, 2, 3, 4, 5]))
        self.assertEqual((found, r["offline"]["queues_checked"]), ([], 1))
        self.assertEqual(self.check(self.drop_trace([1, 3, 5]))[0], [])          # intermediate messages dropped
        for kept in ([3, 4, 5], [1, 2, 3]):                                       # from the start, then the end
            found, r = self.check(self.drop_trace(kept))
            self.assertEqual(found, ["tx_offline_drop"], kept)
            self.assertEqual(r["offline"]["drops_out_of_order"], 1)
            f = next(x for x in r["findings"] if x.finding_key.startswith("tx_offline_drop"))
            self.assertEqual((f.evidence[0].source_ref["tag"], f.confidence), ("[201-P2 E12.FR.05]", 0.5))
        short = self.check(self.drop_trace([2])[:6] + [ev_tx("s3", "2026-12-08T10:11:00Z",
                                                            "2026-12-08T10:11:00Z", 3)])[1]
        self.assertEqual(short["offline"]["queues_checked"], 0)                   # fewer than three positions
        tail = self.check(self.drop_trace([1, 2, 3])[:-2])[1]
        self.assertEqual(tail["offline"]["queues_checked"], 0)                    # the queue end is not in the trace
        f21 = self.check(self.drop_trace([3, 4, 5]), protocol="ocpp-2.1")[1]["findings"]
        self.assertIn("[21-P2 E12.FR.05]", [x.evidence[0].source_ref["tag"] for x in f21
                                             if x.finding_key.startswith("tx_offline_drop")])

    def test_meter_ended_measurands(self):
        conf = {"ended_measurands": ["Energy.Active.Import.Register", "SoC"]}
        def ended(values):
            p = {"eventType": "Ended", "timestamp": "2026-12-08T10:30:00Z", "triggerReason": "EVDeparted", "seqNo": 2,
                 "transactionInfo": {"transactionId": "t1"},
                 "meterValue": [{"timestamp": "2026-12-08T10:30:00Z", "sampledValue": values}]}
            return [{"frame": [2, "e", "TransactionEvent", p], "direction": "to_csms"}, answer("e", None)]
        good = ended([{"value": 10, "context": "Transaction.End"},          # absent measurand: energy import
                      {"value": 80, "context": "Transaction.End", "measurand": "SoC"}])
        found, r = self.check(good, meter=conf)
        self.assertEqual((found, r["meter"]["ended_checked"]), ([], 1))
        found, r = self.check(ended([{"value": 10}, {"value": 80, "measurand": "SoC"}]), meter=conf)  # Sample.Periodic
        self.assertEqual(found, ["meter_ended_missing"])
        f = next(x for x in r["findings"] if x.finding_key.startswith("meter_ended_missing"))
        self.assertEqual(f.evidence[0].source_ref["tag"], "[201-P2 E06.FR.11]")
        self.assertFalse(self.check(good)[1]["meter"]["checked"])                # no configuration given
        self.assertEqual(self.check(good, meter=conf, protocol="ocpp-2.1")[0], [])

    def test_meter_periodic_gap(self):
        def periodic(mid, stamp, seq, reason="MeterValuePeriodic", et="Updated"):
            f = ev_tx(mid, stamp, stamp, seq)
            f["frame"][3].update(triggerReason=reason, eventType=et)
            return [f, answer(mid, stamp)]
        start = periodic("s", "2026-12-08T10:00:00Z", 0, "Authorized", "Started")
        regular = start + periodic("a", "2026-12-08T10:01:00Z", 1) + periodic("b", "2026-12-08T10:02:00Z", 2)
        found, r = self.check(regular, meter={"updated_interval": 60})
        self.assertEqual((found, r["meter"]["periodic_gaps"]), ([], 0))
        gap = start + periodic("a", "2026-12-08T10:01:00Z", 1) + periodic("b", "2026-12-08T10:05:00Z", 2) \
            + periodic("c", "2026-12-08T10:09:00Z", 3)
        found, r = self.check(gap, meter={"updated_interval": 60})
        self.assertEqual(found, ["meter_periodic_gap"])
        self.assertEqual(r["meter"]["periodic_gaps"], 1)                         # once per transaction
        f = next(x for x in r["findings"] if x.finding_key.startswith("meter_periodic_gap"))
        self.assertEqual((f.evidence[0].source_ref["tag"], f.confidence), ("[201-P2 J02.FR.11]", 0.5))
        self.assertEqual(self.check(gap, meter={"updated_interval": 60, "tolerance": 300})[0], [])
        offline = [{"event": "disconnected", "ts": "2026-12-08T10:02:00Z"},
                   {"event": "connected", "ts": "2026-12-08T10:08:00Z"}]
        found, r = self.check(offline + gap, meter={"updated_interval": 60})
        self.assertNotIn("meter_periodic_gap", found)                            # Updated may be dropped offline

    def test_meter_value_window(self):
        f = ev_tx("a", "2026-12-08T10:05:00Z", "2026-12-08T10:05:00Z", 1)
        f["frame"][3]["meterValue"] = [{"timestamp": "2026-12-08T10:04:30Z", "sampledValue": [{"value": 1}]},
                                       {"timestamp": "2026-12-08T10:05:00Z", "sampledValue": [{"value": 2}]}]
        found, r = self.check([f, answer("a", None)], meter={"updated_interval": 60})
        self.assertEqual((found, r["meter"]["values_outside_window"]), ([], 0))
        f["frame"][3]["meterValue"][0]["timestamp"] = "2026-12-08T10:03:00Z"
        found, r = self.check([f, answer("a", None)], meter={"updated_interval": 60})
        self.assertEqual(found, ["meter_value_window"])
        g = next(x for x in r["findings"] if x.finding_key.startswith("meter_value_window"))
        self.assertEqual(g.evidence[0].source_ref["tag"], "[201-P2 J02.FR.10]")
        f["frame"][3]["eventType"] = "Ended"                                     # Ended may span several intervals
        self.assertEqual(self.check([f, answer("a", None)], meter={"updated_interval": 60})[0], [])

    def test_clock_sync(self):
        conf = {"time_source": ["Heartbeat", "NTP"], "tolerance": 5}
        good = BOOT_T + [ev_tx("a", "2026-12-08T10:05:00Z", "2026-12-08T10:05:02Z", 1),
                         answer("a", "2026-12-08T10:05:01Z")]
        found, r = self.check(good, conf)
        self.assertEqual((found, r["clock"]["compared"]), ([], 1))         # BootNotification itself has no timestamp
        off = BOOT_T + [ev_tx("a", "2026-12-08T10:05:00Z", "2026-12-08T11:05:00Z", 1),
                        answer("a", "2026-12-08T10:05:01Z"),
                        ev_tx("c", "2026-12-08T10:06:00Z", "2026-12-08T11:06:00Z", 2),
                        answer("c", "2026-12-08T10:06:01Z")]
        found, r = self.check(off, conf)
        self.assertEqual(found, ["clock_sync"])
        self.assertEqual(sum(1 for f in r["findings"] if f.finding_key.startswith("clock_sync")), 1)   # once
        self.assertEqual(self.check(off, {**conf, "time_source": ["NTP", "Heartbeat"]})[0], [])
        self.assertFalse(self.check(off)[1]["clock"]["checked"])
        queued = BOOT_T + [ev_tx("a", "2026-12-08T10:05:00Z", "2026-12-08T09:00:00Z", 1, True),
                           answer("a", "2026-12-08T10:05:01Z")]
        self.assertEqual(self.check(queued, conf)[0], [])                       # offline events keep their time
        self.assertFalse(self.check(off, conf, protocol="ocpp-1.6")[1]["clock"]["checked"])


class MeterRegister(unittest.TestCase):
    """meter_register_decrease: register values of a transaction never go down (J02.FR.16, 16 §7.31)."""

    def found(self, trace, protocol="ocpp-2.0.1"):
        r = run(trace, protocol)
        return [f for f in r["findings"] if f.finding_key.startswith("meter_register_decrease")], r

    def event(self, mid, event, seq, values, stamp="2026-12-09T10:00:00Z"):
        f = tx(mid, event, seq)
        f["frame"][3]["meterValue"] = [{"timestamp": stamp, "sampledValue": values}]
        return [f, ok(mid)]

    def test_ocpp_20(self):
        trace = (self.event("a", "Started", 0, [{"value": 5}], "2026-12-09T10:00:00Z")
                 + self.event("b", "Updated", 1, [{"value": 7, "unitOfMeasure": {"unit": "kWh"}}],
                              "2026-12-09T10:01:00Z")
                 + self.event("c", "Ended", 2, [{"value": 7.5, "unitOfMeasure": {"unit": "Wh", "multiplier": 3}},
                                                {"value": 3, "measurand": "SoC"}], "2026-12-09T10:02:00Z"))
        found, r = self.found(trace)
        self.assertEqual((found, r["register"]["decreases"]), ([], 0))          # 5 Wh, 7000 Wh, 7500 Wh
        down = trace[:4] + self.event("c", "Ended", 2, [{"value": 6900}], "2026-12-09T10:02:00Z")
        found, r = self.found(down)
        self.assertEqual(len(found), 1)
        self.assertEqual((found[0].evidence[0].source_ref["tag"], found[0].confidence), ("[201-P2 J02.FR.16]", 0.7))
        self.assertEqual(self.found(down, "ocpp-2.1")[0][0].evidence[0].source_ref["tag"], "[21-P2 J02.FR.16]")
        other_phase = trace[:4] + self.event("c", "Ended", 2, [{"value": 1, "phase": "L1"}], "2026-12-09T10:02:00Z")
        self.assertEqual(self.found(other_phase)[0], [])                       # another series
        earlier = trace[:4] + self.event("c", "Ended", 2, [{"value": 1}], "2026-12-09T09:59:00Z")
        self.assertEqual(self.found(earlier)[0], [])                           # ordered by sample time, not frames

    def test_ocpp_16(self):
        mv = {"frame": [2, "m", "MeterValues", {"connectorId": 1, "transactionId": 7, "meterValue": [
            {"timestamp": "2026-01-01T00:30:00Z", "sampledValue": [{"value": "0.004", "unit": "kWh"}]}]}],
              "direction": "to_csms"}
        good = start16("s", 7) + [mv, ok("m")] + stop16("e", 7)                # 0, 4 and 10 Wh
        found, r = self.found(good, "ocpp-1.6")
        self.assertEqual((found, r["register"]["series"]), ([], 1))
        bad = start16("s", 7) + [mv, ok("m")] + stop16("e", 7)
        bad[-2]["frame"][3]["meterStop"] = 3
        found, _ = self.found(bad, "ocpp-1.6")
        self.assertEqual([(f.evidence[0].source_ref["tag"], f.title.split(" ")[1]) for f in found],
                         [("[16 §7.31]", "StopTransaction")])


class Synthetic(unittest.TestCase):
    def test_no_false_alarms_and_every_defect_found(self):
        for protocol in ("ocpp-2.0.1", "ocpp-1.6", "ocpp-2.1"):
            r = sy.evaluate(protocol, ROOT)
            self.assertGreater(r["clean_traces"], 0, protocol)
            self.assertEqual(r["false_alarms_on_clean_traces"], 0, (protocol, r["false_positives"][:5]))
            self.assertEqual(r["misses"], [], protocol)
            self.assertEqual(r["precision"], 1.0, (protocol, r["false_positives"][:5]))
            for d, x in r["by_defect"].items():
                self.assertEqual(x["detected"], x["injected"], (protocol, d))


def as_row(f):
    return {"finding_key": f.finding_key, "title": f.title, "classification": f.classification,
            "evidence": [{"evidence_type": e.evidence_type, "source_ref": e.source_ref, "locator": e.locator,
                          "excerpt_hash": e.excerpt_hash} for e in f.evidence]}


class Regression(unittest.TestCase):
    def test_proposal_from_a_trace_finding(self):
        trace = [{"frame": [2, "1", "TransactionEvent", {}], "direction": "to_csms"}]
        r = run(trace, process="ac-charging-rfid")
        f = next(x for x in r["findings"] if x.finding_key.startswith("required:"))
        d = rg.propose(as_row(f), {"protocol": "ocpp-2.0.1", "process": "ac-charging-rfid"})
        self.assertEqual(d["rule"], "required")
        self.assertEqual(d["message"], "TransactionEvent")
        self.assertIn("required field", d["expect"])
        self.assertEqual(d["observed_in"]["frame_sha256"], f.evidence[-1].excerpt_hash)
        self.assertNotIn("frame", d["observed_in"])          # the frame itself is not copied
        self.assertTrue(d["process_test_cases"])
        for c in d["process_test_cases"]:
            self.assertTrue(c["id"].startswith("ac-charging-rfid."))
        self.assertIn("not run here", d["execution"])

    def test_unknown_rule_and_no_scope(self):
        d = rg.propose({"finding_key": "coverage:x.01", "title": "requirement x.01 is missing", "evidence": []})
        self.assertIn("requirement x.01", d["expect"])
        self.assertEqual(d["process_test_cases"], [])
        self.assertIsNone(d["observed_in"])


@unittest.skipUnless(rules._schemas(ROOT, "ocpp-2.0.1")[0], "needs the local official schemas and jsonschema")
class OfficialSchemas(unittest.TestCase):
    def test_schema_replaces_base_definitions(self):
        r = rules.audit_trace(BOOT, "ocpp-2.0.1", None, "t", ROOT, MODEL, use_schemas=True)
        self.assertTrue(r["official_schemas"].startswith("used"))
        self.assertEqual(r["findings"], [], [f.title for f in r["findings"]])
        bad = [{"frame": [2, "1", "BootNotification", {"reason": "PowerUp"}], "direction": "to_csms"}, BOOT[1]]
        self.assertIn("schema", keys(rules.audit_trace(bad, "ocpp-2.0.1", None, "t", ROOT, MODEL)))


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class Database(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "evr_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)
        imp.import_knowledge(cls.url, ROOT, keep=2)

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def test_record_writes_a_run_awaiting_review(self):
        r = run([{"frame": [2, "1", "BootNotification", {"reason": "Nope"}], "direction": "to_station"}])
        with psycopg.connect(self.url, autocommit=True) as c:
            out = rules.record(c, r)
            self.assertEqual(out["findings"], len(r["findings"]))
            run_row = c.execute("SELECT audit_type, status FROM audit.audit_runs WHERE id = %s",
                                (out["audit_run_id"],)).fetchone()
            self.assertEqual(run_row, ("message_trace", "awaiting_review"))
            n = c.execute("SELECT count(*) FROM audit.audit_findings WHERE audit_run_id = %s",
                          (out["audit_run_id"],)).fetchone()[0]
            self.assertEqual(n, len(r["findings"]))
            p = rg.propose_for_run(c, out["audit_run_id"])
            self.assertEqual(p["proposed"], len(r["findings"]))
            again = rg.propose_for_run(c, out["audit_run_id"])
            self.assertEqual((again["proposed"], again["already_proposed"]), (0, len(r["findings"])))
            rows = c.execute("SELECT DISTINCT t.status FROM audit.audit_test_cases t JOIN audit.audit_findings f "
                             "ON f.id = t.finding_id WHERE f.audit_run_id = %s", (out["audit_run_id"],)).fetchall()
            self.assertEqual(rows, [("proposed",)])
            with self.assertRaises(ValueError):
                rg.propose_for_run(c, uuid.uuid4())


if __name__ == "__main__":
    unittest.main()
