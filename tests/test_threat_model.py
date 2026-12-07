"""F2-13: the threat model names real tests and real files, so it cannot drift from the code silently."""
import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "docs" / "THREAT-MODEL.md"
TEST_REF = re.compile(r"`(tests/[\w/]+\.py)::(\w+)::(\w+)`")
PATH_REF = re.compile(r"`((?:tools|scripts|evplatform|\.github)/[\w./-]*)`")


def defined_tests(path: Path) -> set[tuple[str, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {(c.name, f.name) for c in tree.body if isinstance(c, ast.ClassDef)
            for f in c.body if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))}


class ThreatModel(unittest.TestCase):
    text = DOC.read_text(encoding="utf-8")

    def test_every_named_test_exists(self):
        refs = TEST_REF.findall(self.text)
        self.assertGreater(len(refs), 20)
        cache: dict[str, set] = {}
        for file, cls, name in refs:
            if file not in cache:
                self.assertTrue((ROOT / file).is_file(), file)
                cache[file] = defined_tests(ROOT / file)
            self.assertIn((cls, name), cache[file], f"{file}::{cls}::{name}")

    def test_every_named_path_exists(self):
        for ref in PATH_REF.findall(self.text):
            self.assertTrue((ROOT / ref).exists(), ref)

    def test_threats_from_spec_01_are_covered(self):
        headings = re.findall(r"^### (T\d+)\. (.+)$", self.text, re.M)
        titles = " ".join(t for _, t in headings).lower()
        for threat in ("prompt injection", "exfiltration", "confused deputy", "credential", "cross-tenant"):
            self.assertIn(threat, titles)

    def test_identity_gap_is_tied_to_its_decision(self):
        self.assertIn("SP-30", self.text)
        self.assertIn("D-07", self.text)


if __name__ == "__main__":
    unittest.main()
