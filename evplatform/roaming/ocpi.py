"""OCPI module matrix and partner profile check (F7-11, first step).

Every fact below was checked in the local texts of OCPI 2.2.1 (OCPI221) and OCPI 2.3.0 (OCPI230) on 2026-12-09:

- ModuleID values and "Credentials & Registration ... Required for all implementations" [OCPI221 §6.2.4]
  [OCPI230 §6.2.4]; the 2.3.0 table lists the same nine modules as 2.2.1, while chapter 16 of 2.3.0 defines the
  module "payments" (Module Identifier: payments, Data owner: PTP) [OCPI230 §16]. Resolution: the module chapter
  is the definition, and ModuleID is an OpenEnum in 2.3.0 [OCPI230 §6.2.4], so "payments" is accepted for 2.3.0 and
  the discrepancy is reported in `discrepancies`.
- Interfaces and the roles that typically implement them: the "Interfaces and endpoints" sections of each module,
  e.g. [OCPI230 §8.2.1] "Typically implemented by market roles like: CPO". The wording is "typically", so a missing
  interface is never a finding by itself.
- Endpoint: identifier (ModuleID), role (InterfaceRole), url, all cardinality 1 [OCPI221 §6.2.2] [OCPI230 §6.2.2];
  InterfaceRole is SENDER or RECEIVER [OCPI221 §6.2.3] [OCPI230 §6.2.3]; for credentials the role has no function
  [OCPI230 §6.2.2].
- Version: version and url, cardinality 1 [OCPI221 §6.1.2] [OCPI230 §6.1.2]; known versions, 2.1 and 2.2
  "DEPRECATED, do not use" [OCPI221 §6.2.5] [OCPI230 §6.2.5].
- Custom modules MAY only be sent to parties with an agreement; a prefix such as country code and party id is
  advised [OCPI221 §6.2.5.1] [OCPI230 §6.2.5.1].
"""
from __future__ import annotations

from typing import Any

VERSIONS = ("2.2.1", "2.3.0")
DOC = {"2.2.1": "OCPI221", "2.3.0": "OCPI230"}
KNOWN_VERSIONS = ("2.0", "2.1", "2.1.1", "2.2", "2.2.1", "2.3.0")          # §6.2.5 of 2.3.0 (2.2.1 lacks 2.3.0)
DEPRECATED = {"2.1": "2.1.1", "2.2": "2.2.1"}
ROLES = ("SENDER", "RECEIVER")

# module id -> (name, chapter, type, data owner or None, {interface role: (section, typical implementers)})
_COMMON = {
    "credentials": ("Credentials & Registration", "7", "Configuration", None, {}),
    "locations": ("Locations", "8", "Functional", "CPO",
                  {"SENDER": ("8.2.1", "CPO"), "RECEIVER": ("8.2.2", "eMSP and NSP")}),
    "sessions": ("Sessions", "9", "Functional", "CPO",
                 {"SENDER": ("9.2.1", "CPO"), "RECEIVER": ("9.2.2", "eMSP and SCSP")}),
    "cdrs": ("CDRs", "10", "Functional", "CPO", {"SENDER": ("10.2.1", "CPO"), "RECEIVER": ("10.2.2", "eMSP")}),
    "tariffs": ("Tariffs", "11", "Functional", "CPO",
                {"SENDER": ("11.2.1", "CPO"), "RECEIVER": ("11.2.2", "eMSP and NSP")}),
    "tokens": ("Tokens", "12", "Functional", "MSP", {"RECEIVER": ("12.2.1", "CPO"), "SENDER": ("12.2.2", "eMSP")}),
    "commands": ("Commands", "13", "Functional", None,
                 {"RECEIVER": ("13.2.1", "CPO"), "SENDER": ("13.2.2", "eMSP")}),
    "chargingprofiles": ("Charging Profiles", "14", "Functional", None,
                         {"RECEIVER": ("14.4.1", "CPO"), "SENDER": ("14.4.2", "SCSP")}),
    "hubclientinfo": ("Hub Client Info", "15", "Configuration", "Hub",
                      {"RECEIVER": ("15.3.1", "all parties connecting to a Hub"), "SENDER": ("15.3.2", "the Hub")}),
}
MODULES = {"2.2.1": dict(_COMMON),
           "2.3.0": dict(_COMMON, payments=("Payments", "16", "Functional", "PTP",
                                            {"SENDER": ("16.5.1", "PTP"), "RECEIVER": ("16.5.2", "CPO")}))}
