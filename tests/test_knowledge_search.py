"""Tests of the database search (evplatform/knowledge/search.py). The database part runs when EV_DB_URL is set (CI)."""
import os
import sys
import unittest
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from evplatform.knowledge import search as ks  # noqa: E402

try:
    import psycopg
    from evplatform.db import importer as imp
    from evplatform.db import migrate as mg
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")


class TestPure(unittest.TestCase):
    def test_terms_drop_stop_words_and_short_tokens(self):
        self.assertEqual(ks.terms("How does the BootNotification.req work?"), ["bootnotification.req", "work"])
        self.assertEqual(ks.terms("a to of"), [])

    def test_terms_are_bounded(self):
        self.assertEqual(len(ks.terms(" ".join(f"word{i}" for i in range(40)))), ks.MAX_TERMS)

    def test_sections_follow_markdown_headings(self):
        text = "---\nname: x\n---\n# Title\nintro\n## Alpha\nseqNo here\n```\n# not a heading\n```\n### Beta\nother\n"
        secs = ks.sections(text)
        self.assertEqual([(x["line"], x["heading"]) for x in secs],
                         [(4, "Title"), (6, "Title > Alpha"), (11, "Title > Alpha > Beta")])
        self.assertEqual(ks.best_section(text, ["seqno"]), {"heading": "Title > Alpha", "line": 6})
        self.assertIsNone(ks.best_section(text, ["absent"]))

    def test_version_of(self):
        self.assertEqual(ks.version_of("ocpp-2.0.1", None, []), ("OCPP", "2.0.1"))
        self.assertEqual(ks.version_of(None, None, ["16"]), ("OCPP", "1.6"))
        self.assertEqual(ks.version_of(None, None, ["OCPI230"]), ("OCPI", "2.3.0"))
        self.assertIsNone(ks.version_of(None, None, []))


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class TestDatabase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "evi_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)
        imp.import_knowledge(cls.url, ROOT, keep=2)

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def conn(self):
        return psycopg.connect(self.url, autocommit=True)

    def test_finds_records_with_versions_and_tags(self):
        with self.conn() as c:
            r = ks.search(c, "Reset charging station", 10)
        self.assertTrue(r["hits"])
        self.assertTrue(any(h["version"] for h in r["hits"]))
        self.assertTrue(any(h["tags"] for h in r["hits"]))

    def test_version_filter_is_strict(self):
        with self.conn() as c:
            r = ks.search(c, "Reset", 30, protocol="OCPP", version="2.1")
        self.assertTrue(r["hits"])
        self.assertTrue(all((h["protocol"], h["version"]) == ("OCPP", "2.1") for h in r["hits"]))

    def test_mixed_versions_get_a_warning(self):
        with self.conn() as c:
            r = ks.search(c, "Reset", 30, protocol="OCPP")
        versions = {h["version"] for h in r["hits"]}
        if len(versions) > 1:
            self.assertTrue(any("mix versions" in w for w in r.get("warnings", [])))

    def test_unknown_term_is_an_empty_result_with_a_note(self):
        with self.conn() as c:
            r = ks.search(c, "zzzqqqxxx")
        self.assertEqual(r["hits"], [])
        self.assertIn("memory", r["note"])

    def test_applied_filters_and_editions_are_stated(self):
        """SP-23, F5-01: the result says which protocol, version, edition and errata it applied."""
        with self.conn() as c:
            r = ks.search(c, "Reset", 30, protocol="OCPP", version="2.0.1")
        self.assertEqual(r["applied"]["errata"], "applied")
        self.assertEqual(r["applied"]["editions"], {"OCPP 2.0.1": "Edition 4"})
        self.assertEqual(r["applied"]["errata_documents"], ["201-E"])
        self.assertTrue(all(h["edition"] == "Edition 4" for h in r["hits"]))

    def test_an_edition_the_base_does_not_hold_returns_nothing_and_says_so(self):
        with self.conn() as c:
            held = ks.search(c, "Reset", 30, protocol="OCPP", version="2.0.1", edition="Edition 4")
            other = ks.search(c, "Reset", 30, protocol="OCPP", version="2.0.1", edition="Edition 3")
            self.assertIn("error", ks.search(c, "Reset", 5, edition="Edition 4"))
            self.assertIn("error", ks.search(c, "Reset", 5, errata="maybe"))
        self.assertTrue(held["hits"])
        self.assertEqual(other["hits"], [])
        self.assertIn("Edition 4 only", other["note"])

    def test_records_changed_by_errata_are_marked_and_ignored_errata_is_explained(self):
        with self.conn() as c:
            applied = ks.search(c, "retry attempts message", 30, protocol="OCPP", version="2.0.1")
            ignored = ks.search(c, "retry attempts message", 30, protocol="OCPP", version="2.0.1", errata="ignored")
        amended = [h for h in applied["hits"] if h.get("errata")]
        self.assertTrue(amended)
        self.assertTrue(all(t.startswith("201-E") for h in amended for t in h["errata"]))
        self.assertEqual(ignored["applied"]["errata"], "ignored")
        self.assertTrue(any("errata=ignored" in w for w in ignored["warnings"]))

    def test_skill_hits_point_at_a_section_of_the_file(self):
        with self.conn() as c:
            r = ks.search(c, "seqNo licznik", 30)
        skill_hits = [h for h in r["hits"] if h["kind"] in ("skill", "skill_reference")]
        self.assertTrue(any("section" in h for h in skill_hits))
        for h in skill_hits:                               # a match in the description only has no section
            if "section" not in h:
                continue
            line = (ROOT / h["file"]).read_text(encoding="utf-8").splitlines()[h["section"]["line"] - 1]
            self.assertTrue(line.startswith("#"), (h["file"], line))
            self.assertTrue(line.rstrip("# ").endswith(h["section"]["heading"].split(" > ")[-1]), (h["file"], line))
        self.assertTrue(all("section" not in h for h in r["hits"] if not h["kind"].startswith("skill")))

    def test_requirements_rank_before_skills(self):
        with self.conn() as c:
            r = ks.search(c, "Reset", 30)
        order = [(not h.get("name_match", False), ks.KIND_RANK.get(h["kind"], 9)) for h in r["hits"]]
        self.assertEqual(order, sorted(order))             # named records first, then the authority order

    def test_records_the_query_names_come_first(self):
        with self.conn() as c:
            boot = ks.search(c, "BootNotification request fields", 5)["hits"]
            v21 = ks.search(c, "How does a charging station reset in OCPP 2.1", 5)["hits"]
            dc = ks.search(c, "charging", 30)["hits"]
        self.assertTrue(boot[0]["name_match"] and boot[0]["key"].endswith("/BootNotification"))
        self.assertEqual(v21[0]["version"], "2.1")
        self.assertFalse(any(h.get("name_match") for h in dc if h["key"].startswith("dc-charging")))
        self.assertEqual(ks.name_tokens("variable", "OCPPCommCtrlr.HeartbeatInterval"), ["heartbeat", "interval"])
        self.assertEqual(ks.name_tokens("requirement", "cold-boot.01"), ["cold", "boot"])


if __name__ == "__main__":
    unittest.main()
