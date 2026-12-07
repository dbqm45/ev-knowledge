"""Tests of document extraction into the ingest pipeline (evplatform/ingest/documents.py, plan F3-04).
The database part runs when EV_DB_URL is set (CI). The comparison with `ev_kb.py index` runs when EV_KB_PDF_DIR names a
folder with the registered PDF files (they are not in Git)."""
import json
import os
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from evplatform.ingest import documents as docs  # noqa: E402
from evplatform.ingest import sections as sec  # noqa: E402

try:
    import psycopg
    from evplatform.db import importer as imp
    from evplatform.db import migrate as mg
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")
PDF_DIR = os.environ.get("EV_KB_PDF_DIR")

TEXT = ("1. Intro\n" + "text of the introduction\n" * 10 + "2. Messages\n2.1. Reset\nreset one\n2.2. Heartbeat\nbeat\n"
        "B01 - Boot\nB01.FR.01 first\n")


def write(d: str, name: str, content: str | bytes) -> Path:
    p = Path(d) / name
    p.write_bytes(content if isinstance(content, bytes) else content.encode())
    return p


class Extract(unittest.TestCase):
    def test_text_and_html(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(docs.extract_text(write(d, "a.txt", TEXT)), TEXT)
            html = "<html><script>x</script><p>" + "</p><p>".join(TEXT.splitlines()) + "</p></html>"
            self.assertIn("2.1. Reset", docs.extract_text(write(d, "a.html", html)))

    def test_failures_have_reasons(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaisesRegex(docs.ExtractionError, "no such file"):
                docs.extract_text(Path(d) / "missing.pdf")
            with self.assertRaisesRegex(docs.ExtractionError, "no text layer"):
                docs.extract_text(write(d, "short.txt", "1. Intro\n"))
            pdf = write(d, "x.pdf", b"%PDF-1.4 not really")
            with mock.patch.object(docs.ev_kb.shutil, "which", return_value=None):
                with self.assertRaisesRegex(docs.ExtractionError, "pdftotext"):
                    docs.extract_text(pdf)

    @unittest.skipUnless(docs.ev_kb.shutil.which("pdftotext"), "needs pdftotext (poppler-utils)")
    def test_a_damaged_pdf(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaisesRegex(docs.ExtractionError, "damaged or encrypted"):
                docs.extract_text(write(d, "x.pdf", b"%PDF-1.4 not really"))

    @unittest.skipUnless(PDF_DIR and docs.ev_kb.shutil.which("pdftotext"), "needs EV_KB_PDF_DIR and pdftotext")
    def test_same_text_and_sections_as_ev_kb_index(self):
        """Every registered document whose file is in EV_KB_PDF_DIR and whose text `ev_kb.py index` cached gives the same
        text, hence the same section index."""
        checked = 0
        for meta in sorted((ROOT / ".cache" / "ev-kb").glob("*.json")):
            m = json.loads(meta.read_text(encoding="utf-8"))
            f = Path(PDF_DIR) / str(m.get("file", ""))
            cached = ROOT / ".cache" / "ev-kb" / f"{m.get('id')}.txt"
            if not (f.is_file() and cached.is_file()) or docs._sha(f) != m.get("sha256"):
                continue
            text = docs.extract_text(f)
            self.assertEqual(text, cached.read_text(encoding="utf-8"), m["id"])
            self.assertEqual([s.locator for s in sec.index_text(text)],
                             [s.locator for s in sec.index_text(cached.read_text(encoding="utf-8"))])
            checked += 1
        self.assertGreater(checked, 0, "no registered file of EV_KB_PDF_DIR has a cached text")


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class Record(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "evi_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)
        imp.import_knowledge(cls.url, ROOT, keep=2)

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def test_success_failure_queue_and_retry(self):
        with tempfile.TemporaryDirectory() as d, psycopg.connect(self.url, autocommit=True) as c:
            ok = docs.ingest_file(c, "201-P2", write(d, "v1.txt", TEXT), version_label="test-1")
            self.assertEqual(ok["status"], "CANDIDATE")
            job = c.execute("SELECT status, result FROM ops.jobs WHERE id = %s", (ok["extract_job_id"],)).fetchone()
            self.assertEqual((job[0], job[1]["version_id"]), ("succeeded", ok["version_id"]))

            short = write(d, "scan.txt", "1. Intro\n")
            bad = docs.ingest_file(c, "201-P2", short)
            self.assertEqual(bad["status"], "FAILED")
            self.assertIn("no text layer", bad["error"])
            self.assertEqual([j["job_id"] for j in docs.failed_jobs(c) if j["doc"] == "201-P2"], [bad["job_id"]])
            self.assertNotIn("1. Intro", json.dumps(docs.failed_jobs(c)))          # no text in the record

            with self.assertRaises(ValueError):
                docs.retry(c, bad["job_id"], write(d, "other.txt", TEXT))          # another file
            with self.assertRaises(ValueError):
                docs.retry(c, ok["extract_job_id"], short)                        # not a failed job
            again = docs.retry(c, bad["job_id"], short)
            self.assertEqual(again["status"], "FAILED")
            with mock.patch.object(docs, "MIN_CHARS", 1):                         # e.g. after a fix of the extractor
                fixed = docs.retry(c, bad["job_id"], short)
            self.assertEqual(fixed["status"], "CANDIDATE")
            self.assertNotIn(bad["job_id"], [j["job_id"] for j in docs.failed_jobs(c)])

    def test_pipeline_refusals_are_raised_and_recorded(self):
        with tempfile.TemporaryDirectory() as d, psycopg.connect(self.url, autocommit=True) as c:
            with self.assertRaises(Exception):
                docs.ingest_file(c, "NO-SUCH-DOC", write(d, "v.txt", TEXT))
            row = c.execute("SELECT status, error FROM ops.jobs WHERE job_type = %s AND payload->>'doc' = 'NO-SUCH-DOC'",
                            (docs.JOB_TYPE,)).fetchone()
            self.assertEqual(row[0], "failed")
            self.assertIn("not in the registry", row[1])


if __name__ == "__main__":
    unittest.main()
