"""Testy tools/ev_kb_model.py (stdlib unittest; własne drzewo w katalogu tymczasowym i kilka odczytów z prawdziwej bazy)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import ev_kb  # noqa: E402
import ev_kb_model as km  # noqa: E402


def dump(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


UNAVAILABLE = {"decyzja_platne": {"zakup": "nie-planowany"},
               "wydawcy": {"iec": {"nazwa": "IEC (sklep)", "url": "https://webstore.iec.ch", "sprawdzony": True}},
               "normy_platne": [{"norma": "IEC 61851-1 / EN IEC 61851-1:2019", "dostep": "platna", "temat": "Control Pilot",
                                 "wydawcy": ["iec"], "linki": [{"tytul": "IEC 61851-1:2017", "url": "https://webstore.iec.ch/en/publication/33644", "sprawdzony": True}]}]}
PROCESS = {"id": "p1", "title": "Ładowanie testowe", "summary": "Próbka procesu", "actors": ["evse", "csms"], "confidence": "verified",
           "last_verified": "2026-12-03",
           "steps": [{"id": "a", "name": "Krok A", "boundary": "evse-csms", "sources": ["[201-P2 C01]"]},
                     {"id": "b", "name": "Krok B", "boundary": "ev-evse", "unavailable": ["IEC 61851-1"], "description": "Control Pilot"}],
           "variants": [{"id": "v1", "title": "Wariant jeden", "condition": "kabel najpierw", "sequence": ["b", "a"], "sources": ["[201-P2 E02]"]},
                        {"id": "v2", "title": "Wariant dwa", "condition": "token najpierw", "sequence": ["a"], "sources": ["[201-P2 E03]"]}]}
ACTION = {"id": "reset", "title": "Reset stacji", "category": "device-management", "summary": "restart", "confidence": "verified",
          "last_verified": "2026-12-03",
          "variants": [{"protocol": "ocpp-2.0.1", "version": "Edition 4", "sources": ["[201-P2 B11]"], "messages": ["ocpp-2.0.1/Reset"]},
                       {"protocol": "ocpp-1.6", "version": "Edition 2", "sources": ["[16 §5.14]"]}]}
MESSAGES = {"ocpp-2.0.1/Reset": {"name": "Reset", "protocol": "ocpp-2.0.1", "role": "request", "title": "Reset", "expected_response": "ocpp-2.0.1/ResetResponse"},
            "ocpp-2.0.1/ResetResponse": {"name": "ResetResponse", "protocol": "ocpp-2.0.1", "role": "response", "title": "ResetResponse",
                                         "statuses": ["Accepted", "Rejected", "Scheduled"]}}
REQUIREMENTS = {"topic": "reset", "title": "Reset", "confidence": "verified", "last_verified": "2026-12-03",
                "requirements": [{"id": "reset.01", "text": "Stacja odpowiada ResetResponse.", "kind": "must", "artifacts": ["code"], "sources": ["[201-P2 B11.FR.01]"]},
                                 {"id": "reset.02", "text": "Stacja informuje kierowcę o restarcie.", "kind": "should", "artifacts": ["design", "story"], "sources": ["[201-P2 B11]"]}]}
VARIABLE = {"component": "AuthCtrlr", "name": "Enabled", "title": "Autoryzacja", "aliases": ["AuthEnabled"], "required": False,
            "mutability": "readwrite", "datatype": "boolean", "description": "Czy autoryzować", "sources": ["[201-P2 §2.3.1]"],
            "confidence": "verified", "last_verified": "2026-12-03"}


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        k = self.root / "knowledge"
        dump(self.root / "sources" / "niedostepne.yaml", UNAVAILABLE)
        dump(k / "processes" / "p1.yaml", PROCESS)
        dump(k / "actions" / "reset.yaml", ACTION)
        for ident, m in MESSAGES.items():
            proto, name = ident.split("/")
            dump(k / "messages" / proto / f"{name}.yaml", m)
        dump(k / "requirements" / "reset.yaml", REQUIREMENTS)
        dump(k / "variables" / "AuthCtrlr" / "Enabled.yaml", VARIABLE)

    def tearDown(self):
        self._tmp.cleanup()


class Processes(Base):
    def test_list_and_full_process_with_paid_norm(self):
        self.assertEqual([p["id"] for p in km.cmd_process(root=self.root)["processes"]], ["p1"])
        r = km.cmd_process("p1", root=self.root)
        step_b = next(s for s in r["process"]["steps"] if s["id"] == "b")
        self.assertEqual(step_b["unavailable_details"][0]["zakup"], "nie-planowany")
        self.assertEqual(r["unavailable"][0]["linki"][0]["url"], "https://webstore.iec.ch/en/publication/33644")
        self.assertIn("nie przewiduje zakupu", r["notice"])
        json.dumps(r)   # wynik musi się serializować (daty z YAML jako tekst)

    def test_variant_returns_steps_in_order_and_only_its_unavailable(self):
        r = km.cmd_process("p1", variant="v1", root=self.root)
        self.assertEqual([s["id"] for s in r["steps_in_order"]], ["b", "a"])
        self.assertIn("unavailable", r)
        r2 = km.cmd_process("p1", variant="v2", root=self.root)
        self.assertEqual([s["id"] for s in r2["steps_in_order"]], ["a"])
        self.assertNotIn("unavailable", r2)

    def test_unknown_process_and_variant(self):
        self.assertIn("known", km.cmd_process("brak", root=self.root))
        self.assertIn("known_variants", km.cmd_process("p1", variant="brak", root=self.root))

    def test_query_finds_variant_and_step(self):
        r = km.cmd_process(query="token najpierw", root=self.root)
        self.assertEqual(r["matches"][0]["variant"], "v2")
        self.assertEqual(km.cmd_process(query="kwantowy reaktor", root=self.root)["processes"], [])


class Actions(Base):
    def test_filter_by_protocol_and_version(self):
        r = km.cmd_action("reset", protocol="ocpp-1.6", root=self.root)
        self.assertEqual([v["protocol"] for v in r["action"]["variants"]], ["ocpp-1.6"])
        r = km.cmd_action("Reset stacji", version="Edition 4", root=self.root)
        self.assertEqual([v["protocol"] for v in r["action"]["variants"]], ["ocpp-2.0.1"])

    def test_missing_variant_is_reported_not_invented(self):
        r = km.cmd_action("reset", protocol="ocpp-2.1", root=self.root)
        self.assertIn("error", r)
        self.assertEqual(len(r["available"]), 2)

    def test_list_and_unknown(self):
        self.assertEqual(km.cmd_action(root=self.root)["actions"][0]["protocols"], ["ocpp-1.6", "ocpp-2.0.1"])
        self.assertIn("similar", km.cmd_action("restart stacji", root=self.root))


class Messages(Base):
    def test_message_comes_with_expected_response(self):
        r = km.cmd_message("ocpp-2.0.1", "Reset", root=self.root)
        self.assertEqual(r["messages"][0]["expected_response_message"]["statuses"], ["Accepted", "Rejected", "Scheduled"])

    def test_unknown_message_suggests_similar(self):
        r = km.cmd_message(name="Rese", root=self.root)
        self.assertIn("error", r)
        self.assertEqual(len(km.cmd_message("ocpp", root=self.root)["messages"]), 2)


class Requirements(Base):
    def test_filter_by_artifact_kind_and_query(self):
        r = km.cmd_requirements(topic="reset", artifact="code", root=self.root)
        self.assertEqual([x["id"] for x in r["requirements"]], ["reset.01"])
        r = km.cmd_requirements(artifact="design", root=self.root)
        self.assertEqual([x["id"] for x in r["requirements"]], ["reset.02"])
        r = km.cmd_requirements(kind="should", root=self.root)
        self.assertEqual(r["count"], 1)
        r = km.cmd_requirements(query="kierowcę restart", root=self.root)
        self.assertEqual(r["requirements"][0]["id"], "reset.02")

    def test_topics_and_unknown_topic(self):
        self.assertEqual(km.cmd_requirements(root=self.root)["topics"][0]["count"], 2)
        self.assertIn("known", km.cmd_requirements(topic="brak", root=self.root))

    def test_empty_result_says_base_does_not_cover(self):
        r = km.cmd_requirements(query="kwantowy reaktor", root=self.root)
        self.assertEqual(r["requirements"], [])
        self.assertIn("Nie uzupełniaj z pamięci", r["note"])


class Variables(Base):
    def test_alias_resolves_to_variable(self):
        self.assertEqual(km.cmd_variable("AuthEnabled", root=self.root)["variable"]["id"], "AuthCtrlr.Enabled")
        self.assertEqual(km.cmd_variable("AuthCtrlr.Enabled", root=self.root)["variable"]["datatype"], "boolean")
        self.assertIn("known", km.cmd_variable("Nie.Ma", root=self.root))

    def test_cache_refreshes_after_a_file_changes(self):
        self.assertEqual(len(km.load_model(self.root)["actions"]), 1)
        dump(self.root / "knowledge" / "actions" / "inna.yaml", dict(ACTION, id="inna"))
        self.assertEqual(len(km.load_model(self.root)["actions"]), 2)


class RealKnowledge(unittest.TestCase):
    def test_real_base_is_loadable_and_serializable(self):
        for call in (lambda: km.cmd_process("ac-charging-rfid"), lambda: km.cmd_action("remote-start"),
                     lambda: km.cmd_message("ocpp-2.0.1", "TransactionEvent"), lambda: km.cmd_requirements(topic="ocpi-cdr"),
                     lambda: km.cmd_variable("TxCtrlr.TxStartPoint")):
            r = call()
            self.assertNotIn("error", r)
            json.dumps(r)

    def test_charging_preparation_step_carries_paid_norm_marker(self):
        r = km.cmd_process("ac-charging-rfid", variant="cable-first")
        names = " ".join(u["nazwa"] for u in r["unavailable"])
        self.assertIn("IEC 61851-1", names)
        self.assertTrue(all(u.get("zakup") == "nie-planowany" for u in r["unavailable"] if u.get("dostep") == "platna"))


if __name__ == "__main__":
    unittest.main()