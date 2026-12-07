"""Rules for traceability links (F6-02) and kinds of requirements (F6-08). The database part runs with EV_DB_URL."""
import os
import sys
import unittest
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import ev_kb  # noqa: E402
import ev_kb_model  # noqa: E402

try:
    import psycopg
    from psycopg.types.json import Jsonb
    from evplatform.db import importer as imp
    from evplatform.db import migrate as mg
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")
LINK_TABLES = ("process_requirement_links", "process_component_links", "requirement_component_links",
               "requirement_test_links")


class NormativeRequirements(unittest.TestCase):
    def test_every_requirement_of_the_base_cites_a_registered_document(self):
        """F6-08: knowledge/requirements/ holds normative requirements only; each cites a document of the registry or
        names the unavailable document it depends on. Company requirements never go there."""
        sources = ev_kb.load_sources(ROOT)
        for topic, d in ev_kb_model.load_model(ROOT)["requirements"].items():
            for r in d.get("requirements") or []:
                docs = {ev_kb.split_tag(t.strip("[]"))[0] for t in r.get("sources") or [] if isinstance(t, str)}
                self.assertTrue(docs & set(sources) or r.get("unavailable"), r.get("id"))


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class Database(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "evr_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)
        imp.import_knowledge(cls.url, ROOT, keep=2)
        with psycopg.connect(cls.url) as c:
            cls.rid = c.execute("SELECT id FROM knowledge.requirements LIMIT 1").fetchone()[0]

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def insert(self, status, evidence, reviewed=False):
        with psycopg.connect(self.url) as c:
            with c.transaction():
                c.execute("INSERT INTO process.requirement_test_links (requirement_id, test_ref, link_status, evidence, "
                          "reviewed_at) VALUES (%s, %s, %s, %s, CASE WHEN %s THEN now() END)",
                          (self.rid, "test:" + uuid.uuid4().hex, status, Jsonb(evidence), reviewed))
                raise psycopg.Rollback()

    def test_rules_exist_on_every_link_table(self):
        with psycopg.connect(self.url) as c:
            names = {r[0] for r in c.execute("SELECT conname FROM pg_constraint WHERE conrelid::regclass::text LIKE 'process.%'")}
        for t in LINK_TABLES:
            for rule in ("_basis", "_llm_proposes", "_reviewed"):
                self.assertIn(t + rule, names)

    def test_a_model_only_proposes(self):
        self.insert("proposed", {"basis": "llm", "model": "any"})
        for status in ("inferred", "confirmed"):
            with self.assertRaises(psycopg.errors.CheckViolation):
                self.insert(status, {"basis": "llm"}, reviewed=True)

    def test_only_a_review_confirms_or_rejects_and_every_link_has_a_basis(self):
        self.insert("confirmed", {"basis": "shared requirement id"}, reviewed=True)
        with self.assertRaises(psycopg.errors.CheckViolation):
            self.insert("confirmed", {"basis": "shared requirement id"})
        with self.assertRaises(psycopg.errors.CheckViolation):
            self.insert("rejected", {"basis": "llm"})
        with self.assertRaises(psycopg.errors.CheckViolation):
            self.insert("inferred", {})

    def test_imported_links_are_inferred_with_their_basis(self):
        with psycopg.connect(self.url) as c:
            rows = c.execute("SELECT DISTINCT link_status, evidence->>'basis' FROM process.requirement_test_links").fetchall()
        self.assertEqual(rows, [("inferred", "shared requirement id")])

    def test_internal_requirements_have_no_protocol_version(self):
        with psycopg.connect(self.url) as c:
            pv = c.execute("SELECT id FROM knowledge.protocol_versions LIMIT 1").fetchone()[0]
            with self.assertRaises(psycopg.errors.CheckViolation):
                c.execute("INSERT INTO knowledge.requirements (id, topic, req_key, scope, protocol_version_id, paraphrase, "
                          "kind) VALUES (%s, 'company', 'company.01', 'internal', %s, 'x', 'must')", (str(uuid.uuid4()), pv))
            c.rollback()
            with c.transaction():
                c.execute("INSERT INTO knowledge.requirements (id, topic, req_key, scope, paraphrase, kind) "
                          "VALUES (%s, 'company', 'company.01', 'internal', 'x', 'must')", (str(uuid.uuid4()),))
                raise psycopg.Rollback()
            self.assertEqual(c.execute("SELECT DISTINCT scope FROM knowledge.requirements").fetchall(), [("standard",)])


if __name__ == "__main__":
    unittest.main()
