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

import ev_kb  # noqa: E402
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
        ev_kb_model.set_registers_provider(None)

    def test_provider_replaces_the_files_and_none_restores_them(self):
        fake = {"processes": {"x": {"id": "x"}}, "actions": {}, "messages": {}, "requirements": {}, "variables": {}}
        ev_kb_model.set_model_provider(lambda: fake)
        self.assertEqual(ev_kb_model.load_model(ROOT)["processes"], {"x": {"id": "x"}})
        ev_kb_model.set_model_provider(None)
        self.assertIn("cold-boot", ev_kb_model.load_model(ROOT)["processes"])

    def test_registers_provider_replaces_the_files_and_none_restores_them(self):
        reg = ev_kb_model.registers_from_files(ROOT)
        fake = dict(reg, sources=reg["sources"][:1], unavailable=[], skills=reg["skills"][:1])
        ev_kb_model.set_registers_provider(lambda: fake)
        try:
            self.assertEqual(list(ev_kb_model.registered_sources(ROOT)), [reg["sources"][0].id])
            self.assertEqual(ev_kb_model.cmd_unavailable("15118", None, ROOT)["count"], 0)
            self.assertEqual([s["skill"] for s in ev_kb_model.cmd_skill(None, None, ROOT)["skills"]], [fake["skills"][0]["skill"]])
        finally:
            ev_kb_model.set_registers_provider(None)
        self.assertGreater(len(ev_kb_model.registered_sources(ROOT)), 1)
        self.assertGreater(ev_kb_model.cmd_unavailable("15118", None, ROOT)["count"], 0)

    def test_skill_answers_match_the_file_reader(self):
        reg = ev_kb_model.registers_from_files(ROOT)
        calls = [(None, None), ("ev-ocpp-expert", None), ("ev-ocpp-expert", "SKILL.md"), ("nope", None),
                 ("ev-ocpp-expert", "missing.md")]
        name = next(s["skill"] for s in reg["skills"] if s["references"])
        calls.append((name, next(s for s in reg["skills"] if s["skill"] == name)["references"][0]))
        expected = [ev_kb_model.cmd_skill(n, f, ROOT) for n, f in calls]
        ev_kb_model.set_registers_provider(lambda: reg)
        try:
            self.assertEqual([ev_kb_model.cmd_skill(n, f, ROOT) for n, f in calls], expected)
            self.assertEqual(ev_kb_model.cmd_route("OCPP reset stacji", 5, ROOT), ev_kb.cmd_route("OCPP reset stacji", 5, ROOT))
        finally:
            ev_kb_model.set_registers_provider(None)

    def test_unreachable_database_is_model_unavailable(self):
        for make in (dbmodel.provider, dbmodel.registers_provider):
            with self.assertRaises(dbmodel.ModelUnavailable):
                make("postgresql://nobody@127.0.0.1:1/none")()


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
        cls.files_reg = ev_kb_model.registers_from_files(ROOT)
        with psycopg.connect(cls.url, autocommit=True) as c:
            cls.db = dbmodel.build_model(c)
            cls.db_reg = dbmodel.build_registers(c)

    @classmethod
    def tearDownClass(cls):
        ev_kb_model.set_model_provider(None)
        ev_kb_model.set_registers_provider(None)
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def test_records_are_identical_to_the_files(self):
        for kind in ("processes", "actions", "messages", "variables", "types", "equipment", "site-configurations"):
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
                 lambda: ev_kb_model.cmd_variable(None, "Heartbeat", ROOT),
                 lambda: ev_kb_model.cmd_message("ocpp-2.1", "TransactionEvent", None, ROOT),
                 lambda: ev_kb_model.cmd_type(None, None, None, ROOT),
                 lambda: ev_kb_model.cmd_type("ReasonEnumType", "ocpp-2.1", None, ROOT),
                 lambda: ev_kb_model.cmd_type(None, None, "stoppedReason", ROOT),
                 lambda: ev_kb_model.cmd_equipment("local-controller", None, None, ROOT),
                 lambda: ev_kb_model.cmd_site_configuration("multi-evse-station", None, ROOT)]
        ev_kb_model.set_model_provider(None)
        expected = [c() for c in calls]
        ev_kb_model.set_model_provider(dbmodel.provider(self.url))
        self.assertEqual([c() for c in calls], expected)

    def test_field_types_link_to_data_types(self):
        """G-015: a message and a class type link to the described types of their fields."""
        with psycopg.connect(self.url, autocommit=True) as c:
            rows = c.execute("SELECT f.key, t.key FROM knowledge.entity_refs r "
                             "JOIN knowledge.entities f ON f.id = r.from_entity JOIN knowledge.entities t ON t.id = r.to_entity "
                             "WHERE r.ref_type = 'data_type' AND f.build_id = (SELECT id FROM knowledge.index_builds "
                             "WHERE status = 'current')").fetchall()
        self.assertIn(("ocpp-2.0.1/TransactionEvent", "ocpp-2.0.1/TransactionType"), rows)
        self.assertIn(("ocpp-2.1/TransactionType", "ocpp-2.1/ReasonEnumType"), rows)
        self.assertNotIn(("ocpp-2.1/TransactionEvent", "ocpp-2.0.1/TransactionType"), rows)

    def test_site_configurations_link_to_equipment_and_processes(self):
        """G-059: a site configuration links to its equipment and processes; equipment to described variables."""
        with psycopg.connect(self.url, autocommit=True) as c:
            rows = c.execute("SELECT f.key, t.key, r.ref_type FROM knowledge.entity_refs r "
                             "JOIN knowledge.entities f ON f.id = r.from_entity JOIN knowledge.entities t ON t.id = r.to_entity "
                             "WHERE r.ref_type IN ('equipment', 'process', 'variable') AND f.kind IN ('equipment', 'site_configuration') "
                             "AND f.build_id = (SELECT id FROM knowledge.index_builds WHERE status = 'current')").fetchall()
        self.assertIn(("local-controller", "local-controller", "equipment"), rows)
        self.assertIn(("local-controller", "smart-charging-local-external", "process"), rows)
        self.assertIn(("evse", "EVSE.AllowReset", "variable"), rows)

    def test_registers_are_identical_to_the_files(self):
        """F2-10d: YAML -> database -> the structure the tools read, without differences."""
        self.assertEqual(self.db_reg["sources"], self.files_reg["sources"])         # Source dataclasses, registry order
        self.assertEqual(self.db_reg["unavailable"], self.files_reg["unavailable"])
        self.assertEqual(self.db_reg["taxonomy"], self.files_reg["taxonomy"])
        self.assertEqual(self.db_reg["skills"], self.files_reg["skills"])           # SKILL.md and every reference file

    def test_register_tools_answer_the_same_from_either_backend(self):
        skill = next(s for s in self.files_reg["skills"] if s["references"])
        calls = [lambda: ev_kb_model.cmd_sources(None, None, None, 50, 0, ROOT),
                 lambda: ev_kb_model.cmd_sources(None, "oca-ocpp", None, 5, 3, ROOT),
                 lambda: ev_kb_model.cmd_sources(None, None, "ocpi", 50, 0, ROOT),
                 lambda: ev_kb_model.cmd_sources("BNETZA-LIS", None, None, 50, 0, ROOT),
                 lambda: ev_kb_model.cmd_sources("no-such-id", None, None, 50, 0, ROOT),
                 lambda: ev_kb_model.cmd_unavailable(None, None, ROOT),
                 lambda: ev_kb_model.cmd_unavailable("15118", None, ROOT),
                 lambda: ev_kb_model.cmd_unavailable(None, "paid", ROOT),
                 lambda: ev_kb_model.cmd_skill(None, None, ROOT),
                 lambda: ev_kb_model.cmd_skill(skill["skill"], None, ROOT),
                 lambda: ev_kb_model.cmd_skill(skill["skill"], skill["references"][0], ROOT),
                 lambda: ev_kb_model.cmd_route("roaming OCPI tariffs", 5, ROOT),
                 lambda: ev_kb_model.cmd_route("rozliczenie sesji i CDR", 20, ROOT),
                 lambda: ev_kb_model.unavailable_matches("ISO 15118 i IEC 61851", ROOT),
                 lambda: ev_kb_model.cmd_process("cold-boot", None, None, ROOT)]             # unavailable details of steps
        ev_kb_model.set_model_provider(None)
        ev_kb_model.set_registers_provider(None)
        expected = [c() for c in calls]
        ev_kb_model.set_model_provider(dbmodel.provider(self.url))
        ev_kb_model.set_registers_provider(dbmodel.registers_provider(self.url))
        try:
            self.assertEqual([c() for c in calls], expected)
        finally:
            ev_kb_model.set_model_provider(None)
            ev_kb_model.set_registers_provider(None)


if __name__ == "__main__":
    unittest.main()
