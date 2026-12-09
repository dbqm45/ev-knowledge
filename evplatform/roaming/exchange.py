"""Rules over a recorded OCPI 2.3.0 or 2.2.1 exchange (F7-11): HTTP requests and responses between two platforms.

Each record is {"method", "url", "request"?: body, "status"?: HTTP status, "response"?: body, "headers"?: request
headers}. The endpoints of the version details of both parties ([OCPI230 §6.2.2]) map a URL to a module and an
interface role. Sections checked in the text of OCPI 2.3.0 on 2026-12-09:

- `ocpi_method`: a method the method table of the interface gives as "n/a", e.g. DELETE on the Tokens Receiver
  [OCPI230 §12.2.1]. The Charging Profiles Sender table lists PUT twice, once with a description and once as n/a,
  while [OCPI230 §14.4.2.4] defines the PUT Method: PUT is taken as allowed. The Payments tables list only the
  methods that exist [OCPI230 §16.5.1] [OCPI230 §16.5.2]; there the rule is not applied.
- `ocpi_content_type`: Content-Type SHALL be application/json for a request with a body (POST, PUT, PATCH)
  [OCPI230 §4.1.4]; only when the record has headers.
- `ocpi_envelope`: every response carries status_code (int, four digits) and timestamp (DateTime), both
  cardinality 1 [OCPI230 §4.1.7].
- `ocpi_status_code`: a code neither listed nor in a reserved custom range [OCPI230 §5.1] to [OCPI230 §5.4];
  a custom range code (19xx, 29xx, 39xx, 49xx) from a standard module, which SHALL NOT use them [OCPI230 §5].
- `ocpi_http_status`: an HTTP error together with a success status_code (1xxx), or an HTTP error for a request that
  reached the OCPI layer (status_code 2xxx or 3xxx); a request that addresses an existing resource MUST NOT get an
  HTTP error [OCPI230 §5]. The trace does not show whether the resource exists, so confidence 0.5; GET with 404
  [OCPI230 §5] and the 405 answers of the credentials module [OCPI230 §7.2.2] are not reported.
- `ocpi_patch_last_updated`: a PATCH without last_updated [OCPI230 §8.2.2.3] [OCPI230 §9.2.2.3] [OCPI230 §12.2.1.3].
- OCPI 2.2.1: the same method tables, PATCH sections, envelope, status code list and section numbers, checked in
  the text of OCPI 2.2.1 on 2026-12-09 ([OCPI221 §4.1.4] [OCPI221 §4.1.7] [OCPI221 §5] [OCPI221 §12.2.1.3]); the
  findings then carry OCPI221 tags.
- `ocpi_required`: a required field of the message missing from a pushed object or command, and from the data of a
  successful command, authorization or credentials response; the fields are those of knowledge/messages/ocpi-2.3.0
  (2.2.1: knowledge/messages/ocpi-2.2.1).
"""
from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from evplatform.audit import rules

VERSIONS = {"2.3.0": "OCPI230", "2.2.1": "OCPI221"}     # version -> registry id of its text
NA = {  # (module, interface role) -> (section, methods given as n/a in its method table)
    ("locations", "SENDER"): ("8.2.1", {"POST", "PUT", "PATCH", "DELETE"}),
    ("locations", "RECEIVER"): ("8.2.2", {"POST", "DELETE"}),
    ("sessions", "SENDER"): ("9.2.1", {"POST", "PATCH", "DELETE"}),
    ("sessions", "RECEIVER"): ("9.2.2", {"POST", "DELETE"}),
    ("cdrs", "SENDER"): ("10.2.1", {"POST", "PUT", "PATCH", "DELETE"}),
    ("cdrs", "RECEIVER"): ("10.2.2", {"PUT", "PATCH", "DELETE"}),
    ("tariffs", "SENDER"): ("11.2.1", {"POST", "PUT", "PATCH", "DELETE"}),
    ("tariffs", "RECEIVER"): ("11.2.2", {"POST", "PATCH"}),
    ("tokens", "RECEIVER"): ("12.2.1", {"POST", "DELETE"}),
    ("tokens", "SENDER"): ("12.2.2", {"PUT", "PATCH", "DELETE"}),
    ("commands", "RECEIVER"): ("13.2.1", {"GET", "PUT", "PATCH", "DELETE"}),
    ("commands", "SENDER"): ("13.2.2", {"GET", "PUT", "PATCH", "DELETE"}),
    ("chargingprofiles", "RECEIVER"): ("14.4.1", {"POST", "PATCH"}),
    ("chargingprofiles", "SENDER"): ("14.4.2", {"GET", "PATCH", "DELETE"}),
    ("hubclientinfo", "RECEIVER"): ("15.3.1", {"POST", "PATCH", "DELETE"}),
    ("hubclientinfo", "SENDER"): ("15.3.2", {"POST", "PUT", "PATCH", "DELETE"}),
}
PATCH_SECTIONS = {"locations": "8.2.2.3", "sessions": "9.2.2.3", "tokens": "12.2.1.3"}
COMMANDS = {"START_SESSION": "StartSession", "STOP_SESSION": "StopSession", "RESERVE_NOW": "ReserveNow",
            "CANCEL_RESERVATION": "CancelReservation", "UNLOCK_CONNECTOR": "UnlockConnector"}
