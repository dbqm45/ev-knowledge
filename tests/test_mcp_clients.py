"""Two different MCP clients against the same server, with no model on either side (plan F5-19, docs/MCP-CLIENTS.md).

Client 1 is the official MCP SDK over stdio (`python3 tools/ev_kb_mcp.py`, as a console or IDE client starts it).
Client 2 is plain JSON-RPC over Streamable HTTP with the standard library only (`--transport http`, `/mcp`, bearer
token), as any client written in another language would speak it. Both must see the same tools (the HTTP server leaves
out only LOCAL_ONLY_TOOLS) and get the same results for the same calls; only the per-call trace id differs.
The part with models (F5-20) needs D-10 and is not here."""
import asyncio
import json
import os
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
sys.dont_write_bytecode = True

try:
    from mcp import ClientSession, StdioServerParameters, stdio_client
    import ev_kb_mcp
    HAVE_MCP = True
except ImportError:  # pragma: no cover
    HAVE_MCP = False

CALLS = [
    ("ev_message", {"name": "Authorize", "protocol": "ocpp-2.0.1"}),
    ("ev_requirements", {"topic": "authorization"}),
    ("ev_process_automaton", {"process": "cold-boot"}),
    ("ev_process_design", {"protocol": "ocpp-2.0.1", "messages": ["BootNotification", "StatusNotification"]}),
    ("ev_unavailable", {}),
]
VOLATILE = ("trace_id",)


def _env() -> dict:
    env = {k: v for k, v in os.environ.items() if k not in ("EV_DB_URL", "EV_KB_BACKEND", "EV_KB_POLICY")}
    env.update({"EV_KB_WEB": "0", "PYTHONDONTWRITEBYTECODE": "1"})
    return env


def _stable(result: dict) -> dict:
    return {k: v for k, v in result.items() if k not in VOLATILE}


@unittest.skipUnless(HAVE_MCP, "needs the MCP SDK")
class TwoClients(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        cls.port = s.getsockname()[1]
        s.close()
        cls.token = secrets.token_hex(24)                       # generated per run, never a literal
        cls.proc = subprocess.Popen([sys.executable, str(ROOT / "tools" / "ev_kb_mcp.py"), "--transport", "http",
                                     "--port", str(cls.port)], env={**_env(), "EV_KB_TOKEN": cls.token}, cwd=ROOT,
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
        cls.stdio = asyncio.run(cls._stdio_client())
        cls.http = cls._http_client()

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        try:
            cls.proc.wait(timeout=15)
        except subprocess.TimeoutExpired:  # pragma: no cover
            cls.proc.kill()

    @classmethod
    async def _stdio_client(cls) -> dict:
        params = StdioServerParameters(command=sys.executable, args=[str(ROOT / "tools" / "ev_kb_mcp.py")],
                                       env=_env(), cwd=str(ROOT))
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s:
                init = await s.initialize()
                tools = [t.name for t in (await s.list_tools()).tools]
                results = [(await s.call_tool(n, a)).structured_content for n, a in CALLS]
                unknown = await s.call_tool("ev_no_such_tool", {})
        return {"server": init.server_info.name, "tools": tools, "results": results, "unknown_is_error": unknown.is_error}

    @classmethod
    def _rpc(cls, method: str, params: dict, i: int, token: str | None = None) -> tuple[int, dict]:
        req = urllib.request.Request(
            f"http://127.0.0.1:{cls.port}/mcp", data=json.dumps({"jsonrpc": "2.0", "id": i, "method": method,
                                                                  "params": params}).encode(),
            headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                     "Authorization": f"Bearer {cls.token if token is None else token}"})
        try:
            with cls.opener.open(req, timeout=60) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            return exc.code, {}

    @classmethod
    def _http_client(cls) -> dict:
        _, init = cls._rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                          "clientInfo": {"name": "plain-json-rpc", "version": "1"}}, 1)
        _, listing = cls._rpc("tools/list", {}, 2)
        results = [cls._rpc("tools/call", {"name": n, "arguments": a}, 3 + i)[1]["result"]["structuredContent"]
                   for i, (n, a) in enumerate(CALLS)]
        _, unknown = cls._rpc("tools/call", {"name": "ev_no_such_tool", "arguments": {}}, 99)
        denied, _ = cls._rpc("tools/list", {}, 100, token="x" * 48)
        return {"server": init["result"]["serverInfo"]["name"], "tools": [t["name"] for t in listing["result"]["tools"]],
                "results": results, "unknown_is_error": bool(unknown.get("error") or unknown["result"].get("isError")),
                "wrong_token_status": denied}

    def test_same_server_and_tools(self):
        self.assertEqual(self.stdio["server"], self.http["server"])
        self.assertTrue(self.stdio["tools"])
        self.assertEqual(set(self.stdio["tools"]) - set(self.http["tools"]),
                         set(ev_kb_mcp.LOCAL_ONLY_TOOLS) & set(self.stdio["tools"]))
        self.assertFalse(set(self.http["tools"]) - set(self.stdio["tools"]))

    def test_same_results_for_the_same_calls(self):
        for (name, _), a, b in zip(CALLS, self.stdio["results"], self.http["results"]):
            with self.subTest(tool=name):
                self.assertIn("status", a)
                self.assertTrue(a["trace_id"] and b["trace_id"])
                self.assertEqual(_stable(a), _stable(b))

    def test_errors_are_reported_to_both(self):
        self.assertTrue(self.stdio["unknown_is_error"])
        self.assertTrue(self.http["unknown_is_error"])
        self.assertEqual(self.http["wrong_token_status"], 401)


if __name__ == "__main__":
    unittest.main()
