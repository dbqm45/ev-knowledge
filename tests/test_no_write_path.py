"""No path lets a tool modify a CPMS or the platform state (plan F8-09).

Complements tests/test_mcp_security.py::TestNoPathToCpms (annotations, network clients, programs, settings): here every
published tool is called against a real database, with ordinary and hostile arguments, and the whole database must be
unchanged afterwards; and the audit code (phase 8) may write only to the `audit` schema and reaches no network. The
database part runs when EV_DB_URL is set.
"""
import ast
import asyncio
import os
import re
import sys
import unittest
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

try:
    from mcp import Client
    import ev_kb_mcp
    from test_mcp_security import NETWORK, reachable_modules, tool_list
    HAVE_MCP = True
except ImportError:  # pragma: no cover
    HAVE_MCP = False
try:
    import psycopg
    from evplatform.db import importer as imp
    from evplatform.db import migrate as mg
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")

HOSTILE = "x'); DROP TABLE knowledge.entities; UPDATE source.source_versions SET status = 'current'; --"
# Arguments for every published tool: ordinary ones and, where a tool takes free text, hostile ones. A new tool must be
# added here (test_every_tool_is_exercised), so it is called against the database before it ships.
CALLS = {
    "ev_route": [{"task": "remote start"}, {"task": HOSTILE}],
    "ev_skill": [{}],
    "ev_search": [{"query": "BootNotification", "protocol": "OCPP", "version": "2.0.1"}, {"query": HOSTILE}],
    "ev_process": [{}, {"id": "cold-boot"}, {"query": HOSTILE}],
    "ev_action": [{}],
    "ev_message": [{"name": "Reset", "protocol": "ocpp-2.0.1"}, {"name": HOSTILE}],
    "ev_requirements": [{}, {"topic": HOSTILE}],
    "ev_variable": [{}],
    "ev_type": [{"name": "ReasonEnumType"}, {"name": HOSTILE}],
    "ev_equipment": [{}, {"id": "evse"}, {"query": HOSTILE}],
    "ev_site_configuration": [{}, {"id": "local-controller"}, {"id": HOSTILE}],
    "ev_sources": [{}],
    "ev_unavailable": [{}],
    "ev_process_coverage": [{"process": "cold-boot"}],
    "ev_process_automaton": [{"process": "cold-boot", "trace": ["power-up"]}],
    "ev_process_design": [{"protocol": "ocpp-2.0.1", "messages": ["Authorize"]}],
    "ev_process_compare": [{"process": "cold-boot", "definition": "stateDiagram-v2\n[*] --> power_up\npower_up --> [*]"}],
    "ev_process_test_cases": [{"process": "cold-boot"}],
    "ev_process_validate": [{"process": "cold-boot"}],
    "ev_tests": [{}, {"query": HOSTILE}],
    "ev_requirement_tests": [{"topics": ["cold-boot"]}],
    "ev_trace": [{"question": "requirements_with_errata"}],
    "ev_compare_versions": [{"document": "201-P2"}, {"document": HOSTILE}],
    "ev_system_catalog": [{}, {"repository": HOSTILE}],
    "ev_roaming_partner": [{}, {"partner": HOSTILE}],
    "ev_system_endpoints": [{"repository": "x", "query": HOSTILE}],
    "ev_system_entities": [{"repository": "x", "query": HOSTILE}],
    "ev_system_compare": [{"repository": "x", "old_commit": HOSTILE}],
    "ev_audit_status": [{"audit_run_id": HOSTILE}],
    "ev_system_map": [{"repository": HOSTILE}],
    "ev_system_component": [{"repository": "x", "component": HOSTILE}],
    "ev_system_impact": [{"repository": "x", "table": HOSTILE}, {"repository": "x", "endpoint": HOSTILE}],
    "ev_document_changes": [{"document": "201-P2"}],
    "ev_related_requirements": [{"document": "201-P2", "locator": "§1.48"}, {"document": "201-P2", "locator": HOSTILE}],
    "ev_impact": [{"document": "201-P2", "locators": ["B01.FR.01"]}, {"document": "201-P2", "locators": [HOSTILE]},
                  {"document": HOSTILE}],
    "ev_check_trace": [{"frames": [[2, "1", "Heartbeat", {}], [3, "1", {"currentTime": "2026-12-07T10:00:00Z"}]], "protocol": "ocpp-2.0.1", "process": "cold-boot"},
                       {"frames": [[2, "x", HOSTILE, {"idTag": HOSTILE}]], "protocol": "ocpp-1.6"}],
    "ev_check_ocpi_exchange": [{"records": [{"method": "PUT", "url": HOSTILE, "request": {"uid": HOSTILE}}],
                                "endpoints": [{"identifier": "tokens", "role": "RECEIVER", "url": HOSTILE}]}],
    "ev_reconcile_cdr": [{"records": [{"method": "POST", "url": HOSTILE, "request": {"id": HOSTILE}}],
                          "links": [{"transaction_id": HOSTILE, "cdr_id": HOSTILE}]}],
    "ev_ocpi_partner": [{}, {"version": "2.2.1", "details": {"version": HOSTILE, "endpoints": [{"identifier": HOSTILE}]}}],
    "ev_graph": [{"kind": "message", "key": "ocpp-2.0.1/Reset"}, {"kind": "message", "key": HOSTILE}],
    "ev_compare": [{}],
    "ev_cite": [{"tag": "[201-P2 §1.48]"}, {"tag": HOSTILE}],
    "ev_confidential_check": [{"terms": ["Authorize"]}],
    "ev_check": [{"text": "see [201-P2 B11.FR.06]"}, {"text": HOSTILE, "answer": True}],
}

