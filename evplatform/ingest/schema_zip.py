"""JSON schema packages in ZIP archives (plan F3-04): a parser and a local record of parse failures.

    parse(data)                          -> {"schemas": [...], "errors": [...], "skipped": n}
    record(conn, source_key, data)       a job row `ingest.schemas` with the parse report; a failure ends it as `failed`
    failed_jobs(conn)                    the failed parse jobs (the queue of failures a person looks at)
    retry(conn, job_id, data)            parses the same archive again under a new job that points at the failed one

Only member names, schema identifiers (`$id`, `title`), the detected protocol and SHA-256 hashes are kept; the schema
text is read and dropped (decision D-03). The archive is never extracted to disk. Limits protect against archives that
expand far beyond their size: member count, member size, total size and nesting depth (archives inside archives).
"""
from __future__ import annotations

import hashlib
import io
import json
import uuid
import zipfile
from typing import Any

PARSER_VERSION = "schema-zip-1"
MAX_MEMBERS = 2000
MAX_MEMBER = 5_000_000            # bytes of one JSON file
MAX_TOTAL = 200_000_000           # bytes of all members read, nested archives included
MAX_DEPTH = 2                     # an archive inside an archive inside the package, no deeper
JOB_TYPE = "ingest.schemas"


class ArchiveError(Exception):
    """The archive as a whole cannot be read (not a ZIP, over a limit). Member-level problems are reported, not raised."""


def kind_of(schema: dict) -> str | None:
    """The protocol of a schema by its identifier, as tools/schema_check.py reads it."""
    ident = str(schema.get("$id") or schema.get("id") or "")
    for prefix, kind in (("urn:OCPP:1.6", "ocpp-1.6"), ("urn:OCPP:Cp:2:2020:3", "ocpp-2.0.1"),
                         ("urn:OCPP:Cp:2:2025:1", "ocpp-2.1")):
        if ident.startswith(prefix):
            return kind
    return None


def parse(data: bytes) -> dict:
    """Parses every .json member of a ZIP archive (and of archives inside it, up to MAX_DEPTH)."""
    out: dict[str, Any] = {"archive_sha256": hashlib.sha256(data).hexdigest(), "schemas": [], "errors": [], "skipped": 0}
    budget = [MAX_TOTAL]
    _walk(data, "", 0, out, budget)
    out["schemas"].sort(key=lambda s: s["member"])
    return out


def _walk(data: bytes, prefix: str, depth: int, out: dict, budget: list[int]) -> None:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError) as exc:
        raise ArchiveError(f"{prefix or 'archive'}: not a ZIP archive ({exc})") from None
    with z:
        infos = z.infolist()
        if len(infos) > MAX_MEMBERS:
            raise ArchiveError(f"{prefix or 'archive'}: {len(infos)} members, over the limit of {MAX_MEMBERS}")
        for info in infos:
            name = prefix + info.filename.replace("\\", "/")
            lower = name.lower()
            if info.is_dir():
                continue
            is_json, is_zip = lower.endswith(".json"), lower.endswith(".zip")
            if not (is_json or (is_zip and depth < MAX_DEPTH)):
                out["skipped"] += 1
                if is_zip:
                    out["errors"].append({"member": name, "reason": f"archive nested deeper than {MAX_DEPTH} levels"})
                continue
            limit = MAX_MEMBER if is_json else MAX_TOTAL
            if info.file_size > limit or info.file_size > budget[0]:
                out["errors"].append({"member": name, "reason": f"declared size {info.file_size} over the limit"})
                continue
            try:
                raw = z.read(info)
            except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError) as exc:
                out["errors"].append({"member": name, "reason": f"cannot read the member ({type(exc).__name__})"})
                continue
            budget[0] -= len(raw)
            if is_zip:
                try:
                    _walk(raw, name + "!/", depth + 1, out, budget)
                except ArchiveError as exc:
                    out["errors"].append({"member": name, "reason": str(exc)})
                continue
            out_entry = _schema_entry(name, raw)
            (out["schemas"] if "reason" not in out_entry else out["errors"]).append(out_entry)


