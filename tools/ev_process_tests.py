"""Test cases generated from a reference process (F6-06), one per variant of its automaton (F6-03).

Each test case is the path of one variant: the precondition is the variant condition quoted from the file, the steps
are the variant's steps with their direction and messages, and the expected end is the variant's last step. Related OCA
test cases (201-P6) are those whose header lists a requirement id that a step of the variant cites (inferred link, as
in ev_requirement_tests). Nothing is invented: for the scenarios of the plan the result names candidate variants found
by keywords, or says that none was found; it never writes a scenario the process does not model.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import ev_kb
import ev_kb_model
import ev_process_fsm
import ev_test_links

ROOT = Path(__file__).resolve().parent.parent
# Scenarios the plan asks to cover (todo/plan-extended.md F6-06). Candidate variants are found by keywords (English and
# Polish, as the process files use both) in the variant id, title and condition: a hint for a person, not a proof that
# the variant covers the scenario, and no candidate does not prove that the process lacks it.
SCENARIOS = {
    "normal_flow": None,
    "charger_offline": r"(?<![_\w])offline(?![_\w])|connection[- ]loss|loss of connection|bez połączenia|nie ma połączenia|traci połączenie",
    "hub_unavailable": r"\bhub\b.*(?:unavailable|unreachable|niedostępn)|downtime|(?:emsp|cpo|system)\b.*niedostępn",
    "duplicate_event": r"duplicate|duplikat|resend|retransmi|ponown\w* wys[ył]",
    "delayed_cdr": r"\bcdrs?\b.*(?:late|delay|opóźn|pominięt|missed)|(?:late|delay|opóźn|pominięt|missed)\w*.*\bcdrs?\b",
    "invalid_token": (r"(?:invalid|unknown|blocked|expired|not[- ]accepted|nieważn|nieznan|zablokowan)\w*\W+"
                      r"(?:\w+\W+){0,3}(?:token|id\b|idtoken|identifier|identyfikator)"
                      r"|(?:token|\bid\b|idtoken|identifier|identyfikator)\w*\W+(?:\w+\W+){0,8}"
                      r"(?:invalid|unknown|blocked|expired|not[- ]accepted|inny niż accepted|nieważn|nieznan|zablokowan)"),
    "missing_final_meter_value": r"meter ?values?.*(?:missing|brak|final|końcow)|(?:missing|brak|final|końcow)\w*.*meter ?values?",
    "restart_during_transaction": (r"(?:reboot|restart|zanik zasilania|power (?:loss|failure)).*(?:transaction|transakc)"
                                   r"|(?:transaction|transakc)\w*.*(?:reboot|restart|zanik zasilania|power (?:loss|failure))"),
}


# Rules of the trace audit (evplatform/audit/rules.py) that check a scenario in a recorded OCPP-J trace of the system
# under audit, with what the caller must give to ev_check_trace. A rule only checks what the trace shows; it does not
# turn a scenario into a modelled variant of the process.
TRACE_RULES = {
    "normal_flow": [("sequence", "the process id")],
    "charger_offline": [("tx_offline_flag", "connection events in the trace"),
                        ("tx_offline_drop", "connection events in the trace")],
    "duplicate_event": [("tx_seqno_duplicate", None), ("tx_retry_interval", "retry"), ("tx_retry_attempts", "retry")],
    "missing_final_meter_value": [("meter_ended_missing", "meter.ended_measurands")],
    "restart_during_transaction": [("tx_id_reuse", None), ("tx_seqno", None)],
}


def _trace_rules(scenario: str, protocols: set[str], transactions: bool) -> list[dict]:
    """The rules for `scenario` that apply to the protocols of the process; transaction and meter rules only when the
    process sends TransactionEvent."""
    import sys
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from evplatform.audit import rules
    by_rule: dict[str, set[str]] = {}
    for proto, tags in list(rules.TX_PROTOCOLS.items()) + list(rules.RETRY_TAGS.items()) \
            + list(rules.STATE_TAGS.items()) + list(rules.METER_TAGS.items()):
        for rule in tags:
            by_rule.setdefault(rule, set()).add(proto)
    out = []
    for rule, needs in TRACE_RULES.get(scenario, []):
        if rule.startswith(("tx_", "meter_")) and not transactions:
            continue
        protos = sorted((by_rule.get(rule) or set(rules.PROTOCOLS)) & protocols)
        if protos:
            out.append({"rule": rule, "protocols": protos, **({"needs": needs} if needs else {})})
    return out


def _fr_ids(tags: list) -> list[tuple[str, str]]:
    out = []
    for raw in tags or []:
        if not isinstance(raw, str):
            continue
        doc, rest = ev_kb.split_tag(raw.strip().strip("[]"))
        for part in (x.strip() for x in (rest or "").split(",")):
            if ev_test_links.FR_ID.match(part):
                out.append((doc, part))
    return out


def _oca_by_fr(root: Path) -> dict[tuple[str, str], list[dict]]:
    by_fr: dict[tuple[str, str], list[dict]] = {}
    for proto, data in ev_test_links.load_tests(root).items():
        doc = ev_test_links.INDEXES[proto]
        for c in data.get("test_cases") or []:
            if not c.get("removed"):
                for fr in c.get("requirements") or []:
                    by_fr.setdefault((doc, fr), []).append(c)
    return by_fr


def cmd_process_test_cases(process: str, variant: str | None = None, root: Path = ROOT) -> dict[str, Any]:
    p = ev_kb_model.load_model(root)["processes"].get(process)
    if p is None:
        return {"error": f"unknown process {process!r}", "known": sorted(ev_kb_model.load_model(root)["processes"])}
    variants = p.get("variants") or []
    if variant and variant not in [v.get("id") for v in variants]:
        return {"error": f"unknown variant {variant!r}", "variants": [v.get("id") for v in variants]}
    steps = {s["id"]: s for s in p.get("steps") or []}
    by_fr = _oca_by_fr(root)
    cases = []
    for i, v in enumerate(variants):
        if variant and v.get("id") != variant:
            continue
        seq = [steps[s] for s in v.get("sequence") or [] if s in steps]
        tags = [t for s in seq for t in s.get("sources") or []] + list(v.get("sources") or [])
        oca: dict[str, dict] = {}
        for doc, fr in _fr_ids(tags):
            for c in by_fr.get((doc, fr), []):
                e = oca.setdefault(c["id"], {"id": c["id"], "name": c.get("name"), "via": [],
                                             "source": f"[201-P6 {c['id']}]"})
                if fr not in e["via"]:
                    e["via"].append(fr)
        case = {
            "id": f"{process}.{v.get('id')}", "variant": v.get("id"), "title": v.get("title"),
            "default_variant": i == 0,
            "precondition": v.get("condition"),
            "steps": [{"step": s["id"], "action": s.get("name"), "from": s.get("from"), "to": s.get("to"),
                       "messages": s.get("messages") or [], "sources": s.get("sources") or []} for s in seq],
            "expected_end": seq[-1]["id"] if seq else None,
            "sources": list(dict.fromkeys(tags)),
            "related_oca_test_cases": sorted(oca.values(), key=lambda c: c["id"]),
        }
        unav = [{"step": s["id"], "documents": s["unavailable"]} for s in seq if s.get("unavailable")]
        if unav:
            case["depends_on_unavailable_documents"] = unav
        if v.get("not_specified") or any(s.get("not_specified") for s in seq):
            case["not_specified"] = [x for x in [v.get("not_specified")] + [s.get("not_specified") for s in seq] if x]
        cases.append(case)
    text = {v.get("id"): " ".join(str(v.get(k) or "") for k in ("id", "title", "condition")).lower() for v in variants}
    messages = [m for st in steps.values() for m in st.get("messages") or [] if "/" in m]
    protocols = {m.split("/", 1)[0] for m in messages}
    transactions = any(m.split("/", 1)[1] == "TransactionEvent" for m in messages)
    coverage = []
    for name, rx in SCENARIOS.items():
        if rx is None:
            matched = [variants[0].get("id")] if variants else []
        else:
            matched = [vid for vid, t in text.items() if re.search(rx, t)]
        entry = {"scenario": name, "status": "candidates" if matched else "no_candidate_found", "variants": matched}
        checks = _trace_rules(name, protocols, transactions)
        if checks:
            entry["trace_rules"] = checks
        coverage.append(entry)
    return {"process": process, "basis": "one test case per variant of the process automaton (ev_process_automaton)",
            "assumptions": ev_process_fsm.ASSUMPTIONS, "count": len(cases), "test_cases": cases,
            "scenario_coverage": coverage,
            "note": ("Related OCA test cases are inferred from shared requirement ids. Scenario candidates are keyword hints "
                     "for a person to confirm; no_candidate_found means no variant was matched, not that the scenario "
                     "cannot happen. Do not describe the behaviour of a scenario the process does not model. trace_rules name the "
                     "rules of ev_check_trace that check the scenario in a recorded trace of the system under audit; "
                     "they do not add a variant to the process.")}
