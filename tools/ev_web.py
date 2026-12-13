#!/usr/bin/env python3
"""Przeglądarka wiedzy jako część serwera HTTP: ta sama aplikacja pod jednym adresem serwuje stronę (`/`) i MCP (`/mcp`).

Strona jest generowana z repozytorium (`render_site`) i odświeżana, gdy zmienią się pliki wiedzy (wolumen z `git pull`
albo nowy obraz). Dostęp: z tokenem serwera (HTTP Basic, hasło = token, albo `Authorization: Bearer`); gdy przed aplikacją
stoi proxy z logowaniem organizacji, `EV_KB_SITE_PUBLIC=1` wyłącza token dla strony (MCP nadal go wymaga).
Strona tylko pokazuje wiedzę publiczną z rejestru źródeł; niczego nie zapisuje i nie czyta profili projektów.

Views from the server (F5-14, F5-15): `/` serves a small shell with the first screen; the browser loads the other views
from `/site/views/<id>`, the text of skill files for search from `/site/api/texts`, and the sync state of the sources
from `/site/api/status`. The Knowledge updates view (`/site/views/aktualizacje`) is rendered per request from the
platform database (EV_DB_URL, read-only); without a database it says so and the rest of the page works from files.
Company systems (`/site/views/systems`), Audit runs (`/site/views/audits`) and Company processes
(`/site/views/company-processes`) are rendered the same way (F5-14a, F6-01). The report of one audit run is the view
`/site/views/audit-report--<run id>`, and `/site/reports/<run id>.json|md|pdf` downloads it (F5-07a, F8-06): the same
report as `python -m evplatform.audit.report`, without the server path of the input.
"""
from __future__ import annotations

import asyncio
import base64
import gzip
import hashlib
import hmac
import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote

sys.dont_write_bytecode = True

