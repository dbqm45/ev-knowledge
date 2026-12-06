"""Testy tools/knowledge_check.py (stdlib unittest; własne katalogi tymczasowe, bez sieci i bez kopii dokumentów)."""
import copy
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import knowledge_check as kc  # noqa: E402

TAXONOMY = {"facets": {"actor": {"values": ["cpo", "emsp", "driver"]},
                       "boundary": {"values": ["ev-evse", "evse-csms", "cpo-emsp"]}}}
UNAVAILABLE = {"normy_platne": [{"norma": "ISO 15118 (części -2, -20)", "dostep": "platna", "temat": "EV–EVSE"}]}

MESSAGE = {"name": "Authorize", "protocol": "ocpp-2.0.1", "role": "request", "sender": "evse", "receiver": "csms",
           "expected_response": "ocpp-2.0.1/AuthorizeResponse", "title": "Authorize", "confidence": "verified",
           "last_verified": "2026-12-03", "sources": ["[201-P2 C01]"]}
RESPONSE = {"name": "AuthorizeResponse", "protocol": "ocpp-2.0.1", "role": "response", "sender": "csms", "receiver": "evse",
            "statuses": ["Accepted"], "title": "AuthorizeResponse", "confidence": "verified",
            "last_verified": "2026-12-03", "sources": ["[201-P3]"], "schema_file": "AuthorizeResponse.json"}
PROCESS = {
    "id": "ac-rfid", "title": "AC z RFID", "confidence": "verified", "last_verified": "2026-12-03",
    "actors": ["ev", "evse", "csms", "driver"],
    "steps": [
        {"id": "plug-in", "name": "Vehicle connected", "boundary": "ev-evse", "unavailable": ["ISO 15118"],
         "not_specified": ["Sekwencja sygnałów między pojazdem a stacją."]},
        {"id": "authorize", "name": "Authorization", "boundary": "evse-csms", "from": "evse", "to": "csms",
         "protocols": ["ocpp-2.0.1"], "messages": ["ocpp-2.0.1/Authorize"], "sources": ["[201-P2 C01]"]},
    ],
    "variants": [
        {"id": "cable-first", "title": "Kabel najpierw", "condition": "TxStartPoint: EVConnected",
         "sequence": ["plug-in", "authorize"], "sources": ["[201-P2 E02]"]},
        {"id": "token-first", "title": "Token najpierw", "condition": "TxStartPoint: Authorized",
         "sequence": ["authorize", "plug-in"], "sources": ["[201-P2 E03]"]},
    ],
}
ACTION = {"id": "reset", "title": "Reset", "category": "device-management", "confidence": "verified",
          "last_verified": "2026-12-03",
          "variants": [{"protocol": "ocpp-2.0.1", "messages": ["ocpp-2.0.1/Authorize"], "sources": ["[201-P2 C01]"],
                        "preconditions": ["Stacja połączona z CSMS."]}]}
REQUIREMENTS = {"topic": "authorization", "title": "Autoryzacja", "confidence": "verified", "last_verified": "2026-12-03",
                "requirements": [{"id": "authorization.01", "text": "Stacja oferuje energię dopiero po autoryzacji.",
                                  "kind": "must", "artifacts": ["code", "story"], "sources": ["[201-P2 C01]"]}]}


VARIABLE = {"component": "TxCtrlr", "name": "TxStartPoint", "title": "Punkty startu", "required": True, "mutability": "either",
            "datatype": "MemberList", "values": ["EVConnected", "Authorized"], "description": "Lista zdarzeń startujących transakcję.",
            "confidence": "verified", "last_verified": "2026-12-03", "sources": ["[201-P2 §2.6.4]"]}


