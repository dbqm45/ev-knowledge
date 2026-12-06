"""Tests for skills/ev-integration-architect/scripts/charge_sim.py (stdlib unittest).

A tiny Central System runs in-process on 127.0.0.1 (ocpp_ws.TinyServer + OcppJ); no external network.
"""
import importlib.util
import sys as _sys

_sys.dont_write_bytecode = True  # do not leave __pycache__ inside the skill directory
import contextlib
import io
import json
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "ev-integration-architect" / "scripts" / "charge_sim.py"


def load():
    spec = importlib.util.spec_from_file_location("charge_sim_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


S = load()
W = S.ocpp_ws
FAST = ["--max-wait", "0.02", "--timeout", "2", "--meter-interval", "0", "--quiet"]


class MiniCsms:
    """Configurable Central System for the tests."""

    def __init__(self, **cfg):
        self.cfg = {"boot": ["Accepted"], "interval": 300, "authorize": "Accepted", "start_status": "Accepted",
                    "start_errors": 0, "reject_minus_one": False, "boot_extra": {}, "heartbeat_time": None,
                    "remote": False, "remote_connector": None, "calls_in_pending": [], "calls_after_boot": [],
                    "callerror_heartbeat": None, **cfg}
        self.received = []  # (connection no, action, payload)
        self.results = []  # answers to CS calls
        self.connections = 0
        self.next_tx = 41
        self.lock = threading.Lock()
        self.server = W.TinyServer(self.handle, known_ids=cfg.get("known_ids")).start()
        self.todo = []

    @property
    def endpoint(self):
        return self.server.endpoint

    def stop(self):
        self.server.stop()

    def actions(self):
        return [a for _, a, _ in self.received]

    def handle(self, ws, identity):
        with self.lock:
            self.connections += 1
            conn = self.connections
        rpc = W.OcppJ(ws, lambda a, p, m: self.on_call(conn, a, p), lambda d, t: None, lambda t, x: None,
                      timeout=0.5)
        while True:
            try:
                rpc.serve_until(0.02, lambda: bool(self.todo))
                while self.todo:
                    action, payload = self.todo.pop(0)
                    try:
                        self.results.append((action, rpc.call(action, payload)))
                    except W.CallTimeout:
                        self.results.append((action, "timeout"))
            except W.ConnectionClosed:
                return

    def on_call(self, conn, action, p):
        self.received.append((conn, action, p))
        c = self.cfg
        if action == "BootNotification":
            status = c["boot"].pop(0) if len(c["boot"]) > 1 else c["boot"][0]
            if status == "Pending":
                self.todo.extend(c["calls_in_pending"])
            if status == "Accepted":
                self.todo.extend(c["calls_after_boot"])
            return ("result", {"status": status, "currentTime": "2026-12-01T10:00:00Z", "interval": c["interval"],
                               **c["boot_extra"]})
        if action == "Heartbeat":
            if c["callerror_heartbeat"]:
                return ("error", c["callerror_heartbeat"], "x")
            return ("result", {"currentTime": c["heartbeat_time"] or "2026-12-01T10:00:00.123+01:00"})
        if action == "Authorize":
            return ("result", {"idTagInfo": {"status": c["authorize"]}})
        if action == "StartTransaction":
            if c["start_errors"] > 0:
                c["start_errors"] -= 1
                return ("error", "InternalError", "db down")
            self.next_tx += 1
            return ("result", {"idTagInfo": {"status": c["start_status"]}, "transactionId": self.next_tx})
        if action in ("MeterValues", "StopTransaction"):
            if c["reject_minus_one"] and p.get("transactionId") == -1:
                return ("error", "PropertyConstraintViolation", "unknown transaction")
            return ("result", {"idTagInfo": {"status": "Accepted"}} if action == "StopTransaction" else {})
        if action == "StatusNotification":
            if c["remote"] and p["connectorId"] == 1 and p["status"] == "Available" and not self.remote_sent():
                rs = {"idTag": "REMOTE1"}
                if c["remote_connector"] is not None:
                    rs["connectorId"] = c["remote_connector"]
                self.todo.append(("RemoteStartTransaction", rs))
            if c["remote"] and p["status"] == "Charging":
                self.todo.append(("RemoteStopTransaction", {"transactionId": self.next_tx}))
            return ("result", {})
        return ("error", "NotImplemented", "")

    def remote_sent(self):
        return any(a == "RemoteStartTransaction" for a, _ in self.results) or \
            any(a == "RemoteStartTransaction" for a, _ in self.todo)


def run(csms, *args, cp="CP1"):
    out = io.StringIO()
    code = S.main([csms.endpoint, "--id", cp, *FAST, *args], out=out)
    return code, out.getvalue()


class Model(unittest.TestCase):
    def test_transition_table(self):
        self.assertTrue(S.transition_allowed(1, "Preparing", "Finishing"))  # B6 [16E §3.20]
        self.assertFalse(S.transition_allowed(1, "Available", "Finishing"))  # no A6
        self.assertFalse(S.transition_allowed(1, "Finishing", "Charging"))  # no F3
        self.assertTrue(S.transition_allowed(1, "Faulted", "Reserved"))  # I7
        self.assertTrue(S.transition_allowed(1, "Charging", "Charging"))  # repeated status is not a transition
        self.assertFalse(S.transition_allowed(0, None, "Charging"))  # connector 0: Available/Unavailable/Faulted
        self.assertTrue(S.transition_allowed(0, None, "Unavailable"))
        self.assertEqual(S.transition_code("Charging", "Finishing"), "C6")
        n = sum(len(v) for v in S.TRANSITIONS.values())
        self.assertEqual(n, 7 + 6 + 6 + 6 + 6 + 4 + 4 + 6 + 8)

    def test_check_response(self):
        self.assertEqual(S.check_response("BootNotification", {"status": "Accepted", "currentTime":
                                                                "2026-12-01T10:00:00Z", "interval": 60}), [])
        tags = [t for t, _ in S.check_response("BootNotification", {"status": "OK", "currentTime": "yesterday",
                                                                     "interval": 60.0, "foo": 1})]
        self.assertEqual(sorted(tags), sorted(["[16 §7.38]", "[16E §3.10]", "[J16E §2.4]", "[J16E §3.2]"]))
        tags = [t for t, _ in S.check_response("StartTransaction", {"idTagInfo": {"status": "Ok"}})]
        self.assertEqual(sorted(tags), ["[16 §6.46]", "[16 §7.2]"])
        self.assertEqual(S.check_response("StopTransaction", {}), [])
        self.assertEqual([t for t, _ in S.check_response("MeterValues", {"x": 1})], ["[J16E §3.2]"])
        self.assertEqual([t for t, _ in S.check_response("Heartbeat", {})], ["[16 §6.30]"])
        self.assertTrue(S.parse_time("2026-12-01T10:00:00.5+02:00"))


class Scenarios(unittest.TestCase):
    def csms(self, **cfg):
        c = MiniCsms(**cfg)
        self.addCleanup(c.stop)
        return c

    def test_charge_order_and_statuses(self):
        c = self.csms()
        code, out = run(c, "--scenario", "charge", "--meter-samples", "2")
        self.assertEqual(code, 0, out)
        self.assertIn("Werdykt: OK", out)
        seq = [(a, p.get("status")) if a == "StatusNotification" else (a, None) for _, a, p in c.received]
        self.assertEqual(seq, [("BootNotification", None), ("StatusNotification", "Available"),
                               ("StatusNotification", "Available"), ("StatusNotification", "Preparing"),
                               ("Authorize", None), ("StartTransaction", None), ("StatusNotification", "Charging"),
                               ("MeterValues", None), ("MeterValues", None), ("StopTransaction", None),
                               ("StatusNotification", "Finishing"), ("StatusNotification", "Available")])
        self.assertEqual([p["connectorId"] for _, a, p in c.received if a == "StatusNotification"][:2], [0, 1])
        tx = [p.get("transactionId") for _, a, p in c.received if a in ("MeterValues", "StopTransaction")]
        self.assertEqual(tx, [42, 42, 42])
        stop = [p for _, a, p in c.received if a == "StopTransaction"][0]
        self.assertEqual((stop["meterStop"], stop["reason"], stop["idTag"]), (2000, "Local", "SIMTAG01"))

    def test_boot_pending_then_accepted(self):
        c = self.csms(boot=["Pending", "Accepted"], calls_in_pending=[("GetConfiguration", {})])
        code, out = run(c, "--scenario", "boot")
        self.assertEqual(code, 0, out)
        self.assertEqual(c.actions()[:2], ["BootNotification", "BootNotification"])
        self.assertEqual(c.results[0][1][0], "result")
        keys = {k["key"] for k in c.results[0][1][1]["configurationKey"]}
        self.assertIn("HeartbeatInterval", keys)
        self.assertIn("shortened", out)  # --max-wait note

    def test_boot_rejected_stays_silent(self):
        c = self.csms(boot=["Rejected"])
        code, out = run(c, "--scenario", "boot", "--boot-attempts", "2")
        self.assertEqual(code, 4, out)
        self.assertEqual(c.actions(), ["BootNotification", "BootNotification"])

    def test_cs_request_while_rejected_not_answered(self):
        c = self.csms(boot=["Rejected", "Accepted"])
        orig = c.on_call

        def on_call(conn, action, p):
            r = orig(conn, action, p)
            if action == "BootNotification" and r[1]["status"] == "Rejected":
                c.todo.append(("GetConfiguration", {}))
            return r

        c.on_call = on_call
        code, out = run(c, "--scenario", "boot", "--linger", "0.7")
        self.assertEqual(code, 1, out)
        self.assertIn("sent while Rejected", out)
        self.assertEqual(c.results, [("GetConfiguration", "timeout")])  # no answer while Rejected
        self.assertEqual(c.actions().count("BootNotification"), 2)

    def test_lost_start_uses_minus_one(self):
        c = self.csms()
        code, out = run(c, "--scenario", "lost-start", "--meter-samples", "1")
        self.assertEqual(code, 0, out)
        self.assertNotIn("StartTransaction", c.actions())
        self.assertEqual([p["transactionId"] for _, a, p in c.received if a in ("MeterValues", "StopTransaction")],
                         [-1, -1])

    def test_lost_start_callerror_is_deviation(self):
        c = self.csms(reject_minus_one=True)
        code, out = run(c, "--scenario", "lost-start", "--meter-samples", "0")
        self.assertEqual(code, 1, out)
        self.assertIn("[16E §3.18]", out)

    def test_start_callerror_retried_then_discarded(self):
        c = self.csms(start_errors=5)
        code, out = run(c, "--scenario", "charge", "--meter-samples", "1")
        self.assertEqual(code, 1, out)
        self.assertEqual(c.actions().count("StartTransaction"), 3)  # TransactionMessageAttempts
        self.assertEqual([p["transactionId"] for _, a, p in c.received if a in ("MeterValues", "StopTransaction")],
                         [-1, -1])
        self.assertIn("[J16E §3.3]", out)

    def test_start_invalid_idtag_deauthorized(self):
        c = self.csms(start_status="Invalid")
        code, out = run(c, "--scenario", "charge")
        self.assertEqual(code, 4, out)
        stop = [p for _, a, p in c.received if a == "StopTransaction"][0]
        self.assertEqual(stop["reason"], "DeAuthorized")
        self.assertNotIn("Charging", [p.get("status") for _, a, p in c.received if a == "StatusNotification"])

    def test_authorize_rejected(self):
        c = self.csms(authorize="Blocked")
        code, out = run(c, "--scenario", "charge")
        self.assertEqual(code, 4, out)
        self.assertNotIn("StartTransaction", c.actions())
        self.assertEqual([p["status"] for _, a, p in c.received if a == "StatusNotification"][-1], "Available")

    def test_offline_before_start_queue(self):
        c = self.csms()
        code, out = run(c, "--scenario", "offline", "--meter-samples", "2")
        self.assertEqual(code, 0, out)
        self.assertEqual(c.connections, 2)
        second = [(a, p) for n, a, p in c.received if n == 2]
        self.assertEqual([a for a, _ in second], ["StartTransaction", "MeterValues", "MeterValues", "StopTransaction"])
        self.assertEqual(c.actions().count("BootNotification"), 1)  # no BootNotification on reconnect
        self.assertEqual({p["transactionId"] for a, p in second if a != "StartTransaction"}, {42})

    def test_offline_during_charging(self):
        c = self.csms()
        code, out = run(c, "--scenario", "offline", "--offline-at", "during-charging", "--meter-samples", "1")
        self.assertEqual(code, 0, out)
        second = [(a, p) for n, a, p in c.received if n == 2]
        # queue first, then the current status that changed while offline [16 §4.9]
        self.assertEqual([a for a, _ in second], ["MeterValues", "StopTransaction", "StatusNotification"])
        self.assertEqual(second[-1][1]["status"], "Available")

    def test_remote_start_stop(self):
        c = self.csms(remote=True)
        code, out = run(c, "--scenario", "remote", "--remote-wait", "3")
        self.assertEqual(code, 0, out)
        self.assertEqual([r[1] for r in c.results], [("result", {"status": "Accepted"}),
                                                    ("result", {"status": "Accepted"})])
        stop = [p for _, a, p in c.received if a == "StopTransaction"][0]
        self.assertEqual((stop["reason"], stop["idTag"]), ("Remote", "REMOTE1"))

    def test_remote_start_bad_connector(self):
        c = self.csms(remote=True, remote_connector=0)
        code, out = run(c, "--scenario", "remote", "--remote-wait", "0.3")
        self.assertEqual(code, 1, out)
        self.assertIn("[16 §6.33]", out)
        self.assertEqual(c.results[0][1][:2], ("error", "PropertyConstraintViolation"))

    def test_remote_start_in_pending(self):
        c = self.csms(boot=["Pending", "Accepted"], calls_in_pending=[("RemoteStartTransaction", {"idTag": "X"})])
        code, out = run(c, "--scenario", "boot")
        self.assertEqual(code, 1, out)
        self.assertEqual(c.results[0][1], ("result", {"status": "Rejected"}))

    def test_response_deviations(self):
        c = self.csms(boot_extra={"heartbeatInterval": 300}, heartbeat_time="10:00", interval=60.0)
        code, out = run(c, "--scenario", "heartbeat", "--heartbeats", "1")
        self.assertEqual(code, 1, out)
        for tag in ("[J16E §3.2]", "[J16E §2.4]", "[16E §3.10]"):
            self.assertIn(tag, out)

    def test_heartbeat_callerror_code(self):
        c = self.csms(callerror_heartbeat="Oops")
        code, out = run(c, "--scenario", "heartbeat", "--heartbeats", "2", "--json")
        self.assertEqual(code, 1)
        summary = json.loads(out)
        rules = [d["rule"] for d in summary["deviations"]]
        self.assertIn("[J16 §4.2.3]", rules)
        self.assertIn("[16 §4.6]", rules)
        self.assertEqual(c.actions().count("Heartbeat"), 2)

    def test_trigger_and_unsupported_calls(self):
        c = self.csms(calls_after_boot=[("TriggerMessage", {"requestedMessage": "BootNotification"}),
                                        ("TriggerMessage", {"requestedMessage": "StatusNotification",
                                                            "connectorId": 1}),
                                        ("Reset", {"type": "Soft"}), ("FooBar", {}), ("ClearCache", {})])
        code, out = run(c, "--scenario", "boot", "--linger", "0.5")
        self.assertEqual(code, 1, out)
        self.assertIn("[16E §3.40]", out)
        res = {a: r for a, r in c.results}
        self.assertEqual(c.results[0][1], ("result", {"status": "Rejected"}))
        self.assertEqual(c.results[1][1], ("result", {"status": "Accepted"}))
        self.assertEqual(res["Reset"][:2], ("error", "NotSupported"))
        self.assertEqual(res["FooBar"][:2], ("error", "NotImplemented"))
        self.assertEqual(res["ClearCache"], ("result", {"status": "Rejected"}))
        self.assertEqual(c.actions().count("StatusNotification"), 3)  # 2 after boot + 1 triggered

    def test_handshake_failures(self):
        c = self.csms(known_ids={"CP1"})
        code, out = run(c, cp="CP9")
        self.assertEqual(code, 3, out)
        self.assertIn("404", out)
        srv = W.TinyServer(lambda ws, i: None, omit_subprotocol=True).start()
        self.addCleanup(srv.stop)
        out = io.StringIO()
        self.assertEqual(S.main([srv.endpoint, "--id", "CP1", *FAST], out=out), 3)
        self.assertIn("[J16 §3.2]", out.getvalue())

    def test_log_jsonl_and_usage(self):
        c = self.csms()
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "f.jsonl"
            code, out = run(c, "--scenario", "boot", "--log", str(log))
            self.assertEqual(code, 0, out)
            lines = [json.loads(x) for x in log.read_text().splitlines()]
        self.assertEqual(lines[0]["dir"], "cp>csms")
        self.assertEqual(lines[0]["frame"][2], "BootNotification")
        self.assertEqual(lines[0]["cp"], "CP1")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(S.main(["http://x", "--id", "A"], out=io.StringIO()), 2)
            self.assertEqual(S.main(["ws://x"], out=io.StringIO()), 2)


if __name__ == "__main__":
    unittest.main()
