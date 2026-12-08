"""Draft of a new process from the knowledge base (plan F6-05, concept §6). A proposal for a person, never a decision.

Input: one protocol version (e.g. `ocpp-2.0.1`) and the messages of the new process in order (`Authorize` or
`ocpp-2.0.1/Authorize`). Output, built only from records already in the base (no fact is added here):

- steps     one step per request with its expected response, the sender and receiver of the message and its source
            tags; a response given on its own becomes its own step; transitions follow the given order;
- definition  YAML in the shape of `knowledge/processes/*.yaml`, ready for `library.import_version(..., "yaml")`,
            which stores it as a `draft` under the person who imports it;
- diagram   Mermaid `stateDiagram-v2` of the draft;
- validation  the checks of `validate.validate_graph` on the draft (pass, fail or unknown with evidence);
- reference  reference processes that use the same messages: their variants that pass through those steps, with the
            quoted conditions, `not_specified` notes and source tags. These are the branches and exceptions a designer
            should consider; the draft itself is the single sequence given;
- requirements  requirements whose source tag equals (covered) or lies under (partial) a tag of those reference steps,
            the shared-tag rule of `ev_process_coverage`;
- actions   actions of the base whose variants use the messages;
- billing_and_cdr  steps whose message carries metering, cost or tariff data, found by field names and types
            (rule in ASSUMPTIONS); a pointer for review, not a statement about settlement;
- unavailable  documents the messages or the related reference steps depend on and that this base cannot check: the
            steps are UNAVAILABLE for those parts, never assumed compliant.

Nothing is stored or approved.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

import yaml

from evplatform.process import automaton as pauto
from evplatform.process import definition as pdef
from evplatform.process import validate as pval

ROOT = Path(__file__).resolve().parent.parent.parent
BILLING_TYPES = ("metervalue", "costdetails", "price", "tariff", "cdr")
BILLING_NAMES = ("meter", "cost", "tariff", "price", "cdr")
ASSUMPTIONS = [
    "The draft is the sequence of messages as given; branches and exceptions come from the reference processes listed "
    "and are for a person to add.",
    "A request is paired with the expected response the base records for it; the response is part of the same step.",
    "Requirements are related by shared source tags with reference steps that use the same messages "
    "(covered: same locator, partial: the step cites a parent). A requirement with no shared tag is not listed, "
    "which does not mean it does not apply.",
    "Billing and CDR relevance is found by field names containing meter, cost, tariff, price or cdr, or field types "
    "starting with MeterValue, CostDetails, Price, Tariff or Cdr; it is a pointer for review.",
    "Parts that depend on a document this base cannot check are UNAVAILABLE: neither compliant nor non-compliant.",
]


def _slug(name: str) -> str:
    parts = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])|(?<=[a-z0-9])(?=[A-Z])", "-", name)
    return re.sub(r"-+", "-", parts.lower().replace("_", "-")).strip("-")


def _requirements_for(model: dict, tags: list[tuple[str, str]]) -> list[dict]:
    if str(ROOT / "tools") not in sys.path:
        sys.path.insert(0, str(ROOT / "tools"))
    import ev_process_check as pc
    out = []
    for topic, t in sorted(model["requirements"].items()):
        for req in t.get("requirements") or []:
            rel = None
            for rt in pc._tags(req.get("sources")):
                for st in tags:
                    r = pc._relation(st, rt)
                    if r == "covered" or (r == "partial" and rel is None):
                        rel = r
            if rel:
                out.append({"requirement": req["id"], "topic": topic, "kind": req.get("kind"), "relation": rel,
                            "text": req.get("text"), "sources": req.get("sources") or []})
    return out


def _billing(msg: dict) -> list[str]:
    hits = []
    for f in msg.get("fields") or []:
        n, t = str(f.get("name", "")).lower(), str(f.get("type", "")).lower()
        if any(k in n for k in BILLING_NAMES) or t.startswith(BILLING_TYPES):
            hits.append(f["name"])
    return hits


def design(model: dict, protocol: str, messages: list[str], *, key: str | None = None,
           name: str | None = None) -> dict:
    msgs = model["messages"]
    ids, unknown, other = [], [], []
    for m in messages or []:
        mid = m if "/" in m else f"{protocol}/{m}"
        if mid.split("/")[0] != protocol:
            other.append(mid)
        elif mid not in msgs:
            unknown.append(mid)
        elif mid not in ids:
            ids.append(mid)
    if not ids:
        return {"error": f"none of the messages is a {protocol} message of the base", "code": "NOT_FOUND",
                "unknown_messages": unknown, "other_protocol": other}
    responses = {msgs[m].get("expected_response") for m in ids if msgs[m].get("role") == "request"}
    steps: list[dict] = []
    for mid in ids:
        if mid in responses:                    # carried by the step of its request
            continue
        msg = msgs[mid]
        pair = [mid] + ([msg["expected_response"]] if msg.get("expected_response") in msgs else [])
        step = {"id": _slug(msg["name"]), "name": f"{msg['name']} ({msg.get('sender', '?')} to {msg.get('receiver', '?')})",
                "from": msg.get("sender"), "to": msg.get("receiver"), "protocols": [protocol], "messages": pair,
                "sources": sorted({s for p in pair for s in msgs[p].get("sources") or []})}
        unav = sorted({d for p in pair for d in msgs[p].get("unavailable") or []})
        if unav:
            step["unavailable"] = unav
        steps.append(step)
    pid = key or f"draft-{_slug(ids[0].split('/')[1])}"
    doc = {"id": pid, "title": name or f"Draft process ({protocol})", "confidence": "draft",
           "steps": steps, "variants": [{"id": "main", "title": "Sequence as designed",
                                         "sequence": [s["id"] for s in steps]}]}
    text = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)
    graph = pdef.parse(text, "yaml")

    used = {m for s in steps for m in s["messages"]}
    reference, ref_tags, unav_ref = [], [], set()
    for rid, p in sorted(model["processes"].items()):
        hit = {s["id"]: s for s in p.get("steps") or [] if used & set(s.get("messages") or [])}
        if not hit:
            continue
        for s in hit.values():
            ref_tags += _ref_tags(s.get("sources"))
            unav_ref.update(s.get("unavailable") or [])
        variants = [{"variant": v["id"], "title": v.get("title"), "condition": v.get("condition"),
                     "steps_using_the_messages": [x for x in v.get("sequence") or [] if x in hit],
                     "sources": v.get("sources") or [], **({"not_specified": v["not_specified"]}
                                                           if v.get("not_specified") else {})}
                    for v in p.get("variants") or [] if set(v.get("sequence") or []) & set(hit)]
        reference.append({"process": rid, "title": p.get("title"), "steps": sorted(hit), "variants": variants,
                          "not_specified": [n for s in hit.values() for n in s.get("not_specified") or []]})
    actions = [{"action": aid, "title": a.get("title"),
                "variants": [v.get("protocol") for v in a.get("variants") or [] if used & set(v.get("messages") or [])]}
               for aid, a in sorted(model["actions"].items())
               if any(used & set(v.get("messages") or []) for v in a.get("variants") or [])]
    billing = [{"step": s["id"], "message": m, "fields": f, "sources": msgs[m].get("sources") or []}
               for s in steps for m in s["messages"] if (f := _billing(msgs[m]))]
    unavailable = sorted({d for s in steps for d in s.get("unavailable") or []} | unav_ref)
    return {"proposal": True, "process": pid, "protocol": protocol, "steps": steps,
            "definition_yaml": text, "diagram": pauto.mermaid(graph),
            "validation": pval.validate_graph(graph, model),
            "reference_processes": reference, "requirements": _requirements_for(model, ref_tags),
            "actions": actions, "billing_and_cdr": billing, "unavailable": unavailable,
            "unknown_messages": unknown, "other_protocol": other, "assumptions": ASSUMPTIONS,
            "note": "A draft for a person. Nothing is stored or approved; import the YAML with the library to store it "
                    "as a draft version, which a reviewer approves (F6-01)."}


def _ref_tags(sources: Any) -> list[tuple[str, str]]:
    if str(ROOT / "tools") not in sys.path:
        sys.path.insert(0, str(ROOT / "tools"))
    import ev_process_check as pc
    return pc._tags(sources)
