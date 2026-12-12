"""Keeps docs/KNOWLEDGE-DB-MAPPING.md (plan F2-02) in step with the knowledge files and the migrations (stdlib unittest).

- every field path that occurs in knowledge/ (top-level keys and the keys of dicts in top-level lists) is listed, in
  backticks, in the section of its record kind;
- every record kind allowed by knowledge.entities and every reference type allowed by knowledge.entity_refs (the last
  migration that sets the CHECK) is named in the document;
- the importer writes no record kind the document does not describe.
"""
import re
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "docs" / "KNOWLEDGE-DB-MAPPING.md"
MIGRATIONS = ROOT / "evplatform" / "db" / "migrations"
sys.path.insert(0, str(ROOT))

KIND_FILES = {
    "process": "knowledge/processes/*.yaml",
    "action": "knowledge/actions/*.yaml",
    "message": "knowledge/messages/*/*.yaml",
    "requirement": "knowledge/requirements/*.yaml",
    "variable": "knowledge/variables/*/*.yaml",
    "data_type": "knowledge/types/*/*.yaml",
    "test_case": "knowledge/tests/*.yaml",
    "equipment": "knowledge/equipment/*.yaml",
    "site_configuration": "knowledge/site-configurations/*.yaml",
}


def field_paths(data: dict) -> set[str]:
    out: set[str] = set()
    for key, value in data.items():
        out.add(key)
        items = value if isinstance(value, list) else [value] if isinstance(value, dict) else []
        for item in items:
            if isinstance(item, dict):
                out.update(f"{key}.{sub}" for sub in item)
    return out


def sections(text: str) -> dict[str, str]:
    """Text of each '### `kind`…' section, up to the next heading of level 2 or 3."""
    out: dict[str, str] = {}
    parts = re.split(r"^(#{2,3} .*)$", text, flags=re.M)
    for i in range(1, len(parts), 2):
        m = re.match(r"### `(\w+)`", parts[i])
        if m:
            out[m.group(1)] = parts[i] + parts[i + 1]
    return out


def last_check(column: str) -> set[str]:
    """Values of the last CHECK (column IN (...)) over the migrations, in file order."""
    values: set[str] = set()
    for path in sorted(MIGRATIONS.glob("*.sql")):
        for m in re.finditer(rf"CHECK \({column} IN\s*\(([^)]*)\)", path.read_text(encoding="utf-8")):
            values = set(re.findall(r"'([^']+)'", m.group(1)))
    return values


class MappingDocument(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = DOC.read_text(encoding="utf-8")
        cls.sections = sections(cls.text)

    def test_every_field_path_is_listed_in_its_section(self):
        missing = []
        for kind, pattern in KIND_FILES.items():
            self.assertIn(kind, self.sections, f"no section for {kind}")
            paths: set[str] = set()
            for path in ROOT.glob(pattern):
                data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
                if isinstance(data, dict):
                    paths |= field_paths(data)
            self.assertTrue(paths, f"no files for {kind}")
            missing += [f"{kind}: {p}" for p in sorted(paths) if f"`{p}`" not in self.sections[kind]]
        self.assertEqual(missing, [], "fields not described in docs/KNOWLEDGE-DB-MAPPING.md")

    def test_every_entity_kind_of_the_schema_is_described(self):
        kinds = last_check("kind")
        self.assertIn("process", kinds)
        self.assertEqual(sorted(k for k in kinds if f"`{k}`" not in self.text), [])

    def test_every_reference_type_of_the_schema_is_described(self):
        types = last_check("ref_type")
        self.assertIn("message", types)
        table = self.text.split("## References", 1)[1].split("\n## ", 1)[0]
        self.assertEqual(sorted(t for t in types if f"| `{t}` |" not in table), [])

    def test_the_importer_writes_only_described_kinds(self):
        from evplatform.db import importer
        kinds = set(importer.ENTITY_KIND.values()) | set(importer.REGISTER_KINDS) | {
            "requirement", "skill", "skill_reference", "test_case"}
        self.assertEqual(kinds - last_check("kind"), set())
        self.assertEqual(sorted(k for k in kinds if f"`{k}`" not in self.text), [])


if __name__ == "__main__":
    unittest.main()
