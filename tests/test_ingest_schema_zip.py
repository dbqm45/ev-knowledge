"""Tests of the schema package parser and its failure record (evplatform/ingest/schema_zip.py, plan F3-04).
The database part runs when EV_DB_URL is set (CI)."""
import io
import json
import os
import sys
import unittest
import uuid
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from evplatform.ingest import schema_zip as sz  # noqa: E402

try:
    import psycopg
    from evplatform.db import importer as imp
    from evplatform.db import migrate as mg
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")

RESET = {"$id": "urn:OCPP:Cp:2:2020:3:ResetRequest", "title": "ResetRequest", "type": "object"}
RESET16 = {"id": "urn:OCPP:1.6:2019:12:ResetRequest", "title": "ResetRequest", "type": "object"}


def make_zip(members: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in members.items():
            z.writestr(name, data)
    return buf.getvalue()


class TestParse(unittest.TestCase):
    def test_schemas_with_identifiers_and_hashes_only(self):
        r = sz.parse(make_zip({"schemas/ResetRequest.json": json.dumps(RESET).encode(), "README.txt": b"x"}))
        self.assertEqual(len(r["schemas"]), 1)
        s = r["schemas"][0]
        self.assertEqual((s["member"], s["id"], s["title"], s["kind"]),
                         ("schemas/ResetRequest.json", RESET["$id"], "ResetRequest", "ocpp-2.0.1"))
        self.assertEqual(len(s["sha256"]), 64)
        self.assertEqual(set(s), {"member", "id", "title", "kind", "sha256"})     # no schema text is kept
        self.assertEqual((r["errors"], r["skipped"]), ([], 1))

    def test_member_errors_are_listed_not_raised(self):
        r = sz.parse(make_zip({"a.json": b"{bad", "b.json": b"[1]", "c.json": b"\xff\xfe\x00",
                               "d.json": json.dumps(RESET16).encode()}))
        reasons = {e["member"]: e["reason"] for e in r["errors"]}
        self.assertIn("invalid JSON", reasons["a.json"])
        self.assertIn("not a JSON object", reasons["b.json"])
        self.assertIn("c.json", reasons)
        self.assertEqual([s["kind"] for s in r["schemas"]], ["ocpp-1.6"])

    def test_nested_archives_up_to_the_depth_limit(self):
        inner = make_zip({"Reset.json": json.dumps(RESET).encode()})
        r = sz.parse(make_zip({"pkg/inner.zip": inner}))
        self.assertEqual(r["schemas"][0]["member"], "pkg/inner.zip!/Reset.json")
        deep = make_zip({"l1.zip": make_zip({"l2.zip": make_zip({"l3.zip": inner})})})
        r = sz.parse(deep)
        self.assertEqual(r["schemas"], [])
        self.assertTrue(any("deeper" in e["reason"] for e in r["errors"]))

    def test_not_a_zip_and_member_limits(self):
        with self.assertRaises(sz.ArchiveError):
            sz.parse(b"not a zip")
        old = sz.MAX_MEMBER
        try:
            sz.MAX_MEMBER = 10
            r = sz.parse(make_zip({"big.json": json.dumps(RESET).encode()}))
            self.assertIn("over the limit", r["errors"][0]["reason"])
        finally:
            sz.MAX_MEMBER = old
        old = sz.MAX_MEMBERS
        try:
            sz.MAX_MEMBERS = 1
            with self.assertRaises(sz.ArchiveError):
                sz.parse(make_zip({"a.json": b"{}", "b.json": b"{}"}))
        finally:
            sz.MAX_MEMBERS = old

    @unittest.skipUnless((ROOT / ".cache" / "schemas").is_dir(), "needs schemas extracted by tools/schema_check.py")
    def test_registered_schema_sets(self):
        """The schemas extracted from the registered packages, packed again, parse without errors and get the same
        protocol as tools/schema_check.py gives them."""
        sys.path.insert(0, str(ROOT / "tools"))
        import schema_check
        for d in sorted((ROOT / ".cache" / "schemas").iterdir()):
            files = {p.name: p.read_bytes() for p in d.glob("*.json") if p.name != "_source.json"}
            if not files:
                continue
            r = sz.parse(make_zip(files))
            self.assertEqual((r["errors"], len(r["schemas"])), ([], len(files)), d.name)
            for s in r["schemas"]:
                expected = schema_check.kind_of(json.loads(files[s["member"]].decode("utf-8-sig")))
                self.assertEqual(s["kind"], expected, s["member"])


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class TestRecord(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "evi_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)
        imp.import_knowledge(cls.url, ROOT, keep=2)
        with psycopg.connect(cls.url) as c:
            cls.source = c.execute("SELECT source_key FROM source.sources WHERE classification <> 'confidential' "
                                   "ORDER BY source_key LIMIT 1").fetchone()[0]

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def test_success_failure_queue_and_retry(self):
        good = make_zip({"Reset.json": json.dumps(RESET).encode(), "bad.json": b"{"})
        with psycopg.connect(self.url, autocommit=True) as c:
            ok = sz.record(c, self.source, good)
            self.assertEqual((ok["status"], ok["schemas"], ok["errors"]), ("succeeded", 1, 1))
            res = c.execute("SELECT result FROM ops.jobs WHERE id = %s", (ok["job_id"],)).fetchone()[0]
            self.assertEqual(res["errors"][0]["member"], "bad.json")

            bad = b"PK not really"
            failed = sz.record(c, self.source, bad)
            self.assertEqual(failed["status"], "failed")
            self.assertIn("not a ZIP", failed["error"])
            empty = sz.record(c, self.source, make_zip({"x.json": b"{"}))
            self.assertEqual((empty["status"], empty["error"]), ("failed", "no readable JSON schema in the archive"))
            queue = {j["job_id"] for j in sz.failed_jobs(c)}
            self.assertEqual(queue, {failed["job_id"], empty["job_id"]})

            with self.assertRaises(ValueError):
                sz.retry(c, failed["job_id"], good)                 # another archive
            with self.assertRaises(ValueError):
                sz.retry(c, ok["job_id"], good)                     # not a failed job
            again = sz.retry(c, failed["job_id"], bad)
            self.assertEqual(again["status"], "failed")
            payload = c.execute("SELECT payload FROM ops.jobs WHERE id = %s", (again["job_id"],)).fetchone()[0]
            self.assertEqual(payload["retry_of"], failed["job_id"])

            old = sz.MAX_MEMBER                                    # a retry that succeeds leaves the queue
            try:
                sz.MAX_MEMBER = 1
                tight = make_zip({"Reset.json": json.dumps(RESET).encode()})
                first = sz.record(c, self.source, tight)
                self.assertEqual(first["status"], "failed")
            finally:
                sz.MAX_MEMBER = old
            self.assertIn(first["job_id"], {j["job_id"] for j in sz.failed_jobs(c)})
            self.assertEqual(sz.retry(c, first["job_id"], tight)["status"], "succeeded")
            self.assertNotIn(first["job_id"], {j["job_id"] for j in sz.failed_jobs(c)})

    def test_unknown_and_confidential_sources_are_refused(self):
        with psycopg.connect(self.url, autocommit=True) as c:
            with self.assertRaises(ValueError):
                sz.record(c, "NO-SUCH-SOURCE", make_zip({"a.json": b"{}"}))
            conf = c.execute("SELECT source_key FROM source.sources WHERE classification = 'confidential' LIMIT 1").fetchone()
            if conf:
                with self.assertRaises(ValueError):
                    sz.record(c, conf[0], make_zip({"a.json": b"{}"}))


if __name__ == "__main__":
    unittest.main()
