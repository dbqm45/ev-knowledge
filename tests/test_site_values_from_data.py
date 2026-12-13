"""Values on the knowledge site come from the data, never from a mock-up (plan F5-16), and the source view gives the
retrieval date of the registry, apart from the document's own date (F5-14a)."""
import copy
import importlib.util
import re
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
spec = importlib.util.spec_from_file_location("render_site", ROOT / "tools" / "render_site.py")
rs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rs)

import ev_kb  # noqa: E402


def start_numbers(d: dict) -> list[int]:
    props = re.search(r'class="props">(.*?)</div>', rs.view_start(d)).group(1)
    text = re.sub(r"<[^>]+>", " ", props)
    return [int(n) for n in re.findall(r"\b(\d+) (?:skills|files|source tags|documents|unavailable standards)\b", text)]


class ValuesFromData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = rs.build_data(ROOT)

    def test_start_figures_match_the_repository(self):
        skills = sorted(p.parent.name for p in (ROOT / "skills").glob("*/SKILL.md"))
        entries = ev_kb.load_unavailable(ROOT)
        tags = sum(s["tags"] for s in self.d["skills"].values())
        self.assertEqual(start_numbers(self.d),
                         [len(skills), len(self.d["files"]), tags, len(ev_kb.load_sources(ROOT)), len(entries)])

    def test_start_figures_follow_the_data(self):
        d = copy.deepcopy(self.d)
        d["sources"].pop(next(iter(d["sources"])))
        d["unavailable"] = d["unavailable"][:-1] if isinstance(d["unavailable"], list) else dict(list(d["unavailable"].items())[:-1])
        d["skills"].pop(next(iter(d["skills"])))
        d["files"] = d["files"][1:]
        before, after = start_numbers(self.d), start_numbers(d)
        self.assertEqual([b - a for b, a in zip(before, after)][:2], [1, 1])
        self.assertEqual([b - a for b, a in zip(before, after)][3:], [1, 1])

    def test_explore_hero_and_tiles_follow_the_data(self):
        # UX v3.2, stage U3: the numbers of the stat tiles are counted from the cards, not taken from the board
        html, kb = rs.view_explore(self.d), self.d["kb"]
        tiles = dict(re.findall(r'class="sl">([^<]+)<svg.*?</span><b>(\d+)</b>', html))
        self.assertEqual(tiles, {"Processes": str(len(kb["processes"])), "Messages": str(len(kb["messages"])),
                                 "Requirements": str(sum(len(r.get("requirements") or []) for r in kb["requirements"].values())),
                                 "Steps on unavailable standards": str(sum(1 for p in kb["processes"].values()
                                                                          for s in p.get("steps") or [] if s.get("unavailable")))})
        d = copy.deepcopy(self.d)
        d["kb"]["processes"].pop(next(iter(d["kb"]["processes"])))
        self.assertIn(f'<b>{len(kb["processes"]) - 1}</b>', rs.view_explore(d))

    def test_hotspots_come_from_their_cards(self):
        spots = {s["key"]: s for s in rs.hero_spots(self.d)}
        m = self.d["kb"]["messages"]["ocpp-2.0.1/TransactionEvent"]
        self.assertEqual(spots["station"]["sub"], f'TransactionEvent · {len(m["fields"])} fields')
        self.assertEqual(spots["station"]["href"], "komunikat--ocpp-2.0.1--TransactionEvent")
        self.assertEqual(spots["connector"]["sub"], "UnlockConnector · OCPP 2.0.1")
        self.assertEqual(spots["car"]["href"], "proces--ac-charging-rfid")
        html = rs.view_explore(self.d)
        for s in spots.values():                          # on the photo and, for phones, as a list under it
            self.assertEqual(html.count(f'href="#{s["href"]}"'), 2)
        d = copy.deepcopy(self.d)
        m2 = d["kb"]["messages"]["ocpp-2.0.1/TransactionEvent"]
        m2["fields"] = m2["fields"][:-1]
        del d["kb"]["actions"]["unlock-connector"]        # a missing target is not drawn
        spots2 = {s["key"]: s for s in rs.hero_spots(d)}
        self.assertNotIn("connector", spots2)
        self.assertEqual(spots2["station"]["sub"], f'TransactionEvent · {len(m["fields"]) - 1} fields')
        self.assertNotIn("akcja--unlock-connector", rs.view_explore(d).split('class="stats')[0])

    def test_recently_verified_uses_the_verification_dates(self):
        rows = rs._recent_cards(self.d)
        kb = self.d["kb"]
        newest = max(str(x["last_verified"]) for k in ("messages", "actions", "processes", "requirements")
                     for x in kb[k].values() if x.get("last_verified"))
        self.assertEqual(rows[0][0], newest)
        self.assertEqual([r[0] for r in rows], sorted((r[0] for r in rows), reverse=True))
        self.assertIn(f'<time datetime="{newest}">', rs.view_explore(self.d))

    def test_source_view_separates_the_document_date_from_the_retrieval_date(self):
        s = ev_kb.load_sources(ROOT)["201-P2"]
        self.assertNotEqual(s.published, s.retrieved)
        html = rs.view_zrodlo(self.d, "201-P2", self.d["sources"]["201-P2"])
        props = re.sub(r"<[^>]+>", " ", re.search(r'class="props">(.*?)</div>', html).group(1))
        self.assertRegex(props, r"document date\s+" + re.escape(s.published))
        self.assertRegex(props, r"retrieved\s+" + re.escape(s.retrieved))

    def test_every_source_has_a_retrieval_date(self):
        missing = sorted(i for i, s in ev_kb.load_sources(ROOT).items() if not s.retrieved)
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
