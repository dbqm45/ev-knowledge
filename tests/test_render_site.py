"""Przeglądarka wiedzy (tools/render_site.py): generuje się z repozytorium, linkuje znaczniki i nie zawiera tekstów źródeł."""
import importlib.util
import json
import re
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("render_site", ROOT / "tools" / "render_site.py")
rs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rs)


class TestRenderSite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = rs.build_data(ROOT)

    def test_every_skill_and_file_present(self):
        skills = sorted(p.parent.name for p in (ROOT / "skills").glob("*/SKILL.md"))
        self.assertEqual(sorted(self.data["skills"]), skills)
        for s in skills:
            refs = {p.name for p in (ROOT / "skills" / s / "references").glob("*.md")}
            self.assertEqual(set(self.data["skills"][s]["files"]), refs | {"SKILL.md"}, s)

    def test_tags_become_links_to_registered_sources(self):
        f = next(x for x in self.data["files"] if x["skill"] == "ev-ocpp-expert" and x["file"] == "SKILL.md")
        self.assertGreater(f["tags"], 0)
        self.assertEqual(f["html"].count('class="tag"'), f["tags"])
        for x in self.data["files"]:
            for d in x["docs"]:
                self.assertIn(d, self.data["sources"])

    def test_linker_and_markdown(self):
        lk = rs.Linker({"OCPI230": type("S", (), {"title": "OCPI"})()}, {"ev-x": ["SKILL.md", "a.md"]})
        h = rs.md_to_html("| A | B |\n|---|---|\n| `[OCPI230 §10.3.1]` | `references/a.md` |\n\n- **x** [OCPI230 §8]\n",
                          lk, "ev-x")
        self.assertIn('href="#zrodlo--OCPI230"', h)
        self.assertIn('href="#plik--ev-x--a.md"', h)
        self.assertIn("<strong>x</strong>", h)
        self.assertEqual(h.count('class="tag"'), 2)
        self.assertNotIn("<script", rs.md_to_html("<script>alert(1)</script>", lk, "ev-x"))

    def test_page_has_no_source_texts(self):
        page = rs.render(self.data)
        self.assertNotIn(".cache/ev-kb", page)
        self.assertNotIn("ev-kb-poufne", page)
        self.assertEqual(page.count("</script>"), 3)        # dane JSON nie mogą zamknąć znacznika <script>

    def test_soft_layout_like_migration_intelligence(self):
        """Układ „Soft”: biały panel boczny z marką, górny pasek z okruszkami i wyszukiwarką, jasny motyw."""
        page = rs.render(self.data)
        for needle in ('class="treewrap sidebar"', 'class="brand"', 'class="topbar"', 'id="crumbs"', 'id="q"',
                       "--bg:#f2f3f5", "--accent:#0a4f9e", "color-scheme:light"):
            self.assertIn(needle, page)
        self.assertNotIn('data-theme="dark"><', page)                       # jasny jest domyślny: atrybut ustawia dopiero JS
        self.assertIn('html[data-theme="dark"]{', page)                    # tryb ciemny (paleta UX v3.2)
        self.assertIn("--accent:#86b5f2", page)
        self.assertEqual(page.count('@font-face{font-family:"Inter"'), 2)   # latin and latin-ext, embedded
        self.assertIn('--font:Inter,', page)
        self.assertIn('id="theme"', page)                                  # przełącznik w górnym pasku
        self.assertIn("localStorage.getItem('ev-theme')", page)
        self.assertEqual(page.count('class="crumb"'), page.count('<div class="cols'))   # każda notatka ma okruszki
        self.assertIn('class="crumb-current"', page)
        self.assertEqual(rs._note(["A", "B"], "x").count('class="crumb-up"'), 1)

    def test_three_panes_and_category_notes(self):
        """Lewy panel kategorii, notatki domen i poddomen, prawy panel z linkami zwrotnymi."""
        page = rs.render(self.data)
        self.assertIn('<nav class="tree"', page)
        for dom in self.data["domains"]:
            self.assertIn(f'<section id="dom--{dom["id"]}">', page)
            for s in dom["subdomains"]:
                self.assertIn(f'<section id="sub--{s["id"]}">', page)
                self.assertIn(f'href="#sub--{s["id"]}"', page)
        f = next(x for x in self.data["files"] if x["file"] == "sesja-przerwana.md")
        self.assertTrue(f["backlinks"])
        self.assertTrue(all(isinstance(t, str) for d in self.data["domains"] for s in d["subdomains"] for t in s["topics"]))

    def test_sequence_diagram(self):
        lk = rs.Linker({"OCPI230": type("S", (), {"title": "OCPI"})()}, {"ev-x": ["SKILL.md"]})
        src = ("tytul: T\nuczestnicy:\n  - {id: a, nazwa: A}\n  - {id: b, nazwa: B}\nkroki:\n"
               "  - {od: a, do: b, tekst: X, zrodla: \"[OCPI230 §9.1.1] [NIEMA §1]\"}\n  - {notka: N, zrodla: \"[OCPI230 §10]\"}\n")
        h = rs.md_to_html("```diagram-sekwencji\n" + src + "```\n", lk, "ev-x")
        self.assertIn("<svg", h)
        self.assertEqual(h.count('href="#zrodlo--OCPI230"'), 2)
        self.assertIn("brak w rejestrze", h)                       # znacznik spoza rejestru widać od razu
        bad = rs.md_to_html("```diagram-sekwencji\nuczestnicy: [\n```\n", lk, "ev-x")
        self.assertIn("Diagram nieczytelny", bad)

    def test_context_diagram(self):
        lk = rs.Linker({"OCPI230": type("S", (), {"title": "OCPI"})()}, {"ev-x": ["SKILL.md"]})
        src = ("wezly:\n  - {id: a, nazwa: A, kol: 0, wiersz: 0}\n  - {id: b, nazwa: B, kol: 1, wiersz: 0}\n"
               "polaczenia:\n  - {od: a, do: b, tekst: X, zrodla: \"[OCPI230 §2.3]\", strzalka: true}\n")
        h = rs.md_to_html("```diagram-kontekstu\n" + src + "```\n", lk, "ev-x")
        self.assertIn("<svg", h)
        self.assertIn('href="#zrodlo--OCPI230"', h)
        self.assertIn("cx-head", h)

    def test_repo_diagrams_cite_registered_sources(self):
        page = rs.render(self.data)
        self.assertIn('<figure class="seq">', page)
        self.assertNotIn("brak w rejestrze", page)

    def test_views_are_inert_templates_mounted_by_the_router(self):
        """Every view is pre-rendered HTML in an inert <template>; the router mounts it on first visit (JavaScript required)."""
        page = rs.render(self.data)
        body = page[page.index("<main>"):page.index("</main>")]
        self.assertEqual(body.count("<template data-view="), body.count("<section id="))
        self.assertIn('<template data-view="start"><section id="start">', body)
        self.assertIn("<noscript>", body)
        self.assertNotIn("section:target", page)
        for fn in ("function viewSource(id)", "function mount(id)", "function show(id)"):
            self.assertIn(fn, page)
        self.assertIn('<section id="start">', body)
        self.assertIn('<section id="plik--ev-ocpp-expert--SKILL.md">', body)
        self.assertIn('<section id="zrodlo--OCPI230">', body)
        self.assertGreater(body.count('class="tag"'), 1000)
        self.assertLess(body.rindex('<section id="start">'), len(body))
        self.assertGreater(body.rindex('<section id="start">'), body.rindex('<section id="zrodlo--'))   # domyślny widok na końcu

    def test_server_page_is_a_shell_with_views_loaded_on_demand(self):
        """F5-14: the page from the server embeds the first screen and search; the other views come from the server."""
        parts = rs.render_parts(self.data)
        shell = parts["shell"]
        body = shell[shell.index("<main>"):shell.index("</main>")]
        self.assertEqual(sorted(x.split('"')[1] for x in body.split("<template data-view=")[1:]), sorted(rs.SHELL_VIEWS))
        self.assertEqual(shell.count("</script>"), 3)
        self.assertLess(len(shell), len(parts["page"]) / 5)
        tag = '<script id="data" type="application/json">'
        data = json.loads(shell[shell.index(tag) + len(tag):].split("</script>")[0])
        self.assertEqual(data["server"]["dynamic"], ["aktualizacje", "systems", "audits", "company-processes"])
        self.assertIn("proces--ac-charging-rfid", data["server"]["views"])
        self.assertEqual(set(parts["views"]), set(data["server"]["views"]) - set(rs.DYNAMIC_VIEWS))
        self.assertTrue(parts["views"]["proces--ac-charging-rfid"].startswith('<section id="proces--ac-charging-rfid">'))
        self.assertIn("fetch(BASE+path", shell)
        self.assertEqual(len(parts["texts"]), len(self.data["files"]))
        self.assertFalse(any(re.search(r"<(p|a|div|span)[ >]", t) for t in parts["texts"].values()))   # plain text
        self.assertNotIn('"server"', parts["page"])                       # the static file stays self-contained

    def test_knowledge_updates_view_states(self):
        """F5-14, F5-15: no data means a clear message, never invented values."""
        static = rs.view_updates(None)
        self.assertIn("static file", static)
        self.assertIn("EV_DB_URL", rs.view_updates({"database": "not_configured"}))
        self.assertIn("did not answer", rs.view_updates({"database": "error"}))
        empty = rs.view_updates({"database": "ok", "summary": {"sources": 0, "enabled": 0, "synced": 0, "never_synced": 0,
                                                               "failed": 0, "running": 0, "pending_versions": 0,
                                                               "last_successful_sync_at": None,
                                                               "oldest_successful_sync_at": None},
                                 "sources": [], "changes": []})
        self.assertIn("never", empty)
        self.assertIn("No document has been ingested yet", empty)
        src = {"source": "S1", "name": "One", "enabled": True, "delivery": "fetched", "update_frequency": "monthly",
               "sync_status": "needs_human", "attention": ["host is blocked"], "last_checked_at": None,
               "last_successful_sync_at": None, "current_version": "2026-11-07", "pending_versions": 0}
        ok = dict(src, source="S2", sync_status="ok", attention=[], last_successful_sync_at="2026-12-10T10:00:00+00:00")
        full = rs.view_updates({"database": "ok", "summary": {"sources": 2, "enabled": 2, "synced": 1, "never_synced": 1,
                                                              "failed": 1, "running": 0, "pending_versions": 0,
                                                              "last_successful_sync_at": "2026-12-10T10:00:00+00:00",
                                                              "oldest_successful_sync_at": None},
                                "sources": [src, ok], "changes": []})
        for text in ('<div class="kst warn"><span class="kl">Failed or waiting for a person</span><b>1</b></div>',
                     '<span class="bd st st-bad">needs a person</span>', '<span class="bd st st-ok">ok</span>',
                     '<i style="width:50.0%">', 'data-target="sync-sources"', '<tr data-f="attention never">',
                     '<tr data-f="synced">', 'data-f="attention" aria-pressed=false>Needs attention<span>1</span>'):
            self.assertIn(text, full)
        page = rs.render(self.data)
        self.assertIn('<section id="aktualizacje">', page)
        self.assertIn('href="#aktualizacje"', page)
        self.assertIn('id="sync" href="#aktualizacje" hidden', page)       # the indicator needs the server

    def test_systems_and_audits_view_states(self):
        """F5-14a: the same rule as Knowledge updates; structure only, inferred dependencies said to be proposals."""
        for view in (rs.view_systems, rs.view_audits, rs.view_company_processes):
            self.assertIn("static file", view(None))
            self.assertIn("EV_DB_URL", view({"database": "not_configured"}))
            self.assertIn("did not answer", view({"database": "error"}))
        self.assertIn("No repository has been imported yet", rs.view_systems({"database": "ok", "repositories": []}))
        self.assertIn("No audit run yet", rs.view_audits({"database": "ok", "runs": []}))
        sys_page = rs.view_systems({"database": "ok", "repositories": [{
            "repository": "csms", "commit": "c" * 40,
            "components": [{"component": "gateway", "language": "javascript", "endpoints": 1, "tables": 0},
                           {"component": "<b>", "language": None, "endpoints": 0, "tables": 1}],
            "dependencies": [{"source": "gateway", "target": "<b>", "type": "calls_api"}]}]})
        self.assertIn("calls the API of <code>&lt;b&gt;</code>", sys_page)
        self.assertIn("proposals with evidence", sys_page)
        self.assertIn('<span class="kl">Inferred dependencies</span><b>1</b>', sys_page)
        self.assertIn('<span class="htag" title="Commit of the latest ready snapshot">cccccccccccc</span>', sys_page)
        self.assertNotIn("<code><b>", sys_page)
        runs = rs.view_audits({"database": "ok", "runs": [{
            "audit_run_id": "0123456789", "audit_type": "message_trace", "run_status": "failed", "protocol": "ocpp-2.0.1",
            "process": None, "input": "trace.json", "created_at": "2026-12-08T10:00:00+00:00", "completed_at": None,
            "error": "the input trace.json is missing", "findings_by_status": {"open": 2}}]})
        for text in ("2026-12-08 10:00 UTC", "ocpp-2.0.1 · trace.json", '<span class="bd st st-bad">failed</span>', "open 2",
                     '<div class="kst warn"><span class="kl">Failed</span><b>1</b></div>', '<tr data-f="failed">',
                     "01234567"):
            self.assertIn(text, runs)
        more = rs.view_audits({"database": "ok", "runs": [{
            "audit_run_id": "abcdef0123", "audit_type": "message_trace", "run_status": "awaiting_review",
            "protocol": "ocpp-2.0.1", "process": "plug-and-charge", "input": "t.json", "created_at": None,
            "completed_at": None, "error": None, "findings_by_status": {"open": 1}, "unavailable": ["ISO 15118"],
            "skills": ["ev-ocpp-expert"], "since_previous": {"previous": "x", "new": 2, "gone": 0, "stays": 1,
                                                              "back_after_rejection": 1}},
            {"audit_run_id": "fedcba9876", "audit_type": "message_trace", "run_status": "completed",
             "protocol": None, "process": None, "input": None, "created_at": None, "completed_at": None, "error": None,
             "findings_by_status": {}, "unavailable": [], "skills": [], "since_previous": {"previous": None}}]})
        for text in ('<span class="gap">2 new</span>', "1 staying", "1 back after a rejection", "First run of this scope",
                     '<a href="#niedostepne"><span class="gap">ISO 15118</span></a>', 'href="#skill--ev-ocpp-expert"'):
            self.assertIn(text, more)
        procs = rs.view_company_processes({"database": "ok", "domains": [
            {"domain": "D03", "name": "Charging", "processes": 1, "approved": 1, "skills": ["ev-ocpp-expert"]},
            {"domain": "D06", "name": "Roaming", "processes": 0, "approved": 0, "skills": []}], "processes": [{
            "process": "acme-boot", "name": "ACME <boot>", "domain": "D03.02", "owner_team": None,
            "domain_top": "D03", "domain_name": "Sessions", "domain_level": 2,
            "validation": {"version": 2, "summary": {"pass": 3, "fail": 1, "unknown": 2}, "failed": ["structure"]},
            "versions": [{"version": 2, "status": "review", "valid_from": None, "steps": 4, "format": "mermaid",
                          "imported_by": "author@test"},
                         {"version": 1, "status": "approved", "valid_from": None, "steps": 3, "format": "yaml",
                          "imported_by": None}]}]})
        for text in ("ACME &lt;boot&gt;", '<span class="bd st st-warn">in review</span>', 'v1 <span class="bd st st-ok">approved</span>',
                     '<div class="kst warn"><span class="kl">Versions in review</span><b>1</b></div>', '1 domain without a company process',
                     '<span class="gap">1 fail</span>', "structure", "approve nothing", "Coverage per domain",
                     '<a href="#dom--D03">D03 Charging</a>', '<a href="#sub--D03.02">D03.02 Sessions</a>',
                     '<tr data-dom="D03">', '<option value="D03">D03 Charging (1)</option>'):
            self.assertIn(text, procs)
        self.assertNotIn('<option value="D06">', procs)                  # only domains with a process are offered
        self.assertIn("No company process has been imported yet",
                      rs.view_company_processes({"database": "ok", "processes": []}))
        page = rs.render(self.data)
        for vid in ("systems", "audits", "company-processes"):
            self.assertIn(f'<section id="{vid}">', page)
            self.assertIn(f'href="#{vid}"', page)


