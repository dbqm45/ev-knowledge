"""The finding model of the audit (plan F8-01): Python rules and migration 0015. The database part runs with EV_DB_URL."""
import hashlib
import os
import re
import sys
import unittest
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from evplatform.audit import findings as fm  # noqa: E402

try:
    import psycopg
    from psycopg.types.json import Jsonb
    from evplatform.db import migrate as mg
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")

H = hashlib.sha256(b"excerpt").hexdigest()


def standard(supports="supports"):
    return fm.Evidence("standard", {"tag": "[201-P2 E01.FR.01]", "doc_key": "201-P2"}, {"section": "E01.FR.01"}, supports)


def code(supports="supports"):
    return fm.Evidence("code", {"snapshot": "abc123", "path": "src/tx.py"}, {"lines": [10, 20]}, supports, H)


def finding(classification="potential_issue", evidence=None, **kw):
    base = dict(finding_key="tx-" + uuid.uuid4().hex[:8], classification=classification, severity="high",
                confidence=0.4, evidence_level="observed", title="Duplicate event", description="Seen twice.",
                evidence=list(evidence or []))
    base.update(kw)
    return fm.Finding(**base)


class Rules(unittest.TestCase):
    def test_a_finding_without_evidence_can_be_missing_evidence(self):
        self.assertEqual(fm.problems(finding("missing_evidence")), [])

    def test_confirmed_violation_needs_a_standard_and_the_system(self):
        for ev in ([], [standard()], [code()], [standard(), code("refutes")], [standard("refutes"), code()]):
            self.assertTrue(any("confirmed_violation" in p for p in fm.problems(finding("confirmed_violation", ev))), ev)
        self.assertEqual(fm.problems(finding("confirmed_violation", [standard(), code()])), [])

    def test_evidence_is_located_hashed_and_tagged(self):
        cases = [
            (fm.Evidence("code", {"path": "x"}, {}, "supports", H), "no locator"),
            (fm.Evidence("log", {"index": "x"}, {"query": "q"}), "no excerpt_hash"),
            (fm.Evidence("code", {"path": "x"}, {"lines": [1]}, "supports", "ABC"), "not a lowercase SHA-256"),
            (fm.Evidence("standard", {"doc_key": "201-P2"}, {"section": "E01"}), "no source tag"),
            (fm.Evidence("rumour", {}, {"x": 1}), "evidence_type"),
        ]
        for ev, expected in cases:
            self.assertTrue(any(expected in p for p in fm.problems(finding(evidence=[ev]))), expected)
        self.assertEqual(fm.evidence_problems(fm.Evidence("document", {"doc_key": "x"}, {"page": 3})), [])

    def test_dimensions_are_checked_separately(self):
        for kw, expected in ((dict(severity="urgent"), "severity"), (dict(confidence=1.5), "confidence"),
                             (dict(confidence=True), "confidence"), (dict(classification="bug"), "classification"),
                             (dict(evidence_level="memory"), "evidence_level"), (dict(title=""), "required")):
            self.assertTrue(any(expected in p for p in fm.problems(finding(**kw))), kw)


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class Database(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "eva_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)
        cls.run_id, cls.user = uuid.uuid4(), uuid.uuid4()
        with psycopg.connect(cls.url, autocommit=True) as c:
            c.execute("INSERT INTO iam.users (id, external_id) VALUES (%s, 'reviewer@test')", (cls.user,))
            c.execute("INSERT INTO audit.audit_runs (id, audit_type, scope, status) VALUES (%s, 'test', '{}', 'running')",
                      (cls.run_id,))

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def conn(self):
        return psycopg.connect(self.url, autocommit=True)

    def test_python_enums_match_the_database(self):
        with self.conn() as c:
            defs = dict(c.execute("SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
                                  "WHERE connamespace = 'audit'::regnamespace AND contype = 'c'").fetchall())

        def values(table, column):
            d = next(v for k, v in defs.items() if k.startswith(table) and f"({column} = ANY" in v)
            return set(re.findall(r"'(\w+)'::text", d))
        self.assertEqual(values("audit_findings", "classification"), set(fm.CLASSIFICATIONS))
        self.assertEqual(values("audit_findings", "severity"), set(fm.SEVERITIES))
        self.assertEqual(values("audit_findings", "evidence_level"), set(fm.EVIDENCE_LEVELS))
        self.assertEqual(values("audit_findings", "status"), set(fm.STATUSES))
        self.assertEqual(values("finding_evidence", "evidence_type"), set(fm.EVIDENCE_TYPES))

    def test_record_writes_an_open_finding_and_refuses_a_bad_one(self):
        with self.conn() as c:
            fid = fm.record(c, self.run_id, finding("confirmed_violation", [standard(), code()]))
            self.assertEqual(c.execute("SELECT status FROM audit.audit_findings WHERE id = %s", (fid,)).fetchone()[0], "open")
            self.assertEqual(c.execute("SELECT count(*) FROM audit.finding_evidence WHERE finding_id = %s",
                                       (fid,)).fetchone()[0], 2)
            with self.assertRaises(ValueError):
                fm.record(c, self.run_id, finding("confirmed_violation", [standard()]))

    def raw(self, classification, evidence, status="open"):
        """Writes past the Python check, as a direct SQL client would."""
        with self.conn() as c:
            with c.transaction():
                fid = uuid.uuid4()
                c.execute("INSERT INTO audit.audit_findings (id, audit_run_id, finding_key, classification, severity, "
                          "confidence, evidence_level, title, description, status) "
                          "VALUES (%s, %s, %s, %s, 'high', 0.5, 'observed', 't', 'd', %s)",
                          (fid, self.run_id, uuid.uuid4().hex, classification, status))
                for e in evidence:
                    c.execute("INSERT INTO audit.finding_evidence (id, finding_id, evidence_type, source_ref, "
                              "excerpt_hash, locator, supports_or_refutes) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                              (uuid.uuid4(), fid, e.evidence_type, Jsonb(e.source_ref), e.excerpt_hash, Jsonb(e.locator),
                               e.supports_or_refutes))
            return fid

    def test_the_database_refuses_a_violation_without_both_kinds_of_evidence(self):
        for ev in ([], [standard()], [code()]):
            with self.assertRaises(psycopg.errors.CheckViolation):
                self.raw("confirmed_violation", ev)
        fid = self.raw("confirmed_violation", [standard(), code()])
        with self.conn() as c, self.assertRaises(psycopg.errors.CheckViolation):
            c.execute("DELETE FROM audit.finding_evidence WHERE finding_id = %s AND evidence_type = 'code'", (fid,))

    def test_the_database_refuses_unlocated_unhashed_or_untagged_evidence(self):
        for ev in (fm.Evidence("code", {"path": "x"}, {}, "supports", H), fm.Evidence("log", {"i": "x"}, {"q": "q"}),
                   fm.Evidence("api", {"p": "x"}, {"op": "get"}, "supports", "x" * 64),
                   fm.Evidence("standard", {"doc_key": "201-P2"}, {"section": "E01"})):
            with self.assertRaises(psycopg.errors.CheckViolation):
                self.raw("potential_issue", [ev])

    def review(self, c, fid, decision):
        c.execute("INSERT INTO audit.finding_reviews (id, finding_id, reviewer_id, decision, rationale, decided_at) "
                  "VALUES (%s, %s, %s, %s, 'checked', clock_timestamp())", (uuid.uuid4(), fid, self.user, decision))

    def test_only_a_review_moves_a_finding_on(self):
        with self.assertRaises(psycopg.errors.CheckViolation):
            self.raw("potential_issue", [code()], status="confirmed")
        fid = self.raw("potential_issue", [code()])
        with self.conn() as c:
            with self.assertRaises(psycopg.errors.CheckViolation):
                c.execute("UPDATE audit.audit_findings SET status = 'confirmed' WHERE id = %s", (fid,))
            self.review(c, fid, "needs_more_evidence")
            with self.assertRaises(psycopg.errors.CheckViolation):
                c.execute("UPDATE audit.audit_findings SET status = 'confirmed' WHERE id = %s", (fid,))
            self.review(c, fid, "approve")
            c.execute("UPDATE audit.audit_findings SET status = 'confirmed' WHERE id = %s", (fid,))
            with self.assertRaises(psycopg.errors.CheckViolation):
                c.execute("UPDATE audit.audit_findings SET status = 'rejected' WHERE id = %s", (fid,))
            with self.assertRaises(psycopg.errors.CheckViolation):
                self.review(c, fid, "reject")  # the confirmed finding would no longer match its latest decision
            with c.transaction():
                self.review(c, fid, "reject")
                c.execute("UPDATE audit.audit_findings SET status = 'rejected' WHERE id = %s", (fid,))


if __name__ == "__main__":
    unittest.main()
