"""Validation of company process versions (evplatform/process/validate.py, plan F6-04). The checks run on the knowledge
model of the files; the library part runs when EV_DB_URL is set (CI)."""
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
from evplatform.process import definition as pdef  # noqa: E402
from evplatform.process import validate as pval  # noqa: E402

try:
    import psycopg
    from evplatform.db import importer as imp
    from evplatform.db import migrate as mg
    from evplatform.process import library as lib
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")
MODEL = ev_kb_model.load_model(ROOT)

COMPANY = """id: acme-start
steps:
  - {id: boot, messages: [ocpp-2.0.1/BootNotification, ocpp-2.0.1/BootNotificationResponse]}
  - {id: auth, messages: [ocpp-2.0.1/Authorize]}
  - {id: cert, messages: [ocpp-2.0.1/Get15118EVCertificate]}
  - {id: legacy, messages: [ocpp-1.6/BootNotification, ocpp-1.6/BootNotificationConf]}
  - {id: ghost, messages: [ocpp-2.0.1/NoSuchMessage]}
  - {id: done, name: Ready to charge}
variants:
  - {id: v201, sequence: [boot, auth, cert, done]}
  - {id: v16, sequence: [legacy, done]}
  - {id: odd, sequence: [boot, ghost]}
"""


def checks(text, fmt="yaml"):
    out = pval.validate_graph(pdef.parse(text, fmt), MODEL)
    return out, {c["check"]: c for c in out["checks"]}


class Checks(unittest.TestCase):
    def test_company_yaml(self):
        out, c = checks(COMPANY)
        self.assertEqual(c["messages_exist"]["result"], "fail")
        self.assertEqual(c["messages_exist"]["evidence"], [{"step": "ghost", "message": "ocpp-2.0.1/NoSuchMessage"}])
        self.assertEqual(c["one_version_per_path"]["result"], "pass")                   # 1.6 and 2.0.1 on separate branches
        self.assertIn("Separate branches", c["one_version_per_path"]["note"])
        self.assertEqual(c["requests_have_responses"]["result"], "unknown")
        self.assertEqual({e["request"] for e in c["requests_have_responses"]["evidence"]},
                         {"ocpp-2.0.1/Authorize", "ocpp-2.0.1/Get15118EVCertificate"})
        self.assertEqual(c["messages_with_available_sources"]["result"], "unknown")
        self.assertEqual([e["message"] for e in c["messages_with_available_sources"]["evidence"]],
                         ["ocpp-2.0.1/Get15118EVCertificate"])
        self.assertEqual(c["steps_have_messages"]["evidence"], [{"step": "done"}])
        self.assertEqual(c["structure"]["result"], "pass")
        self.assertEqual(out["summary"], {"pass": 2, "fail": 1, "unknown": 3})

    def test_one_path_with_two_versions_fails(self):
        _, c = checks(COMPANY.replace("sequence: [legacy, done]", "sequence: [legacy, auth, done]"))
        self.assertEqual(c["one_version_per_path"]["result"], "fail")
        self.assertIn({"steps": ["auth", "legacy"], "protocols": ["ocpp-1.6", "ocpp-2.0.1"]},
                      c["one_version_per_path"]["evidence"])

    def test_mermaid_structure_and_no_messages(self):
        _, c = checks("stateDiagram-v2\n[*] --> a\na --> b\nb --> [*]\nc --> b\na --> d\n", "mermaid")
        self.assertEqual(c["structure"]["result"], "fail")
        self.assertEqual(c["structure"]["evidence"], [{"unreachable_step": "c"}, {"step_without_end": "d"}])
        self.assertEqual(c["steps_have_messages"]["result"], "unknown")
        self.assertIn("import the process as YAML", c["steps_have_messages"]["note"])
        self.assertEqual(c["messages_exist"]["result"], "pass")


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class Library(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "evv_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)
        imp.import_knowledge(cls.url, ROOT, keep=2)

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def test_stored_versions_and_the_mcp_tool(self):
        with psycopg.connect(self.url, autocommit=True) as c:
            domain = c.execute("SELECT key FROM taxonomy.domains ORDER BY key LIMIT 1").fetchone()[0]
            lib.import_version(c, "acme-start", "ACME start", domain, COMPANY, "yaml", "author@test")
            fixed = COMPANY.replace("  - {id: odd, sequence: [boot, ghost]}\n", "").replace(
                "  - {id: ghost, messages: [ocpp-2.0.1/NoSuchMessage]}\n", "")
            lib.import_version(c, "acme-start", "ACME start", domain, fixed, "yaml", "author@test")
            new = pval.validate_version(c, "acme-start", root=ROOT)
            old = pval.validate_version(c, "acme-start", 1, ROOT)
            self.assertEqual((new["version"], new["summary"]["fail"]), (2, 0))
            self.assertEqual((old["version"], old["version_status"], old["summary"]["fail"]), (1, "draft", 1))
            self.assertEqual(pval.validate_version(c, "cold-boot")["code"], "NOT_FOUND")          # a reference process
        try:
            import ev_kb_mcp
        except ImportError:  # pragma: no cover
            return
        saved = os.environ.get("EV_DB_URL")
        os.environ["EV_DB_URL"] = self.url
        try:
            out = ev_kb_mcp.ev_process_validate("acme-start")
            self.assertEqual((out["scope"], out["version"], out["status"]), ("company", 2, "ok"))
            self.assertEqual(ev_kb_mcp.ev_process_validate("cold-boot")["process"], "cold-boot")   # the reference check
            self.assertEqual(ev_kb_mcp.ev_process_validate("acme-start", version=1)["version"], 1)
        finally:
            os.environ["EV_DB_URL"] = saved


if __name__ == "__main__":
    unittest.main()
