"""Tests of the database migrations (evplatform/db).

Offline checks run always (file names, checksums). Checks with the PostgreSQL parser run when `pglast` is installed.
Checks against a real database run when EV_DB_URL points to a PostgreSQL server where the user may create databases
(CI uses a pgvector service container); each test class works in its own temporary database.
"""
import os
import sys
import unittest
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from evplatform.db import migrate as mg  # noqa: E402

try:
    import pglast
    from pglast import ast as pgast
    HAVE_PGLAST = True
except ImportError:  # pragma: no cover
    HAVE_PGLAST = False

try:
    import psycopg
    from psycopg import errors as pgerr
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False

DB_URL = os.environ.get("EV_DB_URL", "")


class TestFiles(unittest.TestCase):
    def test_names_are_numbered_and_unique(self):
        migrations = mg.discover()
        self.assertGreaterEqual(len(migrations), 8)
        numbers = [m.version[:4] for m in migrations]
        self.assertEqual(numbers, sorted(numbers))
        self.assertEqual(len(numbers), len(set(numbers)))

    def test_only_the_vector_migration_is_optional(self):
        self.assertEqual([m.version for m in mg.discover() if m.optional], ["0090_optional_vector"])

    def test_checksum_ignores_line_endings(self):
        self.assertEqual(mg.checksum_of(b"a\r\nb\r\n"), mg.checksum_of(b"a\nb\n"))
        self.assertNotEqual(mg.checksum_of(b"a\n"), mg.checksum_of(b"b\n"))

    def test_bad_names_are_rejected(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "x.sql").write_text("select 1;", encoding="utf-8")
            with self.assertRaises(mg.MigrationError):
                mg.discover(Path(d))
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "0001_a.sql").write_text("select 1;", encoding="utf-8")
            (Path(d) / "0001_b.sql").write_text("select 1;", encoding="utf-8")
            with self.assertRaises(mg.MigrationError):
                mg.discover(Path(d))

    def test_no_data_destroying_statements(self):
        for m in mg.discover():
            text = m.sql.upper()
            self.assertNotIn("DROP TABLE", text, m.version)
            self.assertNotIn("TRUNCATE", text, m.version)


@unittest.skipUnless(HAVE_PGLAST, "pglast is not installed")
class TestSql(unittest.TestCase):
    def statements(self):
        for m in mg.discover():
            yield m, pglast.parse_sql(m.sql)

    def test_every_file_parses_as_postgresql(self):
        for m, stmts in self.statements():
            self.assertTrue(stmts, m.version)

    def test_every_table_has_a_primary_key(self):
        for m, stmts in self.statements():
            for rs in stmts:
                s = rs.stmt
                if not isinstance(s, pgast.CreateStmt):
                    continue
                has_pk = False
                for el in s.tableElts:
                    cons = el.constraints or [] if isinstance(el, pgast.ColumnDef) else [el]
                    has_pk |= any(isinstance(c, pgast.Constraint) and c.contype.name == "CONSTR_PRIMARY" for c in cons)
                self.assertTrue(has_pk, f"{m.version}: {s.relation.schemaname}.{s.relation.relname} has no primary key")

    def test_foreign_keys_point_to_tables_created_earlier(self):
        created: set[str] = set()
        for m, stmts in self.statements():
            for rs in stmts:
                s = rs.stmt
                if not isinstance(s, pgast.CreateStmt):
                    continue
                me = f"{s.relation.schemaname}.{s.relation.relname}"
                created.add(me)
                for el in s.tableElts:
                    cons = (el.constraints or []) if isinstance(el, pgast.ColumnDef) else [el]
                    for c in cons:
                        if isinstance(c, pgast.Constraint) and c.contype.name == "CONSTR_FOREIGN":
                            target = f"{c.pktable.schemaname}.{c.pktable.relname}"
                            self.assertIn(target, created, f"{m.version}: {me} references {target}, which does not exist yet")

    def test_every_table_is_in_a_known_schema(self):
        known = {"iam", "source", "taxonomy", "knowledge", "device", "architecture", "process", "runtime", "audit",
                 "eval", "ops", "chat"}
        for m, stmts in self.statements():
            for rs in stmts:
                if isinstance(rs.stmt, pgast.CreateStmt):
                    self.assertIn(rs.stmt.relation.schemaname, known, m.version)