DISCREPANCIES = {"2.3.0": [{
    "what": "the ModuleID table does not list payments, which chapter 16 defines as a module",
    "quotes": ["[OCPI230 §6.2.4] \"The following table contains the list of modules in this version of OCPI\" "
               "(nine modules, no payments)", "[OCPI230 §16] \"Module Identifier: payments\""],
    "resolution": "ModuleID is an OpenEnum in 2.3.0 and the module chapter defines the identifier: payments is "
                  "accepted as a 2.3.0 module"}]}


def _tag(version: str, section: str) -> str:
    return f"[{DOC[version]} §{section}]"


def matrix(version: str) -> dict:
    """Modules of an OCPI version with their interfaces, typical implementers and source tags."""
    if version not in MODULES:
        return {"error": f"unknown OCPI version {version!r}; known: {', '.join(VERSIONS)}"}
    rows = []
    for mid, (name, chapter, kind, owner, interfaces) in MODULES[version].items():
        rows.append({"module": mid, "name": name, "type": kind, "data_owner": owner,
                     "required": mid == "credentials", "source": _tag(version, chapter),
                     "interfaces": [{"role": role, "typically_implemented_by": who, "source": _tag(version, sec)}
                                    for role, (sec, who) in sorted(interfaces.items())]})
    return {"version": version, "modules": rows, "module_list_source": _tag(version, "6.2.4"),
            "discrepancies": DISCREPANCIES.get(version, []),
            "note": "\"Typically implemented by\" is the wording of the source: a party may implement other interfaces."}


def compare_matrix(old: str = "2.2.1", new: str = "2.3.0") -> dict:
    """Modules and interfaces added or removed between two OCPI versions."""
    if old not in MODULES or new not in MODULES:
        return {"error": f"known OCPI versions: {', '.join(VERSIONS)}"}
    a, b = MODULES[old], MODULES[new]
    changed = [m for m in set(a) & set(b) if set(a[m][4]) != set(b[m][4]) or a[m][3] != b[m][3]]
    return {"old": old, "new": new, "added": sorted(set(b) - set(a)), "removed": sorted(set(a) - set(b)),
            "changed": sorted(changed)}


def _implements(market_role: str, who: str) -> bool:
    """True when `market_role` is among the typical implementers `who` as the source words them."""
    role = market_role.strip().lower()
    if who == "the Hub":
        return role == "hub"
    if who == "all parties connecting to a Hub":
        return role != "hub"
    return role in {w.strip().lower() for w in who.split(" and ")}


def _finding(out: list, rule: str, path: str, what: str, tag: str, confidence: float = 0.9) -> None:
    out.append({"rule": rule, "path": path, "what": what, "source": tag, "confidence": confidence,
                "classification": "potential_issue"})


