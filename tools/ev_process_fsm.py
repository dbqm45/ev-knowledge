"""Finite automaton of a reference process (F6-03, SP-05) and simulation of a trace (F5-02).

Derived only from the process file, with these explicit assumptions:

* A state is "this step has happened"; `start` is the state before the first step.
* Transitions are the consecutive pairs of every variant's `sequence`. Nothing else is allowed: a step order that no
  variant lists is not a transition.
* A transition is labelled with the variants that take it. Where a state has several outgoing transitions, the branch
  is chosen by the variant `condition`, quoted as text from the file; the automaton does not evaluate it.
* An accepting state is the last step of a variant. Timing, retries and repetition are not modelled unless a variant
  lists them as steps.

The automaton is the basis for simulation and test generation. It describes the reference model of this base, not an
implementation.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import ev_kb_model

ROOT = Path(__file__).resolve().parent.parent
START = "start"
ASSUMPTIONS = [
    "A state means the step has happened; 'start' is before the first step.",
    "Transitions are only the consecutive steps of the variants in the process file.",
    "Branch conditions are the variant conditions quoted from the file; they are not evaluated.",
    "An accepting state is the last step of a variant; timing, retries and repetition are not modelled unless a variant "
    "lists them as steps.",
]


def automaton(p: dict) -> dict[str, Any]:
    steps = {s["id"]: s for s in p.get("steps") or []}
    variants = p.get("variants") or []
    trans: dict[tuple[str, str], list[str]] = {}
    accepting: dict[str, list[str]] = {}
    unknown_steps = []
    for v in variants:
        seq = list(v.get("sequence") or [])
        unknown_steps += [{"variant": v.get("id"), "step": s} for s in seq if s not in steps]
        for a, b in zip([START] + seq, seq):
            trans.setdefault((a, b), []).append(v.get("id"))
        if seq:
            accepting.setdefault(seq[-1], []).append(v.get("id"))
    cond = {v.get("id"): v.get("condition") for v in variants}
    outgoing: dict[str, list[tuple[str, list[str]]]] = {}
    for (a, b), vs in trans.items():
        outgoing.setdefault(a, []).append((b, vs))
    branches = [{"state": a, "options": [{"next": b, "variants": vs, "conditions": [cond[x] for x in vs]}
                                         for b, vs in outs]}
                for a, outs in outgoing.items() if len(outs) > 1]
    used = {x for pair in trans for x in pair} - {START}
    return {
        "states": [START] + [s for s in steps if s in used],
        "accepting": [{"state": s, "variants": vs} for s, vs in accepting.items()],
        "transitions": [{"from": a, "to": b, "variants": vs} for (a, b), vs in trans.items()],
        "branches": branches,
        "steps_not_in_any_variant": [s for s in steps if s not in used],
        "unknown_steps_in_variants": unknown_steps,
    }


def simulate(p: dict, trace: list[str]) -> dict[str, Any]:
    """Compares a trace of step ids with every variant: `complete` (the trace is the variant), `prefix` (the trace is
    the beginning of the variant), or `deviates` at the first step that differs, with what the variant expects there."""
    steps = {s["id"] for s in p.get("steps") or []}
    per_variant = []
    for v in p.get("variants") or []:
        seq = list(v.get("sequence") or [])
        i = 0
        while i < min(len(seq), len(trace)) and seq[i] == trace[i]:
            i += 1
        if i == len(trace) == len(seq):
            status = {"result": "complete"}
        elif i == len(trace):
            status = {"result": "prefix", "next_expected": seq[i]}
        else:
            status = {"result": "deviates", "at_index": i, "got": trace[i],
                      "expected": seq[i] if i < len(seq) else "end of the variant"}
        per_variant.append({"variant": v.get("id"), "condition": v.get("condition"), **status})
    complete = [x["variant"] for x in per_variant if x["result"] == "complete"]
    prefix = [x["variant"] for x in per_variant if x["result"] == "prefix"]
    if complete:
        verdict = "complete"
    elif prefix:
        verdict = "incomplete"
    else:
        verdict = "no_variant_matches"
    return {"trace": trace, "verdict": verdict, "complete_variants": complete, "consistent_variants": prefix,
            "unknown_steps": [s for s in trace if s not in steps], "variants": per_variant}


def _mid(step: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "_", step)


def mermaid(p: dict, fsm: dict) -> str:
    """stateDiagram-v2 of the automaton; transitions carry the variant ids."""
    names = {s["id"]: s.get("name") or s["id"] for s in p.get("steps") or []}
    lines = ["stateDiagram-v2"]
    for s in fsm["states"][1:]:
        label = names.get(s, s).replace('"', "'").replace(":", " -")
        lines.append(f'    state "{label}" as {_mid(s)}')
    for t in fsm["transitions"]:
        a = "[*]" if t["from"] == START else _mid(t["from"])
        lines.append(f"    {a} --> {_mid(t['to'])} : {', '.join(t['variants'])}")
    for acc in fsm["accepting"]:
        lines.append(f"    {_mid(acc['state'])} --> [*]")
    return "\n".join(lines)


def cmd_process_automaton(process: str, trace: list[str] | None = None, root: Path = ROOT) -> dict[str, Any]:
    p = ev_kb_model.load_model(root)["processes"].get(process)
    if p is None:
        return {"error": f"unknown process {process!r}", "known": sorted(ev_kb_model.load_model(root)["processes"])}
    fsm = automaton(p)
    out: dict[str, Any] = {"process": process, "assumptions": ASSUMPTIONS, **fsm, "mermaid": mermaid(p, fsm)}
    if trace is not None:
        out["simulation"] = simulate(p, list(trace))
    return out
