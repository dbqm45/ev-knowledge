"""Component dependencies, map, profile and change impact over catalog snapshots (plan F7-09). The repository is
synthetic; the database part runs when EV_DB_URL is set (CI)."""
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

from evplatform.privacy.masking import Masker  # noqa: E402
from evplatform.system import catalog as cat  # noqa: E402
from evplatform.system import dependencies as deps  # noqa: E402

try:
    import psycopg
    from evplatform.db import migrate as mg
    from evplatform.system import queries as q
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")

BILLING_API = """openapi: 3.0.3
info: {title: Billing, version: "1"}
paths:
  /cdrs:
    post: {operationId: addCdr, responses: {'201': {description: created}}}
  /cdrs/{id}:
    get: {operationId: getCdr, responses: {'200': {description: ok}}}
"""


def make_repo(d: Path) -> Path:
    files = {
        "billing/pyproject.toml": "[project]\nname = 'billing'\ndependencies = ['requests>=2']\n",
        "billing/api/openapi.yaml": BILLING_API,
        "billing/migrations/0001.sql": "CREATE TABLE cdrs (id uuid PRIMARY KEY, kwh numeric);",
        "gateway/package.json": json.dumps({"name": "gateway", "dependencies": {"@csms/sessions": "^1.0.0", "ws": "8"}}),
        "gateway/config.yaml": "upstream:\n  billing_url: http://billing:8080\n  password: hunter2\n",
        "sessions/package.json": json.dumps({"name": "@csms/sessions"}),
        "sessions/migrations/0001.sql": "CREATE TABLE sessions (id uuid PRIMARY KEY, cdr_id uuid REFERENCES cdrs(id));",
        "sessions/config.yaml": "cdr_api: https://api.example.com/cdrs/42\n",
        "reporting/pyproject.toml": "[project]\nname = 'reporting'\n",
        "reporting/migrations/0001.sql": "CREATE TABLE cdrs (id uuid PRIMARY KEY);",
    }
    for rel, text in files.items():
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_text(text, encoding="utf-8")
    return d


def masker():
    return Masker(b"d" * 32, "test")


EXPECTED = [("billing", "reporting", "shares_table"), ("gateway", "billing", "calls_api"),
            ("gateway", "sessions", "declares_dependency"), ("sessions", "billing", "calls_api"),
            ("sessions", "billing", "references_table"), ("sessions", "reporting", "references_table")]


