"""Automaton, Mermaid diagram and trace simulation of a company process version (plan F5-02 for company processes;
the reference processes are handled by `tools/ev_process_fsm.py` from their variants).

A company version is stored as a graph (`definition.parse`): steps and transitions with START and END. The automaton is
that graph as it is: states are the steps, a transition is allowed only where the definition has one, the accepting
states are the steps with a transition to the end, and a branch point is a step with more than one next step. A trace is
a list of step ids; the simulation walks it from the start:

  complete            every move is a transition and the last step may end the process;
  incomplete          every move is a transition, but the last step does not end it (`next_possible` lists the options);
  deviates            the first move that is not a transition, with the steps the definition allows there.

Describes the company definition, not what a system does; nothing is stored.
"""
from __future__ import annotations

import re
from typing import Any

from evplatform.process import definition as pdef

ASSUMPTIONS = [
    "The automaton is the company definition as stored: a move is allowed only where the definition has a transition.",
    "A step may end the process only where the definition has a transition to the end ([*]).",
    "Conditions of branches are not part of a Mermaid definition; a branch lists the next steps without a reason.",
]


def _mid(step: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "_", step)


def automaton(graph: dict) -> dict:
    nxt: dict[str, list[str]] = {}
    for a, b in graph["transitions"]:
        nxt.setdefault(a, []).append(b)
    steps = list(graph["steps"])
    return {"states": steps,
            "initial": sorted(b for b in nxt.get(pdef.START, []) if b != pdef.END),
            "transitions": [{"from": "start" if a == pdef.START else a, "to": "end" if b == pdef.END else b}
                            for a, b in sorted(graph["transitions"])],
            "accepting": sorted(a for a, b in graph["transitions"] if b == pdef.END and a != pdef.START),
            "branches": [{"state": "start" if s == pdef.START else s,
                          "next": sorted("end" if b == pdef.END else b for b in bs)}
                         for s, bs in sorted(nxt.items()) if len(bs) > 1]}


def mermaid(graph: dict) -> str:
    lines = ["stateDiagram-v2"]
    for sid, s in graph["steps"].items():
        label = str(s.get("name") or sid).replace('"', "'").replace(":", " -")
        lines.append(f'    state "{label}" as {_mid(sid)}')
    for a, b in sorted(graph["transitions"]):
        lines.append(f"    {'[*]' if a == pdef.START else _mid(a)} --> {'[*]' if b == pdef.END else _mid(b)}")
    return "\n".join(lines)


def simulate(graph: dict, trace: list[str]) -> dict:
    nxt: dict[str, set[str]] = {}
    for a, b in graph["transitions"]:
        nxt.setdefault(a, set()).add(b)
    unknown = [s for s in trace if s not in graph["steps"]]
    here = pdef.START
    for i, step in enumerate(trace):
        allowed = nxt.get(here, set())
        if step not in allowed:
            return {"trace": trace, "verdict": "deviates", "at_index": i, "got": step,
                    "allowed": sorted("end" if b == pdef.END else b for b in allowed), "unknown_steps": unknown}
        here = step
    allowed = nxt.get(here, set())
    if not trace or pdef.END not in allowed:
        return {"trace": trace, "verdict": "incomplete",
                "next_possible": sorted("end" if b == pdef.END else b for b in allowed), "unknown_steps": unknown}
    return {"trace": trace, "verdict": "complete",
            "may_continue": sorted(b for b in allowed if b != pdef.END), "unknown_steps": unknown}


def for_version(conn: Any, key: str, version: int | None = None, trace: list[str] | None = None) -> dict:
    row = conn.execute(
        "SELECT v.id, v.version, v.status, v.definition FROM process.process_versions v JOIN process.processes p "
        "ON p.id = v.process_id WHERE p.stable_key = %s AND p.scope = 'company' AND (%s::int IS NULL OR v.version = %s) "
        "ORDER BY v.version DESC LIMIT 1", (key, version, version)).fetchone()
    if row is None:
        return {"error": f"no company process {key!r}" + (f" version {version}" if version else ""), "code": "NOT_FOUND"}
    vid, ver, status, d = row
    graph = {**d, "transitions": [tuple(t) for t in d["transitions"]]}
    out: dict[str, Any] = {"process": key, "scope": "company", "version": ver, "version_id": str(vid),
                           "version_status": status, "assumptions": ASSUMPTIONS, **automaton(graph),
                           "mermaid": mermaid(graph)}
    if trace is not None:
        out["simulation"] = simulate(graph, [str(s) for s in trace][:500])
    return out
