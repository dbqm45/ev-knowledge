#!/usr/bin/env python3
"""Checks of a reference process against the knowledge model (docs/specs/03-mcp-and-agent.md, section 5.1).

Two read-only functions shared by the CLI (`ev_kb.py process-coverage`, `process-validate`) and the MCP tools
`ev_process_coverage` and `ev_process_validate`. They read only files in `knowledge/` and decide deterministically:
no model is involved and nothing is approved.

Coverage is a statement about **shared source tags**: a requirement is covered by a process when a step of the process
cites the same locator of the same document, partially covered when a step cites only a parent section or use case,
and missing when no step does. It says how well the reference process documents the requirement, not whether an
implementation satisfies it.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import ev_kb  # noqa: E402
import ev_kb_model  # noqa: E402

ROOT = ev_kb.ROOT
VERSION_FAMILIES = ("ocpp-", "ocpi-")


def _tags(items: Any) -> list[tuple[str, str]]:
    """(document id, locator) for each source tag in a list of strings such as "[201-P2 B11.FR.06]"."""
    out = []
    for raw in items or []:
        if not isinstance(raw, str):
            continue
        tag = raw.strip().strip("`").strip("[]")
        doc, rest = ev_kb.split_tag(tag)
        if doc and rest:
            out.append((doc, rest.strip()))
    return out


def _relation(step_tag: tuple[str, str], req_tag: tuple[str, str]) -> str | None:
    """`covered` when the locators are equal, `partial` when the step cites an ancestor (section or use case)."""
    if step_tag[0] != req_tag[0]:
        return None
    s, r = step_tag[1], req_tag[1]
    if s == r:
        return "covered"
    if r.startswith(s + "."):
        return "partial"
    return None


def _steps_of(process: dict, variant: str | None) -> tuple[list[dict], str | None]:
    steps = process.get("steps") or []
    if not variant:
        return steps, None
    v = next((x for x in process.get("variants") or [] if x.get("id") == variant), None)
    if v is None:
        return [], f"unknown variant {variant!r}"
    order = {sid: i for i, sid in enumerate(v.get("sequence") or [])}
    return sorted((s for s in steps if s.get("id") in order), key=lambda s: order[s["id"]]), None


def cmd_process_coverage(process: str, variant: str | None = None, topics: list[str] | None = None,
                         requirement_ids: list[str] | None = None, root: Path = ROOT) -> dict:
    model = ev_kb_model.load_model(root)
    p = model["processes"].get(process)
    if p is None:
        return {"error": f"unknown process {process!r}", "known": sorted(model["processes"])}
    steps, err = _steps_of(p, variant)
    if err:
        return {"error": err, "variants": [v.get("id") for v in p.get("variants") or []]}

    step_tags = [(s.get("id"), t) for s in steps for t in _tags(s.get("sources"))]
    all_reqs = []
    for topic, data in model["requirements"].items():
        for r in data.get("requirements") or []:
            all_reqs.append((topic, r))

    explicit = bool(topics or requirement_ids)
    unknown_topics = [t for t in topics or [] if t not in model["requirements"]]
    if unknown_topics:
        return {"error": f"unknown topic {unknown_topics[0]!r}", "known": sorted(model["requirements"])}
    rows = []
    for topic, r in all_reqs:
        if explicit and not ((topics and topic in topics) or (requirement_ids and r.get("id") in requirement_ids)):
            continue
        rtags = _tags(r.get("sources"))
        best = None
        by_step: dict[str, str] = {}
        for sid, st in step_tags:
            for rt in rtags:
                rel = _relation(st, rt)
                if rel:
                    if by_step.get(sid) != "covered":
                        by_step[sid] = rel
                    if rel == "covered" or best is None:
                        best = rel
        if not rtags:
            status = "unknown"
        else:
            status = best or "missing"
        if not explicit and status in ("missing", "unknown"):
            continue                       # default scope: requirements that the process cites at least by section
        rows.append({"requirement": r.get("id"), "topic": topic, "kind": r.get("kind"), "status": status,
                     "steps_citing_it": sorted(s for s, rel in by_step.items() if rel == "covered"),
                     "steps_citing_its_section": sorted(s for s, rel in by_step.items() if rel == "partial"), "text": r.get("text"), "tags": [f"[{d} {loc}]" for d, loc in rtags]})
    counts = {k: sum(1 for x in rows if x["status"] == k) for k in ("covered", "partial", "missing", "unknown")}
    must_not_covered = [x["requirement"] for x in rows if x["kind"] == "must" and x["status"] != "covered"]
    unavailable_steps = [{"step": s.get("id"), "documents": s.get("unavailable")} for s in steps if s.get("unavailable")]
    result: dict[str, Any] = {
        "process": process, "variant": variant, "basis": "shared source tags (see tool description)",
        "scope": ("requirements of the given topics and ids" if explicit
                  else "requirements whose source is cited by a step, at least at section or use case level"),
        "counts": counts, "must_not_fully_covered": must_not_covered, "matrix": rows,
    }
    if unavailable_steps:
        result["steps_depending_on_unavailable_documents"] = unavailable_steps
        result["limits"] = ("The steps listed depend on documents that are not available in this base; their "
                            "requirements cannot be listed. Say so in the answer.")
    return result


def _message_ids(step: dict) -> list[str]:
    return [m for m in step.get("messages") or [] if isinstance(m, str)]


def cmd_process_validate(process: str, root: Path = ROOT) -> dict:
    model = ev_kb_model.load_model(root)
    p = model["processes"].get(process)
    if p is None:
        return {"error": f"unknown process {process!r}", "known": sorted(model["processes"])}
    messages = model["messages"]
    checks: list[dict] = []

    def add(check: str, result: str, evidence: list, note: str = "") -> None:
        checks.append({"check": check, "result": result, "evidence": evidence, **({"note": note} if note else {})})

    # 1. every message of a step exists
    missing = [(s["id"], m) for s in p.get("steps") or [] for m in _message_ids(s) if m not in messages]
    add("messages_exist", "fail" if missing else "pass", [{"step": s, "message": m} for s, m in missing])

    # 2. direction of a step agrees with its messages (first request, or the reverse for a lone response)
    bad_dir = []
    checked = 0
    for s in p.get("steps") or []:
        frm, to = s.get("from"), s.get("to")
        msgs = [messages[m] for m in _message_ids(s) if m in messages]
        if not (frm and to and msgs):
            continue
        first = next((m for m in msgs if m.get("role") == "request"), None)
        if first is not None:
            expected = (first.get("sender"), first.get("receiver"))
        else:
            expected = (msgs[0].get("sender"), msgs[0].get("receiver"))
        if None in expected:
            continue
        checked += 1
        if (frm, to) != expected:
            bad_dir.append({"step": s["id"], "step_direction": [frm, to], "message_direction": list(expected)})
    # A mismatch is not proof of an error: a step may describe the cause or the reply of the listed message, so the
    # result is `unknown` (review it), never `fail`.
    add("step_direction_matches_messages", "unknown" if (bad_dir or not checked) else "pass", bad_dir,
        "These steps name a direction that differs from the direction of the messages they list; check whether the "
        "step describes a cause or a reply, or whether the model is wrong." if bad_dir
        else ("" if checked else "No step has both a direction and messages."))

    # 3. a message belongs to one of the protocols the step declares
    bad_proto = []
    for s in p.get("steps") or []:
        declared = s.get("protocols") or []
        if not declared:
            continue
        for m in _message_ids(s):
            if m in messages and m.split("/")[0] not in declared:
                bad_proto.append({"step": s["id"], "message": m, "declared": declared})
    add("message_protocol_declared", "fail" if bad_proto else "pass", bad_proto)

    # 4. one variant does not mix versions of the same protocol family: a step may hold for several versions (the same
    # requirements in each), but some version must hold for every step of the variant
    mixed = []
    steps_by_id = {s["id"]: s for s in p.get("steps") or []}
    for v in p.get("variants") or []:
        common: dict[str, set] = {}       # family -> versions every step of the variant so far allows
        seen: dict[str, set] = {}
        for sid in v.get("sequence") or []:
            for fam in VERSION_FAMILIES:
                vs = {x for x in (steps_by_id.get(sid) or {}).get("protocols") or [] if x.startswith(fam)}
                if vs:
                    seen.setdefault(fam, set()).update(vs)
                    common[fam] = common[fam] & vs if fam in common else vs
        for fam, vs in common.items():
            if not vs:
                mixed.append({"variant": v.get("id"), "protocols": sorted(seen[fam])})
    add("variant_does_not_mix_versions", "fail" if mixed else "pass", mixed,
        "Versions of OCPP (1.6, 2.0.1, 2.1) and of OCPI are not compatible with each other.")

    # 5. steps that depend on documents not available here cannot be judged
    unav = [{"step": s["id"], "documents": s["unavailable"]} for s in p.get("steps") or [] if s.get("unavailable")]
    add("steps_with_available_sources", "unknown" if unav else "pass", unav,
        "These steps depend on documents that are not available in this base; they are neither compliant nor non-compliant." if unav else "")

    # 6. every step has a source or an explicit unavailable marker
    nosrc = [s["id"] for s in p.get("steps") or [] if not s.get("sources") and not s.get("unavailable")]
    add("steps_have_sources", "fail" if nosrc else "pass", [{"step": x} for x in nosrc])

    summary = {k: sum(1 for c in checks if c["result"] == k) for k in ("pass", "fail", "unknown")}
    return {"process": process, "confidence": p.get("confidence"), "last_verified": p.get("last_verified"),
            "summary": summary, "checks": checks,
            "note": "Deterministic checks of the process definition against the knowledge model. Nothing is approved by this tool."}
