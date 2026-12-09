"""OCPI audits in the audit worker (plan F5-07a): a recorded OCPI exchange and the reconciliation of its CDRs with an
OCPP trace go through the same path as an OCPP trace audit: findings with hashed evidence, review, report. The unit
tests run without a database; the worker tests run when EV_DB_URL is set."""
import hashlib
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

from evplatform.audit import roaming_audit as ra  # noqa: E402
from evplatform.audit import worker  # noqa: E402

try:
    import psycopg
    from evplatform.db import importer as imp
    from evplatform.db import migrate as mg
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")

SECRET = "TOKEN-UID-SECRET-4711"
OK = {"status_code": 1000, "status_message": "Success", "timestamp": "2026-12-09T10:00:00Z"}
TOKEN_URL = f"https://cpo.example/ocpi/2.3.0/tokens/NL/TNM/{SECRET}"
EP = [{"identifier": "tokens", "role": "RECEIVER", "url": "https://cpo.example/ocpi/2.3.0/tokens"},
      {"identifier": "cdrs", "role": "RECEIVER", "url": "https://msp.example/ocpi/2.3.0/cdrs"}]
# A DELETE on Tokens (no such method) and a response without the envelope fields.
EXCHANGE = {"records": [{"method": "DELETE", "url": TOKEN_URL, "status": 200, "response": OK},
                        {"method": "GET", "url": TOKEN_URL, "status": 200, "response": {"status_code": 1000}}],
            "endpoints": EP}


def _cdr(**kw):
    c = {"id": "CDR1", "start_date_time": "2026-12-09T10:20:00Z", "end_date_time": "2026-12-09T11:00:00Z",
         "total_energy": 7.0, "charging_periods": [{"start_date_time": "2026-12-09T10:20:00Z",
                                                    "dimensions": [{"type": "ENERGY", "volume": 5.0}]}]}
    c.update(kw)
    return {"method": "POST", "url": "https://msp.example/ocpi/2.3.0/cdrs", "request": c, "status": 201}


def _tev(mid, event, seq, ts, wh):
    return [{"frame": [2, mid, "TransactionEvent", {
        "eventType": event, "seqNo": seq, "timestamp": ts, "triggerReason": "Authorized",
        "transactionInfo": {"transactionId": "T1"}, "meterValue": [{"timestamp": ts, "sampledValue": [{"value": wh}]}]}]},
        {"frame": [3, mid, {}]}]


# The CDR states 7 kWh and a start 15 minutes after the transaction; the meter says 5 kWh.
CDRS = {"records": [_cdr()], "endpoints": EP[1:],
        "frames": _tev("a", "Started", 0, "2026-12-09T10:05:00Z", 1000)
        + _tev("b", "Ended", 1, "2026-12-09T10:50:00Z", 6000),
        "links": [{"transaction_id": "T1", "cdr_id": "CDR1"}]}


