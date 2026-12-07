"""Structural checks of the platform API contract docs/api/openapi.yaml (plan F2-06; stdlib unittest and PyYAML only).

- every $ref resolves and every operation has a unique operationId, a phase and roles;
- every endpoint of docs/specs/01-technical-architecture.md section 6 is in the contract;
- every operation that writes platform state requires an Idempotency-Key, except the signed Git webhook;
- the enumerations of states and roles equal the CHECK constraints and seeds of the database migrations;
- errors use the Problem Details media type and the stable error codes of the MCP envelope.
"""
import re
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONTRACT = ROOT / "docs" / "api" / "openapi.yaml"
SPEC01 = ROOT / "docs" / "specs" / "01-technical-architecture.md"
SPEC03 = ROOT / "docs" / "specs" / "03-mcp-and-agent.md"
MIGRATIONS = ROOT / "evplatform" / "db" / "migrations"
METHODS = ("get", "post", "put", "patch", "delete")
PHASES = {"now", "MVP-A", "MVP-B", "MVP-C", "P2", "Optional"}


def migration_text() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(MIGRATIONS.glob("*.sql")))


def check_values(table: str, column: str) -> set[str]:
    """Values of `column ... CHECK (column IN (...))` inside `CREATE TABLE table (...)`."""
    text = migration_text()
    body = re.search(rf"CREATE TABLE {re.escape(table)} \((.*?)\n\);", text, re.S)
    assert body, table
    m = re.search(rf"\b{column}\b[^,]*?CHECK \({column} IN\s*\(([^)]*)\)", body.group(1), re.S)
    assert m, f"{table}.{column}"
    return set(re.findall(r"'([^']+)'", m.group(1)))


class Contract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))
        cls.schemas = cls.doc["components"]["schemas"]
        cls.ops = [(path, method, op) for path, item in cls.doc["paths"].items()
                   for method, op in item.items() if method in METHODS]

    def enum(self, *path):
        node = self.schemas
        for key in path:
            node = node[key]
        return set(node["enum"])

    def test_version_and_refs(self):
        self.assertTrue(str(self.doc["openapi"]).startswith("3.1"))
        missing = []

        def walk(node):
            if isinstance(node, dict):
                ref = node.get("$ref")
                if isinstance(ref, str):
                    target = self.doc
                    for part in ref.lstrip("#/").split("/"):
                        target = target.get(part) if isinstance(target, dict) else None
                    if target is None:
                        missing.append(ref)
                for v in node.values():
                    walk(v)
            elif isinstance(node, list):
                for v in node:
                    walk(v)
        walk(self.doc)
        self.assertEqual(missing, [])

    def test_operations_have_id_phase_and_roles(self):
        ids = [op["operationId"] for _, _, op in self.ops]
        self.assertEqual(len(ids), len(set(ids)))
        roles = set(re.findall(r"\(gen_random_uuid\(\), '(\w+)'\)", migration_text()))
        self.assertEqual(roles, {"reader", "auditor", "reviewer", "source_admin"})
        for path, method, op in self.ops:
            self.assertIn(op.get("x-phase"), PHASES, f"{method} {path}")
            self.assertTrue(set(op.get("x-roles", [None])) <= roles, f"{method} {path}")

    def test_every_endpoint_of_spec_01_is_in_the_contract(self):
        section = SPEC01.read_text(encoding="utf-8").split("## 6. Platform API", 1)[1].split("\n## ", 1)[0]
        missing = []
        shape = lambda p: re.sub(r"\{[^}]*\}", "{}", p)       # parameter names may differ
        paths = {shape(p): item for p, item in self.doc["paths"].items()}
        for path, methods in re.findall(r"^\| `/v1(/[^`]*)` \| ([A-Z, ]+) \|", section, re.M):
            for method in (m.strip().lower() for m in methods.split(",")):
                if method not in paths.get(shape(path), {}):
                    missing.append(f"{method.upper()} {path}")
        self.assertEqual(missing, [])

    def test_writes_require_an_idempotency_key(self):
        missing = []
        for path, method, op in self.ops:
            if method == "get" or path in ("/knowledge/search", "/chat", "/webhooks/git"):
                continue
            refs = {p.get("$ref") for p in op.get("parameters", [])}
            if "#/components/parameters/IdempotencyKey" not in refs:
                missing.append(f"{method.upper()} {path}")
        self.assertEqual(missing, [])

    def test_states_equal_the_database(self):
        pairs = [
            (("Job", "properties", "status"), ("ops.jobs", "status")),
            (("AuditStatus",), ("audit.audit_runs", "status")),
            (("CoverageStatus",), ("audit.requirement_coverage", "coverage_status")),
            (("Finding", "properties", "classification"), ("audit.audit_findings", "classification")),
            (("Finding", "properties", "severity"), ("audit.audit_findings", "severity")),
            (("Finding", "properties", "status"), ("audit.audit_findings", "status")),
            (("Finding", "properties", "evidence_level"), ("audit.audit_findings", "evidence_level")),
            (("SyncStatus",), ("source.sources", "sync_status")),
            (("Source", "properties", "authority_level"), ("source.sources", "authority_level")),
            (("Source", "properties", "storage_mode"), ("source.sources", "storage_mode")),
            (("Source", "properties", "classification"), ("source.sources", "classification")),
            (("Source", "properties", "delivery"), ("source.sources", "delivery")),
            (("DocumentVersion", "properties", "status"), ("source.source_versions", "status")),
            (("DocumentVersion", "properties", "hash_kind"), ("source.source_versions", "hash_kind")),
            (("RequirementKind",), ("knowledge.requirements", "kind")),
            (("Requirement", "properties", "status"), ("knowledge.requirements", "status")),
            (("Requirement", "properties", "scope"), ("knowledge.requirements", "scope")),
            (("TraceLink", "properties", "link_status"), ("process.requirement_test_links", "link_status")),
            (("ProcessSummary", "properties", "status"), ("process.process_versions", "status")),
            (("ProcessSummary", "properties", "scope"), ("process.processes", "scope")),
        ]
        for schema_path, (table, column) in pairs:
            with self.subTest(table=table, column=column):
                self.assertEqual(self.enum(*schema_path), check_values(table, column))
        record_kinds = self.enum("RecordKind")
        self.assertTrue(record_kinds <= check_values_entities())

    def test_errors_are_problem_details_with_envelope_codes(self):
        problem = self.doc["components"]["responses"]["Problem"]["content"]
        self.assertEqual(list(problem), ["application/problem+json"])
        spec_codes = set(re.findall(r"`([A-Z_]{6,})`", SPEC03.read_text(encoding="utf-8").split("Stable error codes:", 1)[1]
                                    .split("\n", 1)[0]))
        self.assertEqual(self.enum("ErrorCode"), spec_codes)
        envelope = self.enum("Envelope", "properties", "status")
        self.assertEqual(envelope, {"ok", "partial", "not_found", "denied", "unavailable", "error"})


def check_values_entities() -> set[str]:
    values: set[str] = set()
    for path in sorted(MIGRATIONS.glob("*.sql")):
        for m in re.finditer(r"CHECK \(kind IN\s*\(([^)]*)\)", path.read_text(encoding="utf-8")):
            values = set(re.findall(r"'([^']+)'", m.group(1)))
    return values


if __name__ == "__main__":
    unittest.main()
