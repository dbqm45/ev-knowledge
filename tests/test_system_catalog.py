"""Tests of the catalog snapshots of company repositories (evplatform/system/catalog.py and queries.py, plan F7-05).
The repository is synthetic. The database part runs when EV_DB_URL is set (CI)."""
import json
import os
import shutil
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from evplatform.privacy.masking import Masker  # noqa: E402
from evplatform.system import catalog as cat  # noqa: E402

try:
    import psycopg
    from evplatform.db import migrate as mg
    from evplatform.system import queries as q
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")

OPENAPI = """openapi: 3.0.3
info: {title: Billing, version: "1"}
paths:
  /cdrs/{id}:
    get:
      operationId: getCdr
      parameters: [{name: id, in: path, schema: {type: string}}]
      responses: {'200': {description: ok}}
"""
SWAGGER = {"swagger": "2.0", "info": {"title": "Gateway", "version": "1"},
           "paths": {"/ocpp/{station}": {"get": {"operationId": "connect", "responses": {"101": {"description": "upgrade"}}}}}}
MIGRATION = """CREATE TABLE cdrs (id uuid PRIMARY KEY, station text NOT NULL, kwh numeric);
INSERT INTO cdrs VALUES ('00000000-0000-0000-0000-000000000001', 'CP-SECRET-ROW', 1);"""
APP_YML = "db:\n  host: example.com\n  password: hunter2\nfeature: on\n"


PEM_MARKER = " ".join(["-----BEGIN", "PRIVATE", "KEY-----"])      # built at run time: a synthetic file


def make_repo(d: Path) -> Path:
    (d / "billing" / "migrations").mkdir(parents=True)
    (d / "billing" / "pyproject.toml").write_text("[project]\nname='billing'\n")
    (d / "billing" / "api").mkdir()
    (d / "billing" / "api" / "openapi.yaml").write_text(OPENAPI)
    (d / "billing" / "migrations" / "0001_init.sql").write_text(MIGRATION)
    (d / "billing" / "application.yml").write_text(APP_YML)
    (d / "billing" / "secrets.pem").write_text(PEM_MARKER + "\n")        # never opened by the scan
    (d / "gateway").mkdir()
    (d / "gateway" / "package.json").write_text('{"name": "gateway"}')
    (d / "gateway" / "swagger.json").write_text(json.dumps(SWAGGER))
    (d / "gateway" / "node_modules" / "lib").mkdir(parents=True)
    (d / "gateway" / "node_modules" / "lib" / "openapi.yaml").write_text(OPENAPI)     # a dependency, not the service
    (d / "docs").mkdir()
    (d / "docs" / "readme.md").write_text("no service here")
    return d


def masker():
    return Masker(b"c" * 32, "test")


class Scan(unittest.TestCase):
    def test_components_endpoints_tables_and_config(self):
        with tempfile.TemporaryDirectory() as d:
            comps = {c["key"]: c for c in cat.scan(make_repo(Path(d)), masker())}
            self.assertEqual(sorted(comps), ["billing", "gateway"])                     # docs has no marker
            b, g = comps["billing"], comps["gateway"]
            self.assertEqual((b["language"], g["language"]), ("python", "javascript"))
            self.assertEqual([(e["method"], e["path"]) for e in b["endpoints"]], [("GET", "/cdrs/{id}")])
            self.assertEqual([(e["method"], e["path"]) for e in g["endpoints"]], [("GET", "/ocpp/{station}")])  # not node_modules
            self.assertEqual([c["name"] for c in b["tables"]["cdrs"]["columns"]], ["id", "station", "kwh"])
            values = {e["key"]: e["value"] for e in b["config"][0]["entries"]}
            self.assertEqual(values["db.password"], "[REDACTED:secret]")
            dumped = json.dumps(comps)
            for secret in ("hunter2", "CP-SECRET-ROW", "PRIVATE KEY"):
                self.assertNotIn(secret, dumped)

    def test_without_a_masker_configuration_is_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            b = {c["key"]: c for c in cat.scan(make_repo(Path(d)))}["billing"]
            self.assertEqual(b["config"], [])
            self.assertTrue(any("no masking key" in w for w in b["warnings"]))

    def test_a_repository_that_is_one_service(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "go.mod").write_text("module x\n")
            (Path(d) / "openapi.json").write_text(json.dumps({"openapi": "3.1.0", "info": {}, "paths": {}}))
            comps = cat.scan(Path(d))
            self.assertEqual([(c["key"], c["language"]) for c in comps], [(".", "go")])


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class Snapshots(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "evi_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def test_import_query_and_compare(self):
        with tempfile.TemporaryDirectory() as d, psycopg.connect(self.url, autocommit=True) as c:
            repo = make_repo(Path(d) / "csms")
            r1 = cat.import_snapshot(c, "csms", repo, "a" * 40, masker=masker())
            self.assertEqual((r1["status"], r1["components"], r1["endpoints"], r1["tables"]), ("READY", 2, 2, 1))
            self.assertEqual(cat.import_snapshot(c, "csms", repo, "a" * 40)["status"], "UNCHANGED")
            # the next commit: a new endpoint, a new column, the gateway removed
            (repo / "billing" / "api" / "openapi.yaml").write_text(OPENAPI + """  /cdrs:
    post:
      operationId: addCdr
      responses: {'201': {description: created}}
""")
            (repo / "billing" / "migrations" / "0002_tariff.sql").write_text("ALTER TABLE cdrs ADD COLUMN tariff text;")
            shutil.rmtree(repo / "gateway")
            r2 = cat.import_snapshot(c, "csms", repo, "b" * 40, masker=masker())
            self.assertEqual(r2["status"], "READY")

            c.execute("SET default_transaction_read_only = on")                         # the tools read only
            ov = q.overview(c)
            self.assertEqual(ov["repositories"], [{"repository": "csms", "snapshots": 2, "latest": ov["repositories"][0]["latest"]}])
            now = q.overview(c, "csms")
            self.assertEqual((now["commit"], [x["component"] for x in now["components"]]), ("b" * 40, ["billing"]))
            old = q.overview(c, "csms", "aaaaaaa")
            self.assertEqual([x["component"] for x in old["components"]], ["billing", "gateway"])
            self.assertEqual([e["path"] for e in q.endpoints(c, "csms", "cdr")["endpoints"]], ["/cdrs", "/cdrs/{id}"])
            ent = q.entities(c, "csms", "tariff")["entities"]
            self.assertEqual([e["table"] for e in ent], ["cdrs"])
            diff = q.compare(c, "csms", "aaaa")
            self.assertEqual(diff["components"], {"added": [], "removed": ["gateway"]})
            self.assertEqual(diff["endpoints"]["added"], [{"component": "billing", "method": "POST", "path": "/cdrs"}])
            self.assertEqual(diff["tables"]["changed"][0]["added"], ["tariff"])
            self.assertEqual(q.overview(c, "nope")["code"], "NOT_FOUND")
            self.assertNotIn("hunter2", json.dumps([ov, now, old, diff, ent]))

    def test_a_snapshot_needs_a_commit(self):
        with tempfile.TemporaryDirectory() as d, psycopg.connect(self.url, autocommit=True) as c:
            with self.assertRaises(ValueError):
                cat.import_snapshot(c, "x", make_repo(Path(d)), "main")


if __name__ == "__main__":
    unittest.main()