PL_CHARS = set("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ")


def en_text(x) -> str:
    return rs._txt(x, "en")


class TestEnglishLayer(unittest.TestCase):
    """Warstwa i18n/en/: angielskie metadane dla każdego wpisu; polskie pliki zostają źródłem prawdy."""

    @classmethod
    def setUpClass(cls):
        cls.data = rs.build_data(ROOT)
        cls.i18n = rs.load_i18n(ROOT)
        cls.page = rs.render(cls.data)

    def test_taxonomy_translated(self):
        tr = self.i18n["taxonomy"]
        for dom in self.data["domains"]:
            self.assertIn(dom["id"], tr["domains"], f"brak opisu EN domeny {dom['id']} w i18n/en/taxonomy.yaml")
            self.assertTrue(dom["name"].en and dom["name"].en != dom["name"].pl, f"brak name_en: {dom['id']}")
            for s in dom["subdomains"]:
                e = tr["subdomains"].get(s["id"])
                self.assertTrue(e, f"brak poddomeny {s['id']} w i18n/en/taxonomy.yaml")
                self.assertEqual(len(e["topics"]), len(s["topics"]), f"liczba tematów {s['id']}")
                self.assertTrue(all(isinstance(t, rs.Bi) for t in s["topics"]), s["id"])
        self.assertEqual(set(tr["subdomains"]), {s["id"] for d in self.data["domains"] for s in d["subdomains"]})

    def test_skills_and_files_translated(self):
        for name, s in self.data["skills"].items():
            e = self.i18n["skills"].get(name) or {}
            self.assertTrue(e.get("description") and e.get("katalog"), f"brak opisu EN skilla {name}")
        for f in self.data["files"]:
            self.assertIn(f"{f['skill']}/{f['file']}", self.i18n["files"]["titles"], f"brak tytułu EN {f['skill']}/{f['file']}")

    def test_paid_norms_are_marked_with_links(self):
        paid = [u for u in self.data["unavailable"] if u["paid"]]
        self.assertTrue(paid)
        self.assertTrue(all(u["no_purchase"] and u["publishers"] for u in paid))
        iec = next(u for u in paid if "61851-1" in u["name"])
        self.assertTrue(any(l["url"].endswith("/publication/33644") and l["verified"] for l in iec["links"]))
        iso = next(u for u in paid if "ISO 15118 (" in u["name"])
        self.assertTrue(any(not l["verified"] for l in iso["links"]))

    def test_registers_translated(self):
        reg = self.i18n["registers"]
        un = {x["name"]: x for x in reg["unavailable"]}
        import yaml
        raw = yaml.safe_load((ROOT / "sources" / "niedostepne.yaml").read_text(encoding="utf-8"))
        for section in ("normy_platne", "niezarejestrowane"):
            for e in raw.get(section) or []:
                name = str(e.get("norma") or e.get("dokument") or "")
                x = un.get(name)
                self.assertTrue(x and x.get("topic"), f"brak wpisu EN w registers.yaml: {name[:60]}")
                if e.get("uwaga"):
                    self.assertTrue(x.get("note"), f"brak notatki EN: {name[:60]}")
        for sid, s in rs.ev_kb.load_sources(ROOT).items():
            if s.note:
                self.assertIn(sid, reg["source_notes"], f"brak notatki EN źródła {sid}")
        self.assertEqual(set(reg["access"]), {"platna", "niezarejestrowana", "zablokowany", "licencja_poufna"})

    def test_no_polish_left_in_english_texts(self):
        """W angielskich wersjach nie ma polskich liter (nazwy własne po angielsku albo łacińskie)."""
        def check(label, x):
            self.assertFalse(PL_CHARS & set(en_text(x)), f"polskie znaki w EN: {label}: {en_text(x)[:80]}")
        for dom in self.data["domains"]:
            check(dom["id"], dom["name"]); check(dom["id"], dom["description"])
            for s in dom["subdomains"]:
                check(s["id"], s["name"]); [check(s["id"], t) for t in s["topics"]]
        for name, s in self.data["skills"].items():
            check(name, s["description"]); check(name, s["katalog"])
        for f in self.data["files"]:
            check(f["file"], f["title"])
        for sid, s in self.data["sources"].items():
            for k in ("title", "licence", "note"):
                check(f"{sid}.{k}", s[k])
        for u in self.data["unavailable"]:
            for k in ("name", "access", "topic", "note"):
                check(u["name"][:30], u[k])
            [check(u["name"][:30], x) for x in u["cited_by"]]

    def test_page_is_english_only(self):
        p = self.page
        self.assertIn('<html lang="en">', p)
        for gone in ('class="t-pl"', 'class="t-en"', 'id="lang"', "ev-lang", "function setLang(", 'lang-btn'):
            self.assertNotIn(gone, p)
        self.assertIn(">Coverage map<", p)
        self.assertIn(">Dependency graph<", p)
        self.assertIn("const T=(en,pl)=>en;", p)

    def test_equal_texts_are_not_duplicated_and_escaped(self):
        self.assertEqual(str(rs.L("Start", "Start")), "Start")
        self.assertEqual(str(rs.L("a<b", "a<b")), "a&lt;b")
        b = rs.L("x & y", "x i y")
        self.assertEqual((b.en, b.pl), ("x & y", "x i y"))
        self.assertIn("x &amp; y", str(b))
        self.assertEqual(rs._e(b), str(b))                                   # _e nie escapuje drugi raz
        self.assertEqual(str(rs._trunc(rs.L("abcdef", "ąęśćżź"), 3)), "abc…")
        self.assertEqual(rs._cut("Standards and test cases", 14), "Standards and…")   # cut at a word boundary
        self.assertEqual(rs._cut("short", 14), "short")
        self.assertEqual((rs._n(1, "step"), rs._n(2, "step"), rs._n(2, "process", "processes")), ("1 step", "2 steps", "2 processes"))


