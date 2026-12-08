"""Contract of the MCP surface on the running server (plan F2-13a, docs/specs/03-mcp-and-agent.md §3 and §4).

The server is started as it runs in a container (`--transport http`, bearer token) and every published tool is called
over plain JSON-RPC with the arguments of `tests/test_no_write_path.py` (ordinary and hostile). Every result must carry
the response envelope of §4: a status of the listed values, a stable error code when it fails, provenance, warnings,
trace id and knowledge version, and the status `unavailable` exactly when the result names unavailable documents.
Every tool must carry the annotations of §3. The REST API of docs/specs/01 (`/v1/...`) is not implemented yet; its
contract is kept in step with the specification by `tests/test_openapi_contract.py`."""
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))
sys.dont_write_bytecode = True

try:
    import ev_kb_mcp
    from test_no_write_path import CALLS
    HAVE_MCP = True
except ImportError:  # pragma: no cover
    HAVE_MCP = False

STATUSES = {"ok", "partial", "not_found", "denied", "unavailable", "error"}                 # spec 03 §4
SPEC03 = ROOT / "docs" / "specs" / "03-mcp-and-agent.md"
CODES = set(re.findall(r"`([A-Z_]{6,})`", SPEC03.read_text(encoding="utf-8").split("Stable error codes:", 1)[1]
                       .split("\n", 1)[0]))                                             # spec 03 §4
SHA256 = re.compile(r"[0-9a-f]{64}")


@unittest.skipUnless(HAVE_MCP, "needs the MCP SDK")
class EnvelopeOverHttp(unittest.TestCase):
    def test_codes_are_read_from_the_specification(self):
        self.assertIn("INVALID_ARGUMENT", CODES)
        self.assertIn("NOT_CONFIGURED", CODES)

    @classmethod
    def setUpClass(cls):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        cls.port = s.getsockname()[1]
        s.close()
        cls.token = secrets.token_hex(24)                       # generated per run, never a literal
        env = {k: v for k, v in os.environ.items() if k not in ("EV_DB_URL", "EV_KB_BACKEND", "EV_KB_POLICY")}
        env.update({"EV_KB_WEB": "0", "PYTHONDONTWRITEBYTECODE": "1", "EV_KB_TOKEN": cls.token,
                    "EV_KB_RATE_LIMIT": "0"})             # every tool is called in one burst
        cls.proc = subprocess.Popen([sys.executable, str(ROOT / "tools" / "ev_kb_mcp.py"), "--transport", "http",
                                     "--port", str(cls.port)], env=env, cwd=ROOT,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))     # localhost, never the proxy
        deadline = time.monotonic() + 60
        while True:
            try:
                cls.opener.open(f"http://127.0.0.1:{cls.port}/healthz", timeout=2).close()
                break
            except (urllib.error.URLError, ConnectionError, OSError):
                if time.monotonic() > deadline or cls.proc.poll() is not None:
                    cls.proc.kill()
                    raise RuntimeError("the HTTP server did not start")
                time.sleep(0.2)
        cls.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                               "clientInfo": {"name": "contract-test", "version": "1"}})
        cls.tools = {t["name"]: t for t in cls.rpc("tools/list", {})["result"]["tools"]}
        cls.results = []
        for name, calls in CALLS.items():
            if name in cls.tools:
                for args in calls:
                    reply = cls.rpc("tools/call", {"name": name, "arguments": args})
                    cls.results.append((name, args, reply["result"]))

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        try:
            cls.proc.wait(timeout=15)
        except subprocess.TimeoutExpired:  # pragma: no cover
            cls.proc.kill()

    @classmethod
    def rpc(cls, method: str, params: dict) -> dict:
        req = urllib.request.Request(
            f"http://127.0.0.1:{cls.port}/mcp", data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                                                                  "params": params}).encode(),
            headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                     "Authorization": f"Bearer {cls.token}"})
        with cls.opener.open(req, timeout=120) as resp:
            return json.loads(resp.read())

    def test_every_published_tool_is_called(self):
        self.assertEqual(set(self.tools) - set(CALLS), set())
        self.assertEqual(set(self.tools) & set(ev_kb_mcp.LOCAL_ONLY_TOOLS), set())

    def test_annotations(self):
        for name, tool in self.tools.items():
            with self.subTest(tool=name):
                a = tool.get("annotations") or {}
                self.assertIs(a.get("readOnlyHint"), True)          # no platform-state write is published yet
                self.assertIs(a.get("destructiveHint"), False)
                self.assertIs(a.get("openWorldHint"), False)
                self.assertIn("idempotentHint", a)

    def test_envelope_of_every_result(self):
        self.assertTrue(self.results)
        for name, args, result in self.results:
            with self.subTest(tool=name, args=json.dumps(args)[:80]):
                r = result.get("structuredContent")
                self.assertIsInstance(r, dict)
                self.assertIn(r["status"], STATUSES)
                self.assertTrue(isinstance(r["trace_id"], str) and r["trace_id"])
                self.assertIsInstance(r["knowledge_version"], str)
                self.assertIsInstance(r["warnings"], list)
                self.assertTrue(all(isinstance(w, str) for w in r["warnings"]))
                self.assertIsInstance(r["provenance"], list)
                for p in r["provenance"]:
                    self.assertTrue(p.get("source") and p.get("tag"), p)
                    self.assertIn("locator", p)
                    if p.get("content_hash") is not None:
                        self.assertRegex(p["content_hash"], SHA256)
                if r["status"] in ("error", "denied") or "error" in r:
                    self.assertIn(r.get("code"), CODES)
                elif r.get("code") is not None:
                    self.assertIn(r["code"], CODES)
                if "unavailable" in r:
                    self.assertIsInstance(r["unavailable"], list)
                if "error" not in r and r.get("reason") is None:
                    self.assertEqual(r["status"] == "unavailable", bool(r.get("unavailable")), r["status"])

    def test_structured_and_text_content_agree(self):
        for name, args, result in self.results:
            with self.subTest(tool=name):
                text = next((c["text"] for c in result.get("content") or [] if c.get("type") == "text"), None)
                if text is not None:
                    self.assertEqual(json.loads(text).get("status"), result["structuredContent"]["status"])


if __name__ == "__main__":
    unittest.main()
