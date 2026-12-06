"""The database model must give the same answers as the files (evplatform/knowledge/model.py, MVP-1)."""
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
from evplatform.knowledge import model as dbmodel  # noqa: E402

try:
    import psycopg
    from evplatform.db import importer as imp
    from evplatform.db import migrate as mg
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")


class TestSeam(unittest.TestCase):
    def tearDown(self):
        ev_kb_model.set_model_provider(None)

    def test_provider_replaces_the_files_and_none_restores_them(self):
        fake = {"processes": {"x": {"id": "x"}}, "actions": {}, "messages": {}, "requirements": {}, "variables": {}}
        ev_kb_model.set_model_provider(lambda: fake)
        self.assertEqual(ev_kb_model.load_model(ROOT)["processes"], {"x": {"id": "x"}})
        ev_kb_model.set_model_provider(None)
        self.assertIn("cold-boot", ev_kb_model.load_model(ROOT)["processes"])

    def test_unreachable_database_is_model_unavailable(self):
        load = dbmodel.provider("postgresql://nobody@127.0.0.1:1/none")
        with self.assertRaises(dbmodel.ModelUnavailable):
            load()


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class TestDatabase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "evi_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)
        imp.import_knowledge(cls.url, ROOT, keep=2)
        cls.files = ev_kb_model.load_model(ROOT)
        with psycopg.connect(cls.url, autocommit=True) as c:
            cls.db = dbmodel.build_model(c)

    @classmethod
    def tearDownClass(cls):
        ev_kb_model.set_model_provider(None)
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def test_records_are_identical_to_the_files(self):
        for kind in ("processes", "actions", "messages", "variables"):
            self.assertEqual(set(self.db[kind]), set(self.files[kind]), kind)
            for key, data in self.files[kind].items():
                self.assertEqual(self.db[kind][key], data, f"{kind}/{key}")

    def test_requirements_keep_topics_order_and_top_level_fields(self):
        self.assertEqual(set(self.db["requirements"]), set(self.files["requirements"]))
        for topic, data in self.files["requirements"].items():
            got = self.db["requirements"][topic]
            self.assertEqual(got["requirements"], data["requirements"], topic)
            for field in ("title", "confidence", "last_verified"):
                self.assertEqual(got.get(field), data.get(field), f"{topic}.{field}")

    def test_tools_answer_the_same_from_either_backend(self):
        calls = [lambda: ev_kb_model.cmd_message("ocpp-2.0.1", "Reset", None, ROOT),
                 lambda: ev_kb_model.cmd_requirements(None, None, None, None, ROOT),
                 lambda: ev_kb_model.cmd_requirements("cold-boot", None, "must", None, ROOT),
                 lambda: ev_kb_model.cmd_process(None, None, None, ROOT),
                 lambda: ev_kb_model.cmd_variable(None, "Heartbeat", ROOT)]
        ev_kb_model.set_model_provider(None)
        expected = [c() for c in calls]
        ev_kb_model.set_model_provider(dbmodel.provider(self.url))
        self.assertEqual([c() for c in calls], expected)


if __name__ == "__main__":
    unittest.main()
