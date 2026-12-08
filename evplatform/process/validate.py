"""Validation of a company process version against the knowledge model (plan F6-04; the reference processes are checked
by `tools/ev_process_check.py`). Every check is pass, fail or unknown with evidence; missing information is `unknown`,
never proof of an error, and nothing is approved here.

Checks on the graph of `definition.parse` (steps with messages, transitions with START and END):
- messages_exist             every message id of a step is a message of the base (fail otherwise);
- one_version_per_path       no path from start to end uses two versions of OCPP or of OCPI (fail); versions on
                             separate branches are allowed and listed;
- requests_have_responses    an OCPP request whose response (`...Response`, in 1.6 `...Conf`) the process never names
                             (unknown: a diagram often leaves the response implicit);
- messages_with_available_sources  messages that depend on documents not available here (unknown);
- steps_have_messages        steps without messages cannot be checked against a standard (unknown); a Mermaid
                             definition carries no messages, so all its steps are here;
- structure                  steps not reachable from the start, and steps from which no end is reachable (fail).
The direction of a step is not checked: a company definition does not state it.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from evplatform.process import compare as cmp
from evplatform.process import definition as pdef

ROOT = Path(__file__).resolve().parent.parent.parent
FAMILIES = ("ocpp-", "ocpi-")
NOTE = ("Deterministic checks of a company process definition against the knowledge model. Nothing is approved by this "
        "check; a reviewer decides (F6-01).")


def validate_graph(graph: dict, model: dict) -> dict:
    messages = model["messages"]
    steps, trans = graph["steps"], [tuple(t) for t in graph["transitions"]]
    checks: list[dict] = []

    def add(check: str, result: str, evidence: list, note: str = "") -> None:
        checks.append({"check": check, "result": result, "evidence": evidence, **({"note": note} if note else {})})

    used = {sid: list(s.get("messages") or []) for sid, s in steps.items()}
    missing = [{"step": sid, "message": m} for sid, ms in sorted(used.items()) for m in ms if m not in messages]
    known = {sid: [m for m in ms if m in messages] for sid, ms in used.items()}
    add("messages_exist", "fail" if missing else "pass", missing)

    reach = cmp._reach(trans)
    version_of = {sid: {m.split("/")[0] for m in ms} for sid, ms in known.items()}
    mixed, branches = [], []
    for fam in FAMILIES:
        holders = sorted((sid, v) for sid, vs in version_of.items() for v in vs if v.startswith(fam))
        for i, (a, va) in enumerate(holders):
            for b, vb in holders[i + 1:]:
                if va == vb:
                    continue
                if a == b or b in reach.get(a, set()) or a in reach.get(b, set()):
                    mixed.append({"steps": [a, b], "protocols": sorted({va, vb})})
                else:
                    branches.append({"steps": [a, b], "protocols": sorted({va, vb})})
    add("one_version_per_path", "fail" if mixed else "pass", mixed,
        "Versions of OCPP (1.6, 2.0.1, 2.1) and of OCPI are not compatible with each other; one path must use one."
        + (f" Separate branches use different versions: {branches[:10]}" if branches and not mixed else ""))

    named = {m for ms in known.values() for m in ms}
    no_resp = []
    for sid, ms in sorted(known.items()):
        for m in ms:
            resp = next((m + sfx for sfx in ("Response", "Conf") if m + sfx in messages), None)   # 1.6 names it ...Conf
            if m.startswith("ocpp-") and messages[m].get("role") == "request" and resp and resp not in named:
                no_resp.append({"step": sid, "request": m, "response": resp})
    add("requests_have_responses", "unknown" if no_resp else "pass", no_resp,
        "These requests have no step that names their response; check that the process handles the response "
        "(including a rejection)." if no_resp else "")

    unav = [{"step": sid, "message": m, "documents": messages[m]["unavailable"]}
            for sid, ms in sorted(known.items()) for m in ms if messages[m].get("unavailable")]
    add("messages_with_available_sources", "unknown" if unav else "pass", unav,
        "These messages depend on documents that are not available in this base; the steps that use them are neither "
        "compliant nor non-compliant." if unav else "")

    bare = sorted(sid for sid, ms in used.items() if not ms)
    add("steps_have_messages", "unknown" if bare else "pass", [{"step": s} for s in bare],
        ("These steps name no message, so they cannot be checked against a standard."
         + (" A Mermaid definition carries no messages; import the process as YAML to check them."
            if graph.get("format") == "mermaid" else "")) if bare else "")

    from_start = reach.get(pdef.START, set())
    unreachable = sorted(s for s in steps if s not in from_start)
    dead = sorted(s for s in steps if pdef.END not in reach.get(s, set()))
    add("structure", "fail" if unreachable or dead else "pass",
        [{"unreachable_step": s} for s in unreachable] + [{"step_without_end": s} for s in dead])

    summary = {k: sum(1 for c in checks if c["result"] == k) for k in ("pass", "fail", "unknown")}
    return {"summary": summary, "checks": checks, "note": NOTE}


def validate_version(conn: Any, key: str, version: int | None = None, root: Path = ROOT) -> dict:
    """The checks for a stored version of a company process (the newest when `version` is None)."""
    row = conn.execute(
        "SELECT v.id, v.version, v.status, v.definition FROM process.process_versions v JOIN process.processes p "
        "ON p.id = v.process_id WHERE p.stable_key = %s AND p.scope = 'company' AND (%s::int IS NULL OR v.version = %s) "
        "ORDER BY v.version DESC LIMIT 1", (key, version, version)).fetchone()
    if row is None:
        return {"error": f"no company process {key!r}" + (f" version {version}" if version else ""), "code": "NOT_FOUND"}
    vid, ver, status, definition = row
    if str(root / "tools") not in sys.path:
        sys.path.insert(0, str(root / "tools"))
    import ev_kb_model
    graph = {**definition, "transitions": [tuple(t) for t in definition["transitions"]]}
    out = validate_graph(graph, ev_kb_model.load_model(root))
    return {"process": key, "scope": "company", "version": ver, "version_id": str(vid), "version_status": status,
            "format": definition.get("_meta", {}).get("format"), **out}
