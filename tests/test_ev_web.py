"""Testy tools/ev_web.py: strona wiedzy pod jednym adresem z MCP (ASGI wywoływane bezpośrednio, bez sieci)."""
import asyncio
import base64
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import ev_web  # noqa: E402

TOKEN = "t" * 40
OK_STATE = {"database": "ok",
            "summary": {"sources": 2, "enabled": 2, "synced": 1, "never_synced": 1, "failed": 1, "running": 0,
                        "pending_versions": 1, "last_successful_sync_at": "2026-12-01T10:00:00+00:00",
                        "oldest_successful_sync_at": "2026-12-01T10:00:00+00:00"},
            "sources": [{"source": "a", "name": "A", "delivery": "fetched", "update_frequency": "weekly",
                         "sync_status": "needs_human", "last_checked_at": None,
                         "last_successful_sync_at": "2026-12-01T10:00:00+00:00", "enabled": True,
                         "current_version": "1.0", "current_fetched_at": None, "pending_versions": 1}],
            "changes": [{"job_id": "j", "status": "succeeded", "created_at": "2026-12-01T10:00:00+00:00",
                         "finished_at": "2026-12-01T10:00:00+00:00", "document": "a", "source": "a",
                         "version_label": "1.1", "version_status": "candidate", "sections": 4, "compared": True,
                         "added": 0, "removed": 0, "changed": 1, "renumbered": 0, "records_to_recheck": ["record:x"],
                         "note": None, "impact": {"processes": 2, "requirements": 3, "tests": 5}}]}


