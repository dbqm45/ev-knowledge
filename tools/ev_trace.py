"""Traceability questions (F6-07): a fixed catalog of questions over the requirements of this base, each with its result
and, per requirement, the evidence that is missing.

The links are the ones the other tools infer from shared source tags: a requirement and an OCA test case that share a
requirement id (`ev_requirement_tests`), a requirement and a reference process step that cite the same locator or its
section (`ev_process_coverage`). Missing evidence in this base is not a finding against an implementation.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

import ev_kb
import ev_kb_model
import ev_process_check
import ev_test_links

ROOT = Path(__file__).resolve().parent.parent

QUESTIONS = {
    "requirements_without_tests": ("Which requirements have no OCA test case that lists their requirement ids? (Only "
                                   "documents with a test case index in knowledge/tests/ are in scope.)"),
    "requirements_without_process": "Which requirements are not cited by any step of a reference process?",
    "must_without_evidence": "Which MUST requirements have neither an OCA test case nor a process step citing them?",
    "requirements_with_errata": "Which requirements are amended by an errata sheet?",
    "requirements_depending_on_unavailable": "Which requirements depend on a document that is not available here?",
}
NOTE = ("Links are inferred from shared source tags, not confirmed by a person. Missing evidence in this base is not a "
        "finding against an implementation.")


def protocol_key(tags: list) -> str:
    """"ocpp-2.0.1", "ocpi-2.3.0" … for the first cited document with a known protocol; else "unversioned"."""
    proto, version, _ = ev_kb.protocol_version_of([t for t in tags or [] if isinstance(t, str)])
    return f"{proto.lower()}-{version}" if version != "unversioned" else "unversioned"


def _requirements(root: Path) -> list[tuple[str, dict]]:
    return [(topic, r) for topic, d in ev_kb_model.load_model(root)["requirements"].items()
            for r in d.get("requirements") or []]


def _process_links(root: Path) -> dict[str, list[str]]:
    """Requirement id → reference processes with a step that cites its locator or its section."""
    model = ev_kb_model.load_model(root)
    links: dict[str, list[str]] = {}
    for name in sorted(model["processes"]):
        res = ev_process_check.cmd_process_coverage(name, root=root)
        for row in res.get("matrix") or []:
            if row["status"] in ("covered", "partial"):
                links.setdefault(row["requirement"], []).append(f"{name}:{row['status']}")
    return links


def _test_status(root: Path) -> dict[str, dict]:
    res = ev_test_links.cmd_requirement_tests(None, None, root)
    return {row["requirement"]: row for row in res.get("matrix") or []}


def _row(topic: str, r: dict, missing: list[str], **extra: Any) -> dict:
    return {"requirement": r.get("id"), "topic": topic, "kind": r.get("kind"), "protocol": protocol_key(r.get("sources")),
            "sources": r.get("sources"), "missing_evidence": missing, **extra}


def _without_tests(root: Path, reqs: list) -> list[dict]:
    tests = _test_status(root)
    out = []
    for topic, r in reqs:
        t = tests.get(r.get("id")) or {}
        if t.get("status") == "no_test":
            out.append(_row(topic, r, ["no OCA test case lists its requirement ids or its use case"]))
        elif t.get("status") == "use_case_only":
            out.append(_row(topic, r, ["no OCA test case lists its requirement ids"],
                            use_cases_with_tests=t.get("use_cases_with_tests")))
    return out


def _without_process(root: Path, reqs: list) -> list[dict]:
    links = _process_links(root)
    return [_row(topic, r, ["no reference process step cites its locator or its section"])
            for topic, r in reqs if r.get("sources") and r.get("id") not in links]


def _must_without_evidence(root: Path, reqs: list) -> list[dict]:
    tests, links = _test_status(root), _process_links(root)
    out = []
    for topic, r in reqs:
        if r.get("kind") != "must":
            continue
        missing = []
        status = (tests.get(r.get("id")) or {}).get("status")
        if status == "not_applicable":
            missing.append("no OCA test case index covers the documents it cites")
        elif status != "tested":
            missing.append("no OCA test case lists its requirement ids")
        if r.get("id") not in links:
            missing.append("no reference process step cites its locator or its section")
        if len(missing) == 2:
            out.append(_row(topic, r, missing))
    return out


def _with_errata(root: Path, reqs: list) -> list[dict]:
    out = []
    for topic, r in reqs:
        errata = [t for t in r.get("sources") or [] if isinstance(t, str)
                  and ev_kb.split_tag(t.strip("[]"))[0] in ev_kb.ERRATA_DOCS]
        if errata:
            out.append(_row(topic, r, ["the kind of change (adds, changes, withdraws) is not classified in the files; "
                                       "the database keeps a person's classification"], errata=errata))
    return out


def _unavailable(root: Path, reqs: list) -> list[dict]:
    return [_row(topic, r, ["the document is not available here: the requirement cannot be checked against it"],
                 unavailable=r.get("unavailable")) for topic, r in reqs if r.get("unavailable")]


RUNNERS: dict[str, Callable[[Path, list], list[dict]]] = {
    "requirements_without_tests": _without_tests, "requirements_without_process": _without_process,
    "must_without_evidence": _must_without_evidence, "requirements_with_errata": _with_errata,
    "requirements_depending_on_unavailable": _unavailable,
}


def cmd_trace(question: str | None = None, protocol: str | None = None, topic: str | None = None,
              limit: int = 100, root: Path = ROOT) -> dict[str, Any]:
    if not question:
        return {"questions": [{"question": k, "text": v} for k, v in QUESTIONS.items()]}
    if question not in RUNNERS:
        return {"error": f"unknown question {question!r}", "questions": list(QUESTIONS)}
    reqs = _requirements(root)
    if topic:
        if topic not in {t for t, _ in reqs}:
            return {"error": f"unknown topic {topic!r}", "known": sorted({t for t, _ in reqs})}
        reqs = [(t, r) for t, r in reqs if t == topic]
    if protocol:
        reqs = [(t, r) for t, r in reqs if protocol_key(r.get("sources")) == protocol.lower()]
    items = RUNNERS[question](root, reqs)
    limit = max(1, min(int(limit or 100), 500))
    out: dict[str, Any] = {"question": question, "text": QUESTIONS[question], "filters": {"protocol": protocol,
                           "topic": topic}, "requirements_in_scope": len(reqs), "count": len(items),
                           "items": items[:limit], "note": NOTE}
    if len(items) > limit:
        out["truncated"] = True
    if not reqs:
        out["note"] = "No requirements in this base for these filters. " + NOTE
    return out
