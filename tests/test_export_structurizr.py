"""Testy tools/export_structurizr.py: eksport procesów do Structurizr DSL (widoki dynamiczne)."""
import re
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import export_structurizr as ex  # noqa: E402
import ev_kb_model  # noqa: E402

NAMES = {"driver": "Driver", "evse": "Station", "csms": "CSMS"}
PROC = {"title": "T \"x\"", "summary": "s", "actors": ["driver", "evse", "csms"],
        "steps": [{"id": "a", "name": "Plug in", "from": "driver", "to": "evse", "sources": ["[201-P2 E02]"]},
                  {"id": "b", "name": "Authorize", "from": "evse", "to": "csms", "messages": ["ocpp-2.0.1/Authorize"],
                   "unavailable": ["ISO/IEC 14443"], "sources": ["[201-P2 C01]"]},
                  {"id": "c", "name": "Inside", "from": "evse", "to": "evse"}],
        "variants": [{"id": "v1", "title": "V1", "condition": "c", "sequence": ["a", "b", "c"]}]}


class Export(unittest.TestCase):
    def test_structure_and_numbering(self):
        d = ex.process_to_dsl("p", PROC, NAMES)
        self.assertIn("driver = person", d)
        self.assertIn("evse = softwareSystem", d)
        self.assertIn("dynamic * p_v1", d)
        self.assertIn('1: driver -> evse "Plug in"', d)
        self.assertIn('2: evse -> csms "Authorize (Authorize) [UNAVAILABLE: ISO/IEC 14443]"', d)
        self.assertIn("// bez strzałki", d)                       # krok wewnętrzny nie jest strzałką
        self.assertIn("// [201-P2 C01]", d)                      # źródło w komentarzu
        self.assertEqual(d.count("{"), d.count("}"))

    def test_every_step_has_a_static_relationship(self):
        d = ex.process_to_dsl("p", PROC, NAMES)
        rels = set(re.findall(r"^\s{8}(\w+) -> (\w+) \"komunikacja\"$", d, re.M))
        for a, b in re.findall(r"^\s+\d+: (\w+) -> (\w+) ", d, re.M):
            self.assertIn((a, b), rels)

    def test_quotes_and_identifiers_are_safe(self):
        self.assertEqual(ex.q('a "b"\nc\\d'), "\"a 'b' c/d\"")
        self.assertEqual(ex.ident("payment-provider"), "payment_provider")
        self.assertTrue(ex.ident("1x")[0].isalpha())
        self.assertNotIn('"x"', ex.process_to_dsl("p", PROC, NAMES).splitlines()[2])

    def test_all_repository_processes_export(self):
        for pid, p in ev_kb_model.load_model(ROOT)["processes"].items():
            d = ex.process_to_dsl(pid, p, NAMES)
            self.assertEqual(d.count("dynamic *"), len(p["variants"]), pid)
            self.assertEqual(d.count("{"), d.count("}"), pid)
            for line in d.splitlines():
                if re.match(r"\s+\d+: ", line):
                    self.assertTrue(line.rstrip().endswith('"'), line)

    def test_download_link_in_process_view(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("render_site", ROOT / "tools" / "render_site.py")
        rs = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rs)
        page = rs.render(rs.build_data(ROOT))
        self.assertIn('download="ac-charging-rfid.dsl"', page)
        self.assertIn("data:text/plain;charset=utf-8,", page)


if __name__ == "__main__":
    unittest.main()