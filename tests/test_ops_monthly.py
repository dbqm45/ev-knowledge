"""The monthly report (evplatform/ops/monthly.py, plan F3-08). The month bounds run without a database; the report runs
when EV_DB_URL is set (CI). No network: the fetcher transport is a fake."""
import json
import os
import sys
import tempfile
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from evplatform.ops import monthly  # noqa: E402

try:
    import psycopg
    from evplatform.audit import worker
    from evplatform.db import importer as imp
    from evplatform.db import migrate as mg
    from evplatform.ingest import fetcher as f
    from evplatform.ops import runner
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")
TRACE = [{"frame": [2, "1", "Heartbeat", {}], "direction": "to_station"}]


class Bounds(unittest.TestCase):
    def test_month_bounds(self):
        s, e, label = monthly.month_bounds("2026-12")
        self.assertEqual((s, e, label), (datetime(2026, 12, 1, tzinfo=timezone.utc),
                                         datetime(2027, 1, 1, tzinfo=timezone.utc), "2026-12"))
        _, _, label = monthly.month_bounds(None, now=datetime(2027, 1, 15, tzinfo=timezone.utc))
        self.assertEqual(label, "2026-12")                       # default: the previous full month
        _, _, label = monthly.month_bounds(None, now=datetime(2026, 7, 3, tzinfo=timezone.utc))
        self.assertEqual(label, "2026-06")
        for bad in ("2026", "2026-13", "december"):
            with self.assertRaises(ValueError):
                monthly.month_bounds(bad)


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class Report(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "evm_" + uuid.uuid4().hex[:12]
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

    def test_report_of_the_current_month(self):
        def refused(url, headers):
            return f.Response(503, {"Content-Type": "text/plain"}, b"", url)

        now = datetime.now(timezone.utc)
        month = f"{now.year:04d}-{now.month:02d}"
        with psycopg.connect(self.url, autocommit=True) as c:
            empty = monthly.build(c, month)
            self.assertEqual(empty["audits"]["runs"], {})
            self.assertIn("No audit run was created.", monthly.to_markdown(empty))
            worker.create(c, self.trace, "ocpp-2.0.1")
            runner.run(c, sync_due=0, transport=refused, pause=0, max_audits=1)
            r = monthly.build(c, month)
            jid = monthly.record(c, r)
            row = c.execute("SELECT job_type, status, payload->>'month' FROM ops.jobs WHERE id = %s", (jid,)).fetchone()
            other = monthly.build(c, "2001-01")
        self.assertEqual(row, (monthly.JOB_TYPE, "succeeded", month))
        self.assertEqual(r["month"], month)
        self.assertTrue(r["sources"]["sync_runs"])                         # the refused fetches were recorded
        self.assertEqual(sum(r["audits"]["runs"]["message_trace"].values()), 1)
        self.assertIn("audits_awaiting_review", r["waiting_for_a_person"])
        self.assertEqual((other["sources"]["sync_runs"], other["audits"]["runs"], other["document_versions"]),
                         ({}, {}, []))                                     # another month sees none of it
        md = monthly.to_markdown(r)
        for head in (f"# Monthly report {month}", "## Sources", "## New document versions",
                     "## Document comparisons and impact", "## Audits", "## Company processes", "## Job health",
                     "## Waiting for a person now", "## Notes"):
            self.assertIn(head, md)
        self.assertNotIn("Heartbeat", json.dumps(r) + md)                  # no trace content, counts and keys only


if __name__ == "__main__":
    unittest.main()