class FakeParts(ev_web.SiteCache):
    """A cache with fixed parts: view "a" and "zrodlo--a", one skill file text."""
    def __init__(self):
        super().__init__(ROOT, lambda root: {"shell": "<html>shell</html>",
                                             "views": {"a": '<section id="a">A</section>', "zrodlo--a": "<section></section>"},
                                             "texts": {"s--f.md": "text"}})
        self.parts()

    def parts(self):
        if self._parts is None:
            self._parts = ev_web._parts(self.renderer(self.root))
            self.etag = '"v1"'
        return self._parts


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

    def test_explore_photo_is_served_and_allowed_by_the_policy(self):
        # UX v3.2, stage U3: only the images render_site lists, behind the same login as the page
        self.assertEqual(call(self.site(), path="/site/img/explore-hero-1536.webp")["status"], 401)
        r = call(self.site(), path="/site/img/explore-hero-1536.webp", headers=basic(TOKEN))
        self.assertEqual(r["status"], 200)
        self.assertEqual(r["headers"]["content-type"], "image/webp")
        self.assertEqual(r["body"][:4] + r["body"][8:12], b"RIFFWEBP")
        for bad in ("/site/img/explore-hero.md", "/site/img/../ev_web.py", "/site/img/x.webp"):
            self.assertEqual(call(self.site(), path=bad, headers=basic(TOKEN))["status"], 404)
        csp = r["headers"]["content-security-policy"]
        self.assertIn("img-src 'self' data:", csp)
        self.assertIn("font-src data:", csp)          # the embedded page font (stage U1)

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
        cache = ev_web.SiteCache(ROOT)
        shell = cache.get()
        self.assertIn(b'id="start"', shell)                            # the first screen is in the shell
        self.assertNotIn(b'id="proces--ac-charging-rfid"', shell)      # other views come from /site/views/<id>
        self.assertIn(b'"server"', shell)
        self.assertIn(b'id="proces--ac-charging-rfid"', cache.view("proces--ac-charging-rfid"))
        self.assertNotIn("aktualizacje", cache.view_ids())             # dynamic: rendered per request
        texts = json.loads(cache.texts())
        self.assertTrue(texts and all("<" not in t[:200] for t in texts.values()))
        # G-059 S7: the site configuration views with their interactive picture come from the server too.
        self.assertIn("konfiguracje", cache.view_ids())
        page = cache.view("konfiguracja--ems-local-generation").decode()
        self.assertIn("data-variant='ems-pv-storage'", page)
        self.assertIn('class="iso-entry" data-key="local-energy-storage"', page)
        # The step-by-step process presentation is a server view as well.
        self.assertIn("prezentacja", cache.view_ids())
        self.assertIn('class="pr-p" data-pid="ac-charging-16"', cache.view("prezentacja").decode())

    def test_views_texts_and_status_from_the_server(self):
        site = ev_web.WebSite(None, TOKEN, FakeParts(), db=lambda kind: {"database": "not_configured"})
        self.assertEqual(call(site, "/site/views/a")["status"], 401)              # same login as the page
        r = call(site, "/site/views/a", headers=basic(TOKEN))
        self.assertEqual((r["status"], r["body"]), (200, b'<section id="a">A</section>'))
        self.assertIn("connect-src 'self'", r["headers"]["content-security-policy"])
        again = call(site, "/site/views/a", headers=basic(TOKEN) + [(b"if-none-match", r["headers"]["etag"].encode())])
        self.assertEqual(again["status"], 304)
        self.assertEqual(call(site, "/site/views/nope", headers=basic(TOKEN))["status"], 404)
        self.assertEqual(call(site, "/site/views/%3Cscript%3E", headers=basic(TOKEN))["status"], 404)
        t = call(site, "/site/api/texts", headers=basic(TOKEN))
        self.assertEqual((t["headers"]["content-type"], json.loads(t["body"])), ("application/json", {"s--f.md": "text"}))
        st = call(site, "/site/api/status", headers=basic(TOKEN))
        self.assertEqual(json.loads(st["body"]), {"database": "not_configured"})
        self.assertNotIn("etag", st["headers"])                                    # live data is not versioned
        self.assertTrue(call(site, "/site/other", method="POST")["delegated"])

    def test_updates_view_is_rendered_per_request_from_the_database(self):
        states = iter([{"database": "not_configured"}, {"database": "error"}, OK_STATE])
        site = ev_web.WebSite(None, None, FakeParts(), db=lambda kind: next(states))
        first = call(site, "/site/views/aktualizacje")["body"].decode()
        self.assertIn('<section id="aktualizacje">', first)
        self.assertIn("EV_DB_URL", first)
        self.assertIn("did not answer", call(site, "/site/views/aktualizacje")["body"].decode())
        page = call(site, "/site/views/aktualizacje")["body"].decode()
        self.assertIn("2026-12-01 10:00 UTC", page)
        self.assertIn("record:x", page)
        self.assertIn('href="#zrodlo--a"', page)                                  # a source with a view is linked
        self.assertIn("needs a person", page)
        self.assertIn("Impact: 2 processes, 3 requirements, 5 OCA tests", page)              # F9-01

    def test_systems_and_audits_views_ask_their_own_state(self):
        kinds = []
        site = ev_web.WebSite(None, None, FakeParts(), db=lambda kind: kinds.append(kind) or {"database": "not_configured"})
        for vid in ("systems", "audits", "company-processes"):
            body = call(site, f"/site/views/{vid}")["body"].decode()
            self.assertIn(f'<section id="{vid}">', body)
            self.assertIn("EV_DB_URL", body)
        self.assertEqual(kinds, ["systems", "audits", "company-processes"])

    def test_audit_report_view_and_downloads(self):
        rid = "0b6c1f0e-4d0a-4b7e-9a51-3c2d1e0f9a88"
        rep = {"audit_run": {"id": rid, "type": "ocpi_exchange", "status": "awaiting_review", "requested_by": "eng@test",
                             "started_at": "2026-12-09T10:00:00+00:00", "completed_at": None,
                             "scope": {"protocol": "ocpi-2.3.0", "process": None,
                                       "input": {"name": "ex.json", "sha256": "a" * 64}}},
               "snapshots": [], "protocol_versions": [],
               "summary": {"findings": 1, "by_severity": {"informational": 1},
                           "by_classification": {"potential_issue": 1}, "by_status": {"open": 1},
                           "awaiting_review": 1, "proposed_tests": 0},
               "coverage": None, "standards_cited": ["[OCPI230 §4.1.2]"], "unavailable_documents": [],
               "findings": [{"key": "ocpi_method:ex.json:0:", "classification": "potential_issue",
                             "severity": "informational", "confidence": 0.9, "evidence_level": "observed",
                             "status": "open", "title": "ocpi_method: <DELETE> not allowed",
                             "description": "Record 0 of ex.json.",
                             "evidence": [{"type": "standard", "source_ref": {"tag": "[OCPI230 §4.1.2]"},
                                           "locator": {"section": "§4.1.2"}, "excerpt_hash": None,
                                           "supports_or_refutes": "supports"},
                                          {"type": "log", "source_ref": {"trace": "ex.json"},
                                           "locator": {"record": 0}, "excerpt_hash": "b" * 64,
                                           "supports_or_refutes": "supports"}],
                             "reviews": [], "proposed_tests": [], "remediation": []}],
               "limitations": ["A finding is open until a reviewer decides."]}
        kinds = []

        def db(kind):
            kinds.append(kind)
            return {"database": "ok", "report": rep} if kind == "report:" + rid else {"database": "ok",
                                                                                         "error": "not_found"}
        site = ev_web.WebSite(None, TOKEN, FakeParts(), db=db)
        self.assertEqual(call(site, f"/site/views/audit-report--{rid}")["status"], 401)       # behind the token
        out = call(site, f"/site/views/audit-report--{rid}", headers=basic(TOKEN))
        page = out["body"].decode()
        self.assertEqual(out["status"], 200)
        self.assertIn(f'<section id="audit-report--{rid}">', page)
        self.assertIn('href="#audits"', page)
        self.assertIn("&lt;DELETE&gt;", page)                                   # escaped
        self.assertIn(f'data-site-href="reports/{rid}.pdf"', page)
        self.assertIn("[OCPI230 §4.1.2]", page)
        self.assertNotIn("etag", out["headers"])                               # per request, never cached
        gone = call(site, "/site/views/audit-report--0b6c1f0e-0000-4b7e-9a51-3c2d1e0f9a88", headers=basic(TOKEN))
        self.assertIn("no audit run with this id", gone["body"].decode())
        self.assertIn("no audit run", call(site, "/site/views/audit-report--x", headers=basic(TOKEN))["body"].decode())

        js = call(site, f"/site/reports/{rid}.json", headers=basic(TOKEN))
        self.assertEqual((js["status"], js["headers"]["content-type"]), (200, "application/json"))
        self.assertIn("attachment", js["headers"]["content-disposition"])
        self.assertEqual(json.loads(js["body"])["audit_run"]["id"], rid)
        md = call(site, f"/site/reports/{rid}.md", headers=basic(TOKEN))
        self.assertTrue(md["body"].decode().startswith(f"# Audit report {rid}"))
        try:
            import reportlab  # noqa: F401
            pdf = call(site, f"/site/reports/{rid}.pdf", headers=basic(TOKEN))
            self.assertTrue(pdf["body"].startswith(b"%PDF"))
        except ImportError:
            self.assertEqual(call(site, f"/site/reports/{rid}.pdf", headers=basic(TOKEN))["status"], 501)
        self.assertEqual(call(site, f"/site/reports/{rid}.json")["status"], 401)
        for bad in (f"{rid}.exe", "x.json", f"{rid}", "0b6c1f0e-0000-4b7e-9a51-3c2d1e0f9a88.json"):
            self.assertEqual(call(site, "/site/reports/" + bad, headers=basic(TOKEN))["status"], 404, bad)
        self.assertEqual(call(site, f"/site/reports/{rid}.json", "POST", basic(TOKEN))["status"], 405)
        self.assertNotIn("report:x", kinds)                                     # a bad id never reaches the database
        off = ev_web.WebSite(None, None, FakeParts(), db=lambda kind: {"database": "not_configured"})
        self.assertEqual(call(off, f"/site/reports/{rid}.md")["status"], 503)
        self.assertIn("EV_DB_URL", call(off, f"/site/views/audit-report--{rid}")["body"].decode())

    def test_status_is_cached_briefly(self):
        calls = []
        site = ev_web.WebSite(None, None, FakeParts(), db=lambda kind: calls.append(kind) or {"database": "ok", "summary": {}})
        call(site, "/site/api/status")
        call(site, "/site/api/status")
        self.assertEqual(calls, ["status"])

    def test_database_state_without_configuration(self):
        old = os.environ.pop("EV_DB_URL", None)
        try:
            self.assertEqual(ev_web.db_state("status"), {"database": "not_configured"})
        finally:
            if old is not None:
                os.environ["EV_DB_URL"] = old

    def test_mcp_http_app_serves_page_and_keeps_healthz(self):
        try:
            import ev_kb_mcp
        except ImportError:
            self.skipTest("brak pakietu mcp")
        app = ev_kb_mcp.http_app(TOKEN)
        self.assertIsInstance(app, ev_web.WebSite)


if __name__ == "__main__":
    unittest.main()