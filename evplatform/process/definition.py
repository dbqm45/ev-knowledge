"""Process definitions as a graph of steps (plan F6-01).

Two input forms:
- YAML in the shape of `knowledge/processes/*.yaml` (`id`, `title`, `steps` with `id`, `variants` with `sequence`); the
  graph is the automaton of `tools/ev_process_fsm.py` (transitions are the consecutive steps of the variants);
- Mermaid `stateDiagram-v2` (or `stateDiagram`): `state "Name" as id`, `id : description`, `a --> b [: label]`,
  `[*] --> a`, `a --> [*]`; comments `%%`, `direction`, `classDef`, `class` and notes are skipped. Composite states,
  `<<choice>>`, `<<fork>>` and `<<join>>` are refused with the line, because their meaning would have to be guessed.

The graph: steps {id: {"name", "messages"}}, transitions [(from, to)] with START and END for the diagram's `[*]`.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))
import ev_process_fsm as fsm  # noqa: E402

START, END = "[*]start", "[*]end"
ID = r"[A-Za-z_][A-Za-z0-9_\-]*"


class DefinitionError(ValueError):
    pass


def from_yaml(text: str) -> dict:
    data = yaml.safe_load(text)
    if not isinstance(data, dict) or not isinstance(data.get("steps"), list) or not data["steps"]:
        raise DefinitionError("a YAML process needs a list of `steps`")
    steps: dict[str, dict] = {}
    for i, s in enumerate(data["steps"]):
        if not isinstance(s, dict) or not isinstance(s.get("id"), str):
            raise DefinitionError(f"step {i + 1} has no `id`")
        if s["id"] in steps:
            raise DefinitionError(f"step id {s['id']!r} is used twice")
        steps[s["id"]] = {"name": s.get("name") or s["id"], "messages": sorted(s.get("messages") or [])}
    variants = data.get("variants") or []
    if not variants:
        raise DefinitionError("a YAML process needs `variants` with a `sequence` of step ids (the order of the steps)")
    auto = fsm.automaton(data)
    if auto["unknown_steps_in_variants"]:
        bad = auto["unknown_steps_in_variants"][0]
        raise DefinitionError(f"variant {bad['variant']!r} names an unknown step {bad['step']!r}")
    trans = [(START if t["from"] == fsm.START else t["from"], t["to"]) for t in auto["transitions"]]
    trans += [(a["state"], END) for a in auto["accepting"]]
    return {"format": "yaml", "id": data.get("id"), "title": data.get("title"), "steps": steps,
            "transitions": sorted(set(trans))}


def from_mermaid(text: str) -> dict:
    lines = [ln.strip() for ln in text.splitlines()]
    body = [(n, ln) for n, ln in enumerate(lines, 1) if ln and not ln.startswith("%%")]
    if not body or body[0][1] not in ("stateDiagram-v2", "stateDiagram"):
        raise DefinitionError("a Mermaid process starts with `stateDiagram-v2`")
    steps: dict[str, dict] = {}
    trans: set[tuple[str, str]] = set()
    in_note = False

    def step(sid: str) -> str:
        steps.setdefault(sid, {"name": sid, "messages": []})
        return sid

    for n, ln in body[1:]:
        if in_note:
            in_note = not ln.startswith("end note")
            continue
        if ln.startswith("note "):
            in_note = ":" not in ln            # a one-line note has its text after a colon
            continue
        if re.match(r"(direction|classDef|class|style|accTitle|accDescr)\b", ln):
            continue
        if "{" in ln or ln == "}" or re.search(r"<<(choice|fork|join)>>", ln) or ln == "--":
            raise DefinitionError(f"line {n}: composite states, choice, fork, join and concurrency are not read: {ln!r}")
        if m := re.fullmatch(rf'state\s+"([^"]*)"\s+as\s+({ID})', ln):
            steps[step(m.group(2))]["name"] = m.group(1)
            continue
        if m := re.fullmatch(rf"({ID}|\[\*\])\s*-->\s*({ID}|\[\*\])(?:\s*:\s*(.*))?", ln):
            a, b = m.group(1), m.group(2)
            if a == "[*]" and b == "[*]":
                raise DefinitionError(f"line {n}: a transition from start to end")
            trans.add((START if a == "[*]" else step(a), END if b == "[*]" else step(b)))
            continue
        if m := re.fullmatch(rf"({ID})\s*:\s*(.+)", ln):
            steps[step(m.group(1))]["name"] = m.group(2)
            continue
        if re.fullmatch(ID, ln):
            step(ln)
            continue
        raise DefinitionError(f"line {n}: not read: {ln!r}")
    if not any(a == START for a, _ in trans):
        raise DefinitionError("the diagram has no start transition `[*] --> step`")
    return {"format": "mermaid", "id": None, "title": None, "steps": steps, "transitions": sorted(trans)}


def parse(text: str, fmt: str) -> dict:
    if fmt == "yaml":
        return from_yaml(text)
    if fmt == "mermaid":
        return from_mermaid(text)
    raise DefinitionError(f"unknown format {fmt!r}: yaml or mermaid")


def of_reference(p: dict) -> dict:
    """The graph of a reference process of the base, with the sources of each step."""
    g = from_yaml(yaml.safe_dump(p, allow_unicode=True))
    for s in p.get("steps") or []:
        g["steps"][s["id"]]["sources"] = list(s.get("sources") or [])
    g["id"], g["title"] = p.get("id"), p.get("title")
    return g


def digest(graph: dict) -> str:
    """A hash of the structure (steps, names, messages, transitions), to see that a new version changes something."""
    canon = {"steps": {k: {"name": v["name"], "messages": v.get("messages", [])} for k, v in sorted(graph["steps"].items())},
             "transitions": sorted(map(list, graph["transitions"]))}
    return hashlib.sha256(json.dumps(canon, sort_keys=True).encode()).hexdigest()
