"""Tests of the readers of system artifacts (evplatform/system, plan F7-04): OpenAPI, SQL migrations, configuration.
All inputs are synthetic; the migration catalog is also compared with a database built from the platform's own
migrations when EV_DB_URL is set (CI)."""
import json
import os
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from evplatform.privacy.masking import Masker, MaskingKeyMissing  # noqa: E402
from evplatform.system import config as cfg  # noqa: E402
from evplatform.system import openapi as oa  # noqa: E402
from evplatform.system import sql_catalog as sq  # noqa: E402

try:
    import psycopg
    from evplatform.db import migrate as mg
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")

OPENAPI3 = """
openapi: 3.0.3
info: {title: Charging sessions, version: "1.2"}
security: [{bearer: []}]
paths:
  /sessions/{sessionId}:
    parameters:
      - {name: sessionId, in: path, schema: {type: string}}
    get:
      operationId: getSession
      tags: [sessions]
      parameters:
        - $ref: '#/components/parameters/Expand'
      responses:
        '200': {description: ok, content: {application/json: {schema: {$ref: '#/components/schemas/Session'}}}}
        '404': {description: missing}
    put:
      operationId: putSession
      security: []
      requestBody:
        required: true
        content: {application/json: {schema: {$ref: '#/components/schemas/Session'}}}
      responses: {'204': {description: done}}
  /tariffs:
    get:
      operationId: getSession
      deprecated: true
      parameters:
        - $ref: 'common.yaml#/components/parameters/Page'
        - {name: ghost, in: path, schema: {type: string}}
      responses: {'200': {description: ok, content: {application/json: {schema: {type: array, items: {$ref: '#/components/schemas/Tariff'}}}}}}
components:
  parameters:
    Expand: {name: expand, in: query, required: false, schema: {type: boolean}}
  schemas:
    Session: {type: object, required: [id], properties: {id: {type: string}, kwh: {type: number}}}
    Tariff: {type: object, properties: {code: {type: string}}}
"""

SWAGGER2 = {
    "swagger": "2.0", "info": {"title": "Legacy", "version": "0.9"}, "consumes": ["application/json"],
    "paths": {"/stations": {"post": {"operationId": "addStation",
                                     "parameters": [{"name": "body", "in": "body", "required": True,
                                                     "schema": {"$ref": "#/definitions/Station"}},
                                                    {"name": "dryRun", "in": "query", "type": "boolean"}],
                                     "responses": {"201": {"description": "created"}}}}},
    "definitions": {"Station": {"type": "object", "properties": {"id": {"type": "string"}}}},
}


class OpenAPI(unittest.TestCase):
    def test_openapi_3(self):
        r = oa.parse(oa.load(OPENAPI3))
        self.assertEqual((r["spec"], r["title"], r["version"]), ("openapi 3.0.3", "Charging sessions", "1.2"))
        get = next(e for e in r["endpoints"] if e["method"] == "GET" and e["path"] == "/sessions/{sessionId}")
        self.assertEqual([(p["in"], p["name"], p["required"]) for p in get["parameters"]],
                         [("path", "sessionId", True), ("query", "expand", False)])     # path-level and $ref parameters
        self.assertEqual((get["responses"], get["secured"], get["tags"]), (["200", "404"], True, ["sessions"]))
        put = next(e for e in r["endpoints"] if e["method"] == "PUT")
        self.assertEqual(put["request_body"], {"required": True, "content": {"application/json": "Session"}})
        self.assertFalse(put["secured"])                                              # `security: []` on the operation
        self.assertEqual([s["name"] for s in r["schemas"]], ["Session", "Tariff"])
        self.assertEqual(r["schemas"][0]["required"], ["id"])
        tariffs = next(e for e in r["endpoints"] if e["path"] == "/tariffs")
        self.assertTrue(tariffs["deprecated"])
        w = " | ".join(r["warnings"])
        self.assertIn("external reference 'common.yaml", w)                           # never fetched
        self.assertIn("'ghost' is not in the path", w)
        self.assertIn("operationId 'getSession' is used more than once", w)

    def test_swagger_2_body_parameter(self):
        r = oa.parse(json.loads(json.dumps(SWAGGER2)))
        e = r["endpoints"][0]
        self.assertEqual(e["request_body"], {"required": True, "content": {"application/json": "Station"}})
        self.assertEqual([p["name"] for p in e["parameters"]], ["dryRun"])
        self.assertEqual(r["schemas"][0]["properties"], ["id"])

    def test_not_a_definition(self):
        with self.assertRaises(ValueError):
            oa.parse({"info": {}})
        with self.assertRaises(ValueError):
            oa.parse([1, 2])


