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
