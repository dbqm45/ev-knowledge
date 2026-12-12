"""Tests of the MCP response envelope (tools/ev_envelope.py, docs/specs/03-mcp-and-agent.md, section 4)."""
import asyncio
import os
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import ev_envelope  # noqa: E402
import ev_kb  # noqa: E402

try:
    from mcp import Client
    import ev_kb_mcp
    HAVE_MCP = True
except ImportError:  # pragma: no cover
    HAVE_MCP = False

SOURCES = {"201-P2": ev_kb.Source(id="201-P2", title="OCPP 2.0.1 Part 2", sha256="a" * 64, sha_kind="file", date="2025-12-03")}


class TestBuild(unittest.TestCase):
    def build(self, tool, result, **kw):
        return ev_envelope.build(tool, result, SOURCES, "1.0 (abc)", **kw)

    def test_adds_envelope_without_removing_fields(self):
        original = {"hits": [{"file": "x", "tags": ["[201-P2 §1.48]"]}], "note": ""}
        out = self.build("ev_search", original)
        for key, value in original.items():
            self.assertEqual(out[key], value)
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["knowledge_version"], "1.0 (abc)")
        self.assertEqual(out["warnings"], [])
        self.assertTrue(out["trace_id"])
        self.assertEqual(out["provenance"][0]["source"], "201-P2")
        self.assertEqual(out["provenance"][0]["locator"], "§1.48")
        self.assertEqual(out["provenance"][0]["content_hash"], "a" * 64)
        self.assertEqual(out["provenance"][0]["usage_policy"], "paraphrase_only")

    def test_input_is_not_modified(self):
        original = {"hits": []}
        self.build("ev_search", original)
        self.assertEqual(original, {"hits": []})

    def test_empty_hits_mean_not_found(self):
        self.assertEqual(self.build("ev_search", {"hits": [], "note": "none"})["status"], "not_found")

    def test_unavailable_in_result_gives_unavailable_status(self):
        out = self.build("ev_search", {"hits": [{"x": 1}], "unavailable": [{"dokument": "ISO 15118"}]})
        self.assertEqual(out["status"], "unavailable")
        self.assertEqual(out["unavailable"], [{"dokument": "ISO 15118"}])

    def test_nested_unavailable_is_collected_with_a_warning(self):
        result = {"process": {"steps": [{"id": "a", "unavailable": [{"dokument": "IEC 61851-1"}]},
                                        {"id": "b", "unavailable": [{"dokument": "IEC 61851-1"}]}]}}
        out = self.build("ev_process", result)
        self.assertEqual(out["status"], "ok")
        self.assertEqual(len(out["unavailable"]), 1)
        self.assertTrue(any("not available" in w for w in out["warnings"]))

    def test_ev_cite_reason_maps_to_the_envelope_status(self):
        out = self.build("ev_cite", {"tag": "ZZZ §1", "reason": "UNKNOWN_DOCUMENT"})
        self.assertEqual((out["status"], out["code"]), ("not_found", "NOT_FOUND"))
        self.assertEqual(out["reason"], "UNKNOWN_DOCUMENT")
        out = self.build("ev_cite", {"tag": "X", "reason": "UNAVAILABLE", "unavailable": [{"dokument": "ISO 15118"}]})
        self.assertEqual(out["status"], "unavailable")

    def test_errors_get_stable_codes(self):
        out = self.build("ev_process", {"error": "nieznany proces 'x'", "known": []})
        self.assertEqual((out["status"], out["code"]), ("not_found", "NOT_FOUND"))
        out = self.build("ev_skill", {"error": "bad path"})
        self.assertEqual((out["status"], out["code"]), ("error", "INVALID_ARGUMENT"))
        out = self.build("ev_compare", {"error": "only local"}, local_tools=False)
        self.assertEqual((out["status"], out["code"]), ("denied", "POLICY_BLOCKED"))

    def test_tag_field_gives_provenance(self):
        out = self.build("ev_cite", {"source": {"id": "201-P2"}, "result": {"tag": "201-P2 §1.48", "status": "OK"}})
        self.assertEqual([p["tag"] for p in out["provenance"]], ["201-P2 §1.48"])

    def test_provenance_is_cut_with_a_warning(self):
        tags = " ".join(f"[201-P2 §1.{i}]" for i in range(ev_envelope.MAX_PROVENANCE + 5))
        out = self.build("ev_search", {"hits": [{"text": tags}]})
        self.assertEqual(len(out["provenance"]), ev_envelope.MAX_PROVENANCE)
        self.assertTrue(any("cut" in w for w in out["warnings"]))

    def test_non_dict_results_are_unchanged(self):
        self.assertEqual(self.build("x", ["a"]), ["a"])


