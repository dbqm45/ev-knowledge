"""Traceability questions (tools/ev_trace.py, F6-07)."""
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import ev_kb  # noqa: E402
import ev_process_check  # noqa: E402
import ev_test_links  # noqa: E402
import ev_trace  # noqa: E402


class Catalog(unittest.TestCase):
    def test_every_question_has_a_runner_and_is_listed(self):
        self.assertEqual(set(ev_trace.QUESTIONS), set(ev_trace.RUNNERS))
        listed = {q["question"] for q in ev_trace.cmd_trace()["questions"]}
        self.assertEqual(listed, set(ev_trace.QUESTIONS))

    def test_unknown_question_and_topic(self):
        self.assertIn("error", ev_trace.cmd_trace("everything"))
        self.assertIn("error", ev_trace.cmd_trace("requirements_with_errata", topic="no-such-topic"))

    def test_protocol_key_follows_the_first_cited_document(self):
        self.assertEqual(ev_trace.protocol_key(["[201-P2 B01.FR.01]", "[16 §4.2]"]), "ocpp-2.0.1")
        self.assertEqual(ev_trace.protocol_key(["[OCPI230 §10.3.1]"]), "ocpi-2.3.0")
        self.assertEqual(ev_trace.protocol_key([]), "unversioned")


class Answers(unittest.TestCase):
    def test_every_item_names_its_missing_evidence(self):
        for q in ev_trace.QUESTIONS:
            r = ev_trace.cmd_trace(q, limit=500)
            self.assertIn("note", r)
            for item in r["items"]:
                self.assertTrue(item["missing_evidence"], (q, item["requirement"]))

    def test_without_tests_agrees_with_ev_requirement_tests(self):
        matrix = ev_test_links.cmd_requirement_tests(None, None, ROOT)["matrix"]
        want = {m["requirement"] for m in matrix if m["status"] in ("no_test", "use_case_only")}
        got = {i["requirement"] for i in ev_trace.cmd_trace("requirements_without_tests", limit=500)["items"]}
        self.assertEqual(got, want)

    def test_without_process_means_no_step_cites_it(self):
        items = ev_trace.cmd_trace("requirements_without_process", limit=500)["items"]
        self.assertTrue(items)
        ids = {i["requirement"] for i in items}
        for name in ("cold-boot", "ac-charging-rfid"):
            for row in ev_process_check.cmd_process_coverage(name)["matrix"]:
                if row["status"] in ("covered", "partial"):
                    self.assertNotIn(row["requirement"], ids)

    def test_must_without_evidence_is_must_and_lacks_both(self):
        for item in ev_trace.cmd_trace("must_without_evidence", limit=500)["items"]:
            self.assertEqual(item["kind"], "must")
            self.assertEqual(len(item["missing_evidence"]), 2)

    def test_errata_and_protocol_filter(self):
        r = ev_trace.cmd_trace("requirements_with_errata", limit=500)
        self.assertTrue(r["items"])
        for item in r["items"]:
            self.assertTrue(all(ev_kb.split_tag(t.strip("[]"))[0] in ev_kb.ERRATA_DOCS for t in item["errata"]))
        only = ev_trace.cmd_trace("requirements_with_errata", protocol="ocpp-2.0.1", limit=500)
        self.assertTrue(only["items"])
        self.assertTrue(all(i["protocol"] == "ocpp-2.0.1" for i in only["items"]))
        self.assertLess(only["requirements_in_scope"], r["requirements_in_scope"])


if __name__ == "__main__":
    unittest.main()
