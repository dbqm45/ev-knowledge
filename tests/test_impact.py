"""Impact analysis from a change of a standard (plan F9-01). The database part runs when EV_DB_URL is set."""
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
    from psycopg.types.json import Jsonb
    from evplatform.db import importer as imp
    from evplatform.db import migrate as mg
    from evplatform.knowledge import impact
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class Database(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "evm_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)
        imp.import_knowledge(cls.url, ROOT, keep=2)

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def conn(self):
        return psycopg.connect(self.url, autocommit=True)

    def test_a_requirement_change_reaches_its_process_and_oca_tests(self):
        with self.conn() as c:
            r = impact.analyse(c, "201-P2", ["B01.FR.01"])
            direct = {(d["kind"], d["key"]) for d in r["direct"]}
            self.assertIn(("requirement", "cold-boot.01"), direct)
            self.assertIn(("process", "cold-boot"), direct)
            self.assertIn("cold-boot", [p["process"] for p in r["processes"]])
            tests = {t["test"]: t for t in r["tests"]}
            self.assertIn("oca:ocpp-2.0.1:TC_B_01_CS", tests)
            # every listed test is linked to an affected requirement, as the link table says
            links = {(req, ref) for req, ref in c.execute(
                "SELECT r.req_key, l.test_ref FROM process.requirement_test_links l "
                "JOIN knowledge.requirements r ON r.id = l.requirement_id").fetchall()}
            for t in r["tests"]:
                for req in t["requirements"]:
                    self.assertIn((req, t["test"]), links)
            for d in r["direct"]:
                self.assertTrue(all(x["change"] == "changed" for x in d["reasons"]))

    def test_a_data_type_change_reaches_processes_through_references(self):
        with self.conn() as c:
            r = impact.analyse(c, "201-P2", ["Datatypes §2.28"])
            self.assertEqual([(d["kind"], d["key"]) for d in r["direct"]], [("data_type", "ocpp-2.0.1/IdTokenType")])
            derived = {(d["kind"], d["key"]): d for d in r["derived"]}
            self.assertIn(("process", "ac-charging-rfid"), derived)
            self.assertEqual(derived[("process", "ac-charging-rfid")]["depends_on"], ["data_type:ocpp-2.0.1/IdTokenType"])
            self.assertTrue(any(k == "message" for k, _ in derived))
            for d in r["derived"]:
                self.assertGreaterEqual(d["depth"], 1)
            # depth 0 keeps the direct records only
            self.assertEqual(impact.analyse(c, "201-P2", ["Datatypes §2.28"], depth=0)["derived"], [])

    def test_the_latest_ingest_comparison_is_the_default_basis(self):
        with self.conn() as c:
            self.assertIn("error", impact.analyse(c, "201-P2"))
            jid = uuid.uuid4()
            c.execute("INSERT INTO ops.jobs (id, job_type, status, payload, result, finished_at) "
                      "VALUES (%s, 'ingest.compare', 'succeeded', %s, %s, now())",
                      (jid, Jsonb({"doc": "201-P2"}),
                       Jsonb({"diff": {"added": [], "removed": ["B01.FR.01"], "changed": [], "renumbered": [],
                                       "unchanged": 10}})))
            try:
                r = impact.analyse(c, "201-P2")
                self.assertEqual(r["basis"]["ingest_run"]["job_id"], str(jid))
                self.assertEqual(r["changes"], {"added": 0, "removed": 1, "changed": 0, "renumbered": 0})
                self.assertIn(("requirement", "cold-boot.01"), {(d["kind"], d["key"]) for d in r["direct"]})
                self.assertEqual(r["direct"][0]["reasons"][0]["change"], "removed")
                self.assertEqual(impact.analyse(c, "201-P2", job_id=str(jid))["basis"], r["basis"])
            finally:
                c.execute("DELETE FROM ops.jobs WHERE id = %s", (jid,))

    def test_no_components_is_said_and_errors_are_explicit(self):
        with self.conn() as c:
            r = impact.analyse(c, "201-P2", ["B01.FR.01"])
            self.assertEqual(r["components"], [])
            self.assertTrue(any("not indexed yet" in n for n in r["notes"]))
            none = impact.analyse(c, "201-P2", ["Z99.FR.99"])
            self.assertEqual(none["summary"]["direct"], 0)
            self.assertTrue(any("No record" in n for n in none["notes"]))
            self.assertIn("error", impact.analyse(c, "201-P2", ["B01"], depth=9))
            self.assertIn("error", impact.analyse(c, "201-P2", ["B01"], job_id=str(uuid.uuid4())))
            self.assertIn("error", impact.analyse(c, "201-P2", ["x"] * 51))


if __name__ == "__main__":
    unittest.main()
