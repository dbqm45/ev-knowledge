"""The audit worker (plan F5-07a): a queued run, checkpoints, resuming an interrupted run without writing a finding
twice, and the end of the run with a person. Runs when EV_DB_URL is set."""
import json
import os
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from evplatform.audit import review  # noqa: E402
from evplatform.audit import rules  # noqa: E402
from evplatform.audit import worker  # noqa: E402

try:
    import psycopg
    from evplatform.db import importer as imp
    from evplatform.db import migrate as mg
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")

# Each call is sent in the wrong direction and never answered: two findings per frame.
TRACE = [{"frame": [2, str(i), "Heartbeat", {}], "direction": "to_station"} for i in range(1, 8)]


class Interrupted(BaseException):
    """Stands for a worker process that dies: nothing in the worker catches it."""


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class Worker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "evw_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)
        imp.import_knowledge(cls.url, ROOT, keep=2)
        with psycopg.connect(cls.url, autocommit=True) as c:
            for ext, role in (("rev@test", "reviewer"), ("eng@test", "viewer")):
                uid = uuid.uuid4()
                c.execute("INSERT INTO iam.users (id, external_id) VALUES (%s, %s)", (uid, ext))
                c.execute("INSERT INTO iam.user_roles (user_id, role_id) SELECT %s, id FROM iam.roles WHERE name = %s",
                          (uid, role))
        cls.tmp = tempfile.TemporaryDirectory()
        cls.trace = Path(cls.tmp.name) / "trace.json"
        cls.trace.write_text(json.dumps(TRACE), encoding="utf-8")
        cls.expected = len(rules.audit_trace(TRACE, "ocpp-2.0.1", None, "trace.json", ROOT, use_schemas=False)["findings"])

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def conn(self):
        return psycopg.connect(self.url, autocommit=True)

    def findings(self, c, rid):
        return c.execute("SELECT count(*), count(DISTINCT finding_key) FROM audit.audit_findings WHERE audit_run_id = %s",
                         (rid,)).fetchone()

    def test_queued_run_ends_awaiting_review_and_needs_a_reviewer(self):
        self.assertGreater(self.expected, 4)
        with self.conn() as c:
            made = worker.create(c, self.trace, "ocpp-2.0.1", requested_by="eng@test")
            self.assertEqual(made["status"], "queued")
            scope = c.execute("SELECT scope FROM audit.audit_runs WHERE id = %s", (made["audit_run_id"],)).fetchone()[0]
            self.assertNotIn("frame", json.dumps(scope))                     # a pointer to the input, not the input
            out = worker.run(c, made["audit_run_id"], use_schemas=False)
            self.assertEqual((out["status"], out["findings"], out["resumed"]), ("awaiting_review", self.expected, False))
            self.assertEqual(out["proposals"], self.expected)
            st = worker.status(c, made["audit_run_id"])
            self.assertEqual(st["run_status"], "awaiting_review")
            self.assertEqual(st["findings_by_status"], {"open": self.expected})
            self.assertNotIn("path", st["scope"]["input"])
            self.assertEqual(st["checkpoint"]["stage"], "awaiting_review")
            with self.assertRaises(worker.WorkerError):
                worker.complete(c, made["audit_run_id"], "eng@test")           # not a reviewer
            with self.assertRaises(worker.WorkerError):
                worker.complete(c, made["audit_run_id"], "rev@test")           # findings still open
            for (fid,) in c.execute("SELECT id FROM audit.audit_findings WHERE audit_run_id = %s",
                                    (made["audit_run_id"],)).fetchall():
                review.review(c, fid, "rev@test", "reject", "synthetic trace made for the worker test")
            self.assertEqual(worker.complete(c, made["audit_run_id"], "rev@test")["status"], "completed")
            row = next(r for r in worker.recent(c) if r["audit_run_id"] == made["audit_run_id"])
            self.assertEqual((row["run_status"], row["input"], row["findings_by_status"]),
                             ("completed", "trace.json", {"rejected": self.expected}))

    def test_report_names_a_requester_who_is_not_a_registered_user(self):
        from evplatform.audit import report
        with self.conn() as c:
            known = worker.create(c, self.trace, "ocpp-2.0.1", requested_by="eng@test")["audit_run_id"]
            unknown = worker.create(c, self.trace, "ocpp-2.0.1", requested_by="nobody@test")["audit_run_id"]
            self.assertEqual(report.build(c, known)["audit_run"]["requested_by"], "eng@test")
            self.assertEqual(report.build(c, unknown)["audit_run"]["requested_by"],
                             "nobody@test (not a registered user)")
            for rid in (known, unknown):
                worker.cancel(c, rid, "rev@test")

    def test_interrupted_run_resumes_from_its_checkpoint(self):
        with self.conn() as c:
            made = worker.create(c, self.trace, "ocpp-2.0.1", requested_by="eng@test")
            rid = made["audit_run_id"]

            def die(state):
                raise Interrupted()
            with self.assertRaises(Interrupted):
                worker.run(c, rid, batch=4, use_schemas=False, after_batch=die)
            self.assertEqual(c.execute("SELECT status FROM audit.audit_runs WHERE id = %s", (rid,)).fetchone()[0],
                             "running")
            self.assertEqual(self.findings(c, rid)[0], 4)
            # A worker looking for work does not take a run that moved recently ...
            self.assertEqual(worker.run(c, use_schemas=False)["status"], "idle")
            # ... but one that has not moved for an hour is taken over.
            c.execute("UPDATE audit.audit_runs SET heartbeat_at = now() - interval '2 hours' WHERE id = %s", (rid,))
            # A finding written after the checkpoint and before the process died is not written twice.
            out = worker.run(c, batch=4, use_schemas=False)
            self.assertEqual((out["audit_run_id"], out["status"], out["resumed"]), (rid, "awaiting_review", True))
            total, distinct = self.findings(c, rid)
            self.assertEqual(total, self.expected)
            self.assertEqual(distinct, total)

    def test_changed_input_fails_the_run_and_states_why(self):
        with self.conn() as c:
            p = Path(self.tmp.name) / "changed.json"
            p.write_text(json.dumps(TRACE[:1]), encoding="utf-8")
            made = worker.create(c, p, "ocpp-2.0.1")
            p.write_text(json.dumps(TRACE[:2]), encoding="utf-8")
            out = worker.run(c, made["audit_run_id"], use_schemas=False)
            self.assertEqual(out["status"], "failed")
            self.assertIn("SHA-256", out["error"])
            self.assertIn("SHA-256", worker.status(c, made["audit_run_id"])["error"])
            with self.assertRaises(worker.WorkerError):
                worker.run(c, made["audit_run_id"])                                 # a failed run is not taken again

    def test_cancel_and_bad_requests(self):
        with self.conn() as c:
            made = worker.create(c, self.trace, "ocpp-1.6")
            with self.assertRaises(worker.WorkerError):
                worker.cancel(c, made["audit_run_id"], " ")
            self.assertEqual(worker.cancel(c, made["audit_run_id"], "eng@test")["status"], "cancelled")
            with self.assertRaises(worker.WorkerError):
                worker.cancel(c, made["audit_run_id"], "eng@test")
            with self.assertRaises(worker.WorkerError):
                worker.create(c, self.trace, "ocpp-9")
            with self.assertRaises(worker.WorkerError):
                worker.create(c, Path(self.tmp.name) / "missing.json", "ocpp-2.0.1")
            self.assertEqual(worker.status(c, str(uuid.uuid4()))["code"], "NOT_FOUND")
            self.assertEqual(worker.status(c, "'; DROP TABLE x")["code"], "NOT_FOUND")


if __name__ == "__main__":
    unittest.main()
