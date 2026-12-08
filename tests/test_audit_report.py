"""Audit report (plan F8-06). Runs when EV_DB_URL is set."""
import json
import os
import sys
import unittest
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

try:
    import psycopg
    from evplatform.audit import compare as cmp
    from evplatform.audit import coverage as cov
    from evplatform.audit import regression as rg
    from evplatform.audit import report as rp
    from evplatform.audit import review as rv
    from evplatform.audit import rules
    from evplatform.db import importer as imp
    from evplatform.db import migrate as mg
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")
SECRET_ID = "".join(["04", "A1B2", "C3D4", "E5F6"])     # a synthetic token uid, built at run time


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class Report(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "evp_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)
        imp.import_knowledge(cls.url, ROOT, keep=2)
        with psycopg.connect(cls.url, autocommit=True) as c:
            uid = uuid.uuid4()
            c.execute("INSERT INTO iam.users (id, external_id) VALUES (%s, 'rev@test')", (uid,))
            c.execute("INSERT INTO iam.user_roles (user_id, role_id) SELECT %s, id FROM iam.roles WHERE name = "
                      "'reviewer'", (uid,))

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def conn(self):
        return psycopg.connect(self.url, autocommit=True)

    def test_trace_run_report(self):
        trace = [{"frame": [2, "1", "Authorize", {"idToken": {"idToken": SECRET_ID, "type": "Nope"}}],
                  "direction": "to_station"}]
        res = rules.audit_trace(trace, "ocpp-2.0.1", "ac-charging-rfid", "t", ROOT, use_schemas=False)
        with self.conn() as c:
            run = rules.record(c, res, "ac-charging-rfid")["audit_run_id"]
            rg.propose_for_run(c, run)
            fid = c.execute("SELECT id FROM audit.audit_findings WHERE audit_run_id = %s ORDER BY finding_key LIMIT 1",
                            (run,)).fetchone()[0]
            rv.review(c, fid, "rev@test", "reject", "the trace was captured on a test bench")
            r = rp.build(c, run)
            before = c.execute("SELECT count(*) FROM audit.audit_findings").fetchone()[0]
            rp.build(c, run)
            self.assertEqual(c.execute("SELECT count(*) FROM audit.audit_findings").fetchone()[0], before)
        self.assertEqual(r["audit_run"]["type"], "message_trace")
        self.assertEqual(r["summary"]["findings"], len(res["findings"]))
        self.assertEqual(r["summary"]["proposed_tests"], len(res["findings"]))
        self.assertEqual(r["summary"]["by_status"].get("rejected"), 1)
        self.assertEqual(r["summary"]["awaiting_review"], len(res["findings"]) - 1)
        reviewed = [f for f in r["findings"] if f["reviews"]]
        self.assertEqual(reviewed[0]["reviews"][0]["decision"], "reject")
        self.assertIn("No code snapshot is linked to this run.", r["limitations"])
        text = json.dumps(r) + rp.to_markdown(r)
        self.assertNotIn(SECRET_ID, text)                  # the frame is referenced by hash, never copied
        md = rp.to_markdown(r)
        for head in ("# Audit report", "## Summary", "## Findings", "## Limitations", "Proposed test (proposed)"):
            self.assertIn(head, md)
        self._check_pdf(r)

    def _check_pdf(self, r):
        try:
            import reportlab  # noqa: F401
        except ImportError:
            with self.assertRaises(rp.MissingDependency) as e:
                rp.to_pdf(r)
            self.assertIn("reportlab", str(e.exception))
            return
        import base64
        import re
        import zlib
        pdf = rp.to_pdf(r)
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertEqual(pdf, rp.to_pdf(r))                # invariant output: the same report gives the same bytes
        text = pdf
        for raw in re.findall(rb"stream\r?\n(.*?)endstream", pdf, re.S):
            try:                                           # ReportLab streams: ASCII85, then Flate
                text += zlib.decompress(base64.a85decode(raw.strip(), adobe=True))
            except (ValueError, zlib.error):
                text += raw
        self.assertNotIn(SECRET_ID.encode(), text)         # the frame stays a hash in the PDF too
        for head in (b"Summary", b"Findings", b"Limitations"):
            self.assertIn(head, text)

    def test_coverage_run_report_lists_unavailable_documents(self):
        with self.conn() as c:
            out = cov.run(c, None, ["dc-charging.01", "cold-boot.01"], {})
            r = rp.build(c, out["audit_run_id"])
            with self.assertRaises(ValueError):
                rp.build(c, uuid.uuid4())
        self.assertEqual(r["coverage"]["by_status"].get("source_unavailable"), 1)
        self.assertTrue(r["unavailable_documents"])
        self.assertIn("Depends on documents the base cannot check", rp.to_markdown(r))
        self._check_pdf(r)

    def test_compare_two_runs(self):
        boot = {"frame": [2, "1", "BootNotification", {"reason": "PowerUp"}], "direction": "to_csms"}
        hb = {"frame": [2, "2", "Heartbeat", {}], "direction": "to_csms"}
        first = rules.audit_trace([boot], "ocpp-2.0.1", None, "monday.json", ROOT, use_schemas=False)
        second = rules.audit_trace([hb, dict(boot, frame=[2, "3", "BootNotification", {"reason": "PowerUp"}])],
                                   "ocpp-2.0.1", None, "tuesday.json", ROOT, use_schemas=False)
        with self.conn() as c:
            a = rules.record(c, first)["audit_run_id"]
            b = rules.record(c, second)["audit_run_id"]
            fid = c.execute("SELECT f.id FROM audit.audit_findings f WHERE f.audit_run_id = %s AND "
                            "f.finding_key LIKE 'required:%%'", (a,)).fetchone()[0]
            rv.review(c, fid, "rev@test", "reject", "the bench station omits it on purpose")
            r = cmp.compare(c, a, b)
            cov_a = cov.run(c, None, ["cold-boot.01"], {})["audit_run_id"]
            cov_b = cov.run(c, None, ["cold-boot.01"], {"cold-boot.01": [
                {"type": "code", "source_ref": {"path": "src/boot.py"}, "locator": {"lines": [1, 2]},
                 "supports_or_refutes": "supports", "excerpt_hash": "a" * 64},
                {"type": "test", "source_ref": {"path": "tests/boot.py"}, "locator": {"lines": [1, 2]},
                 "supports_or_refutes": "supports", "excerpt_hash": "b" * 64}]})["audit_run_id"]
            rc = cmp.compare(c, cov_a, cov_b)
            with self.assertRaises(ValueError):
                cmp.compare(c, a, uuid.uuid4())
        sigs = {e["signature"]: e for e in r["stays"]}
        self.assertIn("required:BootNotification:chargingStation", sigs)   # same problem, other trace and frame
        self.assertEqual(sigs["required:BootNotification:chargingStation"]["earlier_decisions"], ["reject"])
        self.assertEqual(r["summary"]["stays_after_rejection"], 1)
        self.assertTrue(any(e["signature"].startswith("unanswered:Heartbeat") for e in r["new"]))
        self.assertEqual(rc["coverage_changes"], [{"requirement": "cold-boot.01", "earlier": "missing",
                                                   "later": "covered"}])
        self.assertEqual([e["signature"] for e in rc["gone"]], ["coverage:cold-boot.01"])


if __name__ == "__main__":
    unittest.main()
