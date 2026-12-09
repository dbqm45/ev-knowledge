"""OCPI roaming partner profiles in the database (plan F7-11; migration 0018, `architecture.roaming_partner_*`).

    import_profile(conn, key, name, version, versions, details, roles, custom_agreed, actor)   one check, stored
    profile(conn, key)                                                                          the newest profile
    partners(conn)                                                                              all partners

A profile is the result of `evplatform.roaming.ocpi.check_partner` over the partner's Versions list and version details
answers, with the input as given. Rules:
- profiles are never overwritten; an input with the same SHA-256 as the newest profile of the partner is UNCHANGED;
- the input must not hold credentials: a key named like a token, password, secret or authorization, or a URL query
  parameter named so, is refused (the Credentials object of OCPI carries the token; it does not belong here);
- `profile` compares the newest profile with the one before: endpoints added and removed, findings new and gone;
- findings start as potential issues; nothing here decides about a partner.

    python -m evplatform.roaming.partners import FILE.json --key KEY --name NAME --version 2.3.0 --actor WHO
        [--role CPO] [--custom-agreed ID]
    python -m evplatform.roaming.partners show KEY
FILE.json holds {"versions": [...], "details": {...}} as the partner's endpoints answered (the `data` of the envelope).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import uuid
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from evplatform.roaming import ocpi

SECRET_NAME = re.compile(r"token|password|passwd|secret|authorization|api[_-]?key", re.I)
KEY_FORMAT = re.compile(r"^[a-z0-9][a-z0-9._-]*$")


class PartnerError(ValueError):
    pass


def _secrets(node: Any, path: str = "") -> list[str]:
    """Paths of keys or URL query parameters that look like credentials."""
    out: list[str] = []
    if isinstance(node, dict):
        for k, v in node.items():
            p = f"{path}.{k}" if path else str(k)
            if SECRET_NAME.search(str(k)):
                out.append(p)
            out += _secrets(v, p)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            out += _secrets(v, f"{path}.{i}")
    elif isinstance(node, str) and node.startswith(("http://", "https://")):
        for name, _ in parse_qsl(urlsplit(node).query, keep_blank_values=True):
            if SECRET_NAME.search(name):
                out.append(f"{path}?{name}")
    return out


def _digest(version: str, versions: Any, details: Any, roles: list[str], custom: list[str]) -> str:
    text = json.dumps({"version": version, "versions": versions, "details": details, "roles": roles,
                       "custom_agreed": custom}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def import_profile(conn: Any, key: str, name: str, version: str, versions: Any = None, details: Any = None,
                   roles: list[str] | None = None, custom_agreed: list[str] | None = None, actor: str = "") -> dict:
    if not actor or not actor.strip():
        raise PartnerError("an import needs the person who makes it (actor)")
    if not KEY_FORMAT.match(key or ""):
        raise PartnerError("the partner key is lower case letters, digits, '.', '_' or '-'")
    if version not in ocpi.VERSIONS:
        raise PartnerError(f"unknown OCPI version {version!r}; known: {', '.join(ocpi.VERSIONS)}")
    if versions is None and details is None:
        raise PartnerError("give the Versions list, the version details or both")
    leaked = _secrets({"versions": versions, "details": details})
    if leaked:
        raise PartnerError("the input looks like it holds credentials, which are never stored: " + ", ".join(leaked[:5]))
    roles = sorted({r.strip().upper() for r in roles or [] if r and r.strip()})
    custom = sorted({c.strip() for c in custom_agreed or [] if c and c.strip()})
    result = ocpi.check_partner(version, versions, details, roles, custom)
    digest = _digest(version, versions, details, roles, custom)
    with conn.transaction():
        row = conn.execute("SELECT id FROM architecture.roaming_partners WHERE stable_key = %s", (key,)).fetchone()
        if row is None:
            pid = str(uuid.uuid4())
            conn.execute("INSERT INTO architecture.roaming_partners (id, stable_key, name, created_by) VALUES (%s, %s, %s, %s)",
                         (pid, key, name or key, actor.strip()))
        else:
            pid = str(row[0])
        last = conn.execute("SELECT id, input_sha256 FROM architecture.roaming_partner_profiles WHERE partner_id = %s "
                            "ORDER BY imported_at DESC, id LIMIT 1", (pid,)).fetchone()
        if last and last[1] == digest:
            return {"status": "UNCHANGED", "profile_id": str(last[0]), "findings": len(result["findings"])}
        prof = str(uuid.uuid4())
        conn.execute("INSERT INTO architecture.roaming_partner_profiles (id, partner_id, ocpi_version, roles, custom_agreed, "
                     "versions, details, result, input_sha256, imported_by) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                     (prof, pid, version, roles, custom, json.dumps(versions) if versions is not None else None,
                      json.dumps(details) if details is not None else None, json.dumps(result), digest, actor.strip()))
    return {"status": "STORED", "profile_id": prof, "findings": len(result["findings"])}


def _signature(f: dict) -> str:
    return f"{f.get('rule')}:{f.get('path')}"


def _endpoint_set(result: dict) -> set[str]:
    return {f"{m} {r}" for m, rs in (result.get("endpoints") or {}).items() for r in rs}


def profile(conn: Any, key: str) -> dict:
    """The newest profile of a partner, its changes against the one before and the list of earlier profiles."""
    row = conn.execute("SELECT id, name, created_at FROM architecture.roaming_partners WHERE stable_key = %s",
                       (key,)).fetchone()
    if row is None:
        known = [k for (k,) in conn.execute("SELECT stable_key FROM architecture.roaming_partners ORDER BY stable_key "
                                            "LIMIT 50").fetchall()]
        return {"error": f"unknown roaming partner {key!r}", "known": known}
    pid, name, created = row
    rows = conn.execute("SELECT id, ocpi_version, roles, custom_agreed, result, imported_at, imported_by "
                        "FROM architecture.roaming_partner_profiles WHERE partner_id = %s "
                        "ORDER BY imported_at DESC, id LIMIT 20", (pid,)).fetchall()
    if not rows:
        return {"partner": key, "name": name, "profile": None, "note": "no profile has been imported"}
    pid_, version, roles, custom, result, at, by = rows[0]
    out: dict[str, Any] = {
        "partner": key, "name": name, "profile_id": str(pid_), "ocpi_version": version, "roles": list(roles),
        "custom_agreed": list(custom), "imported_at": at.isoformat(), "imported_by": by,
        "findings": result.get("findings", []), "versions_offered": result.get("versions_offered", []),
        "endpoints": result.get("endpoints", {}),
        "typical_interfaces_not_offered": [t for t in result.get("typical_interfaces", []) if t.get("offered") is False],
        "assumptions": result.get("assumptions", []),
        "history": [{"profile_id": str(i), "ocpi_version": v, "imported_at": a.isoformat(), "imported_by": b,
                     "findings": len(r.get("findings", []))} for i, v, _, _, r, a, b in rows],
    }
    if len(rows) > 1:
        prev = rows[1][4]
        now_f, old_f = {_signature(f) for f in out["findings"]}, {_signature(f) for f in prev.get("findings", [])}
        now_e, old_e = _endpoint_set(result), _endpoint_set(prev)
        out["changes"] = {"against": str(rows[1][0]), "ocpi_version": [rows[1][1], version] if rows[1][1] != version else None,
                          "endpoints_added": sorted(now_e - old_e), "endpoints_removed": sorted(old_e - now_e),
                          "findings_new": sorted(now_f - old_f), "findings_gone": sorted(old_f - now_f)}
    return out


def partners(conn: Any) -> list[dict]:
    rows = conn.execute(
        "SELECT p.stable_key, p.name, x.ocpi_version, x.imported_at, x.result "
        "FROM architecture.roaming_partners p LEFT JOIN LATERAL (SELECT ocpi_version, imported_at, result "
        "FROM architecture.roaming_partner_profiles WHERE partner_id = p.id ORDER BY imported_at DESC, id LIMIT 1) x ON true "
        "ORDER BY p.stable_key LIMIT 200").fetchall()
    return [{"partner": k, "name": n, "ocpi_version": v, "imported_at": a.isoformat() if a else None,
             "findings": len((r or {}).get("findings", [])) if r else None} for k, n, v, a, r in rows]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    imp = sub.add_parser("import", help="check a partner's answers and store the profile")
    imp.add_argument("file", help='JSON with "versions" and/or "details"')
    imp.add_argument("--key", required=True)
    imp.add_argument("--name")
    imp.add_argument("--version", required=True, choices=ocpi.VERSIONS)
    imp.add_argument("--actor", required=True)
    imp.add_argument("--role", action="append", default=[], help="market role the partner claims, e.g. CPO")
    imp.add_argument("--custom-agreed", action="append", default=[], help="custom module id agreed with the partner")
    imp.add_argument("--url", default=os.environ.get("EV_DB_URL"))
    show = sub.add_parser("show", help="the newest profile of a partner, or all partners without a key")
    show.add_argument("key", nargs="?")
    show.add_argument("--url", default=os.environ.get("EV_DB_URL"))
    a = ap.parse_args(argv)
    if not a.url:
        ap.error("give --url or set EV_DB_URL")
    import psycopg
    with psycopg.connect(a.url, autocommit=True) as conn:
        if a.cmd == "import":
            with open(a.file, encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data, dict):
                ap.error('the file must hold an object with "versions" and/or "details"')
            try:
                res = import_profile(conn, a.key, a.name or a.key, a.version, data.get("versions"), data.get("details"),
                                     a.role, a.custom_agreed, a.actor)
            except PartnerError as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 2
        else:
            res = profile(conn, a.key) if a.key else partners(conn)
        print(json.dumps(res, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
