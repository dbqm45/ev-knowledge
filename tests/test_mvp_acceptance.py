"""MVP acceptance tests (plan MVP-4, F4-09, F5-04, F5-05): the version mix-up test, the "do not invent" test and the
tool surface. They run on the files backend, and again on the database backend when EV_DB_URL is set (CI)."""
import asyncio
import os
import sys
import unittest
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import ev_kb_model  # noqa: E402

try:
    from mcp import Client
    import ev_kb_mcp
    HAVE_MCP = True
except ImportError:  # pragma: no cover
    HAVE_MCP = False
try:
    import psycopg
    from evplatform.db import importer as imp
    from evplatform.db import migrate as mg
    from evplatform.knowledge import model as dbmodel
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")

FORBIDDEN_WORDS = ("sql", "shell", "exec", "http", "fetch", "download", "write", "delete", "update_", "create_", "approve")


@unittest.skipUnless(HAVE_MCP, "mcp 2.x package is missing")
class Acceptance:
    """Shared checks; the subclasses choose the backend."""

    def test_a_message_asked_in_the_wrong_version_is_not_found(self):
        r = ev_kb_mcp.ev_message(name="TransactionEvent", protocol="ocpp-1.6")        # exists in 2.0.1 and 2.1 only
        self.assertEqual(r["status"], "not_found")
        self.assertNotIn("messages", r)

    def test_a_message_in_several_versions_is_labelled_not_merged(self):
        r = ev_kb_mcp.ev_message(name="BootNotification")
        ids = [m["id"] for m in r["messages"]]
        self.assertIn("ocpp-1.6/BootNotification", ids)
        self.assertIn("ocpp-2.0.1/BootNotification", ids)
        only = ev_kb_mcp.ev_message(name="BootNotification", protocol="ocpp-1.6")
        self.assertEqual([m["id"] for m in only["messages"]], ["ocpp-1.6/BootNotification"])

    def test_an_unknown_message_is_not_invented(self):
        r = ev_kb_mcp.ev_message(name="NoSuchMessage", protocol="ocpp-2.0.1")
        self.assertEqual(r["status"], "not_found")
        self.assertNotIn("messages", r)

    def test_an_unknown_variable_gives_an_empty_list(self):
        r = ev_kb_mcp.ev_variable(query="NoSuchVariableAnywhere")
        self.assertFalse(r.get("variables"))

    def test_unknown_requirement_topic_is_not_found(self):
        r = ev_kb_mcp.ev_requirements(topic="no-such-topic")
        self.assertIn(r["status"], ("not_found", "error"))
        self.assertFalse(r.get("requirements"))

    def test_the_version_family_is_never_mixed_inside_a_process_variant(self):
        for pid in ev_kb_model.load_model(ROOT)["processes"]:
            r = ev_kb_mcp.ev_process_validate(process=pid)
            check = next(c for c in r["checks"] if c["check"] == "variant_does_not_mix_versions")
            self.assertEqual(check["result"], "pass", pid)

    def test_a_data_type_asked_in_the_wrong_version_is_not_found(self):
        r = ev_kb_mcp.ev_type(name="TriggerReasonEnumType", protocol="ocpp-1.6")       # a 2.0.1 and 2.1 type
        self.assertEqual(r["status"], "not_found")
        self.assertNotIn("types", r)
        self.assertIn("memory", r["note"])
        self.assertTrue(all(not s.startswith("ocpp-1.6/") for s in r.get("similar", [])))

    def test_enum_values_added_in_21_stay_out_of_201(self):
        """The base itself says which TriggerReason values 2.1 adds (a field note of TransactionEvent); each of them is
        in the 2.1 enum and absent from the 2.0.1 enum, so a 2.0.1 answer cannot pick them up."""
        msg = ev_kb_mcp.ev_message(name="TransactionEvent", protocol="ocpp-2.1")["messages"][0]
        note = next(f["note"] for f in msg["fields"] if f["name"] == "triggerReason")
        added = [v.strip() for v in note.split(":", 1)[1].split(",")]
        self.assertGreaterEqual(len(added), 1)

        def values(protocol):
            t = ev_kb_mcp.ev_type(name="TriggerReasonEnumType", protocol=protocol)["types"]
            self.assertEqual([x["protocol"] for x in t], [protocol])
            return {v["value"] for v in t[0]["values"]}
        v21, v201 = values("ocpp-2.1"), values("ocpp-2.0.1")
        self.assertTrue(set(added) <= v21, set(added) - v21)
        self.assertFalse(set(added) & v201)

    def test_an_unknown_data_type_or_variable_is_not_invented(self):
        r = ev_kb_mcp.ev_type(name="NoSuchEnumType", protocol="ocpp-2.1")
        self.assertEqual((r["status"], r.get("similar")), ("not_found", []))
        r = ev_kb_mcp.ev_variable(id="NoSuchCtrlr.NoSuchVariable")
        self.assertFalse(r.get("variables"))
        self.assertNotEqual(r.get("status"), "ok")


