"""Draft of a new process from the knowledge base (evplatform/process/design.py, MCP ev_process_design, plan F6-05).
The import into the company library runs when EV_DB_URL is set (CI)."""
import os
import sys
import unittest
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import ev_kb_model  # noqa: E402
from evplatform.process import design as pd  # noqa: E402

try:
    import psycopg
    from evplatform.db import importer as imp
    from evplatform.db import migrate as mg
    from evplatform.process import library as lib
    from evplatform.process import validate as pval
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")
MODEL = ev_kb_model.load_model(ROOT)
MESSAGES = ["Authorize", "TransactionEvent", "ocpp-2.0.1/TransactionEventResponse", "MeterValues", "NoSuchMessage",
            "ocpi-2.3.0/PostCdr", "Get15118EVCertificate"]


def draft():
    return pd.design(MODEL, "ocpp-2.0.1", MESSAGES, key="acme-rfid-session", name="ACME RFID session")


class Design(unittest.TestCase):
    def test_steps_pair_requests_with_responses(self):
        r = draft()
        self.assertTrue(r["proposal"])
        self.assertNotIn("status", r)                       # the envelope owns the top-level status
        self.assertEqual([s["id"] for s in r["steps"]],
                         ["authorize", "transaction-event", "meter-values", "get15118-ev-certificate"])
        tx = r["steps"][1]
        self.assertEqual(tx["messages"], ["ocpp-2.0.1/TransactionEvent", "ocpp-2.0.1/TransactionEventResponse"])
        self.assertEqual((tx["from"], tx["to"]), ("evse", "csms"))
        self.assertEqual(tx["sources"], MODEL["messages"]["ocpp-2.0.1/TransactionEvent"]["sources"])
        self.assertEqual(r["unknown_messages"], ["ocpp-2.0.1/NoSuchMessage"])         # listed, not guessed
        self.assertEqual(r["other_protocol"], ["ocpi-2.3.0/PostCdr"])                 # one protocol per design

    def test_definition_diagram_and_validation(self):
        r = draft()
        self.assertIn("[*] --> authorize", r["diagram"])
        self.assertIn("get15118_ev_certificate --> [*]", r["diagram"])
        checks = {c["check"]: c["result"] for c in r["validation"]["checks"]}
        self.assertEqual(checks["messages_exist"], "pass")
        self.assertEqual(checks["requests_have_responses"], "pass")
        self.assertEqual(checks["structure"], "pass")
        self.assertEqual(checks["messages_with_available_sources"], "unknown")       # ISO 15118 is not available

    def test_unavailable_reference_requirements_and_billing(self):
        r = draft()
        cert = r["steps"][3]
        self.assertTrue(cert["unavailable"])
        self.assertTrue(set(cert["unavailable"]) <= set(r["unavailable"]))
        refs = {p["process"]: p for p in r["reference_processes"]}
        self.assertIn("ac-charging-rfid", refs)
        rfid = refs["ac-charging-rfid"]
        self.assertIn("authorize", rfid["steps"])
        self.assertTrue(all(v["steps_using_the_messages"] for v in rfid["variants"]))
        cond = {v["variant"]: v["condition"] for v in rfid["variants"]}
        src = {v["id"]: v.get("condition") for v in MODEL["processes"]["ac-charging-rfid"]["variants"]}
        self.assertTrue(all(cond[k] == src[k] for k in cond))                          # quoted from the base
        reqs = {q["requirement"]: q for q in r["requirements"]}
        self.assertTrue(reqs)
        self.assertTrue(all(q["relation"] in ("covered", "partial") and q["sources"] for q in reqs.values()))
        billing = {(b["step"], b["message"]): b["fields"] for b in r["billing_and_cdr"]}
        self.assertIn("meterValue", billing[("transaction-event", "ocpp-2.0.1/TransactionEvent")])
        self.assertNotIn("authorize", {b["step"] for b in r["billing_and_cdr"]})
        self.assertTrue(any(a["action"] for a in r["actions"]))

    def test_nothing_known(self):
        r = pd.design(MODEL, "ocpp-2.0.1", ["Nope"])
        self.assertEqual(r["code"], "NOT_FOUND")
        self.assertEqual(r["unknown_messages"], ["ocpp-2.0.1/Nope"])

    def test_mcp_tool(self):
        import ev_kb_mcp
        out = ev_kb_mcp.ev_process_design("ocpp-2.0.1", ["Authorize"])
        self.assertEqual(out["status"], "unavailable")    # related reference steps depend on a document not available
        self.assertTrue(out["unavailable"])
        self.assertEqual(out["steps"][0]["id"], "authorize")


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class ImportDraft(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "evd_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)
        imp.import_knowledge(cls.url, ROOT, keep=2)

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def test_the_yaml_imports_as_a_draft(self):
        r = draft()
        with psycopg.connect(self.url, autocommit=True) as c:
            domain = c.execute("SELECT key FROM taxonomy.domains ORDER BY key LIMIT 1").fetchone()[0]
            out = lib.import_version(c, r["process"], "ACME RFID session", domain, r["definition_yaml"], "yaml",
                                     "designer@test")
            self.assertEqual((out["status"], out["version"], out["steps"]), ("DRAFT", 1, 4))
            stored = pval.validate_version(c, r["process"], None, ROOT)
        self.assertEqual(stored["summary"], r["validation"]["summary"])           # the same checks as the proposal


if __name__ == "__main__":
    unittest.main()
