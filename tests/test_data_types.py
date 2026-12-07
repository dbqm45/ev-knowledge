"""Data types of message fields (todo/plan-gaps.md G-015): file format, tools and links."""
from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import ev_kb_model  # noqa: E402
import knowledge_check  # noqa: E402


class TestFiles(unittest.TestCase):
    def test_every_type_names_its_protocol_and_cites_the_specification(self):
        model = ev_kb_model.load_model(ROOT)["types"]
        self.assertGreaterEqual(len(model), 19)
        for tid, t in model.items():
            proto, name = tid.split("/", 1)
            self.assertEqual((t["protocol"], t["name"]), (proto, name))
            if proto.startswith("ocpi-"):                     # OCPI: a numbered section of the specification of the version
                doc = {"ocpi-2.3.0": "[OCPI230 §"}[proto]
                self.assertTrue(any(s.startswith(doc) for s in t["sources"]), tid)
                continue
            doc = {"ocpp-2.0.1": "[201-P2 ", "ocpp-2.1": "[21-P2 "}[proto]
            area = "Enumerations §3." if t["kind"] == "enum" else "Datatypes §2."   # qualified part 2 section
            self.assertTrue(any(s.startswith(doc + area) for s in t["sources"]), tid)

    def test_versions_are_separate(self):
        model = ev_kb_model.load_model(ROOT)["types"]
        v201 = {v["value"] for v in model["ocpp-2.0.1/ReasonEnumType"]["values"]}
        v21 = {v["value"] for v in model["ocpp-2.1/ReasonEnumType"]["values"]}
        self.assertEqual(v21 - v201, {"ReqEnergyTransferRejected"})
        self.assertNotIn("TxResumed", {v["value"] for v in model["ocpp-2.0.1/TriggerReasonEnumType"]["values"]})

    def test_notes_are_paraphrases(self):
        """Licence CC BY-ND: no 8 consecutive words of the specification in a description or note."""
        import re
        words = lambda t: re.findall(r"[a-z0-9]+", t.lower())  # noqa: E731
        texts = {d: ROOT / ".cache" / "ev-kb" / f"{d}.txt" for d in ("201-P2", "21-P2")}
        if not all(p.is_file() for p in texts.values()):
            self.skipTest("no local text of 201-P2 and 21-P2 (python3 tools/ev_kb.py index)")
        grams = {}
        for d, p in texts.items():
            w = words(p.read_text(encoding="utf-8"))
            grams[d] = {tuple(w[i:i + 8]) for i in range(len(w) - 7)}
        for tid, t in ev_kb_model.load_model(ROOT)["types"].items():
            doc = "201-P2" if tid.startswith("ocpp-2.0.1/") else "21-P2"
            for text in [t.get("description") or ""] + [x.get("note") or "" for x in (t.get("values") or []) + (t.get("fields") or [])]:
                w = words(text)
                copied = [" ".join(w[i:i + 8]) for i in range(len(w) - 7) if tuple(w[i:i + 8]) in grams[doc]]
                self.assertEqual(copied, [], tid)


class TestGate(unittest.TestCase):
    def check(self, text: str) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for d in ("sources", "taxonomy"):
                shutil.copytree(ROOT / d, root / d)
            p = root / "knowledge" / "types" / "ocpp-2.0.1" / "DemoEnumType.yaml"
            p.parent.mkdir(parents=True)
            p.write_text(text, encoding="utf-8")
            return knowledge_check.validate(root)

    BASE = ("name: DemoEnumType\nprotocol: ocpp-2.0.1\ntitle: Demo\nconfidence: verified\nlast_verified: 2026-12-07\n"
            "sources: ['[201-P2 §3.67]']\n")

    def test_valid_enumeration_passes(self):
        self.assertEqual(self.check(self.BASE + "kind: enum\nvalues:\n  - {value: A, note: first}\n"), [])

    def test_enumeration_rules(self):
        problems = self.check(self.BASE + "kind: enum\nvalues:\n  - {value: A, note: x}\n  - {value: A, note: y}\n"
                                          "fields:\n  - {name: f, required: true}\n")
        self.assertTrue(any("duplicate value" in p for p in problems), problems)
        self.assertTrue(any("not `fields`" in p for p in problems), problems)

    def test_class_needs_fields_and_known_kind(self):
        self.assertTrue(any("needs `fields`" in p for p in self.check(self.BASE + "kind: class\n")))
        self.assertTrue(any("kind" in p for p in self.check(self.BASE + "kind: union\n")))

    def test_name_must_match_the_file(self):
        problems = self.check(self.BASE.replace("name: DemoEnumType", "name: Other") + "kind: enum\nvalues:\n  - {value: A, note: x}\n")
        self.assertTrue(any("differs from the file name" in p for p in problems), problems)


class TestTools(unittest.TestCase):
    def test_type_lists_users_and_nested_types(self):
        t = ev_kb_model.cmd_type("TransactionType", "ocpp-2.0.1", None, ROOT)["types"][0]
        self.assertEqual(t["used_by"]["messages"], ["ocpp-2.0.1/TransactionEvent"])
        self.assertEqual(t["types"], ["ocpp-2.0.1/ChargingStateEnumType", "ocpp-2.0.1/ReasonEnumType"])
        reason = ev_kb_model.cmd_type("ReasonEnumType", "2.1", None, ROOT)["types"]
        self.assertEqual([r["id"] for r in reason], ["ocpp-2.1/ReasonEnumType"])
        self.assertEqual(reason[0]["used_by"]["types"], ["ocpp-2.1/TransactionType"])

    def test_message_names_the_types_of_its_fields(self):
        m = ev_kb_model.cmd_message("ocpp-2.1", "TransactionEvent", None, ROOT)["messages"][0]
        self.assertIn("ocpp-2.1/TriggerReasonEnumType", m["types"])
        self.assertTrue(all(t.startswith("ocpp-2.1/") for t in m["types"]))

    def test_unknown_type_says_not_described(self):
        r = ev_kb_model.cmd_type("NoSuchEnumType", None, None, ROOT)
        self.assertIn("error", r)
        self.assertIn("memory", r["note"])

    def test_base_type(self):
        self.assertEqual(ev_kb_model.base_type("MeterValueType (0..*)"), "MeterValueType")
        self.assertEqual(ev_kb_model.base_type("string[0..20]"), "string")
        self.assertIsNone(ev_kb_model.base_type(None))


if __name__ == "__main__":
    unittest.main()