def _schema_entry(name: str, raw: bytes) -> dict:
    try:
        doc = json.loads(raw.decode("utf-8-sig"))
    except UnicodeDecodeError:
        return {"member": name, "reason": "not UTF-8 text"}
    except json.JSONDecodeError as exc:
        return {"member": name, "reason": f"invalid JSON at line {exc.lineno} column {exc.colno}"}
    if not isinstance(doc, dict):
        return {"member": name, "reason": "the top level is not a JSON object"}
    ident = doc.get("$id") or doc.get("id")
    return {"member": name, "id": ident if isinstance(ident, str) else None,
            "title": doc.get("title") if isinstance(doc.get("title"), str) else None,
            "kind": kind_of(doc), "sha256": hashlib.sha256(raw).hexdigest()}


def _source(conn: Any, source_key: str) -> tuple | None:
    return conn.execute("SELECT id, classification FROM source.sources WHERE source_key = %s", (source_key,)).fetchone()


def record(conn: Any, source_key: str, data: bytes, *, retry_of: str | None = None) -> dict:
    """Parses an archive of a registered source and records the outcome as a job. An archive that cannot be read, or
    one without a single readable schema, ends the job as `failed` with the reason; member-level errors are listed in
    the job result. Returns the job id, its status and the counts."""
    src = _source(conn, source_key)
    if src is None:
        raise ValueError(f"source {source_key!r} is not in the registry")
    if src[1] == "confidential":
        raise ValueError("confidential sources are checked locally only (tools/ev_kb_poufne.py), never ingested")
    job_id = str(uuid.uuid4())
    payload = {"source": source_key, "archive_sha256": hashlib.sha256(data).hexdigest(), "parser": PARSER_VERSION,
               "retry_of": retry_of}
    conn.execute("INSERT INTO ops.jobs (id, job_type, status, payload, started_at) VALUES (%s, %s, 'running', %s, now())",
                 (job_id, JOB_TYPE, json.dumps(payload)))
    try:
        report = parse(data)
        error = None if report["schemas"] else "no readable JSON schema in the archive"
    except ArchiveError as exc:
        report, error = None, str(exc)
    except Exception as exc:                       # an unexpected parser fault is recorded as well, then raised
        conn.execute("UPDATE ops.jobs SET status = 'failed', finished_at = now(), error = %s WHERE id = %s",
                     (f"{type(exc).__name__}: {exc}"[:500], job_id))
        raise
    status = "failed" if error else "succeeded"
    conn.execute("UPDATE ops.jobs SET status = %s, result = %s, error = %s, finished_at = now() WHERE id = %s",
                 (status, json.dumps(report) if report else None, error[:500] if error else None, job_id))
    counts = {"schemas": len(report["schemas"]), "errors": len(report["errors"])} if report else {}
    return {"job_id": job_id, "status": status, "error": error, **counts}


def failed_jobs(conn: Any, limit: int = 50) -> list[dict]:
    """The failed schema parse jobs, newest first, without those a later retry has succeeded for."""
    rows = conn.execute(
        "SELECT j.id, j.payload, j.error, j.finished_at FROM ops.jobs j WHERE j.job_type = %s AND j.status = 'failed' "
        "AND NOT EXISTS (SELECT 1 FROM ops.jobs r WHERE r.job_type = j.job_type AND r.status = 'succeeded' "
        "AND r.payload->>'retry_of' = j.id::text) ORDER BY j.finished_at DESC LIMIT %s", (JOB_TYPE, limit)).fetchall()
    return [{"job_id": str(i), "source": p.get("source"), "archive_sha256": p.get("archive_sha256"),
             "parser": p.get("parser"), "error": e, "finished_at": t.isoformat() if t else None} for i, p, e, t in rows]


def retry(conn: Any, job_id: str, data: bytes) -> dict:
    """Parses the archive of a failed job again (for example after a parser fix). The archive must be the same one:
    its SHA-256 is compared with the failed job's."""
    row = conn.execute("SELECT payload, status FROM ops.jobs WHERE id = %s AND job_type = %s", (job_id, JOB_TYPE)).fetchone()
    if row is None:
        raise ValueError(f"no schema parse job {job_id}")
    payload, status = row
    if status != "failed":
        raise ValueError(f"job {job_id} is {status}, only a failed job is retried")
    if hashlib.sha256(data).hexdigest() != payload.get("archive_sha256"):
        raise ValueError("the archive differs from the one of the failed job (SHA-256)")
    return record(conn, payload["source"], data, retry_of=job_id)