# (module, role, method, path segments after the endpoint URL or None for any) -> (request message, response message)
OBJECTS = {("tokens", "RECEIVER", "PUT", 3): ("PutToken", None), ("sessions", "RECEIVER", "PUT", 3): ("PutSession", None),
           ("tariffs", "RECEIVER", "PUT", 3): ("PutTariff", None), ("cdrs", "RECEIVER", "POST", 0): ("PostCdr", None),
           ("tokens", "SENDER", "POST", 2): (None, "AuthorizationInfo")}
CREDENTIALS = {"POST": "PostCredentials", "PUT": "PutCredentials"}
STANDARD_CODES = {1000, 2000, 2001, 2002, 2003, 2004, 3000, 3001, 3002, 3003, 4000, 4001, 4002, 4003}
CUSTOM_RANGES = (1900, 2900, 3900, 4900)          # each range is the hundred from this value
BODY_METHODS = ("POST", "PUT", "PATCH")


def _tag(section: str, doc: str = "OCPI230") -> str:
    return f"[{doc} §{section}]"


def _endpoints(endpoints: Any) -> list[tuple[str, str, str]]:
    """(url without trailing slash, module, role), longest URL first."""
    out = []
    for ep in endpoints or [] if isinstance(endpoints, list) else []:
        if isinstance(ep, dict) and all(isinstance(ep.get(k), str) and ep.get(k) for k in ("identifier", "url")):
            out.append((ep["url"].rstrip("/"), ep["identifier"], ep.get("role") if isinstance(ep.get("role"), str) else ""))
    return sorted(out, key=lambda e: -len(e[0]))


def _route(url: str, endpoints: list[tuple[str, str, str]]) -> tuple[str, str, list[str]] | None:
    base = url.split("?", 1)[0].rstrip("/")
    for prefix, module, role in endpoints:
        if base == prefix or base.startswith(prefix + "/"):
            rest = [s for s in base[len(prefix):].split("/") if s]
            return module, role, rest
    return None


