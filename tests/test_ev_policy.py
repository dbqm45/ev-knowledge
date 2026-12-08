"""Tool-call policy (plan F5-08, tools/ev_policy.py): allowlist per role and environment, fail closed, refusals logged
without arguments, and the server checks every call before the tool runs."""
import asyncio
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.dont_write_bytecode = True

import ev_envelope  # noqa: E402
import ev_policy  # noqa: E402

try:
    from mcp import Client
    import ev_kb_mcp
    HAVE_MCP = True
except ImportError:  # pragma: no cover
    HAVE_MCP = False

POLICY = {
    "environment": "staging", "role": "engineer",
    "roles": {"engineer": {"allow": ["ev_*"], "deny": ["ev_confidential_check"]},
              "viewer": {"allow": ["ev_search", "ev_cite"]}},
    "environments": {"staging": {}, "production": {"deny": ["ev_system_*"]}},
}


def policy(**over):
    p = ev_policy.parse(dict(POLICY), "test.yaml")
    for k, v in over.items():
        setattr(p, k, v)
    return p


class Decisions(unittest.TestCase):
    def test_no_policy_file_allows_everything(self):
        p = ev_policy.load({})
        self.assertIsNone(p.source)
        self.assertTrue(p.check("ev_confidential_check").allowed)

    def test_role_allowlist_and_deny(self):
        p = policy()
        self.assertTrue(p.check("ev_search").allowed)
        d = p.check("ev_confidential_check")
        self.assertFalse(d.allowed)
        self.assertIn("role engineer", d.reason)
        v = policy(role="viewer")
        self.assertTrue(v.check("ev_cite").allowed)
        self.assertIn("not on the allowlist", v.check("ev_system_catalog").reason)
        self.assertFalse(v.check("ev_search_extra").allowed)          # the whole name must match

    def test_environment_deny_wins_over_role_allow(self):
        d = policy(environment="production").check("ev_system_endpoints")
        self.assertFalse(d.allowed)
        self.assertIn("environment production", d.reason)
        self.assertTrue(policy(environment="production").check("ev_search").allowed)

    def test_unknown_role_or_environment_allows_nothing(self):
        self.assertFalse(policy(role="admin").check("ev_search").allowed)
        self.assertFalse(policy(environment="dev").check("ev_search").allowed)

    def test_invalid_files_are_refused(self):
        bad = [[], {"roles": {"r": {"allow": ["x"]}}}, {"environments": {"e": {}}, "roles": {}},
               {**POLICY, "extra": 1}, {**POLICY, "roles": {"r": {"allow": "ev_*"}}},
               {**POLICY, "roles": {"r": {"permit": ["ev_*"]}}},
               {**POLICY, "environments": {"staging": {"allow": ["ev_*"]}}}]
        for data in bad:
            with self.assertRaises(ev_policy.PolicyError, msg=data):
                ev_policy.parse(data)

    def test_load_with_overrides_and_fail_closed_at_start(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "policy.json"
            path.write_text(json.dumps(POLICY), encoding="utf-8")
            p = ev_policy.load({"EV_KB_POLICY": str(path), "EV_KB_ROLE": "viewer", "EV_KB_ENV": "production"})
            self.assertEqual((p.role, p.environment), ("viewer", "production"))
            with self.assertRaises(ev_policy.PolicyError):
                ev_policy.load({"EV_KB_POLICY": str(path), "EV_KB_ROLE": "admin"})
            yml = Path(d) / "policy.yaml"
            yml.write_text("environment: staging\nrole: viewer\nroles:\n  viewer: {allow: [ev_search]}\n"
                           "environments:\n  staging: {}\n", encoding="utf-8")
            self.assertTrue(ev_policy.load({"EV_KB_POLICY": str(yml)}).check("ev_search").allowed)

    def test_refusal_is_logged_without_arguments(self):
        with tempfile.TemporaryDirectory() as d:
            p = policy(role="viewer", log_path=str(Path(d) / "refusals.jsonl"))
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                out = p.refuse("ev_system_catalog", p.check("ev_system_catalog"))
            self.assertEqual(out["code"], "POLICY_BLOCKED")
            entry = json.loads((Path(d) / "refusals.jsonl").read_text(encoding="utf-8"))
            self.assertEqual(entry["tool"], "ev_system_catalog")
            self.assertEqual(set(entry), {"time", "event", "tool", "role", "environment", "reason"})
            self.assertEqual(json.loads(err.getvalue()), entry)
            self.assertEqual(ev_envelope.build("ev_system_catalog", out, {})["status"], "denied")


@unittest.skipUnless(HAVE_MCP, "needs the MCP SDK")
class Server(unittest.TestCase):
    def call(self, name, args):
        async def go():
            async with Client(ev_kb_mcp.server) as c:
                return await c.call_tool(name, args)
        return asyncio.run(go()).structured_content

    def test_every_call_passes_the_policy(self):
        saved = ev_kb_mcp.POLICY
        ev_kb_mcp.POLICY = policy(role="viewer")
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                refused = self.call("ev_route", {"task": "remote start"})
            self.assertEqual((refused["status"], refused["code"]), ("denied", "POLICY_BLOCKED"))
            self.assertIn("trace_id", refused)
            self.assertNotIn("skills", refused)                          # the tool did not run
            self.assertNotEqual(self.call("ev_search", {"query": "Reset"})["status"], "denied")
        finally:
            ev_kb_mcp.POLICY = saved
        self.assertNotEqual(self.call("ev_route", {"task": "remote start"})["status"], "denied")


if __name__ == "__main__":
    unittest.main()
