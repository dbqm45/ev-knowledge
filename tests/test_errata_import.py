"""Errata of requirements (F3-12, SP-03): the importer and ev_requirements. The database part runs with EV_DB_URL."""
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
    from evplatform.db import importer as imp
    from evplatform.db import migrate as mg
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")


def errata_tags_in_requirements():
    out = []
    for topic, d in ev_kb_model.load_model(ROOT)["requirements"].items():
        for r in d.get("requirements") or []:
            out += [(r["id"], t) for t in r.get("sources") or []
                    if ev_kb.split_tag(t.strip("[]"))[0] in ev_kb.ERRATA_DOCS]
    return out


class Registry(unittest.TestCase):
    def test_errata_ids_are_errata_sheets_of_the_registry(self):
        sources = ev_kb.load_sources(ROOT)
        for doc in ev_kb.ERRATA_DOCS:
            self.assertIn(doc, sources)
            self.assertIn("errata", sources[doc].file.lower(), doc)
            self.assertTrue(sources[doc].package, doc)

    def test_requirements_report_their_errata(self):
        wanted = errata_tags_in_requirements()
        self.assertTrue(wanted)
        rid, tag = wanted[0]
        topic = rid.rsplit(".", 1)[0]
        rows = {r["id"]: r for r in ev_kb_model.cmd_requirements(topic)["requirements"]}
        self.assertIn(tag, rows[rid]["errata"])
        self.assertTrue(all(ev_kb.split_tag(t.strip("[]"))[0] in ev_kb.ERRATA_DOCS for r in rows.values()
                            for t in r.get("errata") or []))


@unittest.skipUnless(HAVE_PSYCOPG, "needs psycopg")
class Plan(unittest.TestCase):
    def test_one_amendment_per_errata_tag_and_relations_inside_a_package(self):
        plan = imp.build_plan(ROOT)
        self.assertEqual(len(plan.amendments), len(errata_tags_in_requirements()))
        self.assertEqual(plan.counts()["amendments"], len(plan.amendments))
        sources = ev_kb.load_sources(ROOT)
        self.assertTrue(plan.doc_relations)
        for errata, doc in plan.doc_relations:
            self.assertIn(errata, ev_kb.ERRATA_DOCS)
            self.assertNotIn(doc, ev_kb.ERRATA_DOCS)
            self.assertEqual(sources[errata].package, sources[doc].package)


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class Database(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "eve_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)
        cls.first = imp.import_knowledge(cls.url, ROOT, keep=2)

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def rows(self, c):
        return c.execute("SELECT r.req_key, d.doc_key, a.locator, a.change_type FROM knowledge.requirement_amendments a "
                         "JOIN knowledge.requirements r ON r.id = a.requirement_id "
                         "JOIN source.documents d ON d.id = a.document_id ORDER BY 1, 2, 3").fetchall()

    def test_import_records_amendments_and_document_relations(self):
        self.assertFalse(self.first["problems"])
        with psycopg.connect(self.url, autocommit=True) as c:
            got = {(k, f"[{d} {loc}]") for k, d, loc, _ in self.rows(c)}
            rel = c.execute("SELECT f.doc_key, t.doc_key FROM source.source_relations r "
                            "JOIN source.documents f ON f.id = r.from_document_id "
                            "JOIN source.documents t ON t.id = r.to_document_id WHERE r.relation_type = 'amends'").fetchall()
        self.assertEqual(got, set(errata_tags_in_requirements()))
        self.assertIn(("201-E", "201-P2"), rel)

    def test_a_classified_row_survives_and_a_stale_row_goes(self):
        with psycopg.connect(self.url, autocommit=True) as c:
            key, doc, loc, _ = self.rows(c)[0]
            c.execute("UPDATE knowledge.requirement_amendments a SET change_type = 'changes' FROM knowledge.requirements r "
                      "WHERE r.id = a.requirement_id AND r.req_key = %s AND a.locator = %s", (key, loc))
            rid, did = c.execute("SELECT a.requirement_id, a.document_id FROM knowledge.requirement_amendments a "
                                 "JOIN knowledge.requirements r ON r.id = a.requirement_id WHERE r.req_key = %s", (key,)).fetchone()
            c.execute("INSERT INTO knowledge.requirement_amendments VALUES (%s, %s, '§99.99', 'unclassified')", (rid, did))
        res = imp.import_knowledge(self.url, ROOT, keep=2)
        with psycopg.connect(self.url, autocommit=True) as c:
            rows = self.rows(c)
            self.assertIn((key, doc, loc, "changes"), rows)
            self.assertNotIn("§99.99", [r[2] for r in rows])
            with self.assertRaises(psycopg.errors.CheckViolation):
                c.execute("UPDATE knowledge.requirement_amendments SET change_type = 'guessed'")
        self.assertFalse(res["problems"])


if __name__ == "__main__":
    unittest.main()
