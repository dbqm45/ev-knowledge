"""Fetcher: checks whether a registered source changed (plan F3-02, F3-02b, F3-03).

The fetcher decides from the registry and from the response; it stores nothing and calls no model. It returns hashes
and validators, never the text (decision D-03). Keeping the original bytes (S3 with versioning) is a seam: the caller
passes a `keep` callback, and the real one is configured in phase 10.

Rules (CLAUDE.md, source rule):
  * only hosts of documents registered in `sources/*.yaml` are fetched;
  * a host listed in `sources/niedostepne.yaml` (`hosty_zablokowane`) is never retried: the result is NEEDS_HUMAN;
  * a document with `dostarczenie: reczne` (manual delivery) is never fetched, the human supplies the file;
  * a dynamic page is compared by a normalized extract, not by the bytes (SP-01);
  * no login, paywall or robots bypass; redirects to another host are refused.
"""
from __future__ import annotations

import hashlib
import html
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol
from urllib.parse import urljoin, urlparse

import yaml

USER_AGENT = "ev-intelligence-fetcher"                 # generic on purpose: no personal data in requests
MAX_BYTES = 100 * 1024 * 1024

# result statuses
NEW, UNCHANGED, CHANGED = "NEW", "UNCHANGED", "CHANGED"
NEEDS_HUMAN, DENIED, ERROR = "NEEDS_HUMAN", "DENIED", "ERROR"


@dataclass
class Response:
    status: int
    headers: dict[str, str]
    body: bytes
    final_url: str


class Transport(Protocol):
    def __call__(self, url: str, headers: dict[str, str]) -> Response: ...


@dataclass
class Prior:
    """What is known from the previous fetch of the same document."""
    sha256: str | None = None
    content_hash: str | None = None
    etag: str | None = None
    last_modified: str | None = None


@dataclass
class Result:
    status: str
    url: str
    reason: str = ""
    sha256: str | None = None              # hash of the bytes
    content_hash: str | None = None        # hash of the normalized extract (dynamic pages), else equal to sha256
    etag: str | None = None
    last_modified: str | None = None
    size: int = 0
    notes: list[str] = field(default_factory=list)
    sha256_noscript: str | None = None     # HTML: hash of the bytes without <script> elements (a CDN can inject one)

    def as_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v not in (None, "", [])}


@dataclass
class Policy:
    allowed_hosts: set[str]
    blocked_hosts: dict[str, str]          # host -> workaround noted in the register
    manual_urls: set[str]                  # documents delivered by a human

    @classmethod
    def from_registry(cls, root: Path) -> "Policy":
        allowed: set[str] = set()
        manual: set[str] = set()
        blocked: dict[str, str] = {}
        for f in sorted((root / "sources").glob("*.yaml")):
            data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
            if f.name == "niedostepne.yaml":
                for h in data.get("hosty_zablokowane") or []:
                    if isinstance(h, dict) and h.get("host"):
                        blocked[str(h["host"]).lower()] = str(h.get("obejscie") or "")
                continue
            for d in _entries(data):             # documents can be nested (packages, news, whitepapers…)
                url = d["url"]
                if d.get("dostarczenie") == "reczne":
                    manual.add(url)
                host = (urlparse(url).hostname or "").lower()
                if host:
                    allowed.add(host)
        return cls(allowed, blocked, manual)

    def check(self, url: str) -> Result | None:
        """A refusal result, or None when the fetch is allowed."""
        host = (urlparse(url).hostname or "").lower()
        if url in self.manual_urls:
            return Result(NEEDS_HUMAN, url, "manual delivery: a human supplies the file (sources: dostarczenie: reczne)")
        if host in self.blocked_hosts:
            return Result(NEEDS_HUMAN, url, f"host is blocked from this network; workaround: {self.blocked_hosts[host] or 'none'}")
        if host not in self.allowed_hosts:
            return Result(DENIED, url, "host is not in the source registry")
        return None


def _entries(node):
    """Every mapping with a `url` string anywhere in a registry file."""
    if isinstance(node, dict):
        if isinstance(node.get("url"), str):
            yield node
        for v in node.values():
            yield from _entries(v)
    elif isinstance(node, list):
        for v in node:
            yield from _entries(v)


