"""Testy tools/ev_kb.py (stdlib unittest; bez sieci i bez lokalnych kopii dokumentów)."""
import hashlib
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import ev_kb  # noqa: E402

SAMPLE = """Table of Contents
10.3.1. CDR Object . . . . . . . . . . . . . . 106
11.9. Only in TOC . . . . . . . . . . . . . . 120

Chapter 2. Certification profiles
10.3.1. CDR Object
The CDR object describes the charging session.
I. Tariff And Cost
I03.FR.04   To indicate a free transaction, the CSMS SHALL set totalCost to 0.00.
K01.FR.101  When field maxOfflineDuration is present
E13 - Transaction-related message not accepted by CSMS
F02 - Start Transaction remotely
Article 5
Recharging infrastructure
1.
Operators shall provide ad hoc charging.
4.
At recharging points with a power output equal to or more than 50 kW
Article 6
1.
Other article.
ANNEX II
Technical specifications
Part 1: Functional guidelines
1. Share tariffs
Part 2: Technical guidelines
1. Always use step_size 1
6. Usage of 0 (zero) in restrictions
Preface
[[eRoamingAuthorizeStart]]
=== eRoamingAuthorizeStart_V2.1
### CDRInfo *class*
## Live Status Interface
"""


class TestRegistry(unittest.TestCase):
    def test_registry_loads_unique_ids(self):
        sources = ev_kb.load_sources()
        self.assertIn("OCPI230", sources)
        self.assertEqual(len(sources["OCPI230"].sha256), 64)
        self.assertEqual(sources["201-P2"].package, "oca-ocpp201-ed4")
        self.assertTrue(sources["201-P2"].url.startswith("https://openchargealliance.org/"))
        self.assertEqual(sources["AFIR"].sha_kind, "html")

    def test_superseded_snapshots_point_to_a_newer_entry_of_the_same_data(self):
        sources = ev_kb.load_sources()
        old = [s for s in sources.values() if s.superseded_by]
        self.assertIn("ESTAT-EQR", {s.id for s in old})
        for s in old:
            new = sources.get(s.superseded_by)
            self.assertIsNotNone(new, f"{s.id}: superseded_by {s.superseded_by} is not registered")
            same = lambda u: u.split("?")[0] if "bundesnetzagentur.de" in u else u   # BNetzA: ?v= is a cache version
            self.assertEqual(same(new.url), same(s.url), s.id)          # the same data set
            self.assertFalse(new.superseded_by, f"{new.id}: the newest snapshot is not superseded")
            self.assertNotEqual(new.sha256, s.sha256, s.id)

    def test_every_tag_in_skills_points_to_registered_document(self):
        sources = ev_kb.load_sources()
        unknown = []
        for path in sorted((ROOT / "skills").rglob("*.md")):
            for line, tag in ev_kb.extract_tags(path.read_text(encoding="utf-8"), sources):
                doc_id, _ = ev_kb.split_tag(tag)
                if doc_id not in sources:
                    unknown.append(f"{path.relative_to(ROOT)}:{line} [{tag}]")
        self.assertEqual(unknown, [], "znaczniki spoza sources/*.yaml")


class TestUnavailable(unittest.TestCase):
    def test_unavailable_explicit_keys(self):
        hits = ev_kb.unavailable_matches("Jak działa autoryzacja w eMIP?")
        self.assertTrue(any(h.get("dostep") == "licencja_poufna" for h in hits))

    def test_unavailable_register_is_not_citable_but_searchable(self):
        import yaml
        data = yaml.safe_load((ROOT / "sources" / "niedostepne.yaml").read_text(encoding="utf-8"))
        entries = data["normy_platne"] + data["niezarejestrowane"]
        self.assertTrue(entries)
        for e in entries:
            self.assertNotIn("id", e)
            self.assertIn(e.get("dostep"), ("platna", "niezarejestrowana", "zablokowany", "licencja_poufna"))
        sources = ev_kb.load_sources()
        self.assertFalse(any(s.registry == "niedostepne.yaml" for s in sources.values()))
        hits = ev_kb.cmd_search("ISO 15118 norma płatna", 20, sources)   # rejestr ma się dać znaleźć, nie musi być w top 5
        self.assertTrue(any(h["file"] == "sources/niedostepne.yaml" for h in hits))


