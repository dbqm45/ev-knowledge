"""Documents (PDF, HTML, text) into the ingest pipeline, with a record of extraction failures (plan F3-04).

    ingest_file(conn, doc_key, path, ...)   extracts the text the way `tools/ev_kb.py index` does, then
                                            `pipeline.ingest`; every attempt is an `ops.jobs` row `ingest.extract`
    failed_jobs(conn)                       the failed extractions not yet retried with success
    retry(conn, job_id, path)               the same file (by SHA-256) again, under a new job naming the failed one

The extraction is `ev_kb.to_text` itself (`pdftotext -layout` for PDF, the same HTML reduction), so the sections indexed
here are the sections `ev_kb.py cite` reads. A PDF without a text layer (a scan) gives no text and fails with that
reason: it is not read by OCR, which would be a different text. Only the outcome, the file name, its SHA-256 and counts
are recorded; the text is indexed and dropped (D-03).
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

from evplatform.ingest import pipeline

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))
import ev_kb  # noqa: E402

JOB_TYPE = "ingest.extract"
EXTRACTOR = "ev_kb.to_text"
MIN_CHARS = 200                 # less than this from a whole document means no text layer, not a short document


class ExtractionError(Exception):
    pass


def extract_text(path: Path) -> str:
    path = Path(path)
    if not path.is_file():
        raise ExtractionError(f"{path.name}: no such file")
    try:
        text = ev_kb.to_text(path)
    except RuntimeError as exc:                          # pdftotext is not installed
        raise ExtractionError(str(exc)) from None
    except subprocess.CalledProcessError as exc:
        raise ExtractionError(f"pdftotext failed (exit {exc.returncode}): damaged or encrypted PDF") from None
    if len(text.strip()) < MIN_CHARS:
        raise ExtractionError(f"{len(text.strip())} characters of text: no text layer (a scan?), OCR is not used")
    return text


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).is_file() else ""


def ingest_file(conn: Any, doc_key: str, path: Path, *, source_key: str | None = None,
                version_label: str | None = None, retry_of: str | None = None) -> dict:
    """Extracts and ingests one file. A failed extraction ends its job as `failed` and returns status FAILED; a refusal
    of the pipeline (unknown document, confidential or metadata-only source) is raised as before."""
    path = Path(path)
    job_id = str(uuid.uuid4())
    payload = {"doc": doc_key, "file": path.name, "sha256": _sha(path), "extractor": EXTRACTOR,
               "parser": pipeline.PARSER_VERSION, "source": source_key, "version_label": version_label,
               "retry_of": retry_of}
    conn.execute("INSERT INTO ops.jobs (id, job_type, status, payload, started_at) VALUES (%s, %s, 'running', %s, now())",
                 (job_id, JOB_TYPE, json.dumps(payload)))
    try:
        text = extract_text(path)
        res = pipeline.ingest(conn, doc_key, text, source_key=source_key, version_label=version_label)
    except ExtractionError as exc:
        conn.execute("UPDATE ops.jobs SET status = 'failed', error = %s, finished_at = now() WHERE id = %s",
                     (str(exc)[:500], job_id))
        return {"status": "FAILED", "job_id": job_id, "error": str(exc)}
    except Exception as exc:
        conn.execute("UPDATE ops.jobs SET status = 'failed', error = %s, finished_at = now() WHERE id = %s",
                     (f"{type(exc).__name__}: {exc}"[:500], job_id))
        raise
    conn.execute("UPDATE ops.jobs SET status = 'succeeded', result = %s, finished_at = now() WHERE id = %s",
                 (json.dumps({"characters": len(text), **{k: res.get(k) for k in ("status", "version_id", "sections")}}), job_id))
    return {**res, "extract_job_id": job_id}


def failed_jobs(conn: Any, limit: int = 50) -> list[dict]:
    rows = conn.execute(
        "SELECT j.id, j.payload, j.error, j.finished_at FROM ops.jobs j WHERE j.job_type = %s AND j.status = 'failed' "
        "AND NOT EXISTS (SELECT 1 FROM ops.jobs r WHERE r.job_type = j.job_type AND r.status = 'succeeded' "
        "AND r.payload->>'retry_of' = j.id::text) ORDER BY j.finished_at DESC LIMIT %s", (JOB_TYPE, limit)).fetchall()
    return [{"job_id": str(i), "doc": p.get("doc"), "file": p.get("file"), "sha256": p.get("sha256"), "error": e,
             "finished_at": t.isoformat() if t else None} for i, p, e, t in rows]


def retry(conn: Any, job_id: str, path: Path) -> dict:
    row = conn.execute("SELECT payload, status FROM ops.jobs WHERE id = %s AND job_type = %s", (job_id, JOB_TYPE)).fetchone()
    if row is None:
        raise ValueError(f"no extraction job {job_id}")
    payload, status = row
    if status != "failed":
        raise ValueError(f"job {job_id} is {status}, only a failed job is retried")
    if _sha(path) != payload.get("sha256"):
        raise ValueError("the file differs from the one of the failed job (SHA-256)")
    return ingest_file(conn, payload["doc"], path, source_key=payload.get("source"),
                       version_label=payload.get("version_label"), retry_of=job_id)