MIGRATION_1 = """
-- a comment with ; inside
CREATE SCHEMA billing;
CREATE TYPE billing.status AS ENUM ('open', 'it''s closed');
CREATE TABLE billing.invoices (
  id        uuid PRIMARY KEY,
  "Number"  text NOT NULL,                 /* quoted: keeps its case */
  amount    numeric(10, 2) DEFAULT 0,
  status    billing.status NOT NULL,
  note      text CHECK (note <> ';'),
  CONSTRAINT invoices_number_uq UNIQUE ("Number")
);
CREATE TABLE billing.lines (
  invoice_id uuid NOT NULL,
  pos        integer NOT NULL,
  sku        text,
  PRIMARY KEY (invoice_id, pos),
  FOREIGN KEY (invoice_id) REFERENCES billing.invoices (id)
);
CREATE INDEX lines_sku_idx ON billing.lines (lower(sku));
INSERT INTO billing.invoices (id, "Number", status) VALUES ('00000000-0000-0000-0000-000000000001', 'SECRET-123', 'open');
CREATE FUNCTION billing.touch() RETURNS trigger AS $$ BEGIN NEW.note := 'x;y'; RETURN NEW; END $$ LANGUAGE plpgsql;
"""
MIGRATION_2 = """
ALTER TABLE billing.invoices ADD COLUMN currency char(3) NOT NULL DEFAULT 'EUR', DROP COLUMN note;
ALTER TABLE billing.invoices ALTER COLUMN amount TYPE numeric(12, 2), ALTER COLUMN amount SET NOT NULL;
ALTER TABLE billing.lines RENAME COLUMN sku TO product_code;
ALTER TABLE billing.lines RENAME TO invoice_lines;
CREATE TABLE billing.tmp (x int);
DROP TABLE IF EXISTS billing.tmp;
UPDATE billing.invoices SET amount = 1;
VACUUM billing.invoices;
"""


class SqlCatalog(unittest.TestCase):
    def build(self, *texts):
        with tempfile.TemporaryDirectory() as d:
            files = []
            for i, t in enumerate(texts, 1):
                p = Path(d) / f"{i:04d}.sql"
                p.write_text(t, encoding="utf-8")
                files.append(p)
            return sq.build(files)

    def test_tables_columns_and_constraints(self):
        r = self.build(MIGRATION_1)
        inv = r["tables"]["billing.invoices"]
        cols = {c["name"]: c for c in inv["columns"]}
        self.assertEqual(list(cols), ["id", "Number", "amount", "status", "note"])
        self.assertEqual((cols["id"]["primary_key"], cols["id"]["nullable"]), (True, False))
        self.assertEqual((cols["amount"]["type"], cols["amount"]["has_default"]), ("numeric(10, 2)", True))
        self.assertEqual(inv["unique"], [["Number"]])
        self.assertEqual(inv["checks"], 0)                                        # a column CHECK stays in the column
        lines = r["tables"]["billing.lines"]
        self.assertEqual(lines["primary_key"], ["invoice_id", "pos"])
        self.assertEqual(lines["foreign_keys"], [{"columns": ["invoice_id"], "table": "billing.invoices", "ref_columns": ["id"]}])
        self.assertEqual(lines["indexes"][0]["columns"], ["lower(sku)"])
        self.assertEqual(r["enums"], {"billing.status": ["open", "it's closed"]})
        self.assertEqual((r["schemas"], r["data_statements_skipped"], r["warnings"]), (["billing"], 1, []))
        self.assertNotIn("SECRET-123", json.dumps(r))                             # record values are never read

    def test_migrations_apply_in_order(self):
        r = self.build(MIGRATION_1, MIGRATION_2)
        inv = {c["name"]: c for c in r["tables"]["billing.invoices"]["columns"]}
        self.assertNotIn("note", inv)
        self.assertEqual((inv["currency"]["nullable"], inv["currency"]["has_default"]), (False, True))
        self.assertEqual((inv["amount"]["type"], inv["amount"]["nullable"]), ("numeric(12, 2)", False))
        self.assertNotIn("billing.lines", r["tables"])
        self.assertIn("product_code", [c["name"] for c in r["tables"]["billing.invoice_lines"]["columns"]])
        self.assertNotIn("billing.tmp", r["tables"])
        self.assertEqual(r["data_statements_skipped"], 2)
        self.assertEqual(len(r["warnings"]), 1)                                   # VACUUM is reported, not guessed
        self.assertIn("vacuum", r["warnings"][0]["reason"])

    def test_statement_splitting(self):
        parts = sq.split_statements("SELECT ';'; -- x;\nSELECT $f$ a; b $f$; /* ; */ SELECT 1")
        self.assertEqual(len(parts), 3)

    @unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
    def test_catalog_of_the_platform_migrations_matches_the_database(self):
        base, _, _ = DB_URL.rpartition("/")
        name = "evi_" + uuid.uuid4().hex[:12]
        url = base + "/" + name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{name}"')
        try:
            mg.migrate(url)                                                        # without the optional migrations
            files = [m.path for m in mg.discover(ROOT / "evplatform" / "db" / "migrations") if not m.optional]
            r = sq.build(files)
            self.assertEqual(r["warnings"], [])
            with psycopg.connect(url) as c:
                rows = c.execute(
                    "SELECT table_schema || '.' || table_name, column_name, is_nullable FROM information_schema.columns "
                    "WHERE table_schema NOT IN ('pg_catalog', 'information_schema') "
                    "AND (table_schema, table_name) <> ('public', 'schema_migrations')").fetchall()
                pks = dict(c.execute(
                    "SELECT tc.table_schema || '.' || tc.table_name, array_agg(k.column_name::text ORDER BY k.ordinal_position) "
                    "FROM information_schema.table_constraints tc JOIN information_schema.key_column_usage k "
                    "USING (constraint_schema, constraint_name) WHERE tc.constraint_type = 'PRIMARY KEY' "
                    "AND tc.table_schema NOT IN ('pg_catalog', 'information_schema') AND tc.table_name <> 'schema_migrations' "
                    "GROUP BY 1").fetchall())
        finally:
            with psycopg.connect(DB_URL, autocommit=True) as c:
                c.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        db: dict[str, dict[str, bool]] = {}
        for t, col, nullable in rows:
            db.setdefault(t, {})[col] = nullable == "YES"
        mine = {t: {c["name"]: c["nullable"] for c in v["columns"]} for t, v in r["tables"].items()}
        self.assertEqual(mine, db)
        self.assertEqual({t: v["primary_key"] for t, v in r["tables"].items() if v["primary_key"]}, pks)


