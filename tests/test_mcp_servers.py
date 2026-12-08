"""Tool groups by permission (plan F5-00, tools/ev_servers.py): each group publishes only its tools, the groups cover
every tool once, `all` stays the default, and a group server answers with the same envelope and policy."""
import asyncio
import contextlib
import io
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.dont_write_bytecode = True

import ev_servers  # noqa: E402

try:
    from mcp import Client
    import ev_kb_mcp
    import ev_policy
    HAVE_MCP = True
except ImportError:  # pragma: no cover
    HAVE_MCP = False


class Groups(unittest.TestCase):
    def test_group_of(self):
        self.assertEqual(ev_servers.group_of("ev_system_map"), "ev-system")
        self.assertEqual(ev_servers.group_of("ev_audit_status"), "ev-audit")
        self.assertEqual(ev_servers.group_of("ev_search"), "ev-knowledge")
        self.assertEqual(ev_servers.group_of("ev_systemic"), "ev-knowledge")
        with self.assertRaises(ValueError):
            ev_servers.select(["ev_search"], "ev-cpms")


@unittest.skipUnless(HAVE_MCP, "needs the MCP SDK")
class Servers(unittest.TestCase):
    def listing(self, server):
        async def go():
            async with Client(server) as c:
                return [t.name for t in (await c.list_tools()).tools], [p.name for p in (await c.list_prompts()).prompts]
        return asyncio.run(go())

    def test_each_group_lists_only_its_tools_and_together_they_cover_all(self):
        every, prompts = self.listing(ev_kb_mcp.server_for("all"))
        seen = []
        for group in ev_servers.SERVERS[1:]:
            tools, group_prompts = self.listing(ev_kb_mcp.server_for(group))
            self.assertTrue(tools, group)
            self.assertEqual({ev_servers.group_of(t) for t in tools}, {group})
            self.assertEqual(group_prompts, prompts if group == "ev-knowledge" else [])
            seen += tools
        self.assertEqual(sorted(seen), sorted(every))
        self.assertIs(ev_kb_mcp.server_for("all"), ev_kb_mcp.server)

    def test_remote_group_leaves_out_local_tools(self):
        tools, _ = self.listing(ev_kb_mcp.remote_server("ev-knowledge"))
        self.assertFalse(set(tools) & set(ev_kb_mcp.LOCAL_ONLY_TOOLS))
        self.assertEqual(sorted(self.listing(ev_kb_mcp.remote_server("ev-system"))[0]),
                         sorted(self.listing(ev_kb_mcp.server_for("ev-system"))[0]))

    def test_the_tool_list_follows_the_policy(self):
        saved = ev_kb_mcp.POLICY
        ev_kb_mcp.POLICY = ev_policy.parse({"environment": "e", "role": "viewer", "roles": {"viewer": {
            "allow": ["ev_search", "ev_cite", "ev_system_*"], "deny": ["ev_system_impact"]}}, "environments": {"e": {}}}, "test")
        try:
            self.assertEqual(sorted(self.listing(ev_kb_mcp.server_for("all"))[0]),
                             ["ev_cite", "ev_search", "ev_system_catalog", "ev_system_compare", "ev_system_component",
                              "ev_system_endpoints", "ev_system_entities", "ev_system_map"])
            self.assertEqual(self.listing(ev_kb_mcp.remote_server("ev-audit"))[0], [])
        finally:
            ev_kb_mcp.POLICY = saved

    def test_a_group_server_keeps_the_envelope_and_the_policy(self):
        saved, url = ev_kb_mcp.POLICY, os.environ.pop("EV_DB_URL", None)
        ev_kb_mcp.POLICY = ev_policy.parse({"environment": "e", "role": "r", "roles": {"r": {"allow": ["ev_system_*"]}},
                                            "environments": {"e": {"deny": ["ev_system_impact"]}}}, "test")

        def call(name, args, srv=None):
            async def go():
                async with Client(srv or ev_kb_mcp.server_for("ev-system")) as c:
                    return (await c.call_tool(name, args)).structured_content
            return asyncio.run(go())
        try:
            out = call("ev_system_map", {"repository": "x"})
            self.assertEqual((out["code"], "trace_id" in out), ("NOT_CONFIGURED", True))
            with contextlib.redirect_stderr(io.StringIO()):
                # hidden from the list of this role, and refused when called by name on a server that has it
                self.assertEqual(call("ev_system_impact", {"repository": "x", "table": "t"}, ev_kb_mcp.server)["status"],
                                 "denied")
        finally:
            ev_kb_mcp.POLICY = saved
            if url:
                os.environ["EV_DB_URL"] = url


if __name__ == "__main__":
    unittest.main()
