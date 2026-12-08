"""The job runner (evplatform/ops/runner.py, plan F3-09) and the automatic impact analysis after ingest (F9-01). No
network: the fetcher transport is a fake. Runs when EV_DB_URL is set (CI)."""
import json
import os
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

try:
    import psycopg
    from psycopg.types.json import Jsonb
    from evplatform.audit import worker
    from evplatform.db import importer as imp
    from evplatform.db import migrate as mg
    from evplatform.ingest import fetcher as f
    from evplatform.knowledge import impact
    from evplatform.ops import runner
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")
TRACE = [{"frame": [2, "1", "Heartbeat", {}], "direction": "to_station"}]


def refused(url, headers):
    return f.Response(503, {"Content-Type": "text/plain"}, b"", url)


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class Runner(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "evo_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)
        imp.import_knowledge(cls.url, ROOT, keep=2)
        cls.tmp = tempfile.TemporaryDirectory()
        cls.trace = Path(cls.tmp.name) / "trace.json"
        cls.trace.write_text(json.dumps(TRACE), encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def conn(self):
        return psycopg.connect(self.url, autocommit=True)

    def jobs(self, c, job_type):
        return c.execute("SELECT count(*) FROM ops.jobs WHERE job_type = %s", (job_type,)).fetchone()[0]

    def test_1_one_run_does_every_step_once(self):
        with self.conn() as c:
            c.execute("INSERT INTO ops.jobs (id, job_type, status, payload, result, finished_at) "
                      "VALUES (%s, 'ingest.compare', 'succeeded', %s, %s, now())",
                      (uuid.uuid4(), Jsonb({"doc": "201-P2"}),
                       Jsonb({"diff": {"added": [], "removed": ["B01.FR.01"], "changed": [], "renumbered": [],
                                       "unchanged": 10}})))
            made = worker.create(c, self.trace, "ocpp-2.0.1")
            before = self.jobs(c, "ops.run")
            dry = runner.run(c, sync_due=0, dry_run=True)
            self.assertEqual(dry["status"], "dry_run")
            self.assertTrue(dry["would_sync"])
            self.assertEqual(self.jobs(c, "ops.run"), before)                      # a dry run changes nothing

            out = runner.run(c, sync_due=0, transport=refused, pause=0)
            self.assertEqual(out["status"], "succeeded", out)
            st = out["steps"]
            self.assertEqual(list(st), ["close_interrupted", "source_sync", "impact", "audits", "regression", "waiting_for_a_person"])
            self.assertGreater(st["source_sync"]["result"]["counts"]["failed"], 0)   # the fake refuses every fetch
            analysed = st["impact"]["result"]["analysed"]
            self.assertEqual([(a["document"], a["status"]) for a in analysed], [("201-P2", "succeeded")])
            self.assertGreater(analysed[0]["summary"]["direct"], 0)
            self.assertEqual([r["audit_run_id"] for r in st["audits"]["result"]["runs"]], [made["audit_run_id"]])
            self.assertEqual(st["audits"]["result"]["stopped_by"], "idle")
            self.assertGreaterEqual(st["waiting_for_a_person"]["result"]["audits_awaiting_review"], 1)
            row = c.execute("SELECT status, result FROM ops.jobs WHERE id = %s", (out["job_id"],)).fetchone()
            self.assertEqual(row[0], "succeeded")
            stored = c.execute("SELECT result FROM ops.jobs WHERE job_type = 'impact.analysis'").fetchone()[0]
            self.assertIn(("requirement", "cold-boot.01"), {(d["kind"], d["key"]) for d in stored["direct"]})

            again = runner.run(c, sync_due=None)                                     # nothing new: nothing repeated
            self.assertNotIn("source_sync", again["steps"])
            self.assertEqual(again["steps"]["impact"]["result"]["analysed"], [])
            self.assertEqual(again["steps"]["audits"]["result"]["runs"], [])
            self.assertEqual(self.jobs(c, "impact.analysis"), 1)

    def test_2_runs_never_overlap(self):
        with self.conn() as holder, self.conn() as c:
            holder.execute("SELECT pg_advisory_lock(%s)", (runner.LOCK,))
            self.assertEqual(runner.run(c, sync_due=None)["status"], "skipped")
            holder.execute("SELECT pg_advisory_unlock(%s)", (runner.LOCK,))
            self.assertEqual(runner.run(c, sync_due=None)["status"], "succeeded")

    def test_3_a_failing_step_is_recorded_and_the_others_still_run(self):
        with self.conn() as c, mock.patch.object(impact, "record_pending", side_effect=RuntimeError("boom")):
            out = runner.run(c, sync_due=None)
            self.assertEqual(out["status"], "failed")
            self.assertEqual(out["steps"]["impact"], {"status": "failed", "error": "RuntimeError: boom",
                                                      "seconds": out["steps"]["impact"]["seconds"]})
            self.assertEqual(out["steps"]["audits"]["status"], "succeeded")
            err = c.execute("SELECT error FROM ops.jobs WHERE id = %s", (out["job_id"],)).fetchone()[0]
            self.assertEqual(err, "failed steps: impact")


if __name__ == "__main__":
    unittest.main()
