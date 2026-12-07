"""Tests of the knowledge importer (evplatform/db/importer.py, plan task F2-10).

Plan-level checks run without a database. Checks against a real database run when EV_DB_URL is set (CI runs them on
a pgvector service container); each class works in its own temporary database.
"""
import json
import os
import sys
import unittest
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import ev_kb_model  # noqa: E402
from evplatform.db import importer as imp  # noqa: E402
from evplatform.db import migrate as mg  # noqa: E402

try:
    import psycopg
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False

DB_URL = os.environ.get("EV_DB_URL", "")
PLAN = imp.build_plan(ROOT)


class TestPlan(unittest.TestCase):
    def test_counts_match_the_files(self):
        model = ev_kb_model.load_model(ROOT)
        c = PLAN.counts()
        self.assertEqual(c["process"], len(model["processes"]))
        self.assertEqual(c["action"], len(model["actions"]))
        self.assertEqual(c["message"], len(model["messages"]))
        self.assertEqual(c["variable"], len(model["variables"]))
        self.assertEqual(c["requirement"], sum(len(d.get("requirements") or []) for d in model["requirements"].values()))

    def test_identifiers_follow_the_model_loader(self):
        model = ev_kb_model.load_model(ROOT)
        keys = PLAN.keys()
        for plan_kind, model_kind in (("process", "processes"), ("action", "actions"), ("message", "messages"), ("variable", "variables")):
            self.assertEqual(keys[plan_kind], set(model[model_kind]), plan_kind)

    def test_keys_are_unique_per_kind(self):
        seen = set()
        for e in PLAN.entities:
            self.assertNotIn((e.kind, e.key), seen, (e.kind, e.key))
            seen.add((e.kind, e.key))

    def test_test_cases_and_their_links_are_planned(self):
        self.assertIn("TC_B_01_CS", PLAN.keys()["test_case"])
        refs = {t["test_ref"] for t in PLAN.test_links}
        self.assertIn("oca:ocpp-2.0.1:TC_B_01_CS", refs)
        self.assertNotIn("oca:ocpp-2.0.1:TC_C_127_CS", refs)              # removed by an errata
        self.assertTrue(all(t["evidence"]["requirement_ids"] for t in PLAN.test_links))

    def test_skills_and_their_references_are_entities(self):
        keys = PLAN.keys()
        self.assertIn("ev-ocpp-expert", keys["skill"])
        self.assertTrue(any(k.startswith("ev-ocpp-expert/") for k in keys["skill_reference"]))

    def test_references_between_records_resolve(self):
        by_id = {e.id: e for e in PLAN.entities}
        pairs = {(by_id[a].key, by_id[b].key, t) for a, b, t in PLAN.refs}
        self.assertIn(("cold-boot", "ocpp-2.0.1/BootNotification", "message"), pairs)
        self.assertIn(("ac-charging-16", "OCPP16.MinimumStatusDuration", "variable"), pairs)
        self.assertIn(("ocpp-2.0.1/Reset", "ocpp-2.0.1/ResetResponse", "message"), pairs)

    def test_source_tags_and_unavailable_links_are_collected(self):
        by_id = {e.id: e.key for e in PLAN.entities}
        tags = {(by_id[s["entity"]], s["tag"]) for s in PLAN.entity_sources}
        self.assertIn(("cold-boot", "201-P2 B01.FR.08"), tags)
        self.assertTrue(any(s["doc"] == "UNAVAILABLE" and by_id[s["entity"]] == "ac-charging-rfid" for s in PLAN.entity_sources))
        titles = {u["title"] for u in PLAN.unavailable}
        for s in PLAN.entity_sources:
            if s["unavailable"]:
                self.assertIn(s["unavailable"], titles)

    def test_every_requirement_has_a_protocol_version(self):
        self.assertEqual(len(PLAN.requirements), PLAN.counts()["requirement"])
        for r in PLAN.requirements:
            self.assertTrue(r["protocol"] and r["version"], r["key"])
        self.assertEqual(next(r for r in PLAN.requirements if r["key"] == "cold-boot.01")["protocol"], "OCPP")

    def test_protocol_version_of_a_tag(self):
        self.assertEqual(imp.protocol_version_of(["[201-P2 B01]"]), ("OCPP", "2.0.1", "Edition 4"))
        self.assertEqual(imp.protocol_version_of(["[21-P2 B13]"]), ("OCPP", "2.1", "Edition 2"))
        self.assertEqual(imp.protocol_version_of(["[16 §5.4]"]), ("OCPP", "1.6", "Edition 2"))
        self.assertEqual(imp.protocol_version_of(["[OCPI230 §13.1]"]), ("OCPI", "2.3.0", None))
        self.assertEqual(imp.protocol_version_of(["[AFIR art. 5]"]), ("AFIR", "unversioned", None))
        self.assertEqual(imp.protocol_version_of([]), ("unspecified", "unversioned", None))

    def test_superseded_snapshots_are_not_synced(self):
        src = {x["key"]: x for x in PLAN.sources}
        self.assertFalse(src["ESTAT-EQR"]["enabled"])
        self.assertTrue(src["ESTAT-EQR-20261206"]["enabled"])

    def test_registers_are_complete_and_confidential_sources_hold_metadata_only(self):
        import ev_kb
        self.assertEqual(sum(len(s["documents"]) for s in PLAN.sources if s["classification"] == "public"),
                         len(ev_kb.load_sources(ROOT)))
        conf = [s for s in PLAN.sources if s["classification"] == "confidential"]
        self.assertTrue(conf)
        for s in conf:
            self.assertEqual(s["storage_mode"], "metadata_only")
        self.assertTrue(all(s["storage_mode"] == "locator_only" for s in PLAN.sources if s["classification"] == "public"))
        self.assertEqual(len(PLAN.unavailable), len(ev_kb.load_unavailable(ROOT)))

    def test_taxonomy_is_complete(self):
        self.assertEqual(sum(1 for d in PLAN.domains if d["level"] == 1), 23)
        self.assertEqual(sum(1 for d in PLAN.domains if d["level"] == 2), 129)
        self.assertEqual(len({d["key"] for d in PLAN.domains}), len(PLAN.domains))
        self.assertIn(("D07.04", "ev-charging-operations-expert"), set(PLAN.domain_skills))

    def test_search_text_skips_source_tags_and_is_bounded(self):
        text = imp.search_text({"title": "Reset", "sources": ["[201-P2 B11]"], "notes": ["restart"], "n": 3})
        self.assertIn("Reset", text)
        self.assertIn("restart", text)
        self.assertNotIn("B11", text)
        self.assertLessEqual(len(imp.search_text({"x": "a" * 500_000})), imp.MAX_SEARCH_TEXT)

    def test_dry_run_prints_the_counts(self):
        import io
        from contextlib import redirect_stdout
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(imp.main(["--dry-run", "--root", str(ROOT)]), 0)
        self.assertEqual(json.loads(buf.getvalue())["process"], PLAN.counts()["process"])

    def test_missing_url_is_an_error(self):
        old = os.environ.pop("EV_DB_URL", None)
        try:
            self.assertEqual(imp.main([]), 2)
        finally:
            if old:
                os.environ["EV_DB_URL"] = old


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class TestDatabase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.admin = DB_URL
        cls.name = "evi_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(cls.admin, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)
        cls.first = imp.import_knowledge(cls.url, ROOT, keep=2)

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(cls.admin, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def conn(self):
        return psycopg.connect(self.url, autocommit=True)

    def test_the_first_import_has_no_problems_and_the_counts_match_git(self):
        self.assertEqual(self.first["problems"], [])
        self.assertEqual(self.first["counts"], PLAN.counts())

    def test_rows_in_the_tables(self):
        with self.conn() as c:
            n = lambda sql: c.execute(sql).fetchone()[0]
            current = "(SELECT id FROM knowledge.index_builds WHERE status = 'current')"
            per_build = sum(v for k, v in PLAN.counts().items() if k in PLAN.keys())
            self.assertEqual(n(f"SELECT count(*) FROM knowledge.entities WHERE build_id = {current}"), per_build)
            self.assertEqual(n("SELECT count(*) FROM knowledge.requirements r JOIN knowledge.entities e ON e.id = r.entity_id "
                               f"WHERE e.build_id = {current}"), PLAN.counts()["requirement"])
            self.assertEqual(n("SELECT count(*) FROM taxonomy.domains"), 152)
            self.assertEqual(n("SELECT count(*) FROM source.sources"), len(PLAN.sources))
            self.assertEqual(n("SELECT count(*) FROM source.documents"), PLAN.counts()["documents"])
            self.assertEqual(n("SELECT count(*) FROM source.unavailable_documents"), 38)
            self.assertGreater(n("SELECT count(*) FROM knowledge.entity_sources WHERE unavailable_id IS NOT NULL"), 0)
            self.assertGreater(n("SELECT count(*) FROM knowledge.entity_refs"), 0)

    def _current(self, c, sql, *args):
        return c.execute(sql.replace("{build}", "(SELECT id FROM knowledge.index_builds WHERE status = 'current')"), args).fetchall()

    def test_every_tag_resolves_in_the_database_as_in_the_files(self):
        """F2-10a: the tags in knowledge/ and skills/ are the tags of the index, and a document is known to the
        database exactly when ev_kb check knows it."""
        import ev_kb
        sources = ev_kb.load_sources(ROOT)
        files = {tag for path in ev_kb.corpus(ROOT) if path.name != "niedostepne.yaml"
                 for _line, tag in ev_kb.extract_tags(path.read_text(encoding="utf-8"), sources)}
        with self.conn() as c:
            db = {r[0] for r in self._current(c, "SELECT DISTINCT s.tag FROM knowledge.entity_sources s JOIN knowledge.entities e "
                                                 "ON e.id = s.entity_id WHERE e.build_id = {build} AND s.unavailable_id IS NULL")}
            known = {r[0] for r in self._current(c, "SELECT key FROM knowledge.entities WHERE build_id = {build} "
                                                    "AND kind = 'source_document'")}
        self.assertEqual(sorted(files - db), [])
        self.assertEqual(sorted(db - files), [])
        self.assertEqual(known, set(sources))
        for tag in files:
            doc = ev_kb.split_tag(tag)[0]
            self.assertEqual(doc in known, doc in sources, tag)

    def test_unavailable_and_confidential_documents_cannot_be_cited(self):
        """F2-10b: entries of niedostepne.yaml and sources/poufne/ have no path to a citation or to the content index."""
        import ev_kb
        titles = {e["nazwa"] for e in ev_kb.load_unavailable(ROOT)}
        with self.conn() as c:
            known = {r[0] for r in self._current(c, "SELECT key FROM knowledge.entities WHERE build_id = {build} "
                                                    "AND kind = 'source_document'")}
            stored = {r[0] for r in self._current(c, "SELECT key FROM knowledge.entities WHERE build_id = {build} "
                                                     "AND kind = 'unavailable_document'")}
            links = self._current(c, "SELECT s.doc_key, s.locator FROM knowledge.entity_sources s JOIN knowledge.entities e "
                                     "ON e.id = s.entity_id WHERE e.build_id = {build} AND s.unavailable_id IS NOT NULL")
            searchable = self._current(c, "SELECT kind, key FROM knowledge.entities WHERE build_id = {build} AND kind IN "
                                          "('source_document','unavailable_document','taxonomy') AND length(search_vector) > 0")
            confidential = {r[0] for r in c.execute("SELECT d.doc_key FROM source.documents d JOIN source.source_versions v "
                                                     "ON v.id = d.source_version_id JOIN source.sources s ON s.id = v.source_id "
                                                     "WHERE s.classification = 'confidential'")}
        self.assertEqual(stored, titles)
        self.assertFalse(stored & known)
        self.assertTrue(links and all(doc == "UNAVAILABLE" and loc is None for doc, loc in links))
        self.assertEqual(searchable, [])
        self.assertTrue(confidential)
        self.assertFalse(confidential & known)

    def test_taxonomy_in_the_database_matches_the_yaml(self):
        """F2-10c: domains, subdomains, facet values and the skills of each subdomain are all in the database."""
        import yaml
        tax = yaml.safe_load((ROOT / "taxonomy" / "taxonomy.yaml").read_text(encoding="utf-8"))
        domains = tax["domains"]
        subs = [s for d in domains for s in d.get("subdomains") or []]
        pairs = {(d["id"], s) for d in domains for s in d.get("skills") or []} | \
                {(s["id"], k) for s in subs for k in s.get("skills") or []}
        facets = {(f, str(v)) for f, spec in (tax.get("facets") or {}).items() for v in (spec or {}).get("values") or []}
        with self.conn() as c:
            n = lambda sql: c.execute(sql).fetchone()[0]
            self.assertEqual(n("SELECT count(*) FROM taxonomy.domains WHERE level = 1"), len(domains))
            self.assertEqual(n("SELECT count(*) FROM taxonomy.domains WHERE level = 2"), len(subs))
            self.assertEqual({tuple(r) for r in c.execute("SELECT facet, value FROM taxonomy.facets")}, facets)
            self.assertEqual({tuple(r) for r in c.execute("SELECT domain_key, skill_name FROM taxonomy.domain_skills")}, pairs)
            skills = {r[0] for r in self._current(c, "SELECT key FROM knowledge.entities WHERE build_id = {build} AND kind = 'skill'")}
            record = self._current(c, "SELECT body FROM knowledge.entities WHERE build_id = {build} AND kind = 'taxonomy'")
        self.assertEqual(skills, {p.parent.name for p in (ROOT / "skills").glob("*/SKILL.md")})
        self.assertEqual(record[0][0], ev_kb_model._jsonable(tax))

    def test_confidential_source_is_metadata_only(self):
        with self.conn() as c:
            row = c.execute("SELECT classification, storage_mode FROM source.sources WHERE source_key = 'emip'").fetchone()
        self.assertEqual(row, ("confidential", "metadata_only"))

    def test_full_text_search_over_the_imported_records(self):
        with self.conn() as c:
            keys = [r[0] for r in c.execute("SELECT key FROM knowledge.entities WHERE kind = 'message' AND "
                                            "search_vector @@ plainto_tsquery('simple', 'heartbeat') ORDER BY key")]
        self.assertTrue(any("Heartbeat" in k for k in keys))

    def test_a_second_import_replaces_the_current_build_and_prunes_old_ones(self):
        second = imp.import_knowledge(self.url, ROOT, keep=2)
        third = imp.import_knowledge(self.url, ROOT, keep=2)
        self.assertEqual((second["problems"], third["problems"]), ([], []))
        self.assertEqual(third["counts"], self.first["counts"])
        with self.conn() as c:
            statuses = [r[0] for r in c.execute("SELECT status FROM knowledge.index_builds ORDER BY built_at")]
            entities = c.execute("SELECT count(*) FROM knowledge.entities").fetchone()[0]
        self.assertEqual(sorted(statuses), ["current", "superseded"])
        self.assertEqual(entities, 2 * sum(v for k, v in PLAN.counts().items() if k in PLAN.keys()))
        with self.conn() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM source.sources").fetchone()[0], len(PLAN.sources))   # upserts, no duplicates

    def test_requirement_ids_are_stable_across_imports(self):
        with self.conn() as c:
            before = dict(c.execute("SELECT req_key, id FROM knowledge.requirements WHERE scope = 'standard'").fetchall())
        imp.import_knowledge(self.url, ROOT, keep=2)
        with self.conn() as c:
            after = dict(c.execute("SELECT req_key, id FROM knowledge.requirements WHERE scope = 'standard'").fetchall())
            current = c.execute("SELECT count(*) FROM knowledge.requirements r JOIN knowledge.entities e ON e.id = r.entity_id "
                                "WHERE e.build_id = (SELECT id FROM knowledge.index_builds WHERE status = 'current')").fetchone()[0]
        self.assertEqual(before, after)
        self.assertEqual(current, PLAN.counts()["requirement"])

    def test_a_requirement_removed_from_git_is_kept_as_withdrawn(self):
        imp.import_knowledge(self.url, ROOT, keep=3)               # makes sure a superseded build exists
        with self.conn() as c:
            proto = c.execute("SELECT id FROM knowledge.protocol_versions LIMIT 1").fetchone()[0]
            old_entity = c.execute("SELECT e.id FROM knowledge.entities e JOIN knowledge.index_builds b ON b.id = e.build_id "
                                   "WHERE b.status = 'superseded' AND e.kind = 'requirement' LIMIT 1").fetchone()[0]
            c.execute("INSERT INTO knowledge.requirements (id, entity_id, topic, req_key, scope, protocol_version_id, paraphrase, kind, status) "
                      "VALUES (gen_random_uuid(), %s, 't', 'gone.01', 'standard', %s, 'p', 'must', 'verified')", (old_entity, proto))
        imp.import_knowledge(self.url, ROOT, keep=1)               # prunes every superseded build
        with self.conn() as c:
            row = c.execute("SELECT entity_id, status FROM knowledge.requirements WHERE req_key = 'gone.01'").fetchone()
        self.assertEqual(row, (None, "withdrawn"))

    def test_oca_test_cases_and_inferred_links(self):
        """G-021: test cases are records of the build; links are inferred, and an import keeps a reviewed link."""
        imp.import_knowledge(self.url, ROOT, keep=2)
        with self.conn() as c:
            n = c.execute("SELECT count(*) FROM knowledge.entities WHERE kind = 'test_case' AND build_id = "
                          "(SELECT id FROM knowledge.index_builds WHERE status = 'current')").fetchone()[0]
            self.assertEqual(n, PLAN.counts()["test_case"])
            links = c.execute("SELECT link_status, count(*) FROM process.requirement_test_links GROUP BY 1").fetchall()
            self.assertEqual(dict(links), {"inferred": len(PLAN.test_links)})
            rid = c.execute("SELECT id FROM knowledge.requirements WHERE req_key = 'cold-boot.01'").fetchone()[0]
            ev = c.execute("SELECT evidence FROM process.requirement_test_links WHERE requirement_id = %s "
                           "AND test_ref = 'oca:ocpp-2.0.1:TC_B_01_CS'", (rid,)).fetchone()[0]
            self.assertEqual(ev["basis"], "shared requirement id")
            c.execute("UPDATE process.requirement_test_links SET link_status = 'rejected', reviewed_at = now(), "
                      "evidence = '{\"basis\": \"review\", \"why\": \"x\"}' "
                      "WHERE requirement_id = %s AND test_ref = 'oca:ocpp-2.0.1:TC_B_01_CS'", (rid,))
            c.execute("INSERT INTO process.requirement_test_links (requirement_id, test_ref, link_status, evidence) "
                      "VALUES (%s, 'oca:ocpp-2.0.1:TC_Z_99_CS', 'inferred', '{\"basis\": \"shared requirement id\"}')", (rid,))
        imp.import_knowledge(self.url, ROOT, keep=2)
        with self.conn() as c:
            row = c.execute("SELECT link_status, evidence FROM process.requirement_test_links WHERE requirement_id = %s "
                            "AND test_ref = 'oca:ocpp-2.0.1:TC_B_01_CS'", (rid,)).fetchone()
            self.assertEqual(row, ("rejected", {"basis": "review", "why": "x"}))
            self.assertIsNone(c.execute("SELECT 1 FROM process.requirement_test_links "
                                        "WHERE test_ref = 'oca:ocpp-2.0.1:TC_Z_99_CS'").fetchone())
            c.execute("DELETE FROM process.requirement_test_links WHERE link_status = 'rejected'")
        imp.import_knowledge(self.url, ROOT, keep=2)

    def test_verify_detects_a_loss(self):
        imp.import_knowledge(self.url, ROOT, keep=2)
        with self.conn() as c:
            c.execute("DELETE FROM process.requirement_test_links WHERE requirement_id IN "
                      "(SELECT id FROM knowledge.requirements WHERE req_key = 'cold-boot.01')")
            c.execute("DELETE FROM knowledge.requirements WHERE req_key = 'cold-boot.01'")
            c.execute("DELETE FROM knowledge.entity_sources WHERE entity_id IN (SELECT id FROM knowledge.entities WHERE key = 'cold-boot.01')")
            c.execute("DELETE FROM knowledge.entities WHERE key = 'cold-boot.01'")
            problems = imp.verify(c, PLAN)
        self.assertTrue(any("cold-boot.01" in p for p in problems), problems)
        imp.import_knowledge(self.url, ROOT, keep=2)               # restores a clean current build


if __name__ == "__main__":
    unittest.main()