@unittest.skipUnless(HAVE_MCP, "mcp 2.x package is missing")
class TestServerTools(unittest.TestCase):
    def call(self, name, args):
        async def go():
            async with Client(ev_kb_mcp.server) as c:
                return await c.call_tool(name, args)
        return asyncio.run(go()).structured_content

    def test_every_tool_returns_the_envelope(self):
        calls = [("ev_route", {"task": "remote start"}), ("ev_skill", {}), ("ev_search", {"query": "Reset ocpp"}),
                 ("ev_process", {}), ("ev_action", {}), ("ev_message", {"name": "Reset", "protocol": "ocpp-2.0.1"}),
                 ("ev_requirements", {}), ("ev_variable", {}), ("ev_type", {"name": "ReasonEnumType"}), ("ev_equipment", {"id": "evse"}), ("ev_site_configuration", {"id": "local-controller"}), ("ev_compare", {}), ("ev_sources", {}), ("ev_unavailable", {}), ("ev_process_coverage", {"process": "cold-boot"}), ("ev_process_validate", {"process": "cold-boot"}),
                 ("ev_tests", {}), ("ev_requirement_tests", {"topics": ["cold-boot"]}),
                 ("ev_cite", {"tag": "[201-P2 §1.48]"}), ("ev_check", {"text": "see [201-P2 B11.FR.06]"}),
                 ("ev_compare_versions", {"document": "201-P2"}),
                 ("ev_system_catalog", {}), ("ev_roaming_partner", {}), ("ev_system_endpoints", {"repository": "x"}),
                 ("ev_system_entities", {"repository": "x"}), ("ev_system_compare", {"repository": "x", "old_commit": "abc1234"}), ("ev_system_map", {"repository": "x"}), ("ev_system_component", {"repository": "x", "component": "y"}), ("ev_system_impact", {"repository": "x", "table": "t"}), ("ev_audit_status", {"audit_run_id": "x"}), ("ev_document_changes", {"document": "201-P2"}),
                 ("ev_related_requirements", {"document": "201-P2", "locator": "§1.48"}),
                 ("ev_graph", {"kind": "message", "key": "ocpp-2.0.1/Reset"}),
                 ("ev_trace", {"question": "requirements_with_errata"}),
                 ("ev_process_automaton", {"process": "cold-boot", "trace": ["power-up"]}),
                 ("ev_process_design", {"protocol": "ocpp-2.0.1", "messages": ["Authorize"]}),
                 ("ev_process_compare", {"process": "cold-boot", "definition": "stateDiagram-v2\n[*] --> power_up\npower_up --> [*]"}),
                 ("ev_process_test_cases", {"process": "cold-boot"}),
                 ("ev_impact", {"document": "201-P2", "locators": ["B01.FR.01"]}),
                 ("ev_ocpi_partner", {"version": "2.2.1"}),
                 ("ev_reconcile_cdr", {"records": []}),
                 ("ev_check_ocpi_exchange", {"records": [{"method": "GET", "url": "https://x/ocpi/versions"}]}),
                 ("ev_check_trace", {"frames": [[2, "1", "Heartbeat", {}], [3, "1", {"currentTime": "2026-12-07T10:00:00Z"}]], "protocol": "ocpp-2.0.1"})]
        for name, args in calls:
            r = self.call(name, args)
            for key in ("provenance", "warnings", "trace_id", "knowledge_version"):
                self.assertIn(key, r, f"{name} lacks {key}")
            self.assertIn(r["status"], {"ok", "partial", "not_found", "denied", "unavailable", "error"}, name)

    def test_existing_fields_are_kept(self):
        r = self.call("ev_message", {"name": "Reset", "protocol": "ocpp-2.0.1"})
        self.assertIn("messages", r)
        self.assertEqual(r["status"], "ok")
        r = self.call("ev_cite", {"tag": "[NOPE §1]"})
        self.assertEqual((r["status"], r["reason"]), ("not_found", "UNKNOWN_DOCUMENT"))

    def test_no_tool_has_its_own_top_level_status(self):
        """The envelope owns `status`; a tool result must never carry its own (it would be overwritten)."""
        samples = {"ev_route": {"task": "remote start"}, "ev_skill": {}, "ev_search": {"query": "Reset"}, "ev_process": {},
                   "ev_action": {}, "ev_message": {"name": "Reset", "protocol": "ocpp-2.0.1"}, "ev_requirements": {},
                   "ev_variable": {}, "ev_type": {"name": "ReasonEnumType"}, "ev_equipment": {}, "ev_site_configuration": {}, "ev_compare": {}, "ev_sources": {}, "ev_unavailable": {}, "ev_process_coverage": {"process": "cold-boot"}, "ev_process_validate": {"process": "cold-boot"}, "ev_tests": {"test_id": "TC_B_01_CS"}, "ev_requirement_tests": {"topics": ["cold-boot"]}, "ev_cite": {"tag": "[201-P2 §1.48]"},
                   "ev_cite_unknown": {"tag": "[NOPE §1]"}, "ev_check": {"text": "see [201-P2 B11.FR.06]"},
                   "ev_compare_versions": {"document": "201-P2"},
                   "ev_system_catalog": {}, "ev_roaming_partner": {}, "ev_system_endpoints": {"repository": "x"},
                   "ev_system_entities": {"repository": "x"}, "ev_system_compare": {"repository": "x", "old_commit": "abc1234"}, "ev_system_map": {"repository": "x"}, "ev_system_component": {"repository": "x", "component": "y"}, "ev_system_impact": {"repository": "x", "table": "t"}, "ev_audit_status": {"audit_run_id": "x"}, "ev_document_changes": {"document": "201-P2"},
                   "ev_related_requirements": {"document": "201-P2", "locator": "§1.48"},
                   "ev_graph": {"kind": "message", "key": "ocpp-2.0.1/Reset"},
                   "ev_trace": {"question": "requirements_with_errata"},
                   "ev_process_automaton": {"process": "cold-boot", "trace": ["power-up"]},
                   "ev_process_design": {"protocol": "ocpp-2.0.1", "messages": ["Authorize"]},
                   "ev_process_compare": {"process": "cold-boot", "definition": "stateDiagram-v2\n[*] --> power_up\npower_up --> [*]"},
                   "ev_process_test_cases": {"process": "cold-boot"},
                   "ev_impact": {"document": "201-P2", "locators": ["B01.FR.01"]},
                   "ev_check_ocpi_exchange": {"records": [{"method": "GET", "url": "https://x/ocpi/versions"}]},
                   "ev_reconcile_cdr": {"records": []},
                   "ev_ocpi_partner": {"version": "2.3.0", "compare_with": "2.2.1"},
                   "ev_check_trace": {"frames": [[2, "1", "Heartbeat", {}], [3, "1", {"currentTime": "2026-12-07T10:00:00Z"}]], "protocol": "ocpp-2.0.1"}}
        for name, args in samples.items():
            fn = getattr(ev_kb_mcp, name.replace("_unknown", "")).__wrapped__
            self.assertNotIn("status", fn(**args), name)

    def test_unavailable_standard_is_reported_in_the_status(self):
        r = self.call("ev_search", {"query": "parametry styków według EN IEC 62196-2"})
        self.assertEqual(r["status"], "unavailable")
        self.assertTrue(r["unavailable"])

    def test_database_tools_say_so_without_a_database(self):
        old = os.environ.pop("EV_DB_URL", None)
        try:
            r = self.call("ev_document_changes", {"document": "201-P2"})
        finally:
            if old:
                os.environ["EV_DB_URL"] = old
        self.assertEqual((r["status"], r["code"]), ("error", "NOT_CONFIGURED"))

    def test_local_only_tool_is_denied_on_the_shared_server(self):
        r = self.call("ev_compare", {})
        self.assertEqual((r["status"], r["code"]), ("denied", "POLICY_BLOCKED"))

    def test_provenance_carries_the_registered_hash(self):
        r = self.call("ev_process", {"id": "cold-boot"})
        self.assertTrue(r["provenance"])
        first = r["provenance"][0]
        self.assertEqual(first["usage_policy"], "paraphrase_only")
        self.assertEqual(len(first["content_hash"]), 64)


if __name__ == "__main__":
    unittest.main()