def check_partner(version: str, versions: Any = None, details: Any = None, roles: list[str] | None = None,
                  custom_agreed: list[str] | None = None) -> dict:
    """Check the answers of a partner's Versions endpoint (`versions`, the list of Version objects) and Version
    details endpoint (`details`, the object with version and endpoints) against OCPI `version`. `roles` are the
    market roles the partner says it has (e.g. ["CPO"]); they only add an informational list of the interfaces
    such a role typically implements. `custom_agreed` lists custom module ids agreed with the partner."""
    if version not in MODULES:
        return {"error": f"unknown OCPI version {version!r}; known: {', '.join(VERSIONS)}"}
    mods, findings = MODULES[version], []
    agreed = set(custom_agreed or [])
    tag = lambda s: _tag(version, s)
    offered: list[str] = []
    if versions is not None:
        if not isinstance(versions, list) or not versions:
            _finding(findings, "versions_list", "versions", "is not a non-empty list of Version objects", tag("6.1.1"))
        else:
            for i, v in enumerate(versions):
                if not isinstance(v, dict):
                    _finding(findings, "versions_list", f"versions.{i}", "is not a Version object", tag("6.1.2"))
                    continue
                for key in ("version", "url"):
                    if not isinstance(v.get(key), str) or not v.get(key):
                        _finding(findings, "version_field", f"versions.{i}.{key}", "is missing (cardinality 1)",
                                 tag("6.1.2"))
                num = v.get("version")
                if isinstance(num, str):
                    offered.append(num)
                    if num in DEPRECATED:
                        _finding(findings, "version_deprecated", f"versions.{i}.version", f"offers {num}, which the "
                                 f"source marks DEPRECATED (use {DEPRECATED[num]})", _tag("2.3.0", "6.2.5"))
                    elif num not in KNOWN_VERSIONS:
                        _finding(findings, "version_unknown", f"versions.{i}.version", f"offers {num!r}, not a "
                                 "known VersionNumber", _tag("2.3.0", "6.2.5"), 0.5)
            if version not in offered:
                _finding(findings, "version_missing", "versions", f"does not offer {version}", tag("6.1"), 0.7)
    present: dict[str, set] = {}
    if details is not None:
        if not isinstance(details, dict):
            _finding(findings, "details", "details", "is not a version details object", tag("6.2.1"))
        else:
            if details.get("version") != version:
                _finding(findings, "details_version", "details.version", f"is {details.get('version')!r}, not "
                         f"{version}", tag("6.2.1"))
            eps = details.get("endpoints")
            if not isinstance(eps, list) or not eps:
                _finding(findings, "details", "details.endpoints", "is not a non-empty list of Endpoint objects",
                         tag("6.2.1"))
                eps = []
            seen: set[tuple] = set()
            for i, ep in enumerate(eps):
                path = f"details.endpoints.{i}"
                if not isinstance(ep, dict):
                    _finding(findings, "endpoint_field", path, "is not an Endpoint object", tag("6.2.2"))
                    continue
                for key in ("identifier", "role", "url"):
                    if not isinstance(ep.get(key), str) or not ep.get(key):
                        _finding(findings, "endpoint_field", f"{path}.{key}", "is missing (cardinality 1)",
                                 tag("6.2.2"))
                mid, role = ep.get("identifier"), ep.get("role")
                if isinstance(role, str) and role and role not in ROLES:
                    _finding(findings, "endpoint_role", f"{path}.role", f"is {role!r}, not SENDER or RECEIVER",
                             tag("6.2.3"))
                if not isinstance(mid, str) or not mid:
                    continue
                if (mid, role) in seen:
                    _finding(findings, "endpoint_duplicate", path, f"repeats {mid} with role {role}", tag("6.2"), 0.5)
                seen.add((mid, role))
                present.setdefault(mid, set()).add(role)
                if mid in mods:
                    continue
                if mid in agreed:
                    continue
                other = [v for v in VERSIONS if v != version and mid in MODULES[v]]
                what = (f"{mid!r} is a module of OCPI {', '.join(other)}, not of {version}" if other else
                        f"{mid!r} is not a module of OCPI {version}")
                _finding(findings, "endpoint_module", f"{path}.identifier", what + "; a custom module may only be "
                         "sent to a party with an agreement" + ("" if "-" in mid else ", and a prefix is advised"),
                         tag("6.2.5.1"), 0.7)
            if "credentials" not in present:
                _finding(findings, "credentials_missing", "details.endpoints", "has no credentials endpoint, which "
                         "is required for all implementations", tag("6.2.4"))
    expected = []
    for r in roles or []:
        for mid, (_, _, _, _, ifaces) in mods.items():
            for role, (sec, who) in ifaces.items():
                if _implements(r, who):
                    expected.append({"module": mid, "role": role, "market_role": r,
                                     "offered": role in present.get(mid, set()) if details is not None else None,
                                     "source": tag(sec)})
    return {"version": version, "findings": findings, "versions_offered": offered,
            "endpoints": {m: sorted(r for r in rs if isinstance(r, str)) for m, rs in sorted(present.items())},
            "typical_interfaces": expected,
            "assumptions": ["A missing interface that a role \"typically\" implements is listed, not reported: the "
                            "source does not require it.", "Findings start as potential_issue; a reviewer decides."]}
