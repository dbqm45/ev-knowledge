"""Test cases generated from reference processes (F6-06)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import ev_kb_model  # noqa: E402
import ev_process_tests as gen  # noqa: E402
import ev_test_links  # noqa: E402

PROCESSES = ev_kb_model.load_model(ROOT)["processes"]


def test_one_case_per_variant_and_steps_follow_the_variant():
    for pid, p in PROCESSES.items():
        r = gen.cmd_process_test_cases(pid)
        variants = p.get("variants") or []
        assert r["count"] == len(variants) == len(r["test_cases"]), pid
        for v, case in zip(variants, r["test_cases"]):
            assert case["id"] == f"{pid}.{v['id']}"
            assert case["precondition"] == v.get("condition")
            assert [s["step"] for s in case["steps"]] == list(v.get("sequence") or []), case["id"]
            assert case["expected_end"] == (v.get("sequence") or [None])[-1]
        assert [c["default_variant"] for c in r["test_cases"]] == [i == 0 for i in range(len(variants))]


def test_oca_links_come_only_from_cited_requirement_ids():
    index = {c["id"]: c for d in ev_test_links.load_tests(ROOT).values() for c in d.get("test_cases") or []}
    for pid in PROCESSES:
        for case in gen.cmd_process_test_cases(pid)["test_cases"]:
            cited = {fr for _, fr in gen._fr_ids(case["sources"])}
            for link in case["related_oca_test_cases"]:
                assert link["via"] and set(link["via"]) <= cited, (case["id"], link["id"])
                assert link["source"] == f"[201-P6 {link['id']}]"
                assert set(link["via"]) <= set(index[link["id"]].get("requirements") or []), link["id"]


def test_scenario_candidates_are_variants_and_none_is_not_filled_in():
    for pid, p in PROCESSES.items():
        ids = [v["id"] for v in p.get("variants") or []]
        cov = gen.cmd_process_test_cases(pid)["scenario_coverage"]
        assert [s["scenario"] for s in cov] == list(gen.SCENARIOS)
        for s in cov:
            assert set(s["variants"]) <= set(ids)
            assert (s["status"] == "candidates") == bool(s["variants"])


def test_known_candidates_and_no_false_positives():
    def cand(pid, scenario):
        return next(s["variants"] for s in gen.cmd_process_test_cases(pid)["scenario_coverage"]
                    if s["scenario"] == scenario)
    assert {"offline-transaction", "connection-loss-during-transaction"} <= set(cand("ac-charging-rfid", "charger_offline"))
    # ALLOWED_OFFLINE is a whitelist value, not a charger that is offline.
    assert "token-realtime-authorization" not in cand("ac-charging-rfid", "charger_offline")
    assert cand("ac-charging-rfid", "invalid_token") == ["id-not-accepted"]
    # Invalid certificates or firmware signatures are not invalid tokens.
    for pid in ("firmware-update", "firmware-update-16", "firmware-publish-local", "hub-client-info"):
        assert cand(pid, "invalid_token") == [], pid


def test_trace_rules_name_existing_rules_of_the_process_protocols():
    from evplatform.audit import rules
    for pid in PROCESSES:
        cov = {s["scenario"]: s for s in gen.cmd_process_test_cases(pid)["scenario_coverage"]}
        for s in cov.values():
            for r in s.get("trace_rules") or []:
                assert r["rule"] in rules.RULES, (pid, r)
                assert set(r["protocols"]) <= set(rules.PROTOCOLS)
    ac = {s["scenario"]: s for s in gen.cmd_process_test_cases("ac-charging-rfid")["scenario_coverage"]}
    meter = ac["missing_final_meter_value"]
    assert meter["status"] == "no_candidate_found" and meter["variants"] == []     # still no variant is invented
    assert [r["rule"] for r in meter["trace_rules"]] == ["meter_ended_missing"]
    assert "tx_id_reuse" in [r["rule"] for r in ac["restart_during_transaction"]["trace_rules"]]
    assert "trace_rules" not in ac["delayed_cdr"]                                   # OCPI, phase 7
    boot = {s["scenario"]: s for s in gen.cmd_process_test_cases("cold-boot")["scenario_coverage"]}
    assert "trace_rules" not in boot["missing_final_meter_value"]                    # no TransactionEvent in it


def test_single_variant_and_errors():
    r = gen.cmd_process_test_cases("cold-boot", "rejected")
    assert [c["variant"] for c in r["test_cases"]] == ["rejected"]
    assert "error" in gen.cmd_process_test_cases("no-such-process")
    bad = gen.cmd_process_test_cases("cold-boot", "no-such-variant")
    assert "error" in bad and "accepted" in bad["variants"]