class Infer(unittest.TestCase):
    def test_edges_and_their_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            edges = deps.infer(cat.scan(make_repo(Path(d)), masker()))
        self.assertEqual([(e["source"], e["target"], e["type"]) for e in edges], EXPECTED)
        by = {(e["source"], e["target"], e["type"]): e for e in edges}
        self.assertEqual(by[("gateway", "billing", "calls_api")]["evidence"],
                         [{"file": "gateway/config.yaml", "key": "upstream.billing_url", "host": "billing"}])
        self.assertEqual(by[("sessions", "billing", "calls_api")]["evidence"][0]["endpoint"], "GET /cdrs/{id}")
        self.assertEqual(by[("gateway", "sessions", "declares_dependency")]["evidence"],
                         [{"manifest": "package.json", "package": "@csms/sessions"}])
        self.assertTrue(all(e["link_status"] == "inferred" for e in edges))
        self.assertNotIn("hunter2", json.dumps(edges))

    def test_without_configuration_only_migrations_and_manifests_count(self):
        with tempfile.TemporaryDirectory() as d:
            edges = deps.infer(cat.scan(make_repo(Path(d))))
        self.assertNotIn("calls_api", {e["type"] for e in edges})

    def test_an_ambiguous_path_is_not_a_dependency(self):
        comps = [{"key": k, "name": k, "endpoints": [{"method": "GET", "path": "/items/{id}"}], "tables": {}, "config": []}
                 for k in ("a", "b")]
        comps.append({"key": "c", "name": "c", "endpoints": [], "tables": {},
                      "config": [{"file": "c.yaml", "entries": [{"key": "u", "value": "https://x.example.com/items/1"}]}]})
        self.assertEqual(deps.infer(comps), [])


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class Queries(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "eva_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)
        cls.tmp = tempfile.TemporaryDirectory()
        repo = make_repo(Path(cls.tmp.name) / "csms")
        with psycopg.connect(cls.url, autocommit=True) as c:
            out = cat.import_snapshot(c, "csms", repo, "c" * 40, masker=masker())
            assert out["dependencies"] == len(EXPECTED), out
            (repo / "gateway" / "config.yaml").write_text("upstream: {}\n", encoding="utf-8")
            cat.import_snapshot(c, "csms", repo, "d" * 40, masker=masker())

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def conn(self):
        c = psycopg.connect(self.url, autocommit=True)
        c.execute("SET default_transaction_read_only = on")                          # the tools read only
        return c

    def test_map_and_profile(self):
        with self.conn() as c:
            m = q.component_map(c, "csms", "cccc")
            self.assertEqual([n["component"] for n in m["components"]], ["billing", "gateway", "reporting", "sessions"])
            self.assertEqual([(e["source"], e["target"], e["type"]) for e in m["dependencies"]], EXPECTED)
            p = q.component_profile(c, "csms", "billing", "cccc")
            self.assertEqual([e["path"] for e in p["endpoints"]], ["/cdrs", "/cdrs/{id}"])
            self.assertEqual(p["tables"], [{"table": "cdrs", "columns": 2}])
            self.assertEqual(sorted({e["source"] for e in p["used_by"]}), ["gateway", "sessions"])
            g = q.component_profile(c, "csms", "gateway", "cccc")
            self.assertEqual(g["configuration"], [{"file": "gateway/config.yaml",
                                                   "keys": ["upstream.billing_url", "upstream.password"]}])
            self.assertEqual(q.component_profile(c, "csms", "@csms/sessions")["code"], "NOT_FOUND")
            self.assertNotIn("hunter2", json.dumps([m, p, g]))

    def test_impact_of_an_endpoint_a_table_and_a_component(self):
        with self.conn() as c:
            ep = q.change_impact(c, "csms", endpoint="GET /cdrs/{id}", commit="cccc")
            self.assertEqual(ep["owners"], ["billing"])
            self.assertEqual({d["component"]: d["confidence"] for d in ep["direct"]},
                             {"sessions": "calls_this_endpoint", "gateway": "calls_the_owner"})
            tb = q.change_impact(c, "csms", table="cdrs", commit="cccc")
            self.assertEqual(tb["owners"], ["billing", "reporting"])
            self.assertEqual([d["component"] for d in tb["direct"]], ["sessions"])
            self.assertEqual(tb["indirect"], [{"component": "gateway", "distance": 2, "depends_on": "sessions",
                                               "type": "declares_dependency"}])
            co = q.change_impact(c, "csms", component="sessions", commit="cccc")
            self.assertEqual([d["component"] for d in co["direct"]], ["gateway"])
            self.assertEqual(q.change_impact(c, "csms", table="nope")["code"], "NOT_FOUND")
            self.assertEqual(q.change_impact(c, "csms", table="cdrs", component="x")["code"], "INVALID_ARGUMENT")

    def test_site_view_state(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import ev_web
        old = os.environ.get("EV_DB_URL")
        os.environ["EV_DB_URL"] = self.url
        try:
            st = ev_web.db_state("systems")
        finally:
            os.environ["EV_DB_URL"] = old
        self.assertEqual(st["database"], "ok")
        self.assertEqual([(r["repository"], r["commit"]) for r in st["repositories"]], [("csms", "d" * 40)])

    def test_compare_lists_dependency_changes(self):
        with self.conn() as c:
            diff = q.compare(c, "csms", "cccc")
            self.assertEqual(diff["dependencies"], {"added": [], "removed": [
                {"source": "gateway", "target": "billing", "type": "calls_api"}]})


if __name__ == "__main__":
    unittest.main()
