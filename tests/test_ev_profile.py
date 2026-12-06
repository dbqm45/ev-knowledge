"""Testy tools/ev_profile.py i narzędzia ev_compare (profil implementacji czytany tylko lokalnie)."""
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import ev_profile as ep  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, data, name=".ev-intelligence/profile.yaml"):
        p = self.base / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")

    def run_compare(self, **kw):
        return ep.cmd_compare(kw.get("profile"), kw.get("topics"), ROOT, self.base)


class Compare(Base):
    def test_matrix_statuses_and_precedence(self):
        self.write({"profile_version": 1, "topics": {"authorization-cache": "declared"},
                    "requirements": {"authorization-cache.01": {"status": "implemented", "evidence": ["a.py:1"]}},
                    "deviations": [{"requirement": "authorization-cache.03", "reason": "wyłączony", "ticket": "X-1"}]})
        r = self.run_compare()
        self.assertNotIn("error", r, r)
        rows = {x["id"]: x for x in r["rows"]}
        self.assertEqual(rows["authorization-cache.01"]["status"], "implemented")
        self.assertEqual(rows["authorization-cache.03"]["status"], "not-compliant")
        self.assertEqual(rows["authorization-cache.03"]["ticket"], "X-1")
        self.assertEqual(rows["authorization-cache.02"]["status"], "declared")       # domyślny status tematu
        self.assertEqual(r["topics"], ["authorization-cache"])
        self.assertIn("authorization-cache.03", r["attention_must"])
        self.assertNotIn("authorization-cache.01", r["attention_must"])

    def test_missing_entry_is_unknown_not_noncompliant(self):
        self.write({"profile_version": 1})
        r = self.run_compare(topics=["reset"] if "reset" in ep.ev_kb_model.load_model(ROOT)["requirements"] else ["authorization"])
        self.assertTrue(all(x["status"] == "unknown" for x in r["rows"]))

    def test_implemented_without_evidence_warns(self):
        self.write({"profile_version": 1, "requirements": {"authorization.01": {"status": "implemented"}}})
        self.assertTrue(any("authorization.01" in w for w in self.run_compare()["warnings"]))

    def test_unavailable_notice_is_passed_on(self):
        self.write({"profile_version": 1})
        r = self.run_compare()
        flagged = [x for x in r["rows"] if x.get("unavailable")]
        if flagged:
            self.assertIn("notice", r)


class Validation(Base):
    def test_errors_are_reported(self):
        self.write({"profile_version": 1, "zly": 1, "topics": {"nie-ma": "declared", "authorization": "super"},
                    "requirements": {"x.99": {"status": "implemented"}, "authorization.01": {"status": "ok"}},
                    "deviations": [{"requirement": "x.1"}]})
        r = self.run_compare()
        self.assertEqual(r["error"], "profil jest niepoprawny")
        text = " ".join(r["problems"])
        for needle in ("`zly`", "topics.nie-ma", "topics.authorization", "requirements.x.99", "requirements.authorization.01", "deviations[1]"):
            self.assertIn(needle, text)

    def test_path_must_stay_inside_project(self):
        self.write({"profile_version": 1})
        outside = self.base.parent / "poza.yaml"
        for p in ("../poza.yaml", str(outside)):
            self.assertIn("error", self.run_compare(profile=p))
        self.assertIn("brak pliku", self.run_compare(profile="nie-ma.yaml")["error"])
        (self.base / "x.txt").write_text("a", encoding="utf-8")
        self.assertIn(".yaml", self.run_compare(profile="x.txt")["error"])

    def test_broken_yaml(self):
        p = self.base / ".ev-intelligence" / "profile.yaml"
        p.parent.mkdir()
        p.write_text("a: [", encoding="utf-8")
        self.assertIn("nie da się odczytać", self.run_compare()["error"])


class Example(unittest.TestCase):
    def test_example_profile_is_valid(self):
        r = ep.cmd_compare("integrations/claude-code/profile.example.yaml", None, ROOT, ROOT)
        self.assertNotIn("error", r, r)
        self.assertGreater(r["count"], 0)


class McpTool(unittest.TestCase):
    def test_refused_without_local_transport_and_works_with_it(self):
        try:
            import ev_kb_mcp as m
        except ImportError:
            self.skipTest("brak pakietu mcp")
        self.assertFalse(m.LOCAL_TOOLS)
        self.assertIn("tylko w trybie lokalnym", m.ev_compare()["error"])
        m.LOCAL_TOOLS = True
        try:
            self.assertIn("error", m.ev_compare(profile="../x.yaml"))
        finally:
            m.LOCAL_TOOLS = False


if __name__ == "__main__":
    unittest.main()