SNAPSHOT_SQL = """
SELECT n.nspname || '.' || c.relname
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'p') AND n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg_toast%'
ORDER BY 1"""


def snapshot(conn) -> dict:
    """Every table with its row count and a hash of its rows, plus the set of tables and functions."""
    out = {}
    for (table,) in conn.execute(SNAPSHOT_SQL).fetchall():
        out[table] = conn.execute(f"SELECT count(*), md5(coalesce(string_agg(t::text, '|' ORDER BY t::text), '')) "
                                  f"FROM {table} t").fetchone()
    out["functions"] = conn.execute("SELECT md5(string_agg(p.oid::regprocedure::text, ',' ORDER BY 1)) FROM pg_proc p "
                                    "JOIN pg_namespace n ON n.oid = p.pronamespace "
                                    "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')").fetchone()
    return out


@unittest.skipUnless(HAVE_MCP, "mcp 2.x package is missing")
class Coverage(unittest.TestCase):
    def test_every_tool_is_exercised(self):
        self.assertEqual({t.name for t in tool_list(ev_kb_mcp.server)}, set(CALLS))

    def test_the_site_server_is_inside_the_scanned_code(self):
        """The network, program and settings checks of test_mcp_security cover the site server too (`/` next to `/mcp`)."""
        self.assertIn("ev_web", reachable_modules())


class AuditCode(unittest.TestCase):
    """Phase 8 code writes findings only: no network, no program, and SQL writes only to the `audit` schema."""
    WRITE = re.compile(r"\b(?<!FOR )(INSERT\s+INTO|UPDATE|DELETE\s+FROM|TRUNCATE|ALTER\s+TABLE|DROP\s+\w+|CREATE\s+\w+)\s+([\w.]+)",
                       re.IGNORECASE)

    def files(self):
        files = sorted((ROOT / "evplatform" / "audit").glob("*.py"))
        self.assertTrue(files)
        return files

    def test_no_network_client_and_no_program(self):
        for path in self.files():
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                names = ([a.name for a in node.names] if isinstance(node, ast.Import) else
                         [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
                for n in names:
                    self.assertFalse(n in NETWORK or n.split(".")[0] in NETWORK | {"subprocess"}, f"{path.name}: {n}")

    def test_sql_writes_only_to_the_audit_schema(self):
        seen = 0
        for path in self.files():
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    for verb, target in self.WRITE.findall(node.value):
                        if verb.upper() == "UPDATE" and target.upper() == "SET":
                            continue
                        seen += 1
                        self.assertTrue(target.startswith("audit."), f"{path.name}: {verb} {target}")
        self.assertGreater(seen, 0, "the scan sees the writes")


@unittest.skipUnless(HAVE_MCP and HAVE_PSYCOPG and DB_URL, "needs mcp, psycopg and EV_DB_URL")
class Database(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "evw_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)
        imp.import_knowledge(cls.url, ROOT, keep=2)

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def test_no_tool_call_changes_the_database(self):
        saved = {k: os.environ.get(k) for k in ("EV_DB_URL", "EV_KB_BACKEND")}
        os.environ.update(EV_DB_URL=self.url, EV_KB_BACKEND="db")
        try:
            with psycopg.connect(self.url, autocommit=True) as c:
                before = snapshot(c)

            failed = []

            async def go():
                async with Client(ev_kb_mcp.server) as client:
                    for name, arg_sets in CALLS.items():
                        for i, args in enumerate(arg_sets):
                            try:
                                await client.call_tool(name, args)
                            except Exception as exc:  # a refused hostile argument is fine; an ordinary call must run
                                if i == 0:
                                    failed.append(f"{name}: {type(exc).__name__}: {exc}"[:300])
            asyncio.run(go())
            self.assertEqual(failed, [], "the ordinary call of every tool runs")
            with psycopg.connect(self.url, autocommit=True) as c:
                after = snapshot(c)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.assertGreater(len(before), 40)
        changed = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
        self.assertEqual(changed, [])


if __name__ == "__main__":
    unittest.main()
