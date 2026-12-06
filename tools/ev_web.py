#!/usr/bin/env python3
"""Przeglądarka wiedzy jako część serwera HTTP: ta sama aplikacja pod jednym adresem serwuje stronę (`/`) i MCP (`/mcp`).

Strona jest generowana z repozytorium (`render_site`) i odświeżana, gdy zmienią się pliki wiedzy (wolumen z `git pull`
albo nowy obraz). Dostęp: z tokenem serwera (HTTP Basic, hasło = token, albo `Authorization: Bearer`); gdy przed aplikacją
stoi proxy z logowaniem organizacji, `EV_KB_SITE_PUBLIC=1` wyłącza token dla strony (MCP nadal go wymaga).
Strona tylko pokazuje wiedzę publiczną z rejestru źródeł; niczego nie zapisuje i nie czyta profili projektów.
"""
from __future__ import annotations

import base64
import gzip
import hmac
import sys
import threading
from pathlib import Path
from typing import Callable

sys.dont_write_bytecode = True

PATHS = ("/", "/index.html", "/site", "/site/")
WATCH = (("skills", "*.md"), ("knowledge", "*.yaml"), ("sources", "*.yaml"), ("taxonomy", "taxonomy.yaml"), ("i18n", "*.yaml"))
CSP = ("default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def signature(root: Path) -> tuple:
    files = [p for d, pat in WATCH if (root / d).is_dir() for p in (root / d).rglob(pat)]
    files.append(root / "VERSION")
    stamps = [p.stat().st_mtime_ns for p in files if p.is_file()]
    return len(stamps), max(stamps, default=0)


def default_renderer(root: Path) -> str:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import render_site
    return render_site.render(render_site.build_data(root))


class SiteCache:
    """Wygenerowana strona w pamięci; przy zmianie plików generuje się od nowa (błąd zostawia poprzednią wersję)."""

    def __init__(self, root: Path, renderer: Callable[[Path], str] | None = None):
        self.root, self.renderer = Path(root), renderer or default_renderer
        self._sig: tuple | None = None
        self._body: bytes | None = None
        self._gz: tuple[bytes, bytes] | None = None     # (strona, jej wersja gzip): kompresja raz na wersję strony
        self._lock = threading.Lock()

    def get(self) -> bytes | None:
        with self._lock:
            sig = signature(self.root)
            if self._body is None or sig != self._sig:
                try:
                    self._body = self.renderer(self.root).encode("utf-8")
                    self._sig = sig
                except Exception as exc:        # noqa: BLE001: serwer ma działać dalej ze starą stroną
                    sys.stderr.write(f"Błąd generowania strony: {type(exc).__name__}: {str(exc)[:200]}\n")
            return self._body

    def get_gzip(self) -> bytes | None:
        body = self.get()
        if body is None:
            return None
        with self._lock:
            if self._gz is None or self._gz[0] is not body:
                self._gz = (body, gzip.compress(body, compresslevel=6, mtime=0))
            return self._gz[1]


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

    def __init__(self, app, token: str | None, cache: SiteCache, public: bool = False):
        self.app, self.token, self.cache, self.public = app, token, cache, public

    async def _send(self, send, status: int, body: bytes, ctype: str, extra: list | None = None) -> None:
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", ctype.encode()), (b"content-length", str(len(body)).encode()),
                                (b"cache-control", b"private, no-cache"), (b"x-content-type-options", b"nosniff"),
                                (b"referrer-policy", b"no-referrer"), (b"content-security-policy", CSP.encode())] + (extra or [])})
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("path") not in PATHS:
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
        gz = b"gzip" in headers.get(b"accept-encoding", b"").lower()
        body = self.cache.get_gzip() if gz else self.cache.get()
        if body is None:
            await self._send(send, 503, "Strona nie została wygenerowana.\n".encode(), "text/plain; charset=utf-8")
            return
        extra = [(b"vary", b"accept-encoding")] + ([(b"content-encoding", b"gzip")] if gz else [])
        await self._send(send, 200, b"" if scope["method"] == "HEAD" else body, "text/html; charset=utf-8", extra)