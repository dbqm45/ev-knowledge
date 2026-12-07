"""Requirement coverage (plan F8-04) and review of findings (F8-05). The database part runs when EV_DB_URL is set."""
import hashlib
import os
import sys
import unittest
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from evplatform.audit import coverage as cov  # noqa: E402
from evplatform.audit import findings as fm  # noqa: E402

try:
    import psycopg
    from evplatform.audit import review as rv
    from evplatform.db import importer as imp
    from evplatform.db import migrate as mg
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")
H = hashlib.sha256(b"synthetic").hexdigest()


def ev(kind, supports="supports"):
    return fm.Evidence(kind, {"snapshot": "abc", "path": f"src/{kind}.py"}, {"lines": [1, 9]}, supports, H)


def ev_dict(kind, supports="supports"):
    return {"type": kind, "source_ref": {"path": f"src/{kind}.py"}, "locator": {"lines": [1, 2]},
            "supports_or_refutes": supports, "excerpt_hash": H}


REQ = {"key": "x.01", "kind": "must", "unavailable": []}


class Rules(unittest.TestCase):
    def test_statuses(self):
        cases = [([], "missing"), ([ev("code")], "partial"), ([ev("test")], "partial"),
                 ([ev("code"), ev("test")], "covered"), ([ev("api"), ev("log")], "covered"),
                 ([ev("code"), ev("test"), ev("log", "refutes")], "unknown"),
                 ([fm.Evidence("standard", {"tag": "[201-P2 B01.FR.01]"}, {"section": "B01.FR.01"})], "missing")]
        for evidence, status in cases:
            self.assertEqual(cov.assess(REQ, evidence)["status"], status, evidence)

    def test_missing_evidence_is_never_a_violation(self):
        a = cov.assess(REQ, [])
        self.assertEqual(a["finding"].classification, "missing_evidence")
        self.assertEqual(fm.problems(a["finding"]), [])
        u = cov.assess(REQ, [ev("code", "refutes")])
        self.assertEqual(u["finding"].classification, "potential_issue")
        for evidence in ([], [ev("code", "refutes")], [ev("code")], [ev("code"), ev("test")]):
            f = cov.assess(REQ, evidence)["finding"]
            self.assertTrue(f is None or f.classification != "confirmed_violation")
        self.assertIsNone(cov.assess(REQ, [ev("code"), ev("test")])["finding"])

    def test_unavailable_source_wins_and_bad_evidence_is_refused(self):
        r = dict(REQ, unavailable=["IEC 61851-1"])
        a = cov.assess(r, [ev("code"), ev("test")])
        self.assertEqual((a["status"], a["finding"]), ("source_unavailable", None))
        self.assertEqual(a["evidence"]["unavailable"], ["IEC 61851-1"])
        with self.assertRaises(ValueError):
            cov.assess(REQ, [fm.Evidence("code", {"path": "x"}, {"lines": [1]})])      # no hash


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class Database(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "evc_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)
        imp.import_knowledge(cls.url, ROOT, keep=2)
        with psycopg.connect(cls.url, autocommit=True) as c:
            for ext, role in (("rev@test", "reviewer"), ("aud@test", "auditor")):
                uid = uuid.uuid4()
                c.execute("INSERT INTO iam.users (id, external_id) VALUES (%s, %s)", (uid, ext))
                c.execute("INSERT INTO iam.user_roles (user_id, role_id) SELECT %s, id FROM iam.roles WHERE name = %s",
                          (uid, role))

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def conn(self):
        return psycopg.connect(self.url, autocommit=True)

    def test_a_coverage_run_writes_statuses_and_findings(self):
        with self.conn() as c:
            reqs = cov.load_requirements(c, ["cold-boot"])
            self.assertGreater(len(reqs), 2)
            keys = [r["key"] for r in reqs]
            evidence = {keys[0]: [ev_dict("code"), ev_dict("test")], keys[1]: [ev_dict("code")]}
            out = cov.run(c, ["cold-boot"], None, evidence)
            self.assertNotIn("error", out)
            self.assertEqual(out["coverage"]["covered"], 1)
            self.assertEqual(out["coverage"]["partial"], 1)
            self.assertEqual(out["coverage"]["missing"], len(keys) - 2)
            self.assertEqual(out["findings"], len(keys) - 2)
            run = out["audit_run_id"]
            self.assertEqual(c.execute("SELECT status FROM audit.audit_runs WHERE id = %s", (run,)).fetchone()[0],
                             "awaiting_review")
            classes = {r[0] for r in c.execute("SELECT classification FROM audit.audit_findings WHERE audit_run_id = %s",
                                               (run,)).fetchall()}
            self.assertEqual(classes, {"missing_evidence"})
            self.assertEqual(c.execute("SELECT count(*) FROM audit.requirement_coverage WHERE audit_run_id = %s",
                                       (run,)).fetchone()[0], len(keys))

    def test_unavailable_requirements_and_scope_errors(self):
        with self.conn() as c:
            dc = {r["key"]: r for r in cov.load_requirements(c, ["dc-charging"])}
            self.assertTrue(dc["dc-charging.01"]["unavailable"])
            out = cov.run(c, None, ["dc-charging.01"], {"dc-charging.01": [ev_dict("code"), ev_dict("test")]})
            self.assertEqual(out["coverage"]["source_unavailable"], 1)
            self.assertIn("error", cov.run(c, ["cold-boot"], None, {"not-in-scope.01": []}))
            self.assertIn("error", cov.run(c, ["no-such-topic"], None, {}))

    def test_only_a_reviewer_moves_a_finding_and_status_follows_the_decision(self):
        with self.conn() as c:
            out = cov.run(c, None, ["cold-boot.01"], {})
            fid = c.execute("SELECT id FROM audit.audit_findings WHERE audit_run_id = %s",
                            (out["audit_run_id"],)).fetchone()[0]
            for ext, decision, rationale in (("aud@test", "approve", "checked the logs"),
                                             ("nobody@test", "approve", "checked the logs"),
                                             ("rev@test", "approve", "short"), ("rev@test", "merge", "checked the logs")):
                with self.assertRaises(rv.ReviewRefused):
                    rv.review(c, fid, ext, decision, rationale)
            with self.assertRaises(rv.ReviewRefused):
                rv.review(c, uuid.uuid4(), "rev@test", "approve", "checked the logs")
            r = rv.review(c, fid, "rev@test", "approve", "no test of B01.FR.01 in the suite")
            self.assertEqual(r["status"], {"before": "open", "after": "confirmed"})
            r = rv.review(c, fid, "rev@test", "needs_more_evidence", "the integration suite was not searched")
            self.assertEqual(r["status"]["after"], "open")
            r = rv.review(c, fid, "rev@test", "reject", "a test exists in the integration suite")
            self.assertEqual(r["status"]["after"], "rejected")
            self.assertEqual(c.execute("SELECT count(*) FROM audit.finding_reviews WHERE finding_id = %s",
                                       (fid,)).fetchone()[0], 3)
            with self.assertRaises(psycopg.errors.CheckViolation):
                c.execute("UPDATE audit.audit_findings SET status = 'confirmed' WHERE id = %s", (fid,))


if __name__ == "__main__":
    unittest.main()
