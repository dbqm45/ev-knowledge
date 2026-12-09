"""Tests of ev_process_coverage and ev_process_validate (tools/ev_process_check.py)."""
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import ev_process_check as pc  # noqa: E402

try:
    from mcp import Client
    import ev_kb_mcp
    HAVE_MCP = True
except ImportError:  # pragma: no cover
    HAVE_MCP = False


def msg(name, protocol, role, sender, receiver):
    return {"name": name, "protocol": protocol, "title": name, "role": role, "sender": sender, "receiver": receiver,
            "not_specified": ["x"], "sources": ["[201-P2 §1.1]"], "confidence": "verified", "last_verified": "2026-12-04"}


class Fixture(unittest.TestCase):
    """A small knowledge tree in a temporary directory (not the real knowledge base)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        for name, proto, role, snd, rcv in [("Boot", "ocpp-2.0.1", "request", "evse", "csms"),
                                            ("BootResponse", "ocpp-2.0.1", "response", "csms", "evse"),
                                            ("Old", "ocpp-1.6", "request", "evse", "csms")]:
            self.write(f"messages/{proto}/{name}.yaml", msg(name, proto, role, snd, rcv))
        self.write("requirements/boot.yaml", {"topic": "boot", "requirements": [
            {"id": "boot.01", "text": "a", "kind": "must", "artifacts": ["code"], "sources": ["[201-P2 B01.FR.01]"]},
            {"id": "boot.02", "text": "b", "kind": "should", "artifacts": ["code"], "sources": ["[201-P2 B01.FR.02]"]},
            {"id": "boot.03", "text": "c", "kind": "must", "artifacts": ["code"], "sources": ["[201-P2 B01.FR.09]"]}]})
        self.write("requirements/other.yaml", {"topic": "other", "requirements": [
            {"id": "other.01", "text": "d", "kind": "must", "artifacts": ["code"], "sources": ["[201-P2 B05.FR.01]"]}]})

    def write(self, rel, data):
        p = self.root / "knowledge" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")

    def process(self, steps, variants=None):
        self.write("processes/p.yaml", {"id": "p", "title": "P", "confidence": "verified", "last_verified": "2026-12-04",
                                        "actors": ["evse", "csms"], "steps": steps,
                                        "variants": variants or [{"id": "main", "title": "m", "condition": "c",
                                                                  "sequence": [s["id"] for s in steps], "sources": ["[201-P2 B01]"]}]})


class TestCoverage(Fixture):
    def setUp(self):
        super().setUp()
        self.process([
            {"id": "a", "name": "A", "boundary": "evse-csms", "sources": ["[201-P2 B01.FR.01]"]},
            {"id": "b", "name": "B", "boundary": "evse-csms", "sources": ["[201-P2 B01]"]}])

    def status(self, res, rid):
        return next(x["status"] for x in res["matrix"] if x["requirement"] == rid)

    def test_exact_locator_is_covered_and_section_is_partial(self):
        r = pc.cmd_process_coverage("p", root=self.root)
        self.assertEqual(self.status(r, "boot.01"), "covered")
        self.assertEqual(self.status(r, "boot.02"), "partial")
        self.assertEqual(self.status(r, "boot.03"), "partial")
        self.assertEqual(r["counts"], {"covered": 1, "partial": 2, "missing": 0, "unknown": 0})
        self.assertEqual(r["must_not_fully_covered"], ["boot.03"])

    def test_default_scope_leaves_out_requirements_the_process_does_not_cite(self):
        r = pc.cmd_process_coverage("p", root=self.root)
        self.assertNotIn("other.01", [x["requirement"] for x in r["matrix"]])

    def test_explicit_topic_shows_missing(self):
        r = pc.cmd_process_coverage("p", topics=["other"], root=self.root)
        self.assertEqual(self.status(r, "other.01"), "missing")

    def test_variant_limits_the_steps(self):
        self.process([{"id": "a", "name": "A", "boundary": "evse-csms", "sources": ["[201-P2 B01.FR.01]"]},
                      {"id": "b", "name": "B", "boundary": "evse-csms", "sources": ["[201-P2 B01]"]}],
                     [{"id": "v1", "title": "v", "condition": "c", "sequence": ["b"], "sources": ["[201-P2 B01]"]}])
        r = pc.cmd_process_coverage("p", variant="v1", topics=["boot"], root=self.root)
        self.assertEqual(self.status(r, "boot.01"), "partial")

    def test_unknown_process_variant_and_topic(self):
        self.assertIn("error", pc.cmd_process_coverage("zzz", root=self.root))
        self.assertIn("variants", pc.cmd_process_coverage("p", variant="zzz", root=self.root))
        self.assertIn("error", pc.cmd_process_coverage("p", topics=["zzz"], root=self.root))

    def test_unavailable_steps_are_listed_separately(self):
        self.process([{"id": "a", "name": "A", "boundary": "evse-csms", "sources": ["[201-P2 B01.FR.01]"]},
                      {"id": "c", "name": "C", "boundary": "ev-evse", "unavailable": ["ISO 15118"]}])
        r = pc.cmd_process_coverage("p", root=self.root)
        self.assertEqual(r["steps_depending_on_unavailable_documents"][0]["step"], "c")
        self.assertNotIn("unavailable", r)          # the envelope status stays ok: the coverage itself is complete


class TestValidate(Fixture):
    def checks(self, res):
        return {c["check"]: c for c in res["checks"]}

    def test_clean_process_passes(self):
        self.process([{"id": "a", "name": "A", "boundary": "evse-csms", "from": "evse", "to": "csms",
                       "protocols": ["ocpp-2.0.1"], "messages": ["ocpp-2.0.1/Boot", "ocpp-2.0.1/BootResponse"],
                       "sources": ["[201-P2 B01]"]}])
        r = pc.cmd_process_validate("p", root=self.root)
        self.assertEqual(r["summary"], {"pass": 6, "fail": 0, "unknown": 0})

    def test_missing_message_undeclared_protocol_and_mixed_versions_fail(self):
        self.process([
            {"id": "a", "name": "A", "boundary": "evse-csms", "protocols": ["ocpp-2.0.1"],
             "messages": ["ocpp-2.0.1/Nope", "ocpp-1.6/Old"], "sources": ["[201-P2 B01]"]},
            {"id": "b", "name": "B", "boundary": "evse-csms", "protocols": ["ocpp-1.6"], "sources": ["[201-P2 B01]"]},
            {"id": "c", "name": "C", "boundary": "evse-csms"}])
        c = self.checks(pc.cmd_process_validate("p", root=self.root))
        self.assertEqual(c["messages_exist"]["result"], "fail")
        self.assertEqual(c["message_protocol_declared"]["result"], "fail")
        self.assertEqual(c["variant_does_not_mix_versions"]["result"], "fail")
        self.assertEqual(c["steps_have_sources"]["result"], "fail")
        self.assertEqual(c["steps_have_sources"]["evidence"], [{"step": "c"}])

    def test_a_step_shared_by_two_versions_does_not_mix_them(self):
        both = {"boundary": "evse-csms", "protocols": ["ocpp-2.0.1", "ocpp-2.1"], "sources": ["[201-P2 B01]"]}
        self.process([dict(both, id="a", name="A"),
                      {"id": "b", "name": "B", "boundary": "evse-csms", "protocols": ["ocpp-2.0.1"],
                       "sources": ["[201-P2 B01]"]}])
        c = self.checks(pc.cmd_process_validate("p", root=self.root))
        self.assertEqual(c["variant_does_not_mix_versions"]["result"], "pass")     # 2.0.1 holds for every step
        self.process([dict(both, id="a", name="A"),
                      {"id": "b", "name": "B", "boundary": "evse-csms", "protocols": ["ocpp-2.1"],
                       "sources": ["[201-P2 B01]"]},
                      {"id": "c", "name": "C", "boundary": "evse-csms", "protocols": ["ocpp-2.0.1"],
                       "sources": ["[201-P2 B01]"]}])
        c = self.checks(pc.cmd_process_validate("p", root=self.root))
        self.assertEqual(c["variant_does_not_mix_versions"]["result"], "fail")
        self.assertEqual(c["variant_does_not_mix_versions"]["evidence"],
                         [{"variant": "main", "protocols": ["ocpp-2.0.1", "ocpp-2.1"]}])

    def test_direction_mismatch_and_unavailable_steps_are_unknown_not_fail(self):
        self.process([{"id": "a", "name": "A", "boundary": "evse-csms", "from": "csms", "to": "evse",
                       "protocols": ["ocpp-2.0.1"], "messages": ["ocpp-2.0.1/Boot"], "sources": ["[201-P2 B01]"]},
                      {"id": "b", "name": "B", "boundary": "ev-evse", "unavailable": ["IEC 61851-1"]}])
        r = pc.cmd_process_validate("p", root=self.root)
        c = self.checks(r)
        self.assertEqual(c["step_direction_matches_messages"]["result"], "unknown")
        self.assertEqual(c["steps_with_available_sources"]["result"], "unknown")
        self.assertEqual(r["summary"]["fail"], 0)

    def test_unknown_process(self):
        self.assertIn("error", pc.cmd_process_validate("zzz", root=self.root))


class TestRealKnowledge(unittest.TestCase):
    def test_every_reference_process_validates_without_failures(self):
        import ev_kb_model
        for pid in ev_kb_model.load_model(ROOT)["processes"]:
            r = pc.cmd_process_validate(pid, ROOT)
            self.assertEqual(r["summary"]["fail"], 0, f"{pid}: {[c for c in r['checks'] if c['result'] == 'fail']}")

    def test_cold_boot_cites_its_requirements(self):
        r = pc.cmd_process_coverage("cold-boot", root=ROOT)
        self.assertEqual(r["counts"]["missing"], 0)
        self.assertGreaterEqual(r["counts"]["covered"], 10)


@unittest.skipUnless(HAVE_MCP, "mcp 2.x package is missing")
class TestTools(unittest.TestCase):
    def call(self, name, args):
        async def go():
            async with Client(ev_kb_mcp.server) as c:
                return await c.call_tool(name, args)
        return asyncio.run(go()).structured_content

    def test_tools_have_the_envelope(self):
        r = self.call("ev_process_validate", {"process": "cold-boot"})
        self.assertEqual(r["status"], "ok")
        self.assertIn("trace_id", r)
        r = self.call("ev_process_coverage", {"process": "cold-boot"})
        self.assertEqual(r["status"], "ok")
        self.assertTrue(r["provenance"])

    def test_unknown_process_is_not_found(self):
        r = self.call("ev_process_coverage", {"process": "zzz"})
        self.assertEqual((r["status"], r["code"]), ("not_found", "NOT_FOUND"))

    def test_instructions_fit_and_mention_the_tools(self):
        self.assertLessEqual(len(ev_kb_mcp.INSTRUCTIONS), ev_kb_mcp.INSTRUCTIONS_LIMIT)
        self.assertIn("ev_process_coverage", ev_kb_mcp.INSTRUCTIONS)


if __name__ == "__main__":
    unittest.main()