KEY = b"k" * 32


class Config(unittest.TestCase):
    def setUp(self):
        self.m = Masker(KEY, "test")

    def values(self, text, fmt):
        return {e["key"]: e["value"] for e in cfg.parse(text, fmt, self.m)["entries"]}

    def test_secrets_are_removed_and_keys_kept(self):
        text = json.dumps({"db": {"host": "db.internal", "port": 5432, "db_password": "hunter2",
                                  "url": "postgres://app:s3cr3t@example.com/app"},
                           "jwt_secret": "abc", "stripeApiKey": "sk_live_x", "features": ["a", "b"], "empty_token": "",
                           "ocpp": {"idTag": "04A1B2C3"}, "mssql": "Server=x;User Id=a;Password=p@ss;"})
        r = cfg.parse(text, "json", self.m)
        v = {e["key"]: e["value"] for e in r["entries"]}
        self.assertEqual((v["db.host"], v["db.port"], v["features[1]"]), ("db.internal", 5432, "b"))
        for k in ("db.db_password", "jwt_secret", "stripeApiKey"):
            self.assertEqual(v[k], "[REDACTED:secret]", k)
        self.assertEqual(v["db.url"], "postgres://app:[REDACTED:secret]@example.com/app")
        self.assertTrue(v["mssql"].startswith("Server=x;User Id=a;") and "[REDACTED:secret]" in v["mssql"])
        self.assertTrue(v["ocpp.idTag"].startswith("token:"))                     # pseudonym from the masker
        self.assertEqual(v["empty_token"], "")
        out = json.dumps(r)
        for secret in ("hunter2", "s3cr3t", "sk_live_x", "04A1B2C3", "p@ss"):
            self.assertNotIn(secret, out)
        self.assertEqual(r["redacted"], 6)

    def test_formats(self):
        self.assertEqual(self.values("export API_TOKEN='t0k'\nPORT=8080\n# c\n", "env"),
                         {"API_TOKEN": "[REDACTED:secret]", "PORT": "8080"})
        self.assertEqual(self.values("server.port=8080\nspring.datasource.password: pw\n", "properties"),
                         {"server.port": "8080", "spring.datasource.password": "[REDACTED:secret]"})
        self.assertEqual(self.values("[db]\nhost = x\npassword = pw\n", "ini"),
                         {"db.host": "x", "db.password": "[REDACTED:secret]"})
        self.assertEqual(self.values("[mq]\nurl = \"amqp://u:pw@example.com:5672\"\n", "toml"),
                         {"mq.url": "amqp://u:[REDACTED:secret]@example.com:5672"})
        self.assertEqual(self.values("a:\n  - b: 1\n", "yaml"), {"a[0].b": 1})

    def test_format_by_file_name_and_no_key_no_parsing(self):
        self.assertEqual(cfg.format_of(Path(".env.production")), "env")
        self.assertEqual(cfg.format_of(Path("app.yml")), "yaml")
        self.assertIsNone(cfg.format_of(Path("app.xml")))
        with self.assertRaises(MaskingKeyMissing):
            Masker(b"", "test")


if __name__ == "__main__":
    unittest.main()
