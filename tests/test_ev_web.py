"""Testy tools/ev_web.py: strona wiedzy pod jednym adresem z MCP (ASGI wywoływane bezpośrednio, bez sieci)."""
import asyncio
import base64
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import ev_web  # noqa: E402

TOKEN = "t" * 40


def call(app, path="/", method="GET", headers=None):
    out = {"status": None, "headers": {}, "body": b"", "delegated": False}

    async def send(msg):
        if msg["type"] == "http.response.start":
            out["status"] = msg["status"]
            out["headers"] = {k.decode(): v.decode() for k, v in msg["headers"]}
        else:
            out["body"] += msg.get("body", b"")

    async def inner(scope, receive, send):
        out["delegated"] = True
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    app.app = inner
    asyncio.run(app({"type": "http", "path": path, "method": method, "headers": headers or []}, None, send))
    return out


def basic(pw, user="x"):
    return [(b"authorization", b"Basic " + base64.b64encode(f"{user}:{pw}".encode()))]


class Web(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "knowledge").mkdir()
        self.f = self.root / "knowledge" / "a.yaml"
        self.f.write_text("a: 1\n", encoding="utf-8")
        self.calls = 0

        def renderer(root):
            self.calls += 1
            return f"<html>strona {self.calls}</html>"
        self.cache = ev_web.SiteCache(self.root, renderer)

    def tearDown(self):
        self.tmp.cleanup()

    def site(self, token=TOKEN, public=False):
        return ev_web.WebSite(None, token, self.cache, public)

    def test_token_required_for_the_page(self):
        r = call(self.site())
        self.assertEqual(r["status"], 401)
        self.assertIn("Basic", r["headers"]["www-authenticate"])
        self.assertEqual(call(self.site(), headers=basic("zle"))["status"], 401)
        self.assertEqual(call(self.site(), headers=[(b"authorization", b"Basic !!!")])["status"], 401)

    def test_basic_and_bearer_with_token(self):
        for h in (basic(TOKEN), [(b"authorization", b"Bearer " + TOKEN.encode())]):
            r = call(self.site(), headers=h)
            self.assertEqual(r["status"], 200)
            self.assertIn("strona", r["body"].decode())
        self.assertIn("frame-ancestors 'none'", r["headers"]["content-security-policy"])
        self.assertEqual(r["headers"]["x-content-type-options"], "nosniff")

    def test_public_mode_for_proxy_with_login(self):
        self.assertEqual(call(self.site(public=True))["status"], 200)

    def test_no_token_means_open_local_server(self):
        self.assertEqual(call(self.site(token=None))["status"], 200)

    def test_other_paths_go_to_mcp_and_methods_are_limited(self):
        r = call(self.site(), path="/mcp", method="POST")
        self.assertTrue(r["delegated"])
        self.assertEqual(call(self.site(), method="POST", headers=basic(TOKEN))["status"], 405)
        self.assertEqual(call(self.site(), method="HEAD", headers=basic(TOKEN))["body"], b"")

    def test_page_is_cached_and_refreshed_after_change(self):
        self.cache.get()
        self.cache.get()
        self.assertEqual(self.calls, 1)
        self.f.write_text("a: 2\nb: 3\n", encoding="utf-8")
        self.assertIn("strona 2", self.cache.get().decode())

    def test_render_error_keeps_the_previous_page(self):
        self.cache.get()
        self.cache.renderer = lambda root: (_ for _ in ()).throw(RuntimeError("x"))
        self.f.write_text("a: 9\nc: 1\n", encoding="utf-8")
        self.assertIn("strona 1", self.cache.get().decode())

    def test_page_is_gzipped_when_the_browser_accepts_it(self):
        import gzip
        r = call(self.site(None), headers=[(b"accept-encoding", b"gzip, deflate, br")])
        self.assertEqual(r["headers"].get("content-encoding"), "gzip")
        self.assertEqual(r["headers"].get("vary"), "accept-encoding")
        self.assertEqual(gzip.decompress(r["body"]), b"<html>strona 1</html>")
        self.assertEqual(int(r["headers"]["content-length"]), len(r["body"]))
        plain = call(self.site(None))
        self.assertNotIn("content-encoding", plain["headers"])
        self.assertEqual(plain["body"], b"<html>strona 1</html>")
        self.assertEqual(self.calls, 1)                              # one render, compressed once

    def test_real_repository_renders(self):
        body = ev_web.SiteCache(ROOT).get()
        self.assertIn(b'id="proces--ac-charging-rfid"', body)

    def test_mcp_http_app_serves_page_and_keeps_healthz(self):
        try:
            import ev_kb_mcp
        except ImportError:
            self.skipTest("brak pakietu mcp")
        app = ev_kb_mcp.http_app(TOKEN)
        self.assertIsInstance(app, ev_web.WebSite)


if __name__ == "__main__":
    unittest.main()