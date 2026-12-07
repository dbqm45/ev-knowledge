"""Tests of the source sync job (evplatform/ingest/sync.py). No network: the transport is injected.
The database part runs when EV_DB_URL is set (CI)."""
import os
import sys
import unittest
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from evplatform.ingest import fetcher as f  # noqa: E402
from evplatform.ingest import queries as q  # noqa: E402
from evplatform.ingest import sync  # noqa: E402

try:
    import psycopg
    from evplatform.db import importer as imp
    from evplatform.db import migrate as mg
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")

HTML_SRC, FILE_SRC, BLOCKED_SRC = "BNETZA-KARTE", "OCHP-README", "AFIR"     # sources in sources/*.yaml


class Member:
    def __init__(self, url="https://docs.example.org/a.pdf", sha256="", sha_kind="", id="DOC"):
        self.url, self.sha256, self.sha_kind, self.id = url, sha256, sha_kind, id


POLICY = f.Policy({"docs.example.org"}, {}, set())


def answer(status=200, body=b"x", ctype="application/pdf"):
    return lambda url, headers: f.Response(status, {"Content-Type": ctype}, body, url)


class TestPure(unittest.TestCase):
    def test_file_unchanged_against_the_registry_hash(self):
        import hashlib
        body = b"%PDF same"
        m = Member(sha256=hashlib.sha256(body).hexdigest(), sha_kind="file")
        d = sync.check_document(m, POLICY, answer(body=body), None)
        self.assertEqual((d["outcome"], d["fetch"], d["accepted"]), ("ok", f.UNCHANGED, True))

    def test_file_changed_needs_a_person(self):
        d = sync.check_document(Member(sha256="0" * 64, sha_kind="file"), POLICY, answer(body=b"new"), None)
        self.assertEqual(d["outcome"], "changed")
        self.assertNotIn("accepted", d)
        self.assertNotIn("new", str({k: v for k, v in d.items() if k != "reason"}).replace("sha256", ""))   # no text

    def test_page_registered_by_html_hash_records_a_first_state(self):
        m = Member(url="https://docs.example.org/p.html", sha256="1" * 64, sha_kind="html")
        d = sync.check_document(m, POLICY, answer(body=b"<p>a</p>", ctype="text/html"), None)
        self.assertEqual((d["outcome"], d["fetch"]), ("ok", f.NEW))
        again = sync.check_document(m, POLICY, answer(body=b"<p>a</p> ", ctype="text/html"), d)
        self.assertEqual(again["fetch"], f.UNCHANGED)                        # normalized text, not bytes
        changed = sync.check_document(m, POLICY, answer(body=b"<p>b</p>", ctype="text/html"), d)
        self.assertEqual(changed["outcome"], "changed")

    def test_accepted_state_is_dropped_when_the_registry_hash_changes(self):
        m = Member(sha256="2" * 64, sha_kind="file")
        old = {"registry_sha256": "1" * 64, "sha256": "9" * 64, "accepted": True}
        self.assertEqual(sync._prior(m, old).sha256, "2" * 64)

    def test_not_modified_keeps_the_accepted_hashes(self):
        m = Member(sha256="3" * 64, sha_kind="file")
        acc = {"registry_sha256": "3" * 64, "sha256": "3" * 64, "content_hash": "3" * 64, "etag": '"e"', "accepted": True}
        seen = {}
        d = sync.check_document(m, POLICY, lambda u, h: seen.update(h) or f.Response(304, {}, b"", u), acc)
        self.assertEqual(seen.get("If-None-Match"), '"e"')
        self.assertEqual((d["outcome"], d["sha256"]), ("ok", "3" * 64))

    def test_errors_and_refusals(self):
        self.assertEqual(sync.check_document(Member(), POLICY, answer(status=500), None)["outcome"], "failed")
        self.assertEqual(sync.check_document(Member(), POLICY, answer(status=403), None)["outcome"], "needs_human")
        self.assertEqual(sync.check_document(Member(url=""), POLICY, answer(), None)["outcome"], "needs_human")
        self.assertEqual(sync.check_document(Member(url="https://evil.example/x"), POLICY, answer(), None)["outcome"], "failed")

    def test_source_outcome_is_the_worst_document(self):
        self.assertEqual(sync.source_outcome({"a": {"outcome": "ok"}}), "ok")
        self.assertEqual(sync.source_outcome({"a": {"outcome": "ok"}, "b": {"outcome": "failed"}}), "failed")
        self.assertEqual(sync.source_outcome({"a": {"outcome": "failed"}, "b": {"outcome": "changed"}}), "needs_human")

    def test_a_package_is_checked_once_against_its_own_hash(self):
        g = sync.registry_members(ROOT)
        pkg = g["oca-ocpp201-ed4"]
        self.assertEqual(len(pkg), 1)
        self.assertEqual((pkg[0].id, pkg[0].sha_kind), ("oca-ocpp201-ed4", "file"))
        self.assertTrue(pkg[0].url.startswith("https://openchargealliance.org/download/"))

    def test_policy_allows_hosts_of_nested_registry_entries(self):
        pol = f.Policy.from_registry(ROOT)
        self.assertIn("openchargealliance.org", pol.allowed_hosts)          # packages, news, whitepapers

    def test_html_page_with_the_registry_bytes_is_unchanged(self):
        import hashlib
        body = b"<html><p>spec</p></html>"
        m = Member(url="https://docs.example.org/s.html", sha256=hashlib.sha256(body).hexdigest(), sha_kind="file")
        d = sync.check_document(m, POLICY, answer(body=body, ctype="text/html"), None)
        self.assertEqual(d["outcome"], "ok")
        d2 = sync.check_document(m, POLICY, answer(body=body + b" ", ctype="text/html"), None)
        self.assertEqual(d2["outcome"], "changed")                          # other bytes: a person checks
        beacon = body.replace(b"</html>", b'<script src="https://cdn.example/beacon.js"></script></html>')
        d3 = sync.check_document(m, POLICY, answer(body=beacon, ctype="text/html"), None)
        self.assertEqual(d3["outcome"], "ok")                               # only an injected script differs
        self.assertIn("injected", d3["note"])

    def test_registry_sources_used_by_the_database_tests(self):
        g = sync.registry_members(ROOT)
        pol = f.Policy.from_registry(ROOT)
        from urllib.parse import urlparse
        self.assertEqual(g[HTML_SRC][0].sha_kind, "html")
        self.assertEqual(g[FILE_SRC][0].sha_kind, "file")
        self.assertIn(urlparse(g[BLOCKED_SRC][0].url).hostname, pol.blocked_hosts)


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class TestDatabase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "evs_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)
        imp.import_knowledge(cls.url, ROOT, keep=2)
        cls.members = sync.registry_members(ROOT)

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def run_sync(self, c, pages, **kw):
        calls = []

        def transport(url, headers):
            calls.append(url)
            status, body, ctype = pages.get(url, (500, b"", "text/plain"))
            return f.Response(status, {"Content-Type": ctype}, body, url)
        out = sync.sync(c, ROOT, transport, keys=[HTML_SRC, FILE_SRC, BLOCKED_SRC], pause=0, **kw)
        return out, calls

    def state(self, c, key):
        return c.execute("SELECT sync_status, last_checked_at, last_successful_sync_at FROM source.sources "
                         "WHERE source_key = %s", (key,)).fetchone()

    def test_sync_flow_sets_last_successful_sync_only_when_in_step(self):
        html_url = self.members[HTML_SRC][0].url
        file_url = self.members[FILE_SRC][0].url
        with psycopg.connect(self.url, autocommit=True) as c:
            self.assertEqual(sync.sync(c, ROOT, keys=[HTML_SRC], dry_run=True)["sources"], [HTML_SRC])
            pages = {html_url: (200, b"<p>map</p>", "text/html"), file_url: (304, b"", "text/plain")}
            out, calls = self.run_sync(c, pages)
            self.assertNotIn(self.members[BLOCKED_SRC][0].url, calls)              # a blocked host is never fetched
            self.assertEqual(out["sources"], {HTML_SRC: "ok", FILE_SRC: "ok", BLOCKED_SRC: "needs_human"})
            ok_at = self.state(c, HTML_SRC)[2]
            self.assertIsNotNone(ok_at)
            self.assertIsNone(self.state(c, BLOCKED_SRC)[2])
            self.assertEqual(self.state(c, BLOCKED_SRC)[0], "needs_human")

            pages[html_url] = (200, b"<p>map</p>\n", "text/html")                  # same text: still in step
            self.run_sync(c, pages)
            second = self.state(c, HTML_SRC)
            self.assertEqual(second[0], "ok")
            self.assertGreater(second[2], ok_at)

            pages[html_url] = (200, b"<p>new map</p>", "text/html")                # changed: a person ingests it
            out, _ = self.run_sync(c, pages)
            third = self.state(c, HTML_SRC)
            self.assertEqual((out["sources"][HTML_SRC], third[0]), ("needs_human", "needs_human"))
            self.assertEqual(third[2], second[2])                                  # not in step: not moved
            self.assertGreater(third[1], second[1])                                # but it was checked

            pages[file_url] = (500, b"", "text/plain")
            out, _ = self.run_sync(c, pages)
            self.assertEqual(out["sources"][FILE_SRC], "failed")
            self.assertEqual(out["status"], "needs_human")

            jobs = c.execute("SELECT status FROM ops.jobs WHERE job_type = 'source.sync'").fetchall()
            self.assertEqual(len(jobs), 4)
            self.assertFalse(c.execute("SELECT count(*) FROM ops.source_sync_runs WHERE status = 'running' "
                                       "OR finished_at IS NULL").fetchone()[0])     # every run is terminal (F3-10)
            self.assertNotIn("new map", str(c.execute("SELECT detail FROM ops.source_sync_runs").fetchall()))

            ov = q.sync_overview(c)
            row = next(s for s in ov["sources"] if s["source"] == HTML_SRC)
            self.assertTrue(row["attention"] and "changed" in row["attention"][0])
            self.assertGreaterEqual(ov["summary"]["synced"], 1)
            self.assertGreaterEqual(ov["summary"]["manual"], 0)

            self.assertEqual(sync.sync(c, ROOT, due_hours=24, dry_run=True)["sources"].count(HTML_SRC), 0)   # not due

    def test_only_public_fetched_sources_are_selected(self):
        """F3-01: confidential and manually delivered sources are never fetched; unavailable documents are not sources."""
        with psycopg.connect(self.url, autocommit=True) as c:
            picked = {k for _, k in sync.select_sources(c)}
            rows = c.execute("SELECT source_key, classification, delivery, enabled FROM source.sources").fetchall()
            unavailable = {r[0] for r in c.execute("SELECT title FROM source.unavailable_documents")}
        self.assertTrue(picked)
        self.assertEqual(picked, {k for k, cls, d, on in rows if cls == "public" and d == "fetched" and on})
        self.assertTrue(any(cls == "confidential" for _, cls, _, _ in rows))
        self.assertTrue(unavailable)
        self.assertFalse(picked & unavailable)

    def test_interrupted_runs_are_closed(self):
        with psycopg.connect(self.url, autocommit=True) as c:
            sid = c.execute("SELECT id FROM source.sources WHERE source_key = %s", (FILE_SRC,)).fetchone()[0]
            c.execute("UPDATE source.sources SET sync_status = 'running' WHERE id = %s", (sid,))
            c.execute("INSERT INTO ops.source_sync_runs (id, source_id, status, started_at) "
                      "VALUES (%s, %s, 'running', now() - interval '2 hours')", (str(uuid.uuid4()), sid))
            self.assertEqual(sync.close_interrupted(c), 1)
            self.assertEqual(self.state(c, FILE_SRC)[0], "failed")


if __name__ == "__main__":
    unittest.main()