class TestSearchUnits(unittest.TestCase):
    def test_yaml_records_are_separate_units_with_the_file_title(self):
        units = ev_kb.yaml_blocks(ROOT / "knowledge" / "processes" / "payment-ad-hoc.yaml")
        self.assertGreater(len(units), 10)                 # header, every step and every variant
        line, text = next(u for u in units if "id: kiosk-payment" in u[1])
        self.assertTrue(text.startswith("Payment at the station"))
        self.assertEqual((ROOT / "knowledge" / "processes" / "payment-ad-hoc.yaml").read_text(encoding="utf-8")
                         .splitlines()[line - 1].strip(), "- id: kiosk-payment")

    def test_plain_question_finds_a_step_not_line_one(self):
        hits = ev_kb.cmd_search("płatność kodem QR na stacji", 10, ev_kb.load_sources())
        proc = [h for h in hits if h["file"] == "knowledge/processes/payment-ad-hoc.yaml"]
        self.assertTrue(proc)
        self.assertTrue(all(h["line"] > 1 for h in proc))

    def test_file_named_by_the_query_is_raised(self):
        self.assertTrue(ev_kb._names_file(Path("HeartbeatInterval.yaml"), {"heartbeat", "interval", "ocpp"}))
        self.assertFalse(ev_kb._names_file(Path("HeartbeatInterval.yaml"), {"heartbeat"}))


class TestUnavailableNotice(unittest.TestCase):
    def test_matches_paid_norms_but_not_years_or_registered_docs(self):
        names = lambda q: [m["nazwa"] for m in ev_kb.unavailable_matches(q)]   # noqa: E731
        self.assertTrue(any("ISO 15118" in n for n in names("sekwencja SLAC w ISO 15118-2")))
        self.assertTrue(any("2030.5" in n for n in names("IEEE 2030.5 w DER")))
        self.assertEqual(names("plan na rok 2030"), [])
        self.assertEqual(names("OCPP 2.0.1 K01.FR.50 i AFIR art. 5 ust. 4"), [])

    def test_only_keys_entry_does_not_match_name_words(self):
        names = lambda q: [m["nazwa"] for m in ev_kb.unavailable_matches(q)]   # noqa: E731
        self.assertEqual([n for n in names("współczynnik skali SunSpec i rejestry Modbus") if "SunSpec" in n or "Modbus" in n], [])
        self.assertTrue(any("SunSpec Modbus" in n for n in names("Co mówi specyfikacja SunSpec Modbus o uint64?")))

    def test_check_reports_unavailable_norm_as_error(self):
        sources = ev_kb.load_sources()
        r = ev_kb.check_tag("ISO 15118-2 §8.3", sources, Path("/nonexistent"), {})
        self.assertEqual(r.status, "UNAVAILABLE")
        self.assertEqual(ev_kb.check_tag("XYZ9 §1", sources, Path("/nonexistent"), {}).status, "UNKNOWN_DOCUMENT")
        self.assertIn("normą płatną", ev_kb.unavailable_notice(ev_kb.unavailable_matches("ISO 15118")))

    def test_paid_norm_notice_has_decision_and_links(self):
        hits = ev_kb.unavailable_matches("IEC 61851-1")
        self.assertEqual(hits[0]["zakup"], "nie-planowany")
        notice = ev_kb.unavailable_notice(hits)
        self.assertIn("nie przewiduje zakupu", notice)
        self.assertIn("https://webstore.iec.ch/en/publication/33644", notice)
        unverified = ev_kb.unavailable_notice(ev_kb.unavailable_matches("ISO 15118"))
        self.assertIn("[adres niesprawdzony]", unverified)

    def test_every_paid_norm_has_a_publisher_link(self):
        import yaml
        data = yaml.safe_load((ROOT / "sources" / "niedostepne.yaml").read_text(encoding="utf-8"))
        known = set(data["wydawcy"])
        for e in data["normy_platne"]:
            self.assertTrue(e.get("wydawcy"), f"brak wydawcy: {e['norma'][:50]}")
            self.assertTrue(set(e["wydawcy"]) <= known, e["norma"][:50])
            for x in e.get("linki") or []:
                self.assertTrue(x["url"].startswith("https://") and x["tytul"], e["norma"][:50])

    def test_every_skill_has_unavailable_rule(self):
        for p in sorted((ROOT / "skills").glob("*/SKILL.md")):
            self.assertIn("**Źródła niedostępne.**", p.read_text(encoding="utf-8"), p.parent.name)


