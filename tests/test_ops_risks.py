"""New risks between audit runs (evplatform/ops/risks.py, plan F9-02) and their use in the job runner, the monthly
report and the Audit runs view; the domain coverage of the Company processes view (F5-14a). Runs when EV_DB_URL is
set (CI)."""
import os
import sys
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

try:
    import psycopg
    from evplatform.audit import review as rv
    from evplatform.audit import rules
    from evplatform.db import importer as imp
    from evplatform.db import migrate as mg
    from evplatform.ops import monthly, risks, runner
    from evplatform.process import library as lib
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")
BOOT = {"frame": [2, "1", "BootNotification", {"reason": "PowerUp", "chargingStation": {"model": "M", "vendorName": "V"}}],
        "direction": "to_csms"}
BOOT_OK = {"frame": [3, "1", {"currentTime": "2026-01-01T00:00:00Z", "interval": 300, "status": "Accepted"}],
           "direction": "to_station"}
BAD_ENUM = {"frame": [3, "1", {"currentTime": "2026-01-01T00:00:00Z", "interval": 300, "status": "Nope"}],
            "direction": "to_station"}
NO_REASON = {"frame": [2, "1", "BootNotification", {"chargingStation": {"model": "M", "vendorName": "V"}}],
             "direction": "to_csms"}


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class NewRisks(unittest.TestCase):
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
            c.execute("INSERT INTO iam.users (id, external_id) VALUES (%s, 'rev@test')", (uid,))
            c.execute("INSERT INTO iam.user_roles (user_id, role_id) SELECT %s, id FROM iam.roles WHERE name = "
                      "'reviewer'", (uid,))

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def record(self, c, trace, name, process="cold-boot"):
        res = rules.audit_trace(trace, "ocpp-2.0.1", process, name, ROOT, use_schemas=False)
        return str(rules.record(c, res, process)["audit_run_id"])

    def test_comparison_with_the_previous_run_of_the_scope(self):
        with psycopg.connect(self.url, autocommit=True) as c:
            first = self.record(c, [BOOT, BAD_ENUM], "a.json")
            fid = c.execute("SELECT id FROM audit.audit_findings WHERE audit_run_id = %s LIMIT 1", (first,)).fetchone()[0]
            rv.review(c, fid, "rev@test", "reject", "the trace came from a test bench")
            other = self.record(c, [BOOT, BOOT_OK], "x.json", process=None)          # another scope
            second = self.record(c, [NO_REASON, BAD_ENUM], "b.json")
            out = runner.run(c, sync_due=None)
            self.assertEqual(out["steps"]["regression"]["status"], "succeeded")
            done = {d["audit_run_id"]: d for d in out["steps"]["regression"]["result"]["compared"]}
            self.assertEqual(done[first]["previous"], None)
            self.assertEqual(done[other]["previous"], None)
            self.assertEqual((done[second]["previous"], done[second]["new"]), (first, 1))
            self.assertEqual(risks.record_pending(c)["compared"], [])                  # each run once
            stored = risks.for_runs(c, [second])[second]
            self.assertEqual(stored["summary"]["new"], 1)
            self.assertTrue(stored["new"][0]["signature"].startswith("required:"))
            self.assertEqual(len(stored["stays_after_rejection"]), 1)               # rejected before, back again

            now = datetime.now(timezone.utc)
            r = monthly.build(c, f"{now.year:04d}-{now.month:02d}")
            self.assertEqual([n["audit_run_id"] for n in r["new_risks"]], [second])
            md = monthly.to_markdown(r)
            self.assertIn("## New risks", md)
            self.assertIn("back after a rejection", md)

            domain = c.execute("SELECT key FROM taxonomy.domains WHERE level = 2 ORDER BY key LIMIT 1").fetchone()[0]
            lib.import_version(c, "acme-boot", "ACME boot", domain, "stateDiagram-v2\n[*] --> a\na --> [*]\n", "mermaid",
                               "author@test")

        import ev_web
        saved = os.environ.get("EV_DB_URL")
        os.environ["EV_DB_URL"] = self.url
        try:
            audits = ev_web.db_state("audits")
            procs = ev_web.db_state("company-processes")
        finally:
            if saved is None:
                os.environ.pop("EV_DB_URL", None)
            else:
                os.environ["EV_DB_URL"] = saved
        runs = {r["audit_run_id"]: r for r in audits["runs"]}
        self.assertEqual(runs[second]["since_previous"]["new"], 1)
        self.assertEqual(runs[second]["since_previous"]["back_after_rejection"], 1)
        self.assertEqual(runs[first]["since_previous"], {"previous": None})
        self.assertEqual(runs[second]["skills"], ["ev-ocpp-expert"])
        self.assertEqual(runs[second]["unavailable"], [])                    # cold-boot depends on no unavailable norm
        p = procs["processes"][0]
        self.assertEqual((p["domain"], p["domain_level"], p["domain_top"]), (domain, 2, domain.split(".")[0]))
        cov = {d["domain"]: d for d in procs["domains"]}
        self.assertEqual(cov[domain.split(".")[0]]["processes"], 1)
        self.assertEqual(sum(d["processes"] for d in procs["domains"]), 1)
        self.assertTrue(all(isinstance(d["skills"], list) for d in procs["domains"]))


if __name__ == "__main__":
    unittest.main()