class TestModelViews(unittest.TestCase):
    """Widoki z knowledge/: procesy, akcje, komunikaty, uczestnicy; normy niedostępne i tryb techniczny."""

    @classmethod
    def setUpClass(cls):
        cls.data = rs.build_data(ROOT)
        cls.page = rs.render(cls.data)
        cls.body = cls.page[cls.page.index("<main>"):cls.page.index("</main>")]

    def test_every_model_object_has_a_section(self):
        kb = self.data["kb"]
        for i in kb["processes"]:
            self.assertIn(f'<section id="proces--{i}">', self.body)
        for i in kb["actions"]:
            self.assertIn(f'<section id="akcja--{i}">', self.body)
        for i in kb["messages"]:
            self.assertIn('<section id="komunikat--' + i.replace("/", "--") + '">', self.body)
        for a in rs.actor_ids(self.data):
            self.assertIn(f'<section id="aktor--{a}">', self.body)
        for s in ("procesy", "akcje", "aktorzy", "techniczny"):
            self.assertIn(f'<section id="{s}">', self.body)

    def test_modes_in_sidebar_and_explore_is_default(self):
        tree = rs.tree(self.data)
        for href in ("#start", "#procesy", "#akcje", "#aktorzy", "#techniczny"):
            self.assertIn(f'href="{href}"', tree)
        self.assertGreater(self.body.rindex('<section id="start">'), self.body.rindex('<section id="techniczny">'))
        self.assertNotIn('id="xq"', self.body)                        # one search box: the one in the top bar
        for x in rs.protocol_ids(self.data):
            self.assertIn(f'<section id="protokol--{x}">', self.body)
            self.assertIn(f'href="#protokol--{x}"', self.body)
        self.assertEqual(len(rs.CATEGORIES), 14)

    def test_process_steps_have_tabs_and_boundaries(self):
        pid, p = next(iter(self.data["kb"]["processes"].items()))
        sec = self.body[self.body.index(f'<section id="proces--{pid}">'):]
        sec = sec[:sec.index("</section>")]
        self.assertGreaterEqual(sec.count('<details class="step">'), len(p["steps"]))
        for tab in ("Business", "Flow", "Messages", "Technical details", "Sources"):
            self.assertIn(f">{tab}<", sec)
        self.assertIn("bd-evse-csms", sec)
        self.assertIn("<svg", sec)                                     # diagram wariantu z istniejącego renderera

    def test_unavailable_steps_are_marked_paid_with_links(self):
        pid = "ac-charging-rfid"
        sec = self.body[self.body.index(f'<section id="proces--{pid}">'):]
        sec = sec[:sec.index("</section>")]
        self.assertIn('class="nd"', sec)
        self.assertIn(">UNAVAILABLE<", sec)
        self.assertIn("paid standard", sec)
        self.assertIn("No purchase planned", sec)
        self.assertIn("webstore.iec.ch/en/publication/33644", sec)
        self.assertIn("link unverified", sec)                         # adres iso.org nie był sprawdzony

    def test_source_tags_link_to_source_views_without_texts(self):
        pid = "ac-charging-rfid"
        sec = self.body[self.body.index(f'<section id="proces--{pid}">'):]
        sec = sec[:sec.index("</section>")]
        self.assertIn('class="tag" href="#zrodlo--201-P2"', sec)
        self.assertNotIn("tag-bad", sec)
        self.assertNotIn("brak w rejestrze", self.page)

    def test_actor_view_filters_steps(self):
        sec = self.body[self.body.index('<section id="aktor--csms">'):]
        sec = sec[:sec.index("</section>")]
        self.assertIn("Authorize", sec)
        self.assertNotIn(">Vehicle connected<", sec)                  # krok między kierowcą a stacją nie dotyczy CSMS

    def test_reservation_process_and_all_boundaries_have_labels(self):
        self.assertIn("reservation", self.data["kb"]["processes"])
        self.assertIn('<section id="proces--reservation">', self.body)
        used = {s.get("boundary") for p in self.data["kb"]["processes"].values() for s in p.get("steps") or []}
        self.assertLessEqual(used - {None}, set(rs.BOUNDARIES))
        for b in used - {None}:
            self.assertIn(f".bd-{b}{{", self.page)
            self.assertIn(f".sq-arrow.sqb-{b}{{", self.page)

    def test_requirements_views_and_search_index(self):
        for tid in self.data["kb"]["requirements"]:
            self.assertIn(f'<section id="wymagania--{tid}">', self.body)
        self.assertIn('<section id="wymagania">', self.body)
        self.assertIn('href="#wymagania"', rs.tree(self.data))
        blob = json.loads(self.page[self.page.index('id="data" type="application/json">') + 34:self.page.index("</script>", self.page.index('id="data"'))].replace("<\\/", "</"))
        kinds = {x["k"] for x in blob["kb"]}
        self.assertEqual(kinds, {"proces", "akcja", "komunikat", "wymagania"})
        text = " ".join(x["text"] for x in blob["kb"])
        self.assertIn("H01.FR.18", text)                    # znaczniki źródeł są w indeksie wyszukiwania
        self.assertIn("RESERVE_NOW", text)
        self.assertIn("function szukaj(q)", self.page)
        # UX v4 V2: the search page has its own query field, a best match, grouped cards and an aside from the results
        for needle in ('id="sq"', 's4best', 's4hit', 'Protocols in these results', 'Skills that mention it'):
            self.assertIn(needle, self.page)

    def test_search_snippets_skip_actor_lists_and_tags(self):
        p = self.data["kb"]["processes"]["ac-charging-rfid"]
        snip = rs._kb_prose(p)
        self.assertTrue(snip.startswith(p["summary"][:40]))
        self.assertNotIn("payment-provider", snip)                   # actor ids are not prose
        self.assertNotRegex(snip, r"\[[A-Z0-9][\w.-]* §")

    def test_process_page_lists_unavailable_steps_and_pairs_messages(self):
        sec = self.body[self.body.index('<section id="proces--ac-charging-16">'):]
        sec = sec[:sec.index("</section>")]
        self.assertIn('data-step="', sec)
        self.assertIn("depend on a standard that is not available here", sec)
        self.assertIn("StatusNotification</a> <span class=\"muted\">→</span>", sec)
        self.assertIn(">Driver<", sec)                                # actor labels in English, as in the Actors view
        self.assertNotIn(">Kierowca<", sec)
        self.assertIn('class="card vcard vpanel on" data-v="0"', sec)   # the first variant is shown
        self.assertIn('class="ptabs js-on" role="tablist"', sec)
        self.assertIn('class="kstats"', sec)                           # stat tiles under the title (UX v4 V4)
        self.assertIn("Technical", self.body[self.body.index('<section id="techniczny">'):][:400])

    def test_process_page_has_a_mind_map_tab_built_from_the_process_data(self):
        sec = self.body[self.body.index('<section id="proces--ac-charging-rfid">'):]
        sec = sec[:sec.index("</section>")]
        self.assertIn('data-tab="mm">Mind map</button>', sec)
        tree = sec[sec.index('<ul class="mmtree">'):sec.index('<div class="mmdata"')]
        self.assertIn('<li data-k="root"><span class="mml">ac-charging-rfid</span>', tree)
        for branch in ("Variants", "Steps by boundary", "Messages", "Configuration variables", "Sources"):
            self.assertIn(f'<span class="mml">{branch}</span>', tree)
        self.assertIn('<li data-k="br-un"', tree)                    # unavailable standards are their own branch
        self.assertRegex(tree, r'data-k="br" data-n="39"><span class="mml">Steps by boundary')   # counts steps, not groups
        # A response is folded into its request: Authorize is a node, AuthorizeResponse is not.
        self.assertIn('data-i="m:ocpp-2.0.1/Authorize" data-c="--p201"><span class="mml">Authorize</span>', tree)
        self.assertNotIn(">AuthorizeResponse<", tree)
        data = sec[sec.index('<div class="mmdata"'):]
        auth = data[data.index('<div data-i="m:ocpp-2.0.1/Authorize">'):]
        auth = auth[:auth.index('<div data-i=', 10)]
        self.assertIn("Used in 7 steps of this process", auth)
        self.assertIn('href="#komunikat--ocpp-2.0.1--Authorize"', auth)
        self.assertIn('data-i="u:ISO 15118"', data)                   # the unavailable standard keeps its card
        self.assertIn("function mmInit(box)", self.page)
        self.assertIn("a[data-mmv]", self.page)                      # a variant node opens the variant in Scenarios

    def test_graph_starts_filtered_with_legend_above_the_canvas(self):
        self.assertIn('id="gmin" value="3"', self.page)
        self.assertLess(self.page.index('id="glegend"'), self.page.index('<canvas id="gc"'))
        self.assertIn('<canvas id="gc" role="img" aria-label="', self.page)
        self.assertIn("lim=R+40", self.page)                          # document nodes stay inside the skill ring

    def test_file_texts_are_not_duplicated_in_the_search_index(self):
        blob = json.loads(self.page[self.page.index('id="data" type="application/json">') + 34:self.page.index("</script>", self.page.index('id="data"'))].replace("<\\/", "</"))
        self.assertTrue(blob["files"])
        self.assertNotIn("text", blob["files"][0])                    # search reads the text from the file's section
        self.assertIn("function ftext(f)", self.page)

    def test_search_uses_the_query_glossary_and_ranks(self):
        """The page search splits the query like ev_search: stop words out, glossary words added, results ranked."""
        blob = json.loads(self.page[self.page.index('id="data" type="application/json">') + 34:self.page.index("</script>", self.page.index('id="data"'))].replace("<\\/", "</"))
        expand = dict((k, v) for k, v in blob["q"]["expand"])
        self.assertIn("payment", expand["płatnoś"])
        self.assertIn("dzieje", blob["q"]["stop"])
        self.assertIn("qr", blob["q"]["short"])
        for fn in ("function qgroups(q)", "function qrank(G,list)", "function qnorm(t)"):
            self.assertIn(fn, self.page)

    def test_explore_hides_empty_counts(self):
        sec = self.body[self.body.index('<section id="start">'):]
        sec = sec[:sec.index("</section>")]
        self.assertNotIn(">0 steps<", sec)
        self.assertNotIn("0 processes", sec)
        self.assertNotIn(">0 actions<", sec)

    def test_icon_rail_tree_panel_and_protocol_colours(self):
        for needle in ('class="rail js-on"', 'id="ctxbtn"', 'aria-controls="tree-panel"', 'id="tree-panel"', 'id="qkbd"'):
            self.assertIn(needle, self.page)
        self.assertNotIn('id="rmenu"', self.page)
        # UX v3.2, stage U2: the rail holds the four spaces, each opening its first view
        for h, sp in (("start", "explore"), ("procesy", "reference"), ("techniczny", "knowledge"), ("aktualizacje", "workspace")):
            self.assertIn(f'class="ri" href="#{h}" data-space="{sp}"', self.page)
            self.assertIn(f'<a href="#{h}" data-space="{sp}">', self.page)          # the same spaces on phones
        self.assertIn("--accent:#0a4f9e", self.page)                      # UX v3.2 accent (decision D1)
        self.assertIn("--on-bg:#0a4f9e", self.page)                       # the filled current item
        self.assertIn('href="#protokol--ocpp-2.1" style="--c:var(--p21)"', self.page)

    def test_protocol_lens_versions_and_marked_items(self):
        # UX v3.2, stage U4: the lens lists every protocol version with its counts from the data
        kb = self.data["kb"]
        self.assertIn('id="lensbtn"', self.page)
        for x in rs.protocol_ids(self.data):
            self.assertIn(f'<input type="checkbox" value="{x}">', self.page)
            n_m = sum(1 for m in kb["messages"].values() if m.get("protocol") == x)
            row = self.page[self.page.index(f'<input type="checkbox" value="{x}">'):]
            self.assertIn(f"{n_m} messages" if n_m != 1 else "1 message", row[:row.index("</label>")])
        # lists and the action page mark their items with the protocols, so the script can filter them
        for i, p in kb["processes"].items():
            self.assertIn(f'class="card pcard p4card" data-protos="{" ".join(rs._proc_protocols(p))}" data-t=', self.body)
        akcje = self.body[self.body.index('<section id="akcje">'):]
        akcje = akcje[:akcje.index("</section>")]
        self.assertIn('data-lens="actions"', akcje)
        self.assertEqual(akcje.count('<div class="a4row" data-protos='), len(kb["actions"]))
        # the action page keeps its version cards marked; since U6 they are tabs, and the lens picks the first one
        a = rs.view_akcja(self.data, "unlock-connector", kb["actions"]["unlock-connector"])
        self.assertEqual(a.count('role="tabpanel" aria-labelledby="vt-av-unlock-connector-'), len(kb["actions"]["unlock-connector"]["variants"]))
        # search results carry the protocols too
        blob = json.loads(self.page[self.page.index('<script id="data" type="application/json">') + 42:].split("</script>")[0])
        self.assertEqual({tuple(x["p"]) for x in blob["kb"] if x["k"] == "komunikat" and x["id"].startswith("ocpp-1.6/")},
                         {("ocpp-1.6",)})
        self.assertEqual([v["id"] for v in blob["lens"]], [v["id"] for v in rs._lens_versions(self.data)])

    def test_command_palette_markup_and_data(self):
        # UX v3.2, stage U5: one dialog opened from the top search box, Ctrl K or /, over the same search data
        self.assertEqual(self.page.count('<dialog class="pal" id="pal"'), 1)
        for needle in ('role="combobox"', 'aria-controls="pallist"', 'id="pallist" role="listbox"', 'id="palf"',
                       "<kbd>Tab</kbd> filter by type", "<kbd>Esc</kbd> close"):
            self.assertIn(needle, self.page)
        self.assertNotIn("$('#q').focus();$('#q').select()", self.page)
        blob = json.loads(self.page[self.page.index('<script id="data" type="application/json">') + 42:].split("</script>")[0])
        self.assertEqual(sorted(blob["ico"]), sorted(["flow", "bolt", "code", "check", "book", "file", "search", "sync", "alert", "prev", "next", "close"]))
        # the PL mark follows the cards: a Polish title gets it, an English one does not
        kb = self.data["kb"]
        marked = {(x["k"], x["id"]) for x in blob["kb"] if x.get("pl")}
        for i, p in kb["processes"].items():
            self.assertEqual(("proces", i) in marked, bool(rs._pl(str(p.get("title", i)) + " " + str(p.get("summary", "")))))

    def test_action_versions_as_tabs_and_connected(self):
        # UX v3.2, stage U6 (board ObjectPage): a tab per version card, "no card yet" only within the families present
        kb = self.data["kb"]
        a = kb["actions"]["unlock-connector"]
        page = rs.view_akcja(self.data, "unlock-connector", a)
        have = [v["protocol"] for v in a["variants"]]
        for x in have:
            self.assertIn(f'role="tab" id="vt-av-unlock-connector-{x.replace(".", "_")}"', page)
        gaps = rs._no_card_versions(self.data, have)
        self.assertEqual(page.count("no card yet"), len(gaps))
        self.assertTrue(all(rs._family(x) in {rs._family(y) for y in have} and x not in have for x in gaps))
        # Connected: the messages of the cards, the requirement topic with the same ID, a gap per missing version
        self.assertIn('class="aside-btn', page)
        for m in {m for v in a["variants"] for m in v.get("messages") or []} & set(kb["messages"]):
            self.assertIn(rs._a_msg(m), page)
        self.assertIn('href="#wymagania--unlock-connector"', page)
        for x in gaps:
            self.assertIn(f"No {rs._proto_name(x)} card in this base yet", page)

    def test_message_versions_stay_in_the_family(self):
        kb = self.data["kb"]
        mid = "ocpp-2.0.1/UnlockConnector"
        page = rs.view_komunikat(self.data, mid, kb["messages"][mid])
        self.assertIn('href="#komunikat--ocpp-1.6--UnlockConnector"', page.split("</h1>", 1)[1].split("</div>", 1)[0])
        self.assertNotIn('data-proto="ocpi-2.3.0"', page)
        self.assertIn('aria-current="page" data-proto="ocpp-2.0.1"', page)
        self.assertIn('href="#akcja--unlock-connector"', page)

    def test_source_peek_data(self):
        # UX v3.2, stage U6 (board SourcePeek): the registry entry and the unavailable standards travel with the page
        self.assertEqual(self.page.count('<dialog class="peek" id="peek"'), 1)
        blob = json.loads(self.page[self.page.index('<script id="data" type="application/json">') + 42:].split("</script>")[0])
        for i, s in self.data["sources"].items():
            b = blob["sources"][i]
            self.assertEqual((b["url"], b["sha256"], b["registry"], b["cites"]), (s["url"], s["sha256"] or "", s["registry"], len(s["cites"])))
        self.assertEqual(set(blob["unav"]), set(self.data["kb"]["unav"]))
        names = {u["key"] for u in self.data["unavailable"]}
        for n, h in self.data["kb"]["unav"].items():
            self.assertIn(h.get("nazwa"), names)
            u = next(u for u in self.data["unavailable"] if u["key"] == h.get("nazwa"))
            self.assertEqual(len(blob["unav"][n]["cited_by"]), len(u["cited_by"]))
        # the unavailable card and a tag outside the registry open the peek
        self.assertIn('class="ndpeek" data-unav="', self.body)
        self.assertIn('<button type="button" class="tag tag-bad">[X §1]</button>', rs._tag_refs(self.data, ["[X §1]"]))

    def test_compare_versions_counts_from_the_cards(self):
        # UX v3.2, stage U7 (board Compare): the counts and rows come from the two message cards
        kbm = self.data["kb"]["messages"]
        a, b = kbm["ocpp-2.0.1/TransactionEvent"], kbm["ocpp-2.1/TransactionEvent"]
        rows = rs.field_diff(a, b)
        names_a = {f["name"] for f in a["fields"]}
        names_b = {f["name"] for f in b["fields"]}
        self.assertEqual({r["name"] for r in rows if r["kind"] == "added"}, names_b - names_a)
        self.assertEqual({r["name"] for r in rows if r["kind"] == "removed"}, names_a - names_b)
        self.assertEqual(len(rows), len(names_a | names_b))
        order = [r["kind"] for r in rows]
        self.assertEqual(order, sorted(order, key=["type", "added", "removed", "note", "same"].index))   # changed rows first
        page = rs.view_porownanie(self.data, "ocpp-2.0.1", "ocpp-2.1", "TransactionEvent")
        self.assertIn(f'<span>Fields in 2.0.1</span><b class="">{len(names_a)}</b>', page)
        self.assertIn(f'<span>Fields in 2.1</span><b class="">{len(names_b)}</b>', page)
        self.assertEqual(page.count('<tr class="d-add">'), len(names_b - names_a))
        # pairs: adjacent versions of one family, OCPP first; a card in one version only is listed as a gap
        pairs = rs.compare_pairs(self.data)
        self.assertEqual([(x["a"], x["b"]) for x in pairs], [("ocpp-1.6", "ocpp-2.0.1"), ("ocpp-2.0.1", "ocpp-2.1"), ("ocpi-2.2.1", "ocpi-2.3.0")])
        for x in pairs:
            na = {m["name"] for m in kbm.values() if m.get("protocol") == x["a"]}
            nb = {m["name"] for m in kbm.values() if m.get("protocol") == x["b"]}
            self.assertEqual(set(x["only_a"]), na - nb)
            self.assertEqual(set(x["only_b"]), nb - na)
            both = {n for n, _ in x["changed"] + x["notes"] + x["same"]} | set(x["empty"])
            self.assertEqual(both, na & nb)
            for n, _ in x["changed"] + x["notes"] + x["same"]:
                self.assertIn(f'<section id="porownaj--{x["a"]}--{x["b"]}--{n}">', self.page)
        self.assertIn("a gap in this base, not a change", rs.view_porownaj(self.data))
        msg = rs.view_komunikat(self.data, "ocpp-2.0.1/TransactionEvent", a)
        self.assertIn('href="#porownaj--ocpp-2.0.1--ocpp-2.1--TransactionEvent"', msg)

    def test_process_page_scenarios_inspector_and_present(self):
        # UX v3.2, stage U8 (boards Process, States, Present, IA rule 2)
        pid = "ac-charging-rfid"
        p = self.data["kb"]["processes"][pid]
        sec = self.body[self.body.index(f'<section id="proces--{pid}">'):]
        sec = sec[:sec.index("</section>")]
        steps = {s["id"]: s for s in p["steps"]}
        # the diagram has no tag chips: one focusable group per step with the number of its tags
        self.assertNotIn('class="sq-chip"', sec)
        v0 = sec[sec.index('data-v="0" data-vid='):sec.index('data-v="1" data-vid=')]
        seq0 = [i for i in p["variants"][0]["sequence"] if i in steps]
        self.assertEqual(re.findall(r'<g class="sq-step" data-step="([^"]+)"', v0), seq0)
        for i in seq0:
            k = len(steps[i].get("sources") or [])
            if k:
                self.assertIn(f'>{k} {"tag" if k == 1 else "tags"}</text>', v0)
        # the steps list is the text alternative: the same steps in the same order
        self.assertEqual(re.findall(r'class="vs-b" data-step="([^"]+)"', v0), seq0)
        # one inspector template per step, with every tag of that step
        self.assertEqual(sec.count("<template data-insp="), len(steps))
        for sid, st in steps.items():
            t = sec[sec.index(f'<template data-insp="{sid}">'):]
            t = t[:t.index("</template>")]
            for tag in st.get("sources") or []:
                self.assertIn(f'[{str(tag).strip("[]")}]', t)
        # scenario groups follow the section each scenario cites first (the cards have no group field)
        counts = [int(n) for n in re.findall(r'<details class="vgrp" open><summary>.*?<span class="cnt">(\d+)</span>', sec)]
        self.assertEqual(sum(counts), len(p["variants"]))
        self.assertEqual(rs._variant_group(p["variants"][0])[0], "201-P2 E")
        self.assertIn(f'placeholder="Filter {len(p["variants"])} scenarios"', sec)
        # Present opens the step-by-step view; the context panel no longer lists it
        self.assertIn(f'class="btn pbtn" href="#prezentacja" data-pres="{pid}"', sec)
        self.assertNotIn("Present step by step", sec)
        self.assertNotIn('href="#prezentacja"', rs.tree(self.data))
        self.assertIn('class="btn pr-exit"', dict(rs._views(self.data))["prezentacja"])
        for fn in ("function pwSel", "function pwInit", "PR.wantI"):
            self.assertIn(fn, self.page)

    def test_requirements_checklist(self):
        # UX v3.2, stage U9 (board Checklist): every topic with its requirements, musts first; marks kept in the browser
        reqs = self.data["kb"]["requirements"]
        page = rs.view_checklist(self.data)
        self.assertEqual(page.count('class="card ck-topic"'), len(reqs))
        self.assertEqual(page.count('<tr data-id="'), sum(len(r.get("requirements") or []) for r in reqs.values()))
        for tid, r in reqs.items():
            t = page[page.index(f'data-topic="{tid}"'):]
            t = t[:t.index("</table>")]
            kinds = re.findall(r'<tr data-id="[^"]+" data-kind="([^"]*)"', t)
            order = [rs.KINDS.index(k) if k in rs.KINDS else len(rs.KINDS) for k in kinds]
            self.assertEqual(order, sorted(order), tid)                   # musts first
            self.assertEqual(sorted(re.findall(r'<tr data-id="([^"]+)"', t)), sorted(x["id"] for x in r["requirements"]))
        self.assertIn('<option value="na">Not applicable</option>', page)
        self.assertIn("kept in this browser only", page)
        tid = next(iter(reqs))
        self.assertIn(f'href="#checklist" data-ck-add="{tid}"', rs.view_wymagania_temat(self.data, tid, reqs[tid]))
        self.assertIn('href="#checklist"', rs.view_wymagania(self.data))
        self.assertEqual(rs.space_of("checklist"), "reference")
        self.assertIn('<section id="checklist">', self.page)
        for fn in ("function ckRender", "function ckCSV", "function ckMD", "'ev-checklist'"):
            self.assertIn(fn, self.page)

    def test_knowledge_views_and_workspace_static_state(self):
        # UX v3.2, stage U10 (boards Knowledge and Workspace)
        dom = next(x for x in self.data["domains"] if any(not s["skills"] for s in x["subdomains"]))
        page = rs.view_dom(self.data, dom)
        gaps = [s["id"] for s in dom["subdomains"] if not s["skills"]]
        self.assertEqual(page.count('class="c4acc k5acc" data-f="gap"'), len(gaps))       # UX v4 V6: accordions
        self.assertEqual(page.count('class="c4acc k5acc" data-f="covered"'), len(dom["subdomains"]) - len(gaps))
        self.assertIn(f'data-f="gap" aria-pressed=false>Gaps only<span>{len(gaps)}</span>', page)
        for sid in gaps:
            self.assertIn(f'<span class="k5id">{sid}</span>', page)
        # Table / Map / Graph on the four Knowledge pages, the current one marked
        views = dict(rs._views(self.data))
        for vid, cur in (("techniczny", "Table"), ("mapa", "Map"), ("graf", "Graph"), (f"dom--{dom['id']}", "Table")):
            self.assertRegex(views[vid], rf'<nav class="seg kseg"[^>]*>.*aria-current="page"[^>]*>{cur}</a>', vid)
        self.assertIn(f'<span class="tid">{dom["id"]}</span>', rs.tree(self.data))
        # Workspace in the static file: one "needs the platform server" state naming the four views
        for i, _, _, _ in rs.WS_VIEWS:
            v = views[i]
            self.assertIn("Workspace needs the platform server", v)
            self.assertIn(f'href="#{i}" aria-current="page"', v)
            for j, _, _, _ in rs.WS_VIEWS:
                self.assertIn(f'href="#{j}"', v)

    def test_site_configuration_numbered_objects_and_filter(self):
        # UX v3.2, stage U11 (board SiteConfiguration)
        import ev_iso
        views = dict(rs._views(self.data))
        sites = self.data["kb"]["sites"]
        ill = sum(1 for i in sites if ev_iso.variant_for_site(i))
        for v in ev_iso.VARIANTS.values():
            page = views[f"konfiguracja--{v.site}"]
            nums = dict(re.findall(r'<li data-key="([^"]+)" data-n="(\d+)"', page))
            self.assertEqual(sorted(map(int, nums.values())), list(range(1, len(nums) + 1)), v.id)
            marks = dict(re.findall(r"<g class='iso-mk' data-key='([^']+)' data-n='(\d+)'", page))
            for kind in ev_iso.kinds_in(v.id):                   # every drawn object has a marker with the list number
                key = ev_iso.KIT[kind] or f"kit:{kind}"
                self.assertEqual(marks.get(key), nums[key], (v.id, key))
            self.assertIn(f'<span class="muted small">{len(nums)} objects</span>', page)
            self.assertIn('aria-current=page>', page)
            self.assertIn(f'data-scf-f="ill" aria-pressed="false">Illustrated <span>{ill}</span>', page)
            self.assertEqual(page.count("data-scf-item"), len(sites))
        plain = views["konfiguracja--der-controlled-station"]
        self.assertNotIn("iso-mk", plain)
        self.assertIn("No drawing for this configuration", plain)
        self.assertIn('data-ill="0"', plain)
        overview = views["konfiguracje"]
        self.assertEqual(overview.count("data-scf-item"), len(sites))
        self.assertIn(f"{len(sites)} of {len(sites)} shown", overview)
        page = rs.render(self.data)
        for fn in ("function isoStep", "function scfApply", "ArrowDown"):
            self.assertIn(fn, page)

    def test_keyboard_shortcuts_focus_ring_and_phone_steps(self):
        # UX v3.2, stage U12 (boards States and Mobile)
        page = rs.render(self.data)
        self.assertIn('<dialog class="keys" id="keys"', page)
        for label in ("Search and jump", "Filter the list on this page", "Previous and next version tab or scenario",
                      "Next and previous step", "Peek a source", "Close a panel", "Show this list"):
            self.assertIn(label, page)
        for fn in ("function pageFilter", "function keyTabs", "function keyStep", "e.key==='?'", "e.shiftKey&&t.matches"):
            self.assertIn(fn, page)
        self.assertIn(":focus-visible{outline:3px solid var(--accent);outline-offset:2px", page)
        self.assertNotIn("outline:2px solid var(--accent)", page)
        self.assertIn("prefers-reduced-motion:reduce", page)
        self.assertIn("matchMedia('(max-width:640px)').matches){const l=w.querySelector('[data-vm=\"l\"]')", page)
        self.assertIn("<kbd>?</kbd> all shortcuts", page)

    def test_every_view_has_a_space(self):
        ids = [i for i, _ in rs._views(self.data)]
        self.assertEqual([i for i in ids if rs.space_of(i) is None], [])
        self.assertEqual({rs.space_of(i) for i in ids}, {"explore", "reference", "knowledge", "workspace"})
        self.assertEqual(rs.space_of("audit-report--42"), "workspace")
        self.assertIsNone(rs.space_of("nie-ma-takiego"))
        for _, _, _, first, _ in rs.SPACES:                              # the first view of a space is a real view
            self.assertIn(first, ids)

    def test_context_panel_groups_and_counts_from_data(self):
        kb, d = self.data["kb"], self.data
        panel = rs.tree(d)
        for sp, _, label, _, _ in rs.SPACES:
            self.assertIn(f'<div class="ctx" data-space="{sp}"><div class="ctx-h"><b>{label}</b>', panel)
        points = sum(len(r.get("requirements") or []) for r in kb["requirements"].values())
        for href, n in (("procesy", len(kb["processes"])), ("akcje", len(kb["actions"])), ("wymagania", points),
                        ("aktorzy", len(rs.actor_ids(d))), ("konfiguracje", len(kb["sites"])),
                        ("techniczny", len(d["skills"])), ("zrodla", len(d["sources"])), ("niedostepne", len(d["unavailable"]))):
            self.assertRegex(panel, rf'href="#{href}">.*?<span class="cnt">{n}</span></a>')
        ref = panel[panel.index('data-space="reference"'):panel.index('data-space="knowledge"')]
        for x in rs.protocol_ids(d):
            self.assertIn(f'href="#protokol--{x}"', ref)
        know = panel[panel.index('data-space="knowledge"'):panel.index('data-space="workspace"')]
        self.assertIn('href="#dom--', know)                               # the taxonomy tree sits in Knowledge
        self.assertIn('href="#skill--', know)
        self.assertNotIn('href="#dom--', ref)

    def test_explore_hero_stats_and_protocol_cards(self):
        for needle in ('class="hero xhero x4hero"', 'class="x4h"', 'class="task" href', 'class="hero-art"', 'data-kit=\'kiosk\'', 'id="continue"',
                       'id="askf"', 'id="ask"', 'class="qchip" data-q="QR code payment"', 'class="stats xstats"',
                       'class="proto" href="#protokol--ocpp-2.1" style="--c:var(--p21)"'):
            self.assertIn(needle, self.body)
        kb = self.data["kb"]
        self.assertIn(f'<b>{len(kb["processes"])}</b>', self.body)
        self.assertIn(f'<b>{sum(len(r.get("requirements") or []) for r in kb["requirements"].values())}</b>', self.body)
        self.assertLess(self.body.index("#protokol--ocpp-1.6\" style"), self.body.index("#protokol--ocpi-2.2.1\" style"))
        self.assertIn('class="pfoot"', self.body)

    def test_full_width_with_side_panel_and_stage5_views(self):
        self.assertIn('class="cols has-aside"', self.body)
        self.assertIn('class="aside-btn js-on"', self.body)
        self.assertIn('class="aside-pin"', self.body)
        self.assertIn("Messages &amp; sources", self.body)
        self.assertIn('class="ubar"', self.body)                       # unavailable standards stay in the content
        self.assertIn('class="card pcard rcard"', self.body)            # requirement topics as cards
        self.assertIn('class="kbar"', self.body)
        self.assertIn('class="dtiles"', self.body)                      # coverage map summary
        self.assertIn('data-jump="reg-', self.body)                     # jump chips on the sources page
        self.assertIn('class="gbar"', self.body)

    def test_knowledge_lists_use_accordions(self):
        """UX v4, stage V5: domains, registry files and unavailable entries are accordions with Expand/Collapse all."""
        for view, needle in (("mapa", 'id="map-D00" open'), ("zrodla", 'class="c4acc k5acc" id="reg-'),
                             ("niedostepne", 'class="u5paid"')):
            sec = self.body[self.body.index(f'<section id="{view}">'):]
            sec = sec[:sec.index("</section>")]
            self.assertIn(needle, sec)
            self.assertIn('data-acc="open"', sec)
        self.assertIn("t.tagName==='DETAILS')t.open=true", self.page)   # a jump chip opens its accordion

    def test_knowledge_detail_pages_as_on_the_canvas(self):
        """UX v4, stage V6: info cards, subdomain accordions, file cards, document bars, the metadata box."""
        def sec(sid):
            x = self.body[self.body.index(f'<section id="{sid}">'):]
            return x[:x.index("</section>")]
        dom = sec("dom--D01")
        for needle in ('class="k6cards"', 'class="c4acc k5acc" data-f="gap"', 'data-tab="files"', 'data-tab="src"', "Open subdomain D01.01"):
            self.assertIn(needle, dom)
        sub = sec("sub--D01.01")
        self.assertIn('class="k6tcards"', sub)
        self.assertIn("Other subdomains in D01", sub)
        skill = sec("skill--ev-ocpp-expert")
        for needle in ("Not for, ask instead", 'class="k6docs"', 'class="k6bar"', "Next review"):
            self.assertIn(needle, skill)
        f = sec("plik--ev-ocpp-expert--SKILL.md")
        for needle in ("On this page", 'data-jump="h-ev-ocpp-expert-SKILL-2"', "Linked from (", 'class="k6body"'):
            self.assertIn(needle, f)
        src = sec("zrodlo--201-P1")
        self.assertIn('class="k6meta"', src)
        self.assertIn("Open ev-cpms-architect / SKILL", src)
        self.assertIn("details[data-f]", self.page)                     # the gap filter reaches the accordions

    def test_workspace_views_as_on_the_canvas(self):
        """UX v4, stage V7: the static Workspace page keeps the four cards, the server views use the stat tiles of the
        reference lists with their tone, a run id stays on one line and the domain filter is a styled select."""
        static = rs.view_updates(None)
        self.assertEqual(static.count('class="card ws-card'), 4)
        self.assertIn('class="card ws-card on" href="#aktualizacje" aria-current="page"', static)
        self.assertIn('<a class="btn pbtn" href="#procesy">', static)
        runs = rs.view_audits({"database": "ok", "runs": [{
            "audit_run_id": "0123456789", "audit_type": "message_trace", "run_status": "completed", "protocol": None,
            "process": None, "input": None, "created_at": None, "completed_at": None, "error": None,
            "findings_by_status": {}}]})
        self.assertIn('<div class="kstats wstats">', runs)
        self.assertIn('<div class="kst ok"><span class="kl">Completed</span><b>1</b></div>', runs)
        self.assertIn('<div class="kst"><span class="kl">Awaiting review</span><b>0</b></div>', runs)
        self.assertIn('<td class="nw"><a href="#audit-report--0123456789"', runs)
        self.assertNotIn('class="stat', runs)
        procs = rs.view_company_processes({"database": "ok", "domains": [
            {"domain": "D03", "name": "Charging", "processes": 1, "approved": 0, "skills": []}], "processes": [{
            "process": "p", "name": "P", "domain": "D03", "owner_team": None, "domain_top": "D03", "domain_name": None,
            "domain_level": 1, "validation": None, "versions": []}]})
        self.assertIn('<p class="wsel"><label>Domain <select', procs)
        for rule in (".kst.warn b{", ".wsel select{", "table.wkv th{"):
            self.assertIn(rule, rs.CSS)

    def test_review_fixes_after_the_redesign(self):
        """Review of 2026-12-16 (dark theme, phone): button-like links have no underline, the coverage map and the
        source list use the stat tiles of the other lists, the skill date is the next review, and on a phone the skill
        chips of a subdomain accordion go below its title."""
        for rule in ("article a.btn,article .seg a,article a.vtab,article .grid>.card>a{text-decoration:none!important}",
                     ".k5acc>summary .k6sks{order:4;flex:1 1 100%"):
            self.assertIn(rule, rs.CSS)
        page = rs.render(self.data)
        for vid in ("mapa", "zrodla"):
            sec = page[page.index(f'<section id="{vid}">'):]
            sec = sec[:sec.index("</section>")]
            self.assertIn('<div class="kstats wstats">', sec)
            self.assertNotIn('class="stats sstats"', sec)
        self.assertNotIn("Last reviewed", page)

    def test_isometric_drawings_are_blue_line_art(self):
        """The site configuration pictures and the step-by-step process picture use the blue line art of the canvas:
        no orange or warm grey in the pictures or in their stage, highlight, flow and step styles."""
        page = rs.render(self.data)
        for vid in ("konfiguracja--local-controller", "prezentacja"):
            sec = page[page.index(f'<section id="{vid}">'):]
            sec = sec[:sec.index("</section>")]
            self.assertRegex(sec, r"<svg [^>]*>")
            self.assertNotRegex(sec, r"(?i)#f28c00|#eeeae4|rgba\(70,52,34")
        self.assertNotRegex(rs.CSS, r"(?i)#f28c00|#eeeae4|rgba\(242,140,0|#c4a27a|#3b3733")
        for rule in (".pr-stage .pill.on rect{fill:#2563EB;", ".pr-flow path{fill:none;stroke:#0a4f9e;",
                     ".iso [data-kit].sel{filter:drop-shadow(0 0 3px #2563EB)"):
            self.assertIn(rule, rs.CSS)

    def test_not_for_split_falls_back_to_the_sentence(self):
        use, items = rs._not_for("Use for A. Not for B (ev-x), C (ev-y, ev-z) or D (core-routing).")
        self.assertEqual(use, "Use for A.")
        self.assertEqual(items, [("B", ["ev-x"], ""), ("C", ["ev-y", "ev-z"], ""), ("D", [], "core-routing")])
        self.assertEqual(rs._not_for("Use for A. Not for anything odd.")[1], "Not for anything odd.")

    def test_mobile_navigation_skip_link_and_polish_marker(self):
        for needle in ('class="bnav"', 'href="#procesy"', 'id="bmenu"', 'class="skip" href="#start"'):
            self.assertIn(needle, self.page)
        self.assertTrue(rs._pl("Rezerwacja EVSE (OCPP 2.0.1)"))
        self.assertTrue(rs._pl("Komendy zdalne OCPI 2.3.0"))
        self.assertFalse(rs._pl("Cold boot of a Charging Station (OCPP 2.0.1: B01, B02, B03)"))
        self.assertFalse(rs._pl("AC charging with an identifier (OCPP 1.6: Authorize, StartTransaction)"))
        self.assertIn('class="lang"', self.body)

    def test_not_specified_is_shown(self):
        self.assertIn("Not specified by the source", self.page)

    def test_one_script_data_blob_stays_closed(self):
        self.assertEqual(self.page.count("</script>"), 3)
        self.assertTrue(self.data["kb"]["unav"])


if __name__ == "__main__":
    unittest.main()