class TestTags(unittest.TestCase):
    def setUp(self):
        self.sources = ev_kb.load_sources()

    def test_extract_backtick_and_bare_known_ids(self):
        text = "a `[OCPI230 §10.3.1]` b [AFIR art. 5 ust. 4] c [Claude Code](https://x) d [niesprawdzone] e [x]"
        tags = [t for _, t in ev_kb.extract_tags(text, self.sources)]
        self.assertEqual(tags, ["OCPI230 §10.3.1", "AFIR art. 5 ust. 4"])

    def test_backtick_unknown_id_is_reported(self):
        tags = [t for _, t in ev_kb.extract_tags("`[XYZ1 §1]`", self.sources)]
        self.assertEqual(tags, ["XYZ1 §1"])

    def test_bare_unknown_id_with_locator_is_reported(self):
        # G-035: a bare tag with a locator is checked even when its document is unknown (YAML has no backticks)
        text = "[XYZ-9 §1.2] [ABC E01.FR.02] [RFC6455] [A-Z] [ID §sekcja] [DRAFT] [Q1 art. 5]"
        tags = [t for _, t in ev_kb.extract_tags(text, self.sources)]
        self.assertEqual(tags, ["XYZ-9 §1.2", "ABC E01.FR.02", "Q1 art. 5"])
        self.assertEqual(ev_kb.check_tag("XYZ-9 §1.2", self.sources, ev_kb.ROOT, {}).status, "UNKNOWN_DOCUMENT")