def audit_exchange(records: list, endpoints: list | None = None, root=rules.ROOT, model: dict | None = None,
                   version: str = "2.3.0") -> dict:
    """Findings for a recorded OCPI exchange of `version` (2.3.0 or 2.2.1); writes nothing."""
    if version not in VERSIONS:
        return {"error": f"OCPI version must be one of {', '.join(VERSIONS)}"}
    doc, protocol = VERSIONS[version], f"ocpi-{version}"
    _tag = lambda section: f"[{doc} §{section}]"     # noqa: E731
    if not isinstance(records, list):
        return {"error": "the exchange must be a list of records"}
    if len(records) > rules.MAX_FRAMES:
        return {"error": f"at most {rules.MAX_FRAMES} records"}
    messages = {k.split("/", 1)[1]: v for k, v in (model or rules._model(root))["messages"].items()
                if k.startswith(protocol + "/")}
    eps = _endpoints(endpoints)
    findings: list[dict] = []
    response_urls: dict[str, int] = {}
    routed = unrouted = 0

    def add(rule, i, path, what, tag, confidence=0.9):
        findings.append({"rule": rule, "record": i, "path": path, "what": what, "source": tag,
                         "confidence": confidence, "classification": "potential_issue"})

    def required(i, name, body, where):
        m = messages.get(name) or {}
        if not isinstance(body, dict):
            add("ocpi_required", i, where, f"is not a {name} object", _first_tag(m, doc))
            return
        missing = [f["name"] for f in m.get("fields") or [] if f.get("required") and f.get("name") not in body]
        if missing:
            add("ocpi_required", i, where, f"{name} lacks required field(s) {', '.join(missing)}", _first_tag(m, doc))

    for i, r in enumerate(records):
        if not isinstance(r, dict) or not isinstance(r.get("method"), str) or not isinstance(r.get("url"), str):
            add("ocpi_record", i, "", "is not a record with method and url", _tag("4.1.4"), 0.5)
            continue
        method, url = r["method"].upper(), r["url"]
        status, resp, req = r.get("status"), r.get("response"), r.get("request")
        headers = {str(k).lower(): v for k, v in (r.get("headers") or {}).items()} if isinstance(r.get("headers"), dict) else None
        route = _route(url, eps)
        module = route[0] if route else None
        if route:
            routed += 1
        elif url.split("?", 1)[0].rstrip("/") in response_urls and method == "POST":
            module = "commands-result"
        else:
            unrouted += 1
        standard = module in {m for m, _ in NA} | {"credentials", "commands-result"}

        if method in BODY_METHODS and req is not None and headers is not None:
            ctype = str(headers.get("content-type", ""))
            if not ctype.lower().startswith("application/json"):
                add("ocpi_content_type", i, "headers.Content-Type", f"is {ctype or 'absent'!r} for a {method} with "
                    "a body; it SHALL be application/json", _tag("4.1.4"))

        code = None
        if resp is not None:
            if not isinstance(resp, dict):
                add("ocpi_envelope", i, "response", "is not the OCPI response object", _tag("4.1.7"))
            else:
                code = resp.get("status_code")
                if not (isinstance(code, int) and not isinstance(code, bool) and 1000 <= code <= 9999):
                    add("ocpi_envelope", i, "response.status_code", "is missing or not a four-digit int",
                        _tag("4.1.7"))
                    code = None
                if not (isinstance(resp.get("timestamp"), str) and rules._is_datetime(resp["timestamp"])):
                    add("ocpi_envelope", i, "response.timestamp", "is missing or not a DateTime", _tag("4.1.7"))
        if code is not None:
            custom = any(lo <= code < lo + 100 for lo in CUSTOM_RANGES)
            if not custom and code not in STANDARD_CODES:
                add("ocpi_status_code", i, "response.status_code", f"{code} is not an OCPI status code",
                    _tag("5"), 0.7)
            elif custom and standard:
                add("ocpi_status_code", i, "response.status_code", f"{code} is a custom range code from the standard "
                    f"module {module}, which SHALL NOT use them", _tag("5"), 0.7)
        if isinstance(status, int) and status >= 400 and code is not None:
            exempt = (status == 404 and method == "GET") or (status == 405 and module == "credentials")
            if code < 2000:
                add("ocpi_http_status", i, "status", f"is HTTP {status} with the success status_code {code}",
                    _tag("5"), 0.7)
            elif code < 4000 and not exempt:
                add("ocpi_http_status", i, "status", f"is HTTP {status} for a request that reached the OCPI layer "
                    f"(status_code {code}); an existing resource MUST NOT get an HTTP error", _tag("5"), 0.5)

        if not route and module != "commands-result":
            continue
        ok = code is not None and code < 2000 and not (isinstance(status, int) and status >= 400)
        if module == "commands-result":
            required(i, "CommandResult", req, "request")
            continue
        _, role, rest = route
        na = NA.get((module, role))
        if na and method in na[1]:
            add("ocpi_method", i, "method", f"{method} on the {module} {role} interface is n/a in its method table",
                _tag(na[0]))
            continue
        if method == "PATCH" and module in PATCH_SECTIONS and isinstance(req, dict) and "last_updated" not in req:
            add("ocpi_patch_last_updated", i, "request.last_updated", "is missing; any PATCH SHALL contain it",
                _tag(PATCH_SECTIONS[module]))
        if module == "credentials" and method in CREDENTIALS:
            required(i, CREDENTIALS[method], req, "request")
            if ok:
                required(i, "PostCredentials", resp.get("data"), "response.data")   # the server's Credentials object
            continue
        if module == "commands" and role == "RECEIVER" and method == "POST" and rest:
            name = COMMANDS.get(rest[-1])
            if name:
                required(i, name, req, "request")
                if isinstance(req, dict) and isinstance(req.get("response_url"), str):
                    response_urls[req["response_url"].split("?", 1)[0].rstrip("/")] = i
                if ok:
                    required(i, "CommandResponse", resp.get("data"), "response.data")
            continue
        for (m, rl, meth, n), (req_msg, resp_msg) in OBJECTS.items():
            if (m, rl, meth) == (module, role, method) and len(rest) == n:
                if req_msg:
                    required(i, req_msg, req, "request")
                if resp_msg and ok:
                    required(i, resp_msg, resp.get("data"), "response.data")
    counts: dict[str, int] = {}
    for f in findings:
        counts[f["rule"]] = counts.get(f["rule"], 0) + 1
    return {"protocol": protocol, "records": len(records), "routed": routed, "unrouted": unrouted,
            "findings": findings, "by_rule": counts,
            "assumptions": ["A URL is mapped to a module and role by the endpoints given (longest URL prefix); a "
                            "record no endpoint covers is only checked for the envelope and status codes, except a "
                            "POST to the response_url of an earlier command, read as a CommandResult.",
                            "Required fields are checked at the top level of pushed objects only (PUT of a whole "
                            "Token, Session or Tariff, POST of a CDR), commands and their responses.",
                            "Findings start as potential_issue; a reviewer decides."]}


def _first_tag(message: dict, doc: str = "OCPI230") -> str | None:
    return next((t for t in message.get("sources") or [] if str(t).startswith(f"[{doc} ")), None)