class Unit(unittest.TestCase):
    def test_exchange_findings_carry_a_source_and_a_hash_not_the_record(self):
        out = ra.audit_input("ocpi_exchange", EXCHANGE, {"protocol": "ocpi-2.3.0"}, "ex.json", ROOT)
        rules_ = sorted(f.finding_key.split(":")[0] for f in out["findings"])
        self.assertEqual(rules_, ["ocpi_envelope", "ocpi_method"])
        for f in out["findings"]:
            kinds = [e.evidence_type for e in f.evidence]
            self.assertEqual(kinds, ["standard", "log"])
            self.assertRegex(f.evidence[0].source_ref["tag"], r"^\[OCPI230 §[0-9.]+\]$")
            log = f.evidence[1]
            i = log.locator["record"]
            want = hashlib.sha256(json.dumps(EXCHANGE["records"][i], sort_keys=True, ensure_ascii=False)
                                  .encode()).hexdigest()
            self.assertEqual(log.excerpt_hash, want)
            self.assertEqual(f.classification, "potential_issue")
            self.assertNotIn(SECRET, json.dumps([f.title, f.description, [e.source_ref for e in f.evidence],
                                                 [e.locator for e in f.evidence]]))

    def test_221_uses_its_own_document(self):
        data = {"records": [dict(EXCHANGE["records"][0], url=TOKEN_URL.replace("2.3.0", "2.2.1"))],
                "endpoints": [dict(EP[0], url=EP[0]["url"].replace("2.3.0", "2.2.1"))]}
        out = ra.audit_input("ocpi_exchange", data, {"protocol": "ocpi-2.2.1"}, "ex.json", ROOT)
        self.assertTrue(out["findings"])
        self.assertTrue(all(f.evidence[0].source_ref["tag"].startswith("[OCPI221 ") for f in out["findings"]))

    def test_reconciliation_needs_the_tolerances_for_derived_rules(self):
        scope = {"protocol": "ocpi-2.3.0"}
        none = ra.audit_input("cdr_reconciliation", CDRS, scope, "cdr.json", ROOT)
        self.assertEqual(none["findings"], [])
        scope["options"] = {"energy_tolerance_wh": 10, "time_tolerance_s": 60}
        out = ra.audit_input("cdr_reconciliation", CDRS, scope, "cdr.json", ROOT)
        self.assertEqual(sorted(f.finding_key.split(":")[0] for f in out["findings"]),
                         ["cdr_energy_meter", "cdr_energy_periods", "cdr_time_window"])
        self.assertTrue(all(f.confidence == 0.5 for f in out["findings"]))

    def test_bad_input(self):
        self.assertIn("error", ra.audit_input("ocpi_exchange", [], {"protocol": "ocpi-2.3.0"}, "x", ROOT))
        self.assertIn("error", ra.audit_input("ocpi_exchange", EXCHANGE, {"protocol": "ocpp-2.0.1"}, "x", ROOT))
        self.assertIn("error", ra.audit_input("other", EXCHANGE, {"protocol": "ocpi-2.3.0"}, "x", ROOT))


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class Worker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "evr_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)
        imp.import_knowledge(cls.url, ROOT, keep=2)
        with psycopg.connect(cls.url, autocommit=True) as c:
            uid = uuid.uuid4()
            c.execute("INSERT INTO iam.users (id, external_id) VALUES (%s, %s)", (uid, "rev@test"))
            c.execute("INSERT INTO iam.user_roles (user_id, role_id) SELECT %s, id FROM iam.roles WHERE name = %s",
                      (uid, "reviewer"))
        cls.tmp = tempfile.TemporaryDirectory()
        cls.exchange = Path(cls.tmp.name) / "exchange.json"
        cls.exchange.write_text(json.dumps(EXCHANGE), encoding="utf-8")
        cls.cdrs = Path(cls.tmp.name) / "cdrs.json"
        cls.cdrs.write_text(json.dumps(CDRS), encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def conn(self):
        return psycopg.connect(self.url, autocommit=True)

    def test_exchange_run_ends_awaiting_review_with_hashed_evidence_and_a_report(self):
        from evplatform.audit import report, review
        with self.conn() as c:
            made = worker.create(c, self.exchange, "ocpi-2.3.0", audit_type="ocpi_exchange", requested_by="rev@test")
            out = worker.run(c, made["audit_run_id"])
            self.assertEqual((out["status"], out["findings"]), ("awaiting_review", 2))
            typ, scope = c.execute("SELECT audit_type, scope FROM audit.audit_runs WHERE id = %s",
                                   (made["audit_run_id"],)).fetchone()
            self.assertEqual((typ, scope["protocol"]), ("ocpi_exchange", "ocpi-2.3.0"))
            stored = c.execute("SELECT f.title, f.description, e.source_ref, e.locator, e.excerpt_hash "
                               "FROM audit.audit_findings f JOIN audit.finding_evidence e ON e.finding_id = f.id "
                               "WHERE f.audit_run_id = %s", (made["audit_run_id"],)).fetchall()
            self.assertEqual(len(stored), 4)                       # a source and a hashed record per finding
            self.assertNotIn(SECRET, json.dumps(stored, default=str))
            self.assertEqual(sum(1 for r in stored if r[4]), 2)
            st = worker.status(c, made["audit_run_id"])
            self.assertEqual((st["audit_type"], st["findings_by_status"]), ("ocpi_exchange", {"open": 2}))
            for (fid,) in c.execute("SELECT id FROM audit.audit_findings WHERE audit_run_id = %s",
                                    (made["audit_run_id"],)).fetchall():
                review.review(c, fid, "rev@test", "approve", "the recorded exchange shows it")
            self.assertEqual(worker.complete(c, made["audit_run_id"], "rev@test")["status"], "completed")
            r = report.build(c, made["audit_run_id"])
            self.assertEqual((r["audit_run"]["type"], r["summary"]["by_status"]), ("ocpi_exchange", {"confirmed": 2}))
            self.assertTrue(all(t.startswith("[OCPI230 ") for t in r["standards_cited"]))
            md = report.to_markdown(r)
            self.assertIn("ocpi-2.3.0", md)
            self.assertTrue(report.to_pdf(r).startswith(b"%PDF"))
            self.assertNotIn(SECRET, json.dumps(r, default=str) + md)
            # The reports page of the site (tools/ev_web.py) gives the same report without the server path of the input.
            import ev_web
            import render_site
            saved = os.environ.get("EV_DB_URL")
            os.environ["EV_DB_URL"] = self.url
            try:
                state = ev_web.db_state("report:" + made["audit_run_id"])
                missing = ev_web.db_state("report:" + str(uuid.uuid4()))
            finally:
                os.environ["EV_DB_URL"] = saved
            self.assertEqual(state["report"]["summary"], r["summary"])
            self.assertNotIn("path", state["report"]["audit_run"]["scope"]["input"])
            self.assertNotIn(str(self.exchange), json.dumps(state))
            self.assertEqual(missing, {"database": "ok", "error": "not_found"})
            page = render_site.view_audit_report(state, made["audit_run_id"])
            self.assertIn("ocpi_exchange", page)
            self.assertNotIn(SECRET, page)
            self.assertTrue(ev_web.report_file(state, "pdf").startswith(b"%PDF"))

    def test_reconciliation_run_keeps_its_options(self):
        with self.conn() as c:
            made = worker.create(c, self.cdrs, "ocpi-2.3.0", audit_type="cdr_reconciliation",
                                 options={"ocpp_protocol": "ocpp-2.0.1", "energy_tolerance_wh": 10,
                                          "time_tolerance_s": 60})
            scope = c.execute("SELECT scope FROM audit.audit_runs WHERE id = %s", (made["audit_run_id"],)).fetchone()[0]
            self.assertEqual(scope["options"]["energy_tolerance_wh"], 10)
            self.assertNotIn("TransactionEvent", json.dumps(scope))          # a pointer to the input, not the input
            out = worker.run(c, made["audit_run_id"])
            self.assertEqual((out["status"], out["findings"]), ("awaiting_review", 3))

    def test_bad_requests(self):
        with self.conn() as c:
            for kw in ({"protocol": "ocpp-2.0.1", "audit_type": "ocpi_exchange"},
                       {"protocol": "ocpi-2.1.1", "audit_type": "ocpi_exchange"},
                       {"protocol": "ocpi-2.3.0", "audit_type": "message_trace"},
                       {"protocol": "ocpi-2.3.0", "audit_type": "ocpi_exchange", "process": "cold-boot"},
                       {"protocol": "ocpi-2.3.0", "audit_type": "cdr_reconciliation",
                        "options": {"ocpp_protocol": "ocpp-9"}},
                       {"protocol": "ocpi-2.3.0", "audit_type": "nope"}):
                with self.subTest(kw=kw), self.assertRaises(worker.WorkerError):
                    worker.create(c, self.exchange, kw.pop("protocol"), **kw)
            # A wrong input shape fails the run and says why.
            bad = Path(self.tmp.name) / "bad.json"
            bad.write_text("[]", encoding="utf-8")
            made = worker.create(c, bad, "ocpi-2.3.0", audit_type="ocpi_exchange")
            out = worker.run(c, made["audit_run_id"])
            self.assertEqual(out["status"], "failed")
            self.assertIn("records", out["error"])


if __name__ == "__main__":
    unittest.main()
