"""Tests for skills/ev-integration-architect/scripts/ocpp_ws.py (stdlib unittest, localhost only)."""
import importlib.util
import sys as _sys

_sys.dont_write_bytecode = True  # do not leave __pycache__ inside the skill directory
import json
import shutil
import ssl
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "ev-integration-architect" / "scripts" / "ocpp_ws.py"


def load():
    spec = importlib.util.spec_from_file_location("ocpp_ws_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


W = load()


class Recorder:
    def __init__(self):
        self.frames, self.devs = [], []

    def log(self, d, t):
        self.frames.append((d, t))

    def dev(self, tag, text):
        self.devs.append((tag, text))


class Helpers(unittest.TestCase):
    def test_connection_url_examples(self):
        # examples of [J16 §3.1.1]
        self.assertEqual(W.connection_url("ws://centralsystem.example.com/ocpp", "CP001"),
                         "ws://centralsystem.example.com/ocpp/CP001")
        self.assertEqual(W.connection_url("wss://centralsystem.example.com/ocppj", "RDAM 123"),
                         "wss://centralsystem.example.com/ocppj/RDAM%20123")
        self.assertEqual(W.connection_url("ws://h/ocpp/", "A/B"), "ws://h/ocpp/A%2FB")
        with self.assertRaises(ValueError):
            W.connection_url("http://h/ocpp", "CP1")
        with self.assertRaises(ValueError):
            W.connection_url("ws://h/ocpp", "")

    def test_basic_auth_example(self):
        # example of [J16 §6.2.2]: identity AL1000, 20-byte key given in hex
        key = bytes.fromhex("0001020304050607FFFFFFFFFFFFFFFFFFFFFFFF")
        self.assertEqual(W.basic_auth_header("AL1000", key), "Basic QUwxMDAwOgABAgMEBQYH////////////////")

    def test_accept_key(self):
        self.assertEqual(W.accept_key("dGhlIHNhbXBsZSBub25jZQ=="), "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")
        # the key of the request example [J16 §3.1.3] does not match the accept value of the response example
        # [J16 §3.2]; documented in references/symulator-stacji.md §10
        self.assertNotEqual(W.accept_key("x3JJHMbDL1EzLkh9GBhXDw=="), "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")

    def test_frame_roundtrip_lengths_and_mask(self):
        for n in (0, 5, 125, 126, 300, 70000):
            payload = bytes(range(256)) * (n // 256) + bytes(range(n % 256))
            for mask in (False, True):
                raw = W.encode_frame(W.OP_TEXT, payload, mask)
                fin, op, data, used, masked = W._parse_frame(bytearray(raw))
                self.assertTrue(fin)
                self.assertEqual((op, data, used, masked), (W.OP_TEXT, payload, len(raw), mask))
                self.assertIsNone(W._parse_frame(bytearray(raw[:-1])) if n else None)

    def test_message_ids_unique_and_short(self):
        ids = {W.new_message_id() for _ in range(500)}
        self.assertEqual(len(ids), 500)
        self.assertTrue(all(len(i) <= 36 for i in ids))  # [J16 §4.1.4]

    def test_error_codes_keep_errata_spelling(self):
        self.assertIn("OccurenceConstraintViolation", W.ERROR_CODES_16)
        self.assertIn("FormationViolation", W.ERROR_CODES_16)
        self.assertNotIn("FormatViolation", W.ERROR_CODES_16)
        self.assertEqual(len(W.ERROR_CODES_16), 10)


class Handshake(unittest.TestCase):
    def serve(self, handler=None, **kw):
        srv = W.TinyServer(handler or (lambda ws, ident: ws.recv_text(2)), **kw).start()
        self.addCleanup(srv.stop)
        return srv

    def test_subprotocol_and_identity(self):
        seen = {}

        def h(ws, ident):
            seen["id"] = ident
            ws.send_text(ws.recv_text(2))

        srv = self.serve(h)
        ws = W.connect(W.connection_url(srv.endpoint, "RDAM 123"), timeout=2)
        self.assertEqual(ws.subprotocol, "ocpp1.6")
        ws.send_text("hello")
        self.assertEqual(ws.recv_text(2), "hello")
        ws.close()
        self.assertEqual(seen["id"], "RDAM 123")
        req = srv.requests[0]
        self.assertEqual(req["sec-websocket-protocol"], "ocpp1.6")
        self.assertEqual(req["path"], "/ocpp/RDAM%20123")

    def test_no_common_subprotocol_is_rejected(self):
        srv = self.serve(subprotocols=("ocpp2.0.1",))
        with self.assertRaises(W.SubprotocolRejected):
            W.connect(W.connection_url(srv.endpoint, "CP1"), timeout=2)

    def test_missing_subprotocol_header_is_rejected(self):
        srv = self.serve(omit_subprotocol=True)
        with self.assertRaises(W.SubprotocolRejected):
            W.connect(W.connection_url(srv.endpoint, "CP1"), timeout=2)

    def test_unknown_identity_404(self):
        srv = self.serve(known_ids={"CP1"})
        with self.assertRaises(W.HandshakeError) as cm:
            W.connect(W.connection_url(srv.endpoint, "CP2"), timeout=2)
        self.assertEqual(cm.exception.status, 404)

    def test_basic_auth(self):
        srv = self.serve(passwords={"CP1": b"secret-key-16bytes"})
        with self.assertRaises(W.HandshakeError) as cm:
            W.connect(W.connection_url(srv.endpoint, "CP1"), timeout=2, auth=("CP1", b"wrong"))
        self.assertEqual(cm.exception.status, 401)
        ws = W.connect(W.connection_url(srv.endpoint, "CP1"), timeout=2, auth=("CP1", b"secret-key-16bytes"))
        ws.close()

    def test_ping_answered_and_fragmented_text(self):
        got = {}

        def h(ws, ident):
            ws._send(W.OP_PING, b"x")
            # fragmented text: "frag" + "ment"
            ws.sock.sendall(bytes([0x01, 4]) + b"frag" + bytes([0x80, 4]) + b"ment")
            got["after"] = ws.recv_text(2)

        srv = self.serve(h)
        ws = W.connect(W.connection_url(srv.endpoint, "CP1"), timeout=2)
        self.assertEqual(ws.recv_text(2), "fragment")
        ws.send_text("done")
        time.sleep(0.1)
        ws.close()
        self.assertEqual(got["after"], "done")

    @unittest.skipUnless(shutil.which("openssl"), "openssl CLI needed to make a test certificate")
    def test_tls_wss(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        cert, key = Path(d) / "c.pem", Path(d) / "k.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out",
                        str(cert), "-days", "1", "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost"],
                       check=True, capture_output=True)
        sctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        sctx.load_cert_chain(cert, key)
        srv = W.TinyServer(lambda ws, i: ws.send_text("tls"), ssl_context=sctx, host="127.0.0.1").start()
        self.addCleanup(srv.stop)
        url = f"wss://localhost:{srv.port}/ocpp/CP1"
        ws = W.connect(url, timeout=3, ssl_context=W.client_ssl_context(str(cert)))
        self.assertEqual(ws.recv_text(2), "tls")
        ws.close()
        self.assertGreaterEqual(W.client_ssl_context().minimum_version, ssl.TLSVersion.TLSv1_2)
        with self.assertRaises(W.HandshakeError):  # untrusted certificate
            W.connect(url, timeout=3, ssl_context=W.client_ssl_context())


class Rpc(unittest.TestCase):
    """Server side scripted with raw frames; client side is OcppJ."""

    def pair(self, script):
        srv = W.TinyServer(script).start()
        self.addCleanup(srv.stop)
        ws = W.connect(W.connection_url(srv.endpoint, "CP1"), timeout=2)
        self.addCleanup(ws.close)
        rec = Recorder()
        calls = []

        def on_call(action, payload, mid):
            calls.append((action, payload))
            if action == "Unknown":
                return ("error", "NotImplemented", "no")
            return ("result", {"status": "Accepted"})

        return W.OcppJ(ws, on_call, rec.log, rec.dev, timeout=2), rec, calls

    def test_call_result_and_crossing_call(self):
        answers = {}

        def script(ws, ident):
            call = json.loads(ws.recv_text(2))
            ws.send_text(json.dumps([2, "cs-1", "RemoteStopTransaction", {"transactionId": 1}]))  # crossing CALL
            answers["cp"] = json.loads(ws.recv_text(2))
            ws.send_text(json.dumps([3, call[1], {"currentTime": "2026-12-01T10:00:00Z"}]))
            ws.recv_text(1)

        rpc, rec, calls = self.pair(script)
        reply = rpc.call("Heartbeat", {})
        self.assertEqual(reply, ("result", {"currentTime": "2026-12-01T10:00:00Z"}))
        self.assertEqual(calls, [("RemoteStopTransaction", {"transactionId": 1})])
        self.assertEqual(answers["cp"], [3, "cs-1", {"status": "Accepted"}])
        self.assertEqual(rec.devs, [])
        self.assertEqual([d for d, _ in rec.frames], ["out", "in", "out", "in"])

    def test_callerror_checks_and_unmatched_and_type5(self):
        def script(ws, ident):
            call = json.loads(ws.recv_text(2))
            ws.send_text(json.dumps([5, "x", {}]))  # not a 1.6 message type
            ws.send_text(json.dumps([3, "other-id", {}]))  # matches no CALL
            ws.send_text(json.dumps([4, call[1], "FormatViolation", None, None]))
            ws.recv_text(1)

        rpc, rec, _ = self.pair(script)
        reply = rpc.call("StatusNotification", {"connectorId": 0, "errorCode": "NoError", "status": "Available"})
        self.assertEqual(reply[0], "error")
        tags = [t for t, _ in rec.devs]
        self.assertIn("[J16 §4.1.3]", tags)
        self.assertIn("[J16 §4.1.4]", tags)
        self.assertEqual(tags.count("[J16 §4.2.3]"), 3)  # code, description, details

    def test_timeout_and_single_outstanding(self):
        def script(ws, ident):
            ws.recv_text(2)
            time.sleep(0.5)

        rpc, rec, _ = self.pair(script)
        with self.assertRaises(W.CallTimeout):
            rpc.call("Heartbeat", {}, timeout=0.2)
        self.assertIsNone(rpc.outstanding)
        rpc.outstanding = "busy"
        with self.assertRaises(RuntimeError):
            rpc.call("Heartbeat", {})

    def test_message_id_rules(self):
        rpc, _, _ = self.pair(lambda ws, i: time.sleep(0.3))
        with self.assertRaises(ValueError):
            rpc.call("Heartbeat", {}, message_id="x" * 37)
        rpc.sent_ids.add("dup")
        with self.assertRaises(ValueError):
            rpc.call("Heartbeat", {}, message_id="dup")

    def test_incoming_unknown_action_and_bad_frame(self):
        replies = []

        def script(ws, ident):
            ws.send_text(json.dumps([2, "a", "Unknown", {}]))
            replies.append(json.loads(ws.recv_text(2)))
            ws.send_text(json.dumps([2, "b", "Reset"]))  # 3 elements only
            replies.append(json.loads(ws.recv_text(2)))
            ws.send_text("not json")
            time.sleep(0.2)

        rpc, rec, _ = self.pair(script)
        with self.assertRaises(W.ConnectionClosed):  # the script ends and the server closes
            rpc.serve(2)
        self.assertEqual(replies[0], [4, "a", "NotImplemented", "no", {}])
        self.assertEqual(replies[1][2], "FormationViolation")
        self.assertIn("[J16 §4.1.2]", [t for t, _ in rec.devs])


if __name__ == "__main__":
    unittest.main()
