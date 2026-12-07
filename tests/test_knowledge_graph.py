"""Relation graph of the index build (evplatform/knowledge/graph.py, F4-07). Runs when EV_DB_URL is set (CI)."""
import os
import sys
import unittest
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from evplatform.knowledge import graph  # noqa: E402

try:
    import psycopg
    from evplatform.db import importer as imp
    from evplatform.db import migrate as mg
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")


class Arguments(unittest.TestCase):
    def test_invalid_direction_and_depth_are_refused_before_a_query(self):
        self.assertIn("error", graph.related(None, "message", "x", direction="up"))
        self.assertIn("error", graph.related(None, "message", "x", depth=0))
        self.assertIn("error", graph.related(None, "message", "x", depth=graph.MAX_DEPTH + 1))


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class Database(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "evg_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)
        imp.import_knowledge(cls.url, ROOT, keep=2)
        cls.conn = psycopg.connect(cls.url, autocommit=True)
        cls.conn.execute("SET default_transaction_read_only = on")

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def test_incoming_edges_name_who_uses_a_message(self):
        r = graph.related(self.conn, "message", "ocpp-2.0.1/Reset", direction="in")
        self.assertIn({"from": "action:reset", "to": "message:ocpp-2.0.1/Reset", "type": "message"}, r["edges"])
        self.assertEqual(r["nodes"][0], {"kind": "message", "key": "ocpp-2.0.1/Reset", "title": r["nodes"][0]["title"],
                                         "depth": 0})
        self.assertTrue(all(n["depth"] <= 1 for n in r["nodes"]))

    def test_every_edge_is_an_explicit_reference_between_returned_nodes(self):
        r = graph.related(self.conn, "process", "ac-charging-rfid", depth=2)
        names = {f"{n['kind']}:{n['key']}" for n in r["nodes"]}
        self.assertTrue(r["edges"])
        for e in r["edges"]:
            self.assertIn(e["from"], names)
            self.assertIn(e["to"], names)
        stored = {t for (t,) in self.conn.execute("SELECT DISTINCT ref_type FROM knowledge.entity_refs")}
        self.assertLessEqual({e["type"] for e in r["edges"]}, stored)

    def test_depth_grows_the_graph_and_types_narrow_it(self):
        one = graph.related(self.conn, "process", "ac-charging-rfid", depth=1, direction="out")
        two = graph.related(self.conn, "process", "ac-charging-rfid", depth=2, direction="out")
        self.assertGreater(two["count"], one["count"])
        only = graph.related(self.conn, "process", "ac-charging-rfid", depth=2, direction="out", ref_types=["variable"])
        self.assertEqual({e["type"] for e in only["edges"]}, {"variable"})
        self.assertTrue(all(n["kind"] in ("process", "variable") for n in only["nodes"]))

    def test_each_node_appears_once_at_its_shortest_distance(self):
        r = graph.related(self.conn, "message", "ocpp-2.0.1/TransactionEvent", depth=graph.MAX_DEPTH)
        keys = [(n["kind"], n["key"]) for n in r["nodes"]]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual([n["depth"] for n in r["nodes"]], sorted(n["depth"] for n in r["nodes"]))
        self.assertLessEqual(r["count"], graph.MAX_NODES)

    def test_unknown_record(self):
        r = graph.related(self.conn, "message", "ocpp-9/Nope")
        self.assertIn("unknown record", r["error"])


if __name__ == "__main__":
    unittest.main()