class TestLocate(unittest.TestCase):
    def status(self, rest):
        return [p.status for p in ev_kb.locate(rest, SAMPLE)]

    def test_section_found_outside_toc(self):
        parts = ev_kb.locate("§10.3.1", SAMPLE)
        self.assertEqual(parts[0].status, "OK")
        self.assertIn("charging session", parts[0].excerpt)
        self.assertEqual(self.status("§11.9"), ["SECTION_NOT_FOUND"])   # tylko w spisie treści

    def test_top_level_chapter_is_not_a_page_number(self):
        doc = "\n".join(["16", "OCPI 2.3.0", "12 tonnes)", "12. Tokens module", "16. Payments module", "Module"])
        parts = ev_kb.locate("§16", doc)
        self.assertEqual((parts[0].status, parts[0].line), ("OK", 5))       # not the page number on line 1
        self.assertEqual(ev_kb.locate("§12", doc)[0].line, 4)               # not a number inside a sentence
        self.assertEqual(ev_kb.locate("§2", SAMPLE)[0].status, "OK")        # "Chapter 2." still counts

    def test_handbook_paragraph_codes(self):
        doc = "\n".join(["S.2.4.3. Selection of Unit Price. .......... 3-155", "x",
                          "     S.2.4.3. Selection of Unit Price. – When", "T.2.2. EVSE Accuracy Test Tolerances"])
        st = lambda r: [p.status for p in ev_kb.locate(r, doc)]   # noqa: E731
        self.assertEqual(st("S.2.4.3"), ["OK"])
        self.assertEqual(ev_kb.locate("S.2.4.3", doc)[0].line, 3)      # nie linia spisu treści
        self.assertEqual(st("T.2.2 (a)"), ["OK"])
        self.assertEqual(st("UR.9.9"), ["SECTION_NOT_FOUND"])

    def test_block_letter_scopes_section(self):
        doc = "\n".join(["E. Transactions . . . . . . . 10", "A. Security", "1.3. Security profiles", "text",
                          "E. Transactions", "1.2. Transaction IDs", "text", "R. DER Control", "1.3. DER curves"])
        st = lambda r: [p.status for p in ev_kb.locate(r, doc)]   # noqa: E731
        self.assertEqual(st("E §1.2"), ["OK"])
        self.assertEqual(st("E §1.3"), ["SECTION_NOT_FOUND"])        # §1.3 jest tylko w blokach A i R
        self.assertEqual(st("R §1.3"), ["OK"])                    # tytuł bloku z wielkimi literami („DER”)
        self.assertEqual(ev_kb.locate("E §1.2", doc)[0].line, 6)
        self.assertEqual(st("§1.3"), ["OK"])                      # bez litery: cały dokument

    def test_part2_area_qualifier(self):
        doc = "\n".join(["2.1.2. Requirements take precedence over text", "text", "A. Security", "1.6. Installation",
                          "Messages, Datatypes & Enumerations", "1.6. ClearCache", "2.10. ChargingProfileType",
                          "3.3. AuthorizationStatusEnumType", "Referenced Components and Variables",
                          "2.1.2. AllowNewSessionsPendingFirmwareUpdate", "2.10. Tariff & Cost related"])
        loc = lambda r: ev_kb.locate(r, doc)[0]   # noqa: E731
        self.assertEqual((loc("Messages §1.6").status, loc("Messages §1.6").line), ("OK", 6))
        self.assertEqual((loc("Datatypes §2.10").status, loc("Datatypes §2.10").line), ("OK", 7))
        self.assertEqual(loc("Enumerations §3.3").line, 8)
        self.assertEqual((loc("Variables §2.1.2").status, loc("Variables §2.1.2").line), ("OK", 10))
        self.assertEqual((loc("Variables §2.10").status, loc("Variables §2.10").line), ("OK", 11))
        self.assertEqual((loc("General §2.1.2").status, loc("General §2.1.2").line), ("OK", 1))
        self.assertEqual(loc("General §1.6").status, "SECTION_NOT_FOUND")   # §1.6 jest dopiero w bloku A
        self.assertEqual(loc("Variables §3.3").status, "SECTION_NOT_FOUND")
        self.assertEqual(loc("§2.1.2").status, "AMBIGUOUS_SECTION")         # wstęp i zmienne
        self.assertEqual(loc("§1.6").status, "AMBIGUOUS_SECTION")
        self.assertEqual(loc("§3.3").status, "OK")                          # jedno wystąpienie
        self.assertEqual(ev_kb.locate("§1.6", doc.replace("Referenced", "Other"))[0].status, "OK")  # bez obszarów

    def test_chapter_and_ranges(self):
        self.assertEqual(self.status("§2"), ["OK"])
        self.assertEqual(self.status("rozdz. 2"), ["OK"])
        self.assertEqual(self.status("§2–7"), ["SECTION_NOT_FOUND"])
        self.assertEqual(self.status("E13, F02"), ["OK", "OK"])
        self.assertEqual(self.status("E13–F02"), ["OK"])
        self.assertEqual(self.status("E13–F09"), ["SECTION_NOT_FOUND"])

    def test_requirement_and_block(self):
        self.assertEqual(self.status("I03.FR.04"), ["OK"])
        self.assertEqual(self.status("I03.FR.05"), ["SECTION_NOT_FOUND"])
        self.assertEqual(self.status("K01.FR.101"), ["OK"])
        self.assertEqual(self.status("K01.FR.10"), ["SECTION_NOT_FOUND"])
        self.assertEqual(self.status("I"), ["OK"])

    def test_eu_article_paragraph_annex(self):
        self.assertEqual(self.status("art. 5"), ["OK"])
        self.assertEqual(self.status("art. 5 ust. 4"), ["OK"])
        self.assertEqual(self.status("art. 5 ust. 7"), ["SECTION_NOT_FOUND"])   # 1. w art. 6 się nie liczy
        self.assertEqual(self.status("art. 6 ust. 1"), ["OK"])
        self.assertEqual(self.status("Annex II pkt 1.2"), ["OK"])
        self.assertEqual(self.status("Annex III"), ["SECTION_NOT_FOUND"])

    def test_polish_and_german_acts(self):
        pl = "Art. 41b. 1. Operator …\n 2. Wniosek …\nArt. 42. 1. Rejestr …\n 6. Operator …\nArt. 43. 1. Minister\n § 17. Urządzenia\n§ 33\n"
        st = lambda r: [p.status for p in ev_kb.locate(r, pl)]   # noqa: E731
        self.assertEqual(st("art. 42 ust. 6"), ["OK"])
        self.assertEqual(st("art. 42 ust. 1"), ["OK"])
        self.assertEqual(st("art. 42 ust. 9"), ["SECTION_NOT_FOUND"])
        self.assertEqual(st("art. 41b ust. 2"), ["OK"])
        self.assertEqual(st("§ 17"), ["OK"])
        self.assertEqual(st("§ 33"), ["OK"])
        self.assertEqual(st("§ 18"), ["SECTION_NOT_FOUND"])

    def test_guideline_part_point(self):
        self.assertEqual(self.status("cz. 2 pkt 6"), ["OK"])
        self.assertEqual(self.status("cz. 1 pkt 6"), ["SECTION_NOT_FOUND"])
        self.assertEqual(self.status("Preface"), ["OK"])

    def test_asciidoc_anchor(self):
        self.assertEqual(self.status("#eRoamingAuthorizeStart"), ["OK"])
        self.assertEqual(self.status("#eRoamingAuthorizeStop"), ["SECTION_NOT_FOUND"])

    def test_markdown_heading(self):
        self.assertEqual(self.status("#CDRInfo"), ["OK"])
        self.assertEqual(self.status("#Live Status Interface"), ["OK"])
        self.assertEqual(self.status("#Tariffs"), ["SECTION_NOT_FOUND"])

    def test_use_case_and_requirement_point_at_definition_not_mention(self):
        doc = "\n".join([
            "See K11 - Set / Update External Charging Limit for details.",            # 1 mention in a sentence
            "the requirements K11.FR.04 and K13.FR.03 apply (see",                    # 2 mention in prose
            "K11.FR.04 and K13.FR.03)",                                               # 3 prose wrapped to line start
            "AND H01.FR.18",                                                          # 4 condition column of a row
            "K11 - Set / Update External Charging Limit",                             # 5 use case heading
            "K11.FR.04    K11.FR.01          The Charging Station SHALL send a",      # 6 row with column gaps
            "H01.FR.18 If the Configuration Variable: The Charging Station SHALL",     # 7 row, gaps collapsed
            "K13.FR.03",                                                              # 8 row, ID alone on its line
        ])
        lines = {rest: ev_kb.locate(rest, doc)[0].line for rest in ("K11", "K11.FR.04", "H01.FR.18", "K13.FR.03")}
        self.assertEqual(lines, {"K11": 5, "K11.FR.04": 6, "H01.FR.18": 7, "K13.FR.03": 8})
        only_mentioned = ev_kb.locate("K11.FR.04", "\n".join(doc.splitlines()[:4]))[0]
        self.assertEqual((only_mentioned.status, only_mentioned.line), ("OK", 2))     # no row: the first mention

    def test_unsupported_locator_is_unchecked(self):
        self.assertEqual(self.status("tabela F"), ["NIESPRAWDZONE"])