def dump(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        dump(self.root / "taxonomy" / "taxonomy.yaml", TAXONOMY)
        dump(self.root / "sources" / "niedostepne.yaml", UNAVAILABLE)
        dump(self.root / "sources" / "test.yaml", {"documents": [{"id": "201-P2", "title": "Part 2"}, {"id": "201-P3", "title": "Schemas"}]})
        k = self.root / "knowledge"
        dump(k / "messages" / "ocpp-2.0.1" / "Authorize.yaml", MESSAGE)
        dump(k / "messages" / "ocpp-2.0.1" / "AuthorizeResponse.yaml", RESPONSE)
        dump(k / "processes" / "ac-rfid.yaml", PROCESS)
        dump(k / "actions" / "reset.yaml", ACTION)
        dump(k / "requirements" / "authorization.yaml", REQUIREMENTS)
        dump(k / "variables" / "TxCtrlr" / "TxStartPoint.yaml", VARIABLE)

    def tearDown(self):
        self._tmp.cleanup()

    def change(self, rel: str, base: dict, fn) -> list[str]:
        data = copy.deepcopy(base)
        fn(data)
        dump(self.root / "knowledge" / rel, data)
        return kc.validate(self.root)

    def assertProblem(self, problems: list[str], fragment: str):
        self.assertTrue(any(fragment in p for p in problems), f"brak {fragment!r} w: {problems}")


class Valid(Base):
    def test_complete_tree_passes(self):
        self.assertEqual(kc.validate(self.root), [])

    def test_empty_or_missing_knowledge_passes(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(kc.validate(Path(d)), [])

    def test_template_files_are_skipped(self):
        (self.root / "knowledge" / "processes" / "_szablon.yaml").write_text("to nie jest obiekt: [", encoding="utf-8")
        self.assertEqual(kc.validate(self.root), [])

    def test_cli_exit_codes(self):
        self.assertEqual(kc.main(["--root", str(self.root)]), 0)
        (self.root / "knowledge" / "actions" / "reset.yaml").write_text("zepsute: [", encoding="utf-8")
        self.assertEqual(kc.main(["--root", str(self.root)]), 1)

    def test_repository_itself_passes(self):
        self.assertEqual(kc.validate(ROOT), [])


class Sources(Base):
    def test_step_without_sources_or_unavailable(self):
        p = self.change("processes/ac-rfid.yaml", PROCESS, lambda d: d["steps"][1].pop("sources"))
        self.assertProblem(p, "brak `sources` i `unavailable`")

    def test_unavailable_must_match_register(self):
        p = self.change("processes/ac-rfid.yaml", PROCESS, lambda d: d["steps"][0].update(unavailable=["Norma Zmyślona 9999"]))
        self.assertProblem(p, "nie pasuje do żadnego wpisu")

    def test_tag_format(self):
        p = self.change("processes/ac-rfid.yaml", PROCESS, lambda d: d["steps"][1].update(sources=["201-P2 C01"]))
        self.assertProblem(p, "zły format")

    def test_tag_with_unregistered_document(self):
        p = self.change("processes/ac-rfid.yaml", PROCESS, lambda d: d["steps"][1].update(sources=["[201-P9 C01]"]))
        self.assertProblem(p, "nie ma w rejestrze")

    def test_variant_needs_sources(self):
        p = self.change("processes/ac-rfid.yaml", PROCESS, lambda d: d["variants"][0].pop("sources"))
        self.assertProblem(p, "variants[1]: brak `sources` i `unavailable`")


class Processes(Base):
    def test_unknown_boundary(self):
        p = self.change("processes/ac-rfid.yaml", PROCESS, lambda d: d["steps"][1].update(boundary="gdzies"))
        self.assertProblem(p, "`boundary`")

    def test_boundary_comes_from_taxonomy(self):
        p = self.change("processes/ac-rfid.yaml", PROCESS, lambda d: d["steps"][1].update(boundary="payment"))
        self.assertProblem(p, "`boundary`")          # w TAXONOMY testu nie ma `payment`

    def test_unknown_actor(self):
        p = self.change("processes/ac-rfid.yaml", PROCESS, lambda d: d["actors"].append("kosmita"))
        self.assertProblem(p, "'kosmita'")

    def test_dead_message_reference(self):
        p = self.change("processes/ac-rfid.yaml", PROCESS, lambda d: d["steps"][1].update(messages=["ocpp-2.0.1/Nie"]))
        self.assertProblem(p, "brak pliku knowledge/messages/ocpp-2.0.1/Nie.yaml")

    def test_sequence_unknown_step(self):
        p = self.change("processes/ac-rfid.yaml", PROCESS, lambda d: d["variants"][0]["sequence"].append("brak"))
        self.assertProblem(p, "nieznany krok 'brak'")

    def test_step_missing_from_every_variant(self):
        def drop(d):
            for v in d["variants"]:
                v["sequence"] = ["authorize"]
        self.assertProblem(self.change("processes/ac-rfid.yaml", PROCESS, drop), "'plug-in' nie występuje w żadnym wariancie")

    def test_duplicate_step_id(self):
        p = self.change("processes/ac-rfid.yaml", PROCESS, lambda d: d["steps"][1].update(id="plug-in"))
        self.assertProblem(p, "powtórzone `id` kroku")

    def test_id_must_match_filename(self):
        p = self.change("processes/ac-rfid.yaml", PROCESS, lambda d: d.update(id="inny"))
        self.assertProblem(p, "różni się od nazwy pliku")

    def test_unknown_field_is_reported(self):
        p = self.change("processes/ac-rfid.yaml", PROCESS, lambda d: d["steps"][1].update(boundry="evse-csms"))
        self.assertProblem(p, "nieznane pole `boundry`")

    def test_needs_at_least_one_variant(self):
        p = self.change("processes/ac-rfid.yaml", PROCESS, lambda d: d.update(variants=[]))
        self.assertProblem(p, "`variants`")

    def test_bad_date_and_confidence(self):
        def bad(d):
            d["last_verified"] = "wczoraj"
            d["confidence"] = "pewne"
        p = self.change("processes/ac-rfid.yaml", PROCESS, bad)
        self.assertProblem(p, "`last_verified`")
        self.assertProblem(p, "`confidence`")


class Actions(Base):
    def test_unknown_category(self):
        p = self.change("actions/reset.yaml", ACTION, lambda d: d.update(category="inne"))
        self.assertProblem(p, "`category`")

    def test_dead_message_reference(self):
        p = self.change("actions/reset.yaml", ACTION, lambda d: d["variants"][0].update(messages=["ocpp-2.0.1/Reset"]))
        self.assertProblem(p, "brak pliku")

    def test_variant_without_sources(self):
        p = self.change("actions/reset.yaml", ACTION, lambda d: d["variants"][0].pop("sources"))
        self.assertProblem(p, "brak `sources` i `unavailable`")

    def test_empty_list_field_rejected(self):
        p = self.change("actions/reset.yaml", ACTION, lambda d: d["variants"][0].update(preconditions=[]))
        self.assertProblem(p, "`preconditions`")


class Messages(Base):
    def test_name_must_match_filename(self):
        p = self.change("messages/ocpp-2.0.1/Authorize.yaml", MESSAGE, lambda d: d.update(name="Inny"))
        self.assertProblem(p, "różni się od nazwy pliku")

    def test_protocol_must_match_directory(self):
        p = self.change("messages/ocpp-2.0.1/Authorize.yaml", MESSAGE, lambda d: d.update(protocol="ocpp-1.6"))
        self.assertProblem(p, "różni się od katalogu")

    def test_expected_response_must_exist(self):
        p = self.change("messages/ocpp-2.0.1/Authorize.yaml", MESSAGE, lambda d: d.update(expected_response="ocpp-2.0.1/Brak"))
        self.assertProblem(p, "`expected_response`")

    def test_role_and_sender(self):
        def bad(d):
            d["role"] = "krzyk"
            d["sender"] = "marsjanin"
        p = self.change("messages/ocpp-2.0.1/Authorize.yaml", MESSAGE, bad)
        self.assertProblem(p, "`role`")
        self.assertProblem(p, "`sender`")

    def test_fields_need_required_flag(self):
        p = self.change("messages/ocpp-2.0.1/Authorize.yaml", MESSAGE, lambda d: d.update(fields=[{"name": "idToken"}]))
        self.assertProblem(p, "`required`")


class Variables(Base):
    def test_component_must_match_directory(self):
        p = self.change("variables/TxCtrlr/TxStartPoint.yaml", VARIABLE, lambda d: d.update(component="AuthCtrlr"))
        self.assertProblem(p, "różni się od katalogu")

    def test_mutability_and_required(self):
        def bad(d):
            d["mutability"] = "czasem"
            d["required"] = "tak"
        p = self.change("variables/TxCtrlr/TxStartPoint.yaml", VARIABLE, bad)
        self.assertProblem(p, "`mutability`")
        self.assertProblem(p, "`required`")

    def test_protocol_and_profile_of_a_configuration_key(self):
        ok = self.change("variables/TxCtrlr/TxStartPoint.yaml", VARIABLE, lambda d: d.update(protocol="ocpp-1.6", profile="Core"))
        self.assertEqual(ok, [])
        bad = self.change("variables/TxCtrlr/TxStartPoint.yaml", VARIABLE, lambda d: d.update(protocol="ocpp-9.9"))
        self.assertProblem(bad, "protocol")

    def test_variable_needs_a_source(self):
        p = self.change("variables/TxCtrlr/TxStartPoint.yaml", VARIABLE, lambda d: d.pop("sources"))
        self.assertProblem(p, "brak `sources` i `unavailable`")

    def test_dead_variable_reference_from_process_step_and_variant(self):
        def ref(d):
            d["steps"][1]["variables"] = ["TxCtrlr.TxStartPoint", "TxCtrlr.Nie"]
            d["variants"][0]["variables"] = ["AuthCtrlr.Brak"]
        p = self.change("processes/ac-rfid.yaml", PROCESS, ref)
        self.assertProblem(p, "zmienna 'TxCtrlr.Nie'")
        self.assertProblem(p, "zmienna 'AuthCtrlr.Brak'")

    def test_variable_reference_from_action_variant(self):
        ok = self.change("actions/reset.yaml", ACTION, lambda d: d["variants"][0].update(variables=["TxCtrlr.TxStartPoint"]))
        self.assertEqual(ok, [])
        bad = self.change("actions/reset.yaml", ACTION, lambda d: d["variants"][0].update(variables=["EVSE.AllowReset"]))
        self.assertProblem(bad, "EVSE.AllowReset")


class Requirements(Base):
    def test_id_must_start_with_topic(self):
        p = self.change("requirements/authorization.yaml", REQUIREMENTS, lambda d: d["requirements"][0].update(id="billing.01"))
        self.assertProblem(p, "nie zaczyna się od tematu")

    def test_id_format(self):
        p = self.change("requirements/authorization.yaml", REQUIREMENTS, lambda d: d["requirements"][0].update(id="auth1"))
        self.assertProblem(p, "oczekiwany format")

    def test_duplicate_id(self):
        def dup(d):
            d["requirements"].append(copy.deepcopy(d["requirements"][0]))
        self.assertProblem(self.change("requirements/authorization.yaml", REQUIREMENTS, dup), "powtórzone `id`")

    def test_text_is_a_paraphrase_not_a_long_quote(self):
        p = self.change("requirements/authorization.yaml", REQUIREMENTS,
                        lambda d: d["requirements"][0].update(text="x" * (kc.TEXT_MAX + 1)))
        self.assertProblem(p, "parafrazy, nie cytaty")

    def test_kind_and_artifacts(self):
        def bad(d):
            d["requirements"][0]["kind"] = "kto wie"
            d["requirements"][0]["artifacts"] = ["film"]
        p = self.change("requirements/authorization.yaml", REQUIREMENTS, bad)
        self.assertProblem(p, "`kind`")
        self.assertProblem(p, "`artifacts`")


if __name__ == "__main__":
    unittest.main()