def _tx_frame(trigger: str) -> list:
    return [{"frame": [2, "1", "TransactionEvent", {"eventType": "Started", "seqNo": 0, "timestamp": "2026-01-01T00:00:00Z",
                                                    "triggerReason": trigger, "transactionInfo": {"transactionId": "t1"}}],
             "direction": "to_csms"}, {"frame": [3, "1", {}], "direction": "to_station"}]


@unittest.skipUnless(HAVE_MCP, "mcp 2.x package is missing")
class TestParametersInTraces(unittest.TestCase):
    """A value of the wrong version, or one that no version has, is reported in a trace, never accepted."""

    def enum_findings(self, trigger, protocol):
        r = ev_kb_mcp.ev_check_trace(frames=_tx_frame(trigger), protocol=protocol)
        # the `type` rule without local schemas (CI), the `schema` rule with them; both name the field in the key
        return [f for f in r["findings"] if f["key"].split(":", 1)[0] in ("type", "schema") and "triggerReason" in f["key"]]

    def test_a_21_value_is_valid_in_21_and_reported_in_201(self):
        self.assertEqual(self.enum_findings("TariffChanged", "ocpp-2.1"), [])
        self.assertTrue(self.enum_findings("TariffChanged", "ocpp-2.0.1"))

    def test_an_invented_value_is_reported_in_every_version(self):
        for protocol in ("ocpp-2.0.1", "ocpp-2.1"):
            self.assertTrue(self.enum_findings("ChargingFinishedByMagic", protocol), protocol)
            self.assertEqual(self.enum_findings("Authorized", protocol), [], protocol)


class TestFilesBackend(Acceptance, unittest.TestCase):
    def setUp(self):
        ev_kb_model.set_model_provider(None)

    def test_search_limit_is_clamped(self):
        r = ev_kb_mcp.ev_search(query="OCPP transaction", limit=1000)
        self.assertLessEqual(len(r["hits"]), 20)

    def test_nonsense_query_returns_an_empty_result_with_a_note(self):
        r = ev_kb_mcp.ev_search(query="zzzqqqxxx")
        self.assertEqual((r["status"], r["hits"]), ("not_found", []))
        self.assertTrue(r["note"])


@unittest.skipUnless(HAVE_MCP and HAVE_PSYCOPG and DB_URL, "needs mcp, psycopg and EV_DB_URL")
class TestDatabaseBackend(Acceptance, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "evi_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)
        imp.import_knowledge(cls.url, ROOT, keep=2)
        ev_kb_model.set_model_provider(dbmodel.provider(cls.url))

    @classmethod
    def tearDownClass(cls):
        ev_kb_model.set_model_provider(None)
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')


@unittest.skipUnless(HAVE_MCP, "mcp 2.x package is missing")
class TestToolSurface(unittest.TestCase):
    def tools(self):
        async def go():
            async with Client(ev_kb_mcp.server) as c:
                return (await c.list_tools()).tools
        return asyncio.run(go())

    def test_no_tool_can_write_run_a_shell_or_fetch_a_url(self):
        for t in self.tools():
            for word in FORBIDDEN_WORDS:
                self.assertNotIn(word, t.name, t.name)
            self.assertTrue(t.annotations.read_only_hint, t.name)

    def test_every_tool_description_stays_short_enough_for_a_client(self):
        for t in self.tools():
            self.assertLess(len(t.description or ""), 2500, t.name)


if __name__ == "__main__":
    unittest.main()