class TestCheckAndIndex(unittest.TestCase):
    def setUp(self):
        self.sources = ev_kb.load_sources()
        self.tmp = tempfile.TemporaryDirectory()
        self.ddir = Path(self.tmp.name)
        (self.ddir / "OCPI230.txt").write_text(SAMPLE, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_check_statuses(self):
        def st(tag):
            return ev_kb.check_tag(tag, self.sources, self.ddir, {}).status
        self.assertEqual(st("OCPI230 §10.3.1"), "OK")
        self.assertEqual(st("OCPI230 §99.1"), "SECTION_NOT_FOUND")
        self.assertEqual(st("OCPI230"), "OK")
        self.assertEqual(st("OCPI221 §1"), "NO_TEXT")
        self.assertEqual(st("NOPE §1"), "UNKNOWN_DOCUMENT")

    def test_cli_check_exit_codes(self):
        good = self.ddir / "good.md"
        good.write_text("Fakt `[OCPI230 §10.3.1]`, brak kopii `[OCPI221 §1]`.\n", encoding="utf-8")
        bad = self.ddir / "bad.md"
        bad.write_text("Fakt `[OCPI230 §42.1]`.\n", encoding="utf-8")
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(ev_kb.main(["--docs", str(self.ddir), "check", str(good)]), 0)
        self.assertIn("Werdykt: OK", out.getvalue())
        with redirect_stdout(io.StringIO()):
            self.assertEqual(ev_kb.main(["--docs", str(self.ddir), "check", "--require-text", str(good)]), 1)
            self.assertEqual(ev_kb.main(["--docs", str(self.ddir), "check", str(bad)]), 1)

    def test_check_directory_includes_yaml_files(self):
        folder = self.ddir / "wiedza"
        folder.mkdir()
        (folder / "proces.yaml").write_text('sources: ["[OCPI230 §42.1]"]\n', encoding="utf-8")
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(ev_kb.main(["--docs", str(self.ddir), "check", str(folder)]), 1)
        self.assertIn("proces.yaml", out.getvalue())

    def test_index_accepts_only_registered_sha(self):
        doc = self.ddir / "doc.txt"
        doc.write_text("1. Heading\n", encoding="utf-8")
        digest = hashlib.sha256(doc.read_bytes()).hexdigest()
        cache = self.ddir / "cache"
        res = ev_kb.cmd_index([str(doc)], cache, self.sources)
        self.assertEqual(res[0]["status"], "NOT_IN_REGISTRY")
        fake = {"T1": ev_kb.Source(id="T1", sha256=digest, sha_kind="file")}
        res = ev_kb.cmd_index([str(doc)], cache, fake)
        self.assertEqual(res[0]["status"], "OK")
        self.assertEqual((cache / "T1.txt").read_text(encoding="utf-8"), "1. Heading\n")

    def test_html_to_text(self):
        self.assertEqual(ev_kb.html_to_text("<p>Article&nbsp;5</p><script>x</script><div>a<br>b</div>"),
                         "Article 5\na\nb\n")


class TestRouteSearch(unittest.TestCase):
    def test_route_billing(self):
        res = ev_kb.cmd_route("wycena sesji z taryfy OCPI i step_size w CDR", 3)
        self.assertEqual(res["skills"][0]["skill"], "ev-billing-tariff-expert")
        self.assertTrue(any(d["domain"] == "D09" for d in res["domains"]))

    def test_search_returns_tagged_fragments_and_nothing_for_nonsense(self):
        sources = ev_kb.load_sources()
        hits = ev_kb.cmd_search("totalCost transakcja bezpłatna", 3, sources)
        self.assertTrue(hits)
        self.assertTrue(any("201-P2 I03.FR.04" in h["tags"] for h in hits))
        self.assertEqual(ev_kb.cmd_search("kwantowy reaktor fuzji", 3, sources), [])


if __name__ == "__main__":
    unittest.main()
