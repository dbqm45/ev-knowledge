"""Tests of the ingest pipeline (evplatform/ingest/pipeline.py). The database part runs when EV_DB_URL is set (CI)."""
import os
import sys
import unittest
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from evplatform.ingest import pipeline as pl  # noqa: E402
from evplatform.ingest import queries as q  # noqa: E402

try:
    import psycopg
    from evplatform.db import importer as imp
    from evplatform.db import migrate as mg
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")

V1 = "1. Intro\ntext\n2. Messages\n2.1. Reset\nreset one\n2.2. Heartbeat\nbeat\nB01 - Boot\nB01.FR.01 first\n"
V2 = V1.replace("reset one", "reset two")


class TestPure(unittest.TestCase):
    def test_parent_locator(self):
        have = {"§5", "§5.16", "B01"}
        self.assertEqual(pl.parent_locator("§5.16.3", have), "§5.16")
        self.assertEqual(pl.parent_locator("§5.9", have), "§5")
        self.assertEqual(pl.parent_locator("B01.FR.02", have), "B01")
        self.assertIsNone(pl.parent_locator("§7", have))

    def test_transitions(self):
        self.assertTrue(pl.allowed("candidate", "verified"))
        self.assertTrue(pl.allowed("verified", "current"))
        self.assertFalse(pl.allowed("candidate", "current"))      # a person verifies first
        self.assertFalse(pl.allowed("superseded", "current"))      # an old version is never revived


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class TestDatabase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "evi_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)
        imp.import_knowledge(cls.url, ROOT, keep=2)
        cls.key = "201-P2"

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def conn(self):
        return psycopg.connect(self.url, autocommit=True)

    def test_flow_candidate_diff_promote(self):
        with self.conn() as c:
            first = pl.ingest(c, self.key, V1)
            self.assertEqual(first["status"], "CANDIDATE")
            self.assertEqual(pl.ingest(c, self.key, V1)["status"], "UNCHANGED")
            with self.assertRaises(pl.PipelineError):
                pl.promote(c, first["version_id"], "current", "tester")        # not verified yet
            with self.assertRaises(pl.PipelineError):
                pl.promote(c, first["version_id"], "verified", " ")             # needs an actor
            pl.promote(c, first["version_id"], "verified", "tester")
            pl.promote(c, first["version_id"], "current", "tester")
            second = pl.ingest(c, self.key, V2)
            report = c.execute("SELECT result FROM ops.jobs WHERE id = %s", (second["job_id"],)).fetchone()[0]
            self.assertEqual(report["diff"]["changed"], ["§2.1"])
            self.assertNotIn("reset one", str(report))                           # no source text is stored
            cmp_ = q.compare_versions(c, self.key)
            self.assertEqual(cmp_["diff"]["changed"], ["§2.1"])
            self.assertEqual(cmp_["old"]["version_id"], first["version_id"])
            self.assertEqual(cmp_["new"]["version_id"], second["version_id"])
            runs = q.document_changes(c, self.key)["runs"]
            self.assertEqual(runs[0]["changed"], 1)
            self.assertEqual(len(runs), 2)
            rel = q.related_requirements(c, self.key, "§1.48", kind=None)
            self.assertIsInstance(rel["records"], list)
            self.assertNotIn("reset", str(cmp_).replace("Reset", ""))               # locators and hashes only
            pl.promote(c, second["version_id"], "verified", "tester")
            pl.promote(c, second["version_id"], "current", "tester")
            status = dict(c.execute("SELECT id::text, status FROM source.source_versions WHERE id IN (%s, %s)",
                                    (first["version_id"], second["version_id"])).fetchall())
            self.assertEqual(status[first["version_id"]], "superseded")
            self.assertEqual(status[second["version_id"]], "current")
            n = c.execute("SELECT count(*) FROM source.document_sections s JOIN source.documents d ON d.id = s.document_id "
                          "WHERE d.source_version_id = %s", (first["version_id"],)).fetchone()[0]
            self.assertGreater(n, 0)                                             # the old version is kept

    def test_sync_overview_and_recent_changes_for_the_site(self):
        with self.conn() as c:
            pl.ingest(c, self.key, V1.replace("beat", "beat sync"))
            changes = q.recent_changes(c, 5)
            self.assertTrue(changes and changes[0]["document"] == self.key)
            self.assertNotIn("beat sync", str(changes))                                          # no source text
            src = changes[0]["source"]
            ov = q.sync_overview(c)
            row = next(s for s in ov["sources"] if s["source"] == src)
            self.assertGreaterEqual(row["pending_versions"], 1)
            self.assertEqual(ov["summary"]["enabled"] + ov["summary"]["manual"], sum(s["enabled"] for s in ov["sources"]))
            before = ov["summary"]["synced"]
            c.execute("UPDATE source.sources SET last_successful_sync_at = '2026-12-01T10:00:00Z', sync_status = 'ok' "
                      "WHERE source_key = %s", (src,))
            sm = q.sync_overview(c)["summary"]
            self.assertEqual(sm["synced"], before + 1)
            self.assertTrue(sm["last_successful_sync_at"].startswith("2026-12-01T10:00:00"))   # from the column, not assumed
        old = os.environ.get("EV_DB_URL")
        os.environ["EV_DB_URL"] = self.url
        try:
            import ev_web
            st = ev_web.db_state("updates")
            self.assertEqual(st["database"], "ok")
            self.assertTrue(st["changes"])
        finally:
            os.environ["EV_DB_URL"] = old

    def test_compare_without_versions_is_a_clear_error(self):
        with self.conn() as c:
            self.assertEqual(q.compare_versions(c, "NO-SUCH-DOC")["code"], "NOT_INGESTED")

    def test_unknown_and_confidential_sources_are_refused(self):
        with self.conn() as c:
            with self.assertRaises(pl.PipelineError):
                pl.ingest(c, "NO-SUCH-SOURCE", V1)
            with self.assertRaisesRegex(pl.PipelineError, "confidential"):
                pl.ingest(c, "x", V1, source_key="emip")

    def test_a_failed_ingest_leaves_a_failed_job_and_metrics_count_it(self):
        """F3-10: a job row always ends in a terminal status; an interrupted one is closed by the next sync run."""
        from unittest import mock
        from evplatform.ingest import sync
        with self.conn() as c:
            with mock.patch.object(pl, "parent_locator", side_effect=RuntimeError("boom")):
                with self.assertRaises(RuntimeError):
                    pl.ingest(c, "21-P2", V1, version_label="will-fail")        # not the document of the flow test
            self.assertIsNone(c.execute("SELECT 1 FROM source.source_versions WHERE version_label = 'will-fail'").fetchone())
            row = c.execute("SELECT status, error, finished_at IS NOT NULL FROM ops.jobs WHERE job_type = 'ingest.compare' "
                            "ORDER BY started_at DESC LIMIT 1").fetchone()
            self.assertEqual(row, ("failed", "RuntimeError: boom", True))
            stale = str(uuid.uuid4())
            c.execute("INSERT INTO ops.jobs (id, job_type, status, started_at) VALUES "
                      "(%s, 'ingest.compare', 'running', now() - interval '2 hours')", (stale,))
            m = q.job_metrics(c)
            self.assertEqual(m["stale_running"], 1)
            self.assertLess(m["terminal_or_in_progress_share"], 1)
            sync.close_interrupted(c)
            self.assertEqual(c.execute("SELECT status FROM ops.jobs WHERE id = %s", (stale,)).fetchone()[0], "failed")
            m = q.job_metrics(c)
        self.assertEqual((m["stale_running"], m["terminal_or_in_progress_share"]), (0, 1.0))
        self.assertGreaterEqual(m["by_type"]["ingest.compare"]["failed"], 2)
        self.assertIn("versions_to_review", m["changes_waiting"])

    def test_metadata_only_source_keeps_no_section_index(self):
        """F3-02a: the storage mode of a source limits what ingest records."""
        with self.conn() as c:
            skey = pl._resolve_source(c, self.key, None)[1]
            c.execute("UPDATE source.sources SET storage_mode = 'metadata_only' WHERE source_key = %s", (skey,))
            try:
                before = c.execute("SELECT count(*) FROM source.document_sections").fetchone()[0]
                with self.assertRaisesRegex(pl.PipelineError, "metadata_only"):
                    pl.ingest(c, self.key, V1)
                self.assertEqual(c.execute("SELECT count(*) FROM source.document_sections").fetchone()[0], before)
            finally:
                c.execute("UPDATE source.sources SET storage_mode = 'locator_only' WHERE source_key = %s", (skey,))

    def test_z_a_change_cited_by_records_needs_a_reviewer(self):
        """F3-06: a version whose changed sections are cited by records becomes current only by a reviewer."""
        with self.conn() as c:
            base = pl.ingest(c, self.key, V1)
            if base["status"] == "CANDIDATE":
                pl.promote(c, base["version_id"], "verified", "tester")
                pl.promote(c, base["version_id"], "current", "tester")
            cur = c.execute("SELECT v.id::text FROM source.source_versions v JOIN source.sources s ON s.id = v.source_id "
                            "JOIN source.documents d ON d.source_version_id = v.id WHERE d.doc_key = %s "
                            "AND v.status = 'current'", (self.key,)).fetchone()
            self.assertIsNotNone(cur)
            new = pl.ingest(c, self.key, "1. Intro\ntext\nB01 - Boot\nB01.FR.01 first, now changed\n")
            self.assertGreater(pl.recheck_count(c, new["version_id"]), 0)       # records cite B01.FR.01
            pl.promote(c, new["version_id"], "verified", "tester")
            with self.assertRaises(pl.PipelineError):
                pl.promote(c, new["version_id"], "current", "tester")
            uid = uuid.uuid4()
            c.execute("INSERT INTO iam.users (id, external_id) VALUES (%s, 'expert@test')", (uid,))
            c.execute("INSERT INTO iam.user_roles (user_id, role_id) SELECT %s, id FROM iam.roles WHERE name = "
                      "'reviewer'", (uid,))
            self.assertEqual(pl.promote(c, new["version_id"], "current", "expert@test")["to"], "current")

    def test_storage_modes_follow_d03(self):
        """D-03: no mode keeps full text; the database refuses one."""
        with self.conn() as c:
            with self.assertRaises(psycopg.errors.CheckViolation):
                c.execute("UPDATE source.sources SET storage_mode = 'full_text_internal'")


if __name__ == "__main__":
    unittest.main()
