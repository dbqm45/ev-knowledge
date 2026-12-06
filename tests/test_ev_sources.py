"""Tests of the source register tools ev_sources and ev_unavailable (tools/ev_kb_model.py, tools/ev_kb_mcp.py)."""
import asyncio
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import ev_kb  # noqa: E402
import ev_kb_model as model  # noqa: E402

try:
    from mcp import Client
    import ev_kb_mcp
    HAVE_MCP = True
except ImportError:  # pragma: no cover
    HAVE_MCP = False


class TestSources(unittest.TestCase):
    def test_summary_lists_registries_and_counts_every_source(self):
        r = model.cmd_sources()
        self.assertEqual(r["total"], len(ev_kb.load_sources(ROOT)))
        self.assertEqual(sum(x["documents"] for x in r["registries"]), r["total"])
        self.assertIn("oca-ocpp.yaml", [x["registry"] for x in r["registries"]])
        self.assertEqual(r["unavailable_documents"], len(ev_kb.load_unavailable(ROOT)))

    def test_one_source_has_hash_licence_and_package_members(self):
        r = model.cmd_sources("201-P2")
        s = r["source"]
        self.assertEqual(s["id"], "201-P2")
        self.assertEqual(len(s["sha256"]), 64)
        self.assertTrue(s["licence"])
        self.assertIn("201-E", r["package_members"])
        self.assertNotIn("text", s)

    def test_unknown_source_suggests_similar_ids(self):
        r = model.cmd_sources("201-P22")
        self.assertIn("error", r)
        self.assertIn("201-P2", r["similar"])

    def test_registry_page_and_offset(self):
        first = model.cmd_sources(registry="oca-ocpp", limit=3)
        self.assertEqual(len(first["sources"]), 3)
        self.assertEqual(first["next_offset"], 3)
        second = model.cmd_sources(registry="oca-ocpp", limit=3, offset=3)
        self.assertFalse({x["id"] for x in first["sources"]} & {x["id"] for x in second["sources"]})
        self.assertEqual(first["total"], second["total"])

    def test_limit_is_bounded(self):
        self.assertEqual(model.cmd_sources(query="OCPP", limit=100000)["limit"], model.MAX_PAGE)

    def test_manual_delivery_is_reported(self):
        r = model.cmd_sources(query="modbus")
        self.assertTrue(r["sources"])
        self.assertTrue(all(x["delivery"] == "manual" for x in r["sources"]))


class TestUnavailable(unittest.TestCase):
    def test_register_lists_paid_standards_with_the_purchase_decision(self):
        r = model.cmd_unavailable()
        self.assertEqual(r["count"], len(ev_kb.load_unavailable(ROOT)))
        iso = [e for e in r["entries"] if "15118" in e["name"]]
        self.assertTrue(iso)
        self.assertEqual(iso[0]["access"], "paid")
        self.assertEqual(iso[0]["purchase"], "not-planned")
        self.assertIn("decision", r)

    def test_query_and_access_filters(self):
        self.assertTrue(all("15118" in e["name"] or "15118" in (e["topic"] or "") or "15118" in (e["note"] or "")
                            for e in model.cmd_unavailable(query="15118")["entries"]))
        blocked = model.cmd_unavailable(access="blocked")
        self.assertTrue(all(e["access"] == "blocked" for e in blocked["entries"]))
        self.assertIn("error", model.cmd_unavailable(access="nonsense"))

    def test_entries_have_no_id_and_cannot_be_cited(self):
        for e in model.cmd_unavailable()["entries"]:
            self.assertNotIn("id", e)

    def test_no_match_says_it_is_not_proof_of_availability(self):
        r = model.cmd_unavailable(query="zzzqqq")
        self.assertEqual(r["count"], 0)
        self.assertIn("does not mean", r["note"])


@unittest.skipUnless(HAVE_MCP, "mcp 2.x package is missing")
class TestTools(unittest.TestCase):
    def call(self, name, args):
        async def go():
            async with Client(ev_kb_mcp.server) as c:
                return await c.call_tool(name, args)
        return asyncio.run(go()).structured_content

    def test_tools_are_read_only_and_have_the_envelope(self):
        async def go():
            async with Client(ev_kb_mcp.server) as c:
                return {t.name: t for t in (await c.list_tools()).tools}
        tools = asyncio.run(go())
        for name in ("ev_sources", "ev_unavailable"):
            self.assertTrue(tools[name].annotations.read_only_hint)
        r = self.call("ev_sources", {})
        self.assertEqual(r["status"], "ok")
        self.assertIn("trace_id", r)

    def test_unknown_source_is_not_found(self):
        r = self.call("ev_sources", {"source": "NOPE-1"})
        self.assertEqual((r["status"], r["code"]), ("not_found", "NOT_FOUND"))

    def test_instructions_stay_within_the_limit_and_mention_the_tools(self):
        self.assertLessEqual(len(ev_kb_mcp.INSTRUCTIONS), ev_kb_mcp.INSTRUCTIONS_LIMIT)
        self.assertIn("ev_sources", ev_kb_mcp.INSTRUCTIONS)


if __name__ == "__main__":
    unittest.main()
