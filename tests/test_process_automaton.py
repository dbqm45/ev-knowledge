"""Automaton, diagram and trace simulation of company process versions (evplatform/process/automaton.py, plan F5-02).
The library part runs when EV_DB_URL is set (CI)."""
import os
import sys
import unittest
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from evplatform.process import automaton as pa  # noqa: E402
from evplatform.process import definition as pdef  # noqa: E402

try:
    import psycopg
    from evplatform.db import importer as imp
    from evplatform.db import migrate as mg
    from evplatform.process import library as lib
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")

DIAGRAM = """stateDiagram-v2
state "Station boots" as boot
state "Wait: retry" as wait
[*] --> boot
boot --> accepted
boot --> wait
wait --> boot
accepted --> [*]
accepted --> charging
charging --> [*]
"""


class Graph(unittest.TestCase):
    def setUp(self):
        self.g = pdef.parse(DIAGRAM, "mermaid")

    def test_automaton(self):
        a = pa.automaton(self.g)
        self.assertEqual(a["initial"], ["boot"])
        self.assertEqual(a["accepting"], ["accepted", "charging"])
        self.assertEqual(a["branches"], [{"state": "accepted", "next": ["charging", "end"]},
                                         {"state": "boot", "next": ["accepted", "wait"]}])

    def test_mermaid_round_trip(self):
        text = pa.mermaid(self.g)
        self.assertIn('state "Wait - retry" as wait', text)
        self.assertEqual(pdef.digest(pdef.parse(text, "mermaid")),
                         pdef.digest({**self.g, "steps": {**self.g["steps"], "wait": {"name": "Wait - retry", "messages": []}}}))

    def test_simulation(self):
        sim = lambda t: pa.simulate(self.g, t)            # noqa: E731
        self.assertEqual(sim(["boot", "wait", "boot", "accepted"])["verdict"], "complete")
        self.assertEqual(sim(["boot", "accepted"])["may_continue"], ["charging"])
        inc = sim(["boot", "wait"])
        self.assertEqual((inc["verdict"], inc["next_possible"]), ("incomplete", ["boot"]))
        dev = sim(["boot", "charging"])
        self.assertEqual((dev["verdict"], dev["at_index"], dev["allowed"]), ("deviates", 1, ["accepted", "wait"]))
        self.assertEqual(sim(["accepted"])["allowed"], ["boot"])                  # the first step must follow the start
        self.assertEqual(sim(["nope"])["unknown_steps"], ["nope"])
        self.assertEqual(sim([])["verdict"], "incomplete")


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class Library(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "evu_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)
        imp.import_knowledge(cls.url, ROOT, keep=2)

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def test_stored_version_and_the_mcp_tool(self):
        with psycopg.connect(self.url, autocommit=True) as c:
            domain = c.execute("SELECT key FROM taxonomy.domains ORDER BY key LIMIT 1").fetchone()[0]
            lib.import_version(c, "acme-boot", "ACME boot", domain, DIAGRAM, "mermaid", "author@test")
            out = pa.for_version(c, "acme-boot", trace=["boot", "accepted", "charging"])
            self.assertEqual((out["version"], out["simulation"]["verdict"]), (1, "complete"))
            self.assertEqual(pa.for_version(c, "acme-boot", 7)["code"], "NOT_FOUND")
            ov = lib.overview(c, ROOT)
            self.assertEqual([(p["process"], [v["status"] for v in p["versions"]]) for p in ov], [("acme-boot", ["draft"])])
            self.assertEqual(ov[0]["validation"]["version"], 1)
            self.assertEqual(ov[0]["validation"]["failed"], [])
            self.assertGreater(ov[0]["validation"]["summary"]["unknown"], 0)          # a Mermaid version names no messages
        import ev_web
        saved = os.environ.get("EV_DB_URL")
        os.environ["EV_DB_URL"] = self.url
        try:
            st = ev_web.db_state("company-processes")
        finally:
            os.environ["EV_DB_URL"] = saved
        self.assertEqual((st["database"], [p["process"] for p in st["processes"]]), ("ok", ["acme-boot"]))
        try:
            import ev_kb_mcp
        except ImportError:  # pragma: no cover
            return
        saved = os.environ.get("EV_DB_URL")
        os.environ["EV_DB_URL"] = self.url
        try:
            out = ev_kb_mcp.ev_process_automaton("acme-boot", ["boot", "charging"])
            self.assertEqual((out["scope"], out["simulation"]["verdict"], out["status"]), ("company", "deviates", "ok"))
            self.assertNotIn("scope", ev_kb_mcp.ev_process_automaton("cold-boot"))        # the reference automaton
        finally:
            os.environ["EV_DB_URL"] = saved


if __name__ == "__main__":
    unittest.main()
