"""A company process compared with a reference process, step by step (plan F6-03).

Steps are matched in this order, each step at most once:
1. the same id, ignoring case and the difference between "-" and "_" (a Mermaid export writes `power_up` for `power-up`);
2. the same name, ignoring case and spaces;
3. the same non-empty list of messages.

Then the transitions are compared through that matching. The result lists missing and extra steps and transitions,
order conflicts (the company goes a → b where the reference reaches a only after b), and steps of the company process
that cannot be reached from the start or cannot reach an end. Every reference step carries its source tags. The result
is a proposal for a person: the reference processes are a model of this base, not a requirement on the company, and a
difference can be intended.
"""
from __future__ import annotations

import re
from typing import Any

from evplatform.process.definition import END, START

ASSUMPTIONS = [
    "Steps match by id (case, '-' and '_' ignored), then by name, then by the same list of messages; each at most once.",
    "Transitions are compared only between matched steps; the start and the end match each other.",
    "An order conflict is a company transition a -> b where the reference reaches a from b but not b from a.",
    "Differences are proposals for review: a company process may differ from the reference on purpose.",
]


def _nid(s: str) -> str:
    return re.sub(r"[-_\s]+", "_", s.strip().lower())


def _nname(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def match(company: dict, reference: dict) -> dict[str, str]:
    """company step id -> reference step id."""
    out: dict[str, str] = {}
    used: set[str] = set()
    rules = [lambda s: _nid(s[0]), lambda s: _nname(s[1].get("name", "")),
             lambda s: tuple(s[1].get("messages") or []) or None]
    for rule in rules:
        index: dict[Any, list[str]] = {}
        for rid, rs in reference["steps"].items():
            if rid not in used and rule((rid, rs)) not in (None, ""):
                index.setdefault(rule((rid, rs)), []).append(rid)
        for cid, cs in company["steps"].items():
            if cid in out:
                continue
            key = rule((cid, cs))
            cands = [r for r in index.get(key, []) if r not in used] if key not in (None, "") else []
            if len(cands) == 1:                         # an ambiguous match is not a match
                out[cid] = cands[0]
                used.add(cands[0])
    return out


def _reach(trans: list[tuple[str, str]]) -> dict[str, set[str]]:
    nxt: dict[str, set[str]] = {}
    for a, b in trans:
        nxt.setdefault(a, set()).add(b)
    out = {}
    for start in {x for t in trans for x in t}:
        seen, todo = set(), [start]
        while todo:
            for b in nxt.get(todo.pop(), ()):
                if b not in seen:
                    seen.add(b)
                    todo.append(b)
        out[start] = seen
    return out


def compare(company: dict, reference: dict) -> dict:
    m = match(company, reference)
    back = {v: k for k, v in m.items()}

    def to_ref(x: str) -> str | None:
        return x if x in (START, END) else m.get(x)

    def label(x: str) -> str:
        return {START: "start", END: "end"}.get(x, x)

    def src(rid: str) -> list[str]:
        return reference["steps"].get(rid, {}).get("sources", [])

    ref_trans = set(map(tuple, reference["transitions"]))
    comp_trans = set(map(tuple, company["transitions"]))
    mapped = {(to_ref(a), to_ref(b)) for a, b in comp_trans}
    missing_trans = [{"from": label(a), "to": label(b), "sources": src(b if b != END else a)}
                     for a, b in sorted(ref_trans)
                     if (a in (START, END) or a in back) and (b in (START, END) or b in back) and (a, b) not in mapped]
    extra_trans = []
    order_conflicts = []
    ref_reach = _reach(sorted(ref_trans))
    for a, b in sorted(comp_trans):
        ra, rb = to_ref(a), to_ref(b)
        if ra is None or rb is None or (ra, rb) in ref_trans:
            continue
        item = {"from": label(a), "to": label(b), "reference_from": label(ra), "reference_to": label(rb)}
        extra_trans.append(item)
        if ra in ref_reach.get(rb, set()) and rb not in ref_reach.get(ra, set()):
            order_conflicts.append({**item, "note": f"in the reference {label(ra)} comes after {label(rb)}",
                                    "sources": src(ra) + src(rb)})
    comp_reach = _reach(sorted(comp_trans))
    from_start = comp_reach.get(START, set())
    unreachable = sorted(s for s in company["steps"] if s not in from_start)
    dead_ends = sorted(s for s in company["steps"] if END not in comp_reach.get(s, set()))
    missing_steps = [{"step": r, "name": reference["steps"][r]["name"], "sources": src(r)}
                     for r in reference["steps"] if r not in back]
    extra_steps = [{"step": c, "name": company["steps"][c]["name"]} for c in company["steps"] if c not in m]
    differences = (len(missing_steps) + len(extra_steps) + len(missing_trans) + len(extra_trans)
                   + len(unreachable) + len(dead_ends))
    return {
        "reference": reference.get("id"), "classification": "proposal", "assumptions": ASSUMPTIONS,
        "matched": [{"company": c, "reference": r} for c, r in sorted(m.items())],
        "missing_steps": missing_steps, "extra_steps": extra_steps,
        "missing_transitions": missing_trans, "extra_transitions": extra_trans, "order_conflicts": order_conflicts,
        "unreachable_steps": unreachable, "steps_without_end": dead_ends,
        "verdict": "same_structure" if differences == 0 else "differs",
    }