def _admin_url_and_name():
    base, _, tail = DB_URL.rpartition("/")
    name = "evt_" + uuid.uuid4().hex[:12]
    return DB_URL, base + "/" + name, name


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class TestDatabase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.admin_url, cls.url, cls.name = _admin_url_and_name()
        with psycopg.connect(cls.admin_url, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        cls.applied = mg.migrate(cls.url)

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(cls.admin_url, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def conn(self):
        return psycopg.connect(self.url, autocommit=True)

    def test_all_required_migrations_were_applied_and_a_second_run_is_a_no_op(self):
        self.assertEqual(self.applied, [m.version for m in mg.discover() if not m.optional])
        self.assertEqual(mg.migrate(self.url), [])

    def test_a_changed_applied_file_is_refused(self):
        with self.conn() as c:
            c.execute("UPDATE public.schema_migrations SET checksum = 'x' WHERE version = '0003_taxonomy'")
        try:
            with self.assertRaises(mg.MigrationError):
                mg.migrate(self.url)
        finally:
            with self.conn() as c:
                good = next(m for m in mg.discover() if m.version == "0003_taxonomy").checksum
                c.execute("UPDATE public.schema_migrations SET checksum = %s WHERE version = '0003_taxonomy'", (good,))

    def test_roles_are_seeded(self):
        with self.conn() as c:
            names = {r[0] for r in c.execute("SELECT name FROM iam.roles")}
        self.assertEqual(names, {"reader", "auditor", "reviewer", "source_admin"})

    def test_expected_tables_exist(self):
        expected = {"source.sources", "source.document_sections", "knowledge.entities", "knowledge.requirements",
                    "architecture.repository_snapshots", "process.process_versions", "audit.audit_findings",
                    "audit.requirement_coverage", "ops.jobs", "eval.eval_runs", "chat.messages", "taxonomy.domains"}
        with self.conn() as c:
            have = {f"{r[0]}.{r[1]}" for r in c.execute(
                "SELECT table_schema, table_name FROM information_schema.tables WHERE table_type = 'BASE TABLE'")}
        self.assertLessEqual(expected, have)

    def test_check_constraints_reject_unknown_states(self):
        with self.conn() as c:
            with self.assertRaises(pgerr.CheckViolation):
                c.execute("INSERT INTO source.sources (id, source_key, registry_file, name, source_type, authority_level,"
                          " license_policy, update_frequency) VALUES (gen_random_uuid(), 'k', 'f', 'n', 't', 'invented', 'l', 'u')")
            with self.assertRaises(pgerr.CheckViolation):
                c.execute("INSERT INTO ops.jobs (id, job_type, status) VALUES (gen_random_uuid(), 'x', 'sleeping')")

    def test_only_one_current_index_build(self):
        with self.conn() as c:
            c.execute("INSERT INTO knowledge.index_builds (id, git_commit, counts, status)"
                      " VALUES (gen_random_uuid(), 'a', '{}', 'current')")
            try:
                with self.assertRaises(pgerr.UniqueViolation):
                    c.execute("INSERT INTO knowledge.index_builds (id, git_commit, counts, status)"
                              " VALUES (gen_random_uuid(), 'b', '{}', 'current')")
            finally:
                c.execute("DELETE FROM knowledge.index_builds")

    def test_requirement_uniqueness_for_standard_and_internal_scope(self):
        with self.conn() as c:
            build = c.execute("INSERT INTO knowledge.index_builds (id, git_commit, counts, status)"
                              " VALUES (gen_random_uuid(), 'a', '{}', 'building') RETURNING id").fetchone()[0]
            ent = c.execute("INSERT INTO knowledge.entities (id, build_id, kind, key, body, path)"
                            " VALUES (gen_random_uuid(), %s, 'requirement', 'r.01', '{}', 'p') RETURNING id", (build,)).fetchone()[0]
            proto = c.execute("INSERT INTO knowledge.protocols (id, name) VALUES (gen_random_uuid(), 'OCPP') RETURNING id").fetchone()[0]
            pv = c.execute("INSERT INTO knowledge.protocol_versions (id, protocol_id, version_label, edition, status)"
                           " VALUES (gen_random_uuid(), %s, '2.0.1', 'Edition 4', 'current') RETURNING id", (proto,)).fetchone()[0]
            ins = ("INSERT INTO knowledge.requirements (id, entity_id, topic, req_key, scope, protocol_version_id,"
                   " paraphrase, kind) VALUES (gen_random_uuid(), %s, 't', %s, %s, %s, 'p', 'must')")
            try:
                c.execute(ins, (ent, "r.01", "standard", pv))
                with self.assertRaises(pgerr.UniqueViolation):
                    c.execute(ins, (ent, "r.01", "standard", pv))
                with self.assertRaises(pgerr.CheckViolation):          # a standard requirement needs a protocol version
                    c.execute(ins, (ent, "r.02", "standard", None))
                c.execute(ins, (ent, "x.01", "internal", None))
                with self.assertRaises(pgerr.UniqueViolation):         # internal keys are unique without a version
                    c.execute(ins, (ent, "x.01", "internal", None))
                with self.assertRaises(pgerr.CheckViolation):          # artifacts are limited to three values
                    c.execute("INSERT INTO knowledge.requirements (id, entity_id, topic, req_key, scope, protocol_version_id,"
                              " paraphrase, kind, artifacts) VALUES (gen_random_uuid(), %s, 't', 'z', 'internal', NULL, 'p',"
                              " 'must', ARRAY['bad'])", (ent,))
            finally:
                for table in ("knowledge.requirements", "knowledge.entities", "knowledge.index_builds",
                              "knowledge.protocol_versions", "knowledge.protocols"):
                    c.execute(f"DELETE FROM {table}")

    def test_foreign_keys_are_enforced(self):
        with self.conn() as c:
            with self.assertRaises(pgerr.ForeignKeyViolation):
                c.execute("INSERT INTO audit.audit_run_snapshots (audit_run_id, snapshot_id)"
                          " VALUES (gen_random_uuid(), gen_random_uuid())")

    def test_full_text_index_works(self):
        with self.conn() as c:
            build = c.execute("INSERT INTO knowledge.index_builds (id, git_commit, counts, status)"
                              " VALUES (gen_random_uuid(), 'a', '{}', 'building') RETURNING id").fetchone()[0]
            try:
                c.execute("INSERT INTO knowledge.entities (id, build_id, kind, key, title, body, path, search_vector)"
                          " VALUES (gen_random_uuid(), %s, 'message', 'ocpp-2.0.1/Reset', 'Reset request', '{}', 'p',"
                          " to_tsvector('simple', 'Reset request restarts the station'))", (build,))
                rows = c.execute("SELECT key FROM knowledge.entities WHERE search_vector @@ plainto_tsquery('simple', 'restarts')").fetchall()
                self.assertEqual(rows, [("ocpp-2.0.1/Reset",)])
            finally:
                c.execute("DELETE FROM knowledge.entities")
                c.execute("DELETE FROM knowledge.index_builds")


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class TestVector(unittest.TestCase):
    def test_optional_vector_migration(self):
        admin, url, name = _admin_url_and_name()
        with psycopg.connect(admin, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{name}"')
        try:
            try:
                applied = mg.migrate(url, with_vector=True)
            except psycopg.errors.FeatureNotSupported:
                self.skipTest("the server has no pgvector extension")
            except psycopg.errors.UndefinedFile:
                self.skipTest("the server has no pgvector extension")
            self.assertIn("0090_optional_vector", applied)
            with psycopg.connect(url, autocommit=True) as c:
                c.execute("SELECT '[1,2,3]'::vector")
        finally:
            with psycopg.connect(admin, autocommit=True) as c:
                c.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


if __name__ == "__main__":
    unittest.main()
