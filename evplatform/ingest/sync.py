"""Source sync job: checks the registered sources for changes and records the result (plan F3-01, F3-09, F3-10; F5-15).

    EV_DB_URL=postgresql://... python -m evplatform.ingest.sync [--due HOURS | --all] [--source KEY ...] [--dry-run]

For every enabled public source delivered by fetching (`source.sources.delivery = 'fetched'`) the job fetches the
documents of the source with `fetcher.fetch` (registry hosts only, blocked hosts and manual documents are never
fetched) and compares them with the last accepted state. The outcome of a source:

  * ok: every document is unchanged (or its first state was recorded). `last_checked_at` and
    `last_successful_sync_at` are set: the knowledge base is in step with the source;
  * needs_human: a document changed, or the host refuses automated access. A person supplies the new version
    (`python -m evplatform.ingest.cli add`) and updates `sources/*.yaml`; `last_successful_sync_at` stays as it was;
  * failed: a network or HTTP error, or a redirect to another host. The next run tries again.

Each run is one `ops.jobs` row (`source.sync`) and one `ops.source_sync_runs` row per source, always ending in a
terminal status (F3-10). The rows hold hashes and HTTP validators only, never document text (decision D-03).
Manual sources (`delivery = 'manual'`) are not checked: a person delivers them.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import yaml

from evplatform.ingest import fetcher, queries

ROOT = Path(__file__).resolve().parents[2]
STALE_RUN = queries.STALE_RUN   # a run still 'running' after this was interrupted: it is closed as failed
RANK = {"ok": 0, "failed": 1, "needs_human": 2}


def new_id() -> str:
    return str(uuid.uuid4())


@dataclass
class Download:
    """What one request checks: a document, or a whole package (one archive with its own hash in the registry)."""
    id: str
    url: str
    sha256: str = ""
    sha_kind: str = ""


def _packages(root: Path) -> dict[str, Download]:
    out: dict[str, Download] = {}

    def walk(n):
        if isinstance(n, dict):
            if "documents" in n and isinstance(n.get("id"), (str, int)):
                sha, kind = (str(n["sha256"]), "file") if n.get("sha256") else (str(n.get("sha256_html") or ""), "html")
                out[str(n["id"])] = Download(str(n["id"]), str(n.get("url") or ""), sha, kind if sha else "")
            for v in n.values():
                walk(v)
        elif isinstance(n, list):
            for v in n:
                walk(v)
    for f in sorted((root / "sources").glob("*.yaml")):
        walk(yaml.safe_load(f.read_text(encoding="utf-8")) or {})
    return out


def registry_members(root: Path) -> dict[str, list]:
    """What to fetch for every registered source, keyed like `source.sources.source_key`: the document itself, or
    for a package the package archive once (its members' hashes are of the files inside the archive)."""
    if str(root / "tools") not in sys.path:
        sys.path.insert(0, str(root / "tools"))
    import ev_kb
    packages = _packages(root)
    groups: dict[str, list] = {}
    for s in ev_kb.load_sources(root).values():
        if s.package:
            pkg = packages.get(s.package) or Download(s.package, s.url)
            groups.setdefault(s.package, [pkg])
        else:
            groups.setdefault(s.id, []).append(Download(s.id, s.url, s.sha256, s.sha_kind))
    return groups


def _accepted(conn: Any, source_id: str) -> dict[str, dict]:
    """The last accepted state of each document of a source, from earlier runs (`ops.source_sync_runs.detail`)."""
    out: dict[str, dict] = {}
    rows = conn.execute("SELECT detail FROM ops.source_sync_runs WHERE source_id = %s AND finished_at IS NOT NULL "
                        "ORDER BY started_at DESC LIMIT 20", (source_id,)).fetchall()
    for (detail,) in rows:
        for key, d in ((detail or {}).get("documents") or {}).items():
            if key not in out and d.get("accepted"):
                out[key] = d
    return out


def _prior(member, accepted: dict | None) -> fetcher.Prior | None:
    """What a document is compared with: the state accepted by an earlier run while the registry hash was the same;
    otherwise the hash in `sources/*.yaml`. A page registered by an HTML hash has no comparable state until the first
    run records one (dynamic pages are compared by their normalized text, SP-01)."""
    if accepted and accepted.get("registry_sha256", "") == member.sha256:
        return fetcher.Prior(accepted.get("sha256"), accepted.get("content_hash"), accepted.get("etag"),
                             accepted.get("last_modified"))
    if member.sha256 and member.sha_kind == "file":
        return fetcher.Prior(sha256=member.sha256)
    return None


def check_document(member, policy: fetcher.Policy, transport: fetcher.Transport, accepted: dict | None) -> dict:
    """One document: outcome ok / changed / needs_human / failed with hashes and validators, never text."""
    if not member.url:
        return {"outcome": "needs_human", "reason": "no URL in the registry"}
    prior = _prior(member, accepted)
    r = fetcher.fetch(member.url, policy, transport, prior)
    d = {"url": member.url, "fetch": r.status, "reason": r.reason, "registry_sha256": member.sha256,
         **{k: v for k, v in r.as_dict().items() if k in ("sha256", "content_hash", "etag", "last_modified", "size")}}
    if r.status == fetcher.UNCHANGED:
        if prior is not None and not r.sha256:       # 304 Not Modified: keep the accepted hashes
            d.update(sha256=prior.sha256, content_hash=prior.content_hash)
        d.update(outcome="ok", accepted=True)
    elif r.status == fetcher.NEW:
        same = bool(member.sha256) and r.sha256 == member.sha256
        d.update(outcome="ok", accepted=True,
                 note="same bytes as the registry" if same else "first state recorded: compared from the next run")
    elif r.status == fetcher.CHANGED and accepted is None and member.sha256 and member.sha256 in (r.sha256, r.sha256_noscript):
        # a page registered by the hash of its bytes: the fetcher compares the text, the bytes are what the registry
        # has (a CDN may add an analytics <script> for some clients; scripts carry no document content)
        d.update(outcome="ok", accepted=True, note="same bytes as the registry" if member.sha256 == r.sha256
                 else "same bytes as the registry apart from an injected <script>")
    elif r.status == fetcher.CHANGED:
        d.update(outcome="changed", reason="the document changed: a person ingests the new version and updates the registry")
    elif r.status == fetcher.NEEDS_HUMAN:
        d["outcome"] = "needs_human"
    else:                                              # DENIED, ERROR
        d["outcome"] = "failed"
    return d


def source_outcome(docs: dict[str, dict]) -> str:
    worst = "ok"
    for d in docs.values():
        o = "needs_human" if d["outcome"] == "changed" else d["outcome"]
        worst = max(worst, o, key=RANK.get)
    return worst


def select_sources(conn: Any, keys: list[str] | None = None, due_hours: float | None = None) -> list[tuple[str, str]]:
    sql = ("SELECT id::text, source_key FROM source.sources WHERE enabled AND classification = 'public' "
           "AND delivery = 'fetched'")
    args: list = []
    if keys:
        sql += " AND source_key = ANY(%s)"
        args.append(list(keys))
    if due_hours is not None:
        sql += " AND (last_checked_at IS NULL OR last_checked_at < now() - make_interval(secs => %s))"
        args.append(float(due_hours) * 3600)
    return [(r[0], r[1]) for r in conn.execute(sql + " ORDER BY last_checked_at NULLS FIRST, source_key", args).fetchall()]


def close_interrupted(conn: Any) -> int:
    """Runs left 'running' by a crash end as failed, so that every run has a terminal status (F3-10)."""
    n = conn.execute(f"UPDATE ops.source_sync_runs SET status = 'failed', finished_at = now(), "
                     f"detail = detail || '{{\"reason\": \"interrupted\"}}'::jsonb "
                     f"WHERE status = 'running' AND started_at < now() - interval '{STALE_RUN}'").rowcount
    conn.execute("UPDATE source.sources s SET sync_status = 'failed' WHERE sync_status = 'running' AND NOT EXISTS "
                 "(SELECT 1 FROM ops.source_sync_runs r WHERE r.source_id = s.id AND r.status = 'running')")
    conn.execute(f"UPDATE ops.jobs SET status = 'failed', finished_at = now(), error = 'interrupted' "
                 f"WHERE status = 'running' AND started_at < now() - interval '{STALE_RUN}'")     # every job type
    return n


def sync(conn: Any, root: Path = ROOT, transport: fetcher.Transport = fetcher.urllib_transport,
         keys: list[str] | None = None, due_hours: float | None = None, pause: float = 1.0,
         dry_run: bool = False, log: Callable[[str], None] = lambda s: None) -> dict:
    """Checks the selected sources and records the outcome. `dry_run` lists what would be checked and fetches nothing."""
    close_interrupted(conn)
    selected = select_sources(conn, keys, due_hours)
    if dry_run:
        return {"dry_run": True, "sources": [k for _, k in selected]}
    members = registry_members(root)
    policy = fetcher.Policy.from_registry(root)
    job_id = new_id()
    conn.execute("INSERT INTO ops.jobs (id, job_type, status, payload, started_at) VALUES (%s, 'source.sync', 'running', %s, now())",
                 (job_id, json.dumps({"sources": [k for _, k in selected], "due_hours": due_hours})))
    counts = {"ok": 0, "needs_human": 0, "failed": 0, "skipped": 0}
    results: dict[str, str] = {}
    try:
        for i, (sid, key) in enumerate(selected):
            claimed = conn.execute("UPDATE source.sources SET sync_status = 'running' WHERE id = %s AND sync_status <> 'running' "
                                   "RETURNING id", (sid,)).fetchone()
            if not claimed:                            # another run is checking it
                counts["skipped"] += 1
                continue
            run_id = new_id()
            conn.execute("INSERT INTO ops.source_sync_runs (id, source_id, job_id, status) VALUES (%s, %s, %s, 'running')",
                         (run_id, sid, job_id))
            docs: dict[str, dict] = {}
            try:
                accepted = _accepted(conn, sid)
                group = members.get(key) or []
                if not group:
                    docs[key] = {"outcome": "needs_human", "reason": "not in sources/*.yaml any more"}
                for j, m in enumerate(group):
                    if (i or j) and pause:
                        time.sleep(pause)              # polite: one request at a time
                    docs[m.id] = check_document(m, policy, transport, accepted.get(m.id))
                outcome = source_outcome(docs)
            except Exception as exc:                   # noqa: BLE001: a source never stays 'running'
                outcome = "failed"
                docs["_error"] = {"outcome": "failed", "reason": f"{type(exc).__name__}: {str(exc)[:200]}"}
            conn.execute("UPDATE ops.source_sync_runs SET status = %s, finished_at = now(), detail = %s WHERE id = %s",
                         (outcome, json.dumps({"documents": docs}), run_id))
            conn.execute("UPDATE source.sources SET sync_status = %s, last_checked_at = now(), "
                         "last_successful_sync_at = CASE WHEN %s THEN now() ELSE last_successful_sync_at END WHERE id = %s",
                         (outcome, outcome == "ok", sid))
            counts[outcome] += 1
            results[key] = outcome
            log(f"{key}: {outcome}" + "".join(f"\n  {k}: {d['outcome']}{' (' + d['reason'] + ')' if d.get('reason') else ''}"
                                              for k, d in docs.items() if d["outcome"] != "ok"))
    except BaseException as exc:
        conn.execute("UPDATE ops.jobs SET status = 'failed', finished_at = now(), error = %s, result = %s WHERE id = %s",
                     (f"{type(exc).__name__}: {str(exc)[:200]}", json.dumps({"counts": counts, "sources": results}), job_id))
        raise
    status = "needs_human" if counts["needs_human"] else "succeeded"
    conn.execute("UPDATE ops.jobs SET status = %s, finished_at = now(), result = %s WHERE id = %s",
                 (status, json.dumps({"counts": counts, "sources": results}), job_id))
    return {"job_id": job_id, "status": status, "counts": counts, "sources": results}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default=os.environ.get("EV_DB_URL"))
    ap.add_argument("--root", type=Path, default=ROOT, help="repository with sources/*.yaml")
    ap.add_argument("--source", action="append", help="source key (repeatable); default: every fetched source")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--due", type=float, default=24.0, metavar="HOURS", help="only sources not checked for HOURS (default 24)")
    g.add_argument("--all", action="store_true", help="check every selected source now")
    ap.add_argument("--pause", type=float, default=1.0, help="seconds between requests (default 1)")
    ap.add_argument("--dry-run", action="store_true", help="list the sources that would be checked; fetch nothing")
    args = ap.parse_args(argv)
    if not args.url:
        print("No database URL: set EV_DB_URL or pass --url.", file=sys.stderr)
        return 2
    import psycopg

    with psycopg.connect(args.url, autocommit=True) as conn:
        out = sync(conn, args.root, keys=args.source, due_hours=None if args.all or args.source else args.due,
                   pause=args.pause, dry_run=args.dry_run, log=lambda s: print(s, file=sys.stderr))
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0 if args.dry_run or not out["counts"]["failed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