_SCRIPT = re.compile(rb"(?is)<script\b[^>]*>.*?</script>\n?")
_TAGS_DROPPED = re.compile(r"(?is)<(script|style|noscript|nav|footer|header)\b.*?</\1>")
_COMMENTS = re.compile(r"(?s)<!--.*?-->")
_TAG = re.compile(r"(?s)<[^>]+>")


def normalize_html(raw: bytes) -> str:
    """Visible text of a page without scripts, styles, navigation, markup and whitespace differences."""
    text = raw.decode("utf-8", errors="replace")
    text = _COMMENTS.sub(" ", text)
    text = _TAGS_DROPPED.sub(" ", text)
    text = html.unescape(_TAG.sub(" ", text))
    return re.sub(r"\s+", " ", text).strip()


def _is_html(resp: Response) -> bool:
    ct = next((v for k, v in resp.headers.items() if k.lower() == "content-type"), "")
    return "html" in ct.lower()


def fetch(url: str, policy: Policy, transport: Transport, prior: Prior | None = None,
          keep: Callable[[str, bytes], None] | None = None) -> Result:
    refusal = policy.check(url)
    if refusal:
        return refusal
    headers = {"User-Agent": USER_AGENT}
    if prior and prior.etag:
        headers["If-None-Match"] = prior.etag
    if prior and prior.last_modified:
        headers["If-Modified-Since"] = prior.last_modified
    try:
        resp = transport(url, headers)
    except Exception as exc:                                    # network errors are results, not crashes
        return Result(ERROR, url, f"{type(exc).__name__}: {exc}")
    if resp.status == 304:
        return Result(UNCHANGED, url, "not modified", prior.sha256 if prior else None,
                      prior.content_hash if prior else None, prior.etag if prior else None,
                      prior.last_modified if prior else None)
    final_host = (urlparse(resp.final_url).hostname or "").lower()
    if final_host != (urlparse(url).hostname or "").lower():
        return Result(DENIED, url, f"redirect to another host ({final_host}) refused")
    if resp.status in (401, 403, 202, 429):
        return Result(NEEDS_HUMAN, url, f"HTTP {resp.status}: access challenge or refusal; do not retry or bypass")
    if resp.status != 200:
        return Result(ERROR, url, f"HTTP {resp.status}")
    if len(resp.body) > MAX_BYTES:
        return Result(ERROR, url, "response too large")
    sha = hashlib.sha256(resp.body).hexdigest()
    content = sha
    notes: list[str] = []
    if _is_html(resp):
        content = hashlib.sha256(normalize_html(resp.body).encode("utf-8")).hexdigest()
        notes.append("compared by the normalized text extract")
    h = {k.lower(): v for k, v in resp.headers.items()}
    status = NEW if prior is None or not (prior.sha256 or prior.content_hash) else (
        UNCHANGED if content == (prior.content_hash or prior.sha256) else CHANGED)
    if keep and status in (NEW, CHANGED):
        keep(sha, resp.body)
    noscript = hashlib.sha256(_SCRIPT.sub(b"", resp.body)).hexdigest() if _is_html(resp) else None
    return Result(status, url, "", sha, content, h.get("etag"), h.get("last-modified"), len(resp.body), notes, noscript)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def urllib_transport(url: str, headers: dict[str, str]) -> Response:
    """Default transport. A redirect is followed once, by hand, so that `fetch` can check the host."""
    opener = urllib.request.build_opener(_NoRedirect)
    target = url
    for _ in range(3):
        req = urllib.request.Request(target, headers=headers)
        try:
            with opener.open(req, timeout=30) as r:
                return Response(r.status, dict(r.headers), r.read(MAX_BYTES + 1), target)
        except urllib.error.HTTPError as e:
            loc = e.headers.get("Location") if e.headers else None
            if e.code in (301, 302, 303, 307, 308) and loc:
                nxt = urljoin(target, loc)
                if urlparse(nxt).hostname != urlparse(url).hostname:
                    return Response(e.code, dict(e.headers), b"", nxt)
                target = nxt
                continue
            return Response(e.code, dict(e.headers or {}), b"", target)
    return Response(310, {}, b"", target)