PATHS = ("/", "/index.html", "/site", "/site/")
VIEWS_PREFIX, API_TEXTS, API_STATUS = "/site/views/", "/site/api/texts", "/site/api/status"
REPORTS_PREFIX, REPORT_VIEW = "/site/reports/", "audit-report--"
IMG_PREFIX = "/site/img/"   # the images of the page (tools/site/), only the names render_site.HERO_IMG lists
REPORT_FORMATS = {"json": "application/json", "md": "text/markdown; charset=utf-8", "pdf": "application/pdf"}
CODE_ROOT = Path(__file__).resolve().parent.parent          # the evplatform package lives next to tools/
STATUS_TTL = 30.0                                            # seconds: the sync indicator of many pages asks one query
WATCH = (("skills", "*.md"), ("knowledge", "*.yaml"), ("sources", "*.yaml"), ("taxonomy", "taxonomy.yaml"), ("i18n", "*.yaml"))
# font-src data: lets the embedded page font load; img-src 'self' serves the large Explore photo from /site/img/.
CSP = ("default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src 'self' data:; font-src data:; "
       "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def signature(root: Path) -> tuple:
    files = [p for d, pat in WATCH if (root / d).is_dir() for p in (root / d).rglob(pat)]
    files.append(root / "VERSION")
    stamps = [p.stat().st_mtime_ns for p in files if p.is_file()]
    return len(stamps), max(stamps, default=0)


def _render_site():
    if str(Path(__file__).resolve().parent) not in sys.path:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
    import render_site
    return render_site


def default_renderer(root: Path) -> dict:
    rs = _render_site()
    return rs.render_parts(rs.build_data(root))


def _parts(out: str | dict) -> dict:
    """The renderer gives the split page (`render_site.render_parts`) or, in tests, one HTML string."""
    if isinstance(out, str):
        return {"shell": out.encode("utf-8"), "views": {}, "texts": b"{}"}
    return {"shell": out["shell"].encode("utf-8"), "views": {k: v.encode("utf-8") for k, v in out["views"].items()},
            "texts": json.dumps(out["texts"], ensure_ascii=False, separators=(",", ":")).encode("utf-8")}


class SiteCache:
    """Wygenerowana strona w pamięci; przy zmianie plików generuje się od nowa (błąd zostawia poprzednią wersję)."""

    def __init__(self, root: Path, renderer: Callable[[Path], str | dict] | None = None):
        self.root, self.renderer = Path(root), renderer or default_renderer
        self._sig: tuple | None = None
        self._parts: dict | None = None
        self.etag = ""
        self._gz: dict[str, tuple[bytes, bytes]] = {}   # klucz -> (treść, jej wersja gzip): kompresja raz na wersję
        self._lock = threading.Lock()

    def parts(self) -> dict | None:
        """Shell, views and texts of the current knowledge version; rendered again when the files change."""
        with self._lock:
            sig = signature(self.root)
            if self._parts is None or sig != self._sig:
                try:
                    self._parts = _parts(self.renderer(self.root))
                    self._sig = sig
                    self.etag = '"' + hashlib.sha256(repr(sig).encode()).hexdigest()[:16] + '"'
                    self._gz = {}
                except Exception as exc:        # noqa: BLE001: serwer ma działać dalej ze starą stroną
                    sys.stderr.write(f"Błąd generowania strony: {type(exc).__name__}: {str(exc)[:200]}\n")
            return self._parts

    def get(self) -> bytes | None:
        p = self.parts()
        return p["shell"] if p else None

    def view(self, view_id: str) -> bytes | None:
        p = self.parts()
        return p["views"].get(view_id) if p else None

    def view_ids(self) -> set[str]:
        p = self.parts()
        return set(p["views"]) if p else set()

    def texts(self) -> bytes | None:
        p = self.parts()
        return p["texts"] if p else None

    def gzipped(self, key: str, body: bytes) -> bytes:
        with self._lock:
            got = self._gz.get(key)
            if got is None or got[0] is not body:
                got = self._gz[key] = (body, gzip.compress(body, compresslevel=6, mtime=0))
            return got[1]

    def get_gzip(self) -> bytes | None:
        body = self.get()
        return None if body is None else self.gzipped("shell", body)


def _db_state(fn: Callable[[Any, Any], dict]) -> dict:
    """Runs read-only queries against the platform database (EV_DB_URL). Without a database the answer says so; it never
    falls back to guessed values. Connection errors go to the server log, not to the browser."""
    url = os.environ.get("EV_DB_URL")
    if not url:
        return {"database": "not_configured"}
    try:
        import psycopg
        if str(CODE_ROOT) not in sys.path:
            sys.path.insert(0, str(CODE_ROOT))
        from evplatform.ingest import queries
    except ImportError as exc:
        sys.stderr.write(f"Knowledge updates: {exc}\n")
        return {"database": "not_configured"}
    try:
        with psycopg.connect(url, autocommit=True, connect_timeout=5) as conn:
            conn.execute("SET default_transaction_read_only = on")
            return {"database": "ok", **fn(conn, queries)}
    except Exception as exc:                    # noqa: BLE001: strona działa dalej, widok mówi, że bazy nie ma
        sys.stderr.write(f"Knowledge updates: database error: {type(exc).__name__}: {str(exc).strip()[:200]}\n")
        return {"database": "error"}


def _systems(conn: Any) -> dict:
    from evplatform.system import queries as sysq
    names = [r["repository"] for r in sysq.overview(conn)["repositories"] if r["snapshots"]][:20]
    return {"repositories": [m for m in (sysq.component_map(conn, n) for n in names) if "error" not in m]}


def _skills_for_protocol(protocol: str | None) -> list[str]:
    """Skills of the taxonomy whose name names the protocol family (OCPP, OCPI), for the links of the Audit runs view."""
    if not protocol:
        return []
    import yaml
    family = protocol.split("-")[0].upper()
    skills = (yaml.safe_load((CODE_ROOT / "taxonomy" / "taxonomy.yaml").read_text(encoding="utf-8")) or {}).get("skills") or {}
    return sorted(k for k, v in skills.items() if family in str((v or {}).get("name", "")).upper().split())


def _run_unavailable(conn: Any, run: dict, processes: dict) -> list[str]:
    """Documents the base cannot check that a run depends on: from its coverage evidence and from the steps of the
    reference process it checked against."""
    docs = {d for (d,) in conn.execute(
        "SELECT DISTINCT jsonb_array_elements_text(coalesce(evidence->'unavailable', '[]'::jsonb)) "
        "FROM audit.requirement_coverage WHERE audit_run_id = %s", (run["audit_run_id"],)).fetchall()}
    proc = processes.get(run.get("process") or "")
    if proc:
        docs |= {d for s in proc.get("steps") or [] for d in s.get("unavailable") or []}
    return sorted(docs)


def _audits(conn: Any) -> dict:
    from evplatform.audit import worker
    from evplatform.ops import risks
    runs = worker.recent(conn, 30)
    compared = risks.for_runs(conn, [r["audit_run_id"] for r in runs])
    import ev_kb_model
    processes = ev_kb_model.load_model(CODE_ROOT)["processes"]
    for r in runs:
        r["unavailable"] = _run_unavailable(conn, r, processes)
        r["skills"] = _skills_for_protocol(r.get("protocol"))
        c = compared.get(r["audit_run_id"])
        if c is not None:
            r["since_previous"] = ({"previous": c["previous"], **{k: c["summary"][k] for k in ("new", "gone", "stays")},
                                    "back_after_rejection": len(c.get("stays_after_rejection") or [])}
                                   if c.get("previous") else {"previous": None})
    return {"runs": runs}


def _run_id(text: str) -> str | None:
    import uuid
    try:
        return str(uuid.UUID(text))
    except ValueError:
        return None


def _report(conn: Any, run_id: str) -> dict:
    """The report of one run (evplatform.audit.report.build) without the server path of the input."""
    from evplatform.audit import report
    rid = _run_id(run_id)
    if rid is None:
        return {"error": "not_found"}
    try:
        r = report.build(conn, rid)
    except ValueError:
        return {"error": "not_found"}
    inp = (r["audit_run"].get("scope") or {}).get("input")
    if isinstance(inp, dict):
        inp.pop("path", None)
    return {"report": r}


def report_file(state: dict, fmt: str) -> bytes:
    """The bytes of a report in `fmt` (json, md, pdf); `state` is db_state("report:<id>") with a report."""
    from evplatform.audit import report
    r = state["report"]
    if fmt == "json":
        return json.dumps(r, ensure_ascii=False, indent=2).encode("utf-8")
    if fmt == "md":
        return report.to_markdown(r).encode("utf-8")
    return report.to_pdf(r)


def _company_processes(conn: Any) -> dict:
    from evplatform.process import library
    procs = library.overview(conn, CODE_ROOT)
    doms = conn.execute("SELECT key, parent_key, name, level FROM taxonomy.domains ORDER BY key").fetchall()
    top = {k: (p or k) for k, p, _, _ in doms}
    names = {k: n for k, _, n, _ in doms}
    skills: dict[str, list[str]] = {}
    for k, s in conn.execute("SELECT domain_key, skill_name FROM taxonomy.domain_skills ORDER BY 1, 2").fetchall():
        skills.setdefault(k, []).append(s)
    for p in procs:
        p["domain_top"] = top.get(p["domain"], p["domain"])
        p["domain_name"] = names.get(p["domain"])
        p["domain_level"] = 2 if p["domain_top"] != p["domain"] else 1
    coverage = []
    for k, parent, n, level in doms:
        if level != 1:
            continue
        mine = [p for p in procs if p["domain_top"] == k]
        coverage.append({"domain": k, "name": n, "processes": len(mine),
                         "approved": sum(1 for p in mine if any(v["status"] == "approved" for v in p["versions"])),
                         "skills": skills.get(k, [])})
    return {"processes": procs, "domains": coverage}


def db_state(kind: str) -> dict:
    """`status`: the summary for the Knowledge synced indicator; `updates`: everything the Knowledge updates view shows;
    `systems` and `audits`: the catalog snapshots and the audit runs (F5-14a); `report:<run id>`: one audit report."""
    if kind == "status":
        return _db_state(lambda c, q: {"summary": q.sync_overview(c)["summary"]})
    if kind == "systems":
        return _db_state(lambda c, q: _systems(c))
    if kind == "audits":
        return _db_state(lambda c, q: _audits(c))
    if kind.startswith("report:"):
        if str(CODE_ROOT) not in sys.path:
            sys.path.insert(0, str(CODE_ROOT))
        return _db_state(lambda c, q: _report(c, kind[len("report:"):]))
    if kind == "company-processes":
        return _db_state(lambda c, q: _company_processes(c))
    return _db_state(lambda c, q: {**q.sync_overview(c), "changes": q.recent_changes(c, 20)})


def authorized(headers: dict, token: str | None) -> bool:
    if not token:
        return True
    got = headers.get(b"authorization", b"").decode("latin-1")
    if got.startswith("Bearer "):
        return hmac.compare_digest(got[7:].encode(), token.encode())
    if got.startswith("Basic "):
        try:
            _, _, pw = base64.b64decode(got[6:], validate=True).decode("utf-8").partition(":")
        except (ValueError, UnicodeDecodeError):
            return False
        return hmac.compare_digest(pw.encode(), token.encode())
    return False


class WebSite:
    """ASGI: GET `/` zwraca stronę (po sprawdzeniu tokenu); wszystko inne idzie do aplikacji MCP."""

    def __init__(self, app, token: str | None, cache: SiteCache, public: bool = False,
                 db: Callable[[str], dict] | None = None):
        self.app, self.token, self.cache, self.public, self.db = app, token, cache, public, db or db_state
        self._status: tuple[float, bytes] | None = None

    def _route(self, path: str) -> str | None:
        if path in PATHS:
            return "page"
        if path.startswith(VIEWS_PREFIX):
            return "view"
        if path.startswith(REPORTS_PREFIX):
            return "report"
        if path.startswith(IMG_PREFIX):
            return "img"
        return {API_TEXTS: "texts", API_STATUS: "status"}.get(path)

    async def _status_json(self) -> bytes:
        now = time.monotonic()
        if self._status is None or now - self._status[0] > STATUS_TTL:
            state = await asyncio.to_thread(self.db, "status")
            self._status = (now, json.dumps(state, separators=(",", ":")).encode())
        return self._status[1]

    async def _dynamic_html(self, view_id: str) -> bytes:
        rs = _render_site()
        if view_id.startswith(REPORT_VIEW):
            run_id = view_id[len(REPORT_VIEW):]
            state = ({"database": "ok", "error": "not_found"} if _run_id(run_id) is None
                     else await asyncio.to_thread(self.db, "report:" + run_id))
            html = rs.view_audit_report(state, run_id)
        elif view_id == "systems":
            html = rs.view_systems(await asyncio.to_thread(self.db, "systems"))
        elif view_id == "audits":
            html = rs.view_audits(await asyncio.to_thread(self.db, "audits"))
        elif view_id == "company-processes":
            html = rs.view_company_processes(await asyncio.to_thread(self.db, "company-processes"))
        else:
            html = rs.view_updates(await asyncio.to_thread(self.db, "updates"), self.cache.view_ids())
        return rs.section_html(view_id, html).encode("utf-8")

    async def _send(self, send, status: int, body: bytes, ctype: str, extra: list | None = None) -> None:
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", ctype.encode()), (b"content-length", str(len(body)).encode()),
                                (b"cache-control", b"private, no-cache"), (b"x-content-type-options", b"nosniff"),
                                (b"referrer-policy", b"no-referrer"), (b"content-security-policy", CSP.encode())] + (extra or [])})
        await send({"type": "http.response.body", "body": body})

    async def _report_download(self, send, name: str, head: bool) -> None:
        """`<run id>.<json|md|pdf>`: the report as a file; 404 for an unknown run, 503 without a database."""
        text = "text/plain; charset=utf-8"
        run_id, _, fmt = name.rpartition(".")
        if fmt not in REPORT_FORMATS or _run_id(run_id) is None:
            await self._send(send, 404, b"Unknown report\n", text)
            return
        state = await asyncio.to_thread(self.db, "report:" + run_id)
        if state.get("database") != "ok":
            await self._send(send, 503, b"The platform database is not available (EV_DB_URL).\n", text)
            return
        if not state.get("report"):
            await self._send(send, 404, b"Unknown report\n", text)
            return
        if str(CODE_ROOT) not in sys.path:
            sys.path.insert(0, str(CODE_ROOT))
        from evplatform.audit import report
        try:
            body = await asyncio.to_thread(report_file, state, fmt)
        except report.MissingDependency as exc:    # PDF without reportlab: the message names the package
            await self._send(send, 501, f"{str(exc)[:200]}\n".encode(), text)
            return
        disp = f'attachment; filename="audit-report-{_run_id(run_id)[:8]}.{fmt}"'.encode()
        await self._send(send, 200, b"" if head else body, REPORT_FORMATS[fmt], [(b"content-disposition", disp)])

    async def __call__(self, scope, receive, send):
        route = self._route(scope.get("path") or "") if scope["type"] == "http" else None
        if route is None:
            await self.app(scope, receive, send)
            return
        if scope["method"] not in ("GET", "HEAD"):
            await self._send(send, 405, b"Method not allowed\n", "text/plain; charset=utf-8", [(b"allow", b"GET, HEAD")])
            return
        if not self.public and not authorized(dict(scope.get("headers") or []), self.token):
            await self._send(send, 401, "Wymagane logowanie (hasło = token serwera).\n".encode(), "text/plain; charset=utf-8",
                             [(b"www-authenticate", b'Basic realm="EV Intelligence", charset="UTF-8"')])
            return
        headers = dict(scope.get("headers") or [])
        if route == "report":
            await self._report_download(send, unquote(scope["path"][len(REPORTS_PREFIX):]), scope["method"] == "HEAD")
            return
        if route == "img":
            name, rs = unquote(scope["path"][len(IMG_PREFIX):]), _render_site()
            f = rs.SITE_DIR / name
            if name not in rs.HERO_IMG or not f.is_file():
                await self._send(send, 404, b"Unknown image\n", "text/plain; charset=utf-8")
                return
            body = f.read_bytes()
            await self._send(send, 200, b"" if scope["method"] == "HEAD" else body, "image/webp")
            return
        if self.cache.get() is None:
            await self._send(send, 503, "Strona nie została wygenerowana.\n".encode(), "text/plain; charset=utf-8")
            return
        ctype, key, extra = "text/html; charset=utf-8", route, []
        if route == "page":
            body = self.cache.get()
        elif route == "texts":
            body, ctype = self.cache.texts(), "application/json"
        elif route == "status":
            body, ctype, key = await self._status_json(), "application/json", ""
        else:
            view_id = unquote(scope["path"][len(VIEWS_PREFIX):])
            if view_id in _render_site().DYNAMIC_VIEWS or (view_id.startswith(REPORT_VIEW) and len(view_id) > len(REPORT_VIEW)):
                body, key = await self._dynamic_html(view_id), ""
            else:
                body, key = self.cache.view(view_id), "view:" + view_id
                if body is None:
                    await self._send(send, 404, b"Unknown view\n", "text/plain; charset=utf-8")
                    return
        if key and route != "page":                 # versioned: the browser revalidates with the knowledge version
            etag = (self.cache.etag[:-1] + "-" + hashlib.sha256(key.encode()).hexdigest()[:8] + '"').encode()
            if headers.get(b"if-none-match") == etag:
                await self._send(send, 304, b"", ctype, [(b"etag", etag)])
                return
            extra.append((b"etag", etag))
        gz = b"gzip" in headers.get(b"accept-encoding", b"").lower()
        if gz:
            body = self.cache.gzipped(key, body) if key else gzip.compress(body, compresslevel=6, mtime=0)
        extra += [(b"vary", b"accept-encoding")] + ([(b"content-encoding", b"gzip")] if gz else [])
        await self._send(send, 200, b"" if scope["method"] == "HEAD" else body, ctype, extra)