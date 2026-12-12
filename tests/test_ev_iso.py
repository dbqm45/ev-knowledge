"""Tests for tools/ev_iso.py, the illustration library of charging site configurations (G-059 S6)."""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "tools"))

import ev_iso  # noqa: E402

PLAN_VARIANTS = {"individual-supply", "shared-allinone", "local-controller", "power-cabinet", "ems-pv-storage"}
PLAN_KIT = {"station", "evse", "connector", "dispenser", "cabinet", "transformer", "kiosk", "storage", "vehicle",
            "person"}


class KitTest(unittest.TestCase):
    def test_kit_covers_the_plan(self):
        self.assertLessEqual(PLAN_KIT, set(ev_iso.KIT))

    def test_linked_objects_have_an_equipment_entry(self):
        eq = ev_iso.equipment_ids()
        for kind, e in ev_iso.KIT.items():
            if e is not None:
                self.assertIn(e, eq, kind)

    def test_split_dc_objects_stay_illustrative(self):
        # S4: no registered source describes a power cabinet or a dispenser.
        self.assertIsNone(ev_iso.KIT["cabinet"])
        self.assertIsNone(ev_iso.KIT["dispenser"])

    def test_unknown_kit_object_is_refused(self):
        with self.assertRaises(KeyError):
            ev_iso.Scene(0, 0).add("power-cabinet", (0, 0, 0, 1, 1, 1), "")


class VariantTest(unittest.TestCase):
    def test_plan_variants_exist_and_name_a_site_configuration(self):
        self.assertEqual(PLAN_VARIANTS, set(ev_iso.VARIANTS))
        sites = ev_iso.site_ids()
        for v in ev_iso.VARIANTS.values():
            self.assertIn(v.site, sites, v.id)

    def test_every_variant_is_valid_svg_with_links(self):
        eq = ev_iso.equipment_ids()
        for vid in ev_iso.VARIANTS:
            svg = ev_iso.render(vid)
            root = ElementTree.fromstring(svg)
            self.assertEqual(root.get("data-variant"), vid)
            linked = set(re.findall(r"data-equipment='([^']+)'", svg))
            self.assertTrue(linked, vid)
            self.assertLessEqual(linked, eq, vid)

    def test_illustrative_objects_are_labelled_once_per_kind(self):
        for vid in ev_iso.VARIANTS:
            svg = ev_iso.render(vid)
            drawn = set(re.findall(r"data-kit='([^']+)' data-illustrative='true'", svg)) - {"person"}
            labels = re.findall(r"class='illustrative-label' data-kit='([^']+)'", svg)
            self.assertEqual(drawn, set(labels), vid)
            self.assertEqual(len(labels), len(set(labels)), vid)

    def test_power_cabinet_variant_draws_no_linked_cabinet(self):
        svg = ev_iso.render("power-cabinet")
        self.assertIn("data-kit='cabinet' data-illustrative='true'", svg)
        self.assertIn("data-kit='dispenser' data-illustrative='true'", svg)

    def test_rendering_is_deterministic(self):
        for vid in ev_iso.VARIANTS:
            self.assertEqual(ev_iso.render(vid), ev_iso.render(vid))

    def test_check_is_clean(self):
        self.assertEqual(ev_iso.check(), [])


class HtmlTest(unittest.TestCase):
    def test_page_data_covers_every_variant_and_linked_object(self):
        data = ev_iso.page_data()
        self.assertEqual([v["id"] for v in data["variants"]], list(ev_iso.VARIANTS))
        for v in data["variants"]:
            self.assertEqual(v["site"]["id"], ev_iso.VARIANTS[v["id"]].site)
            for e in set(re.findall(r"data-equipment='([^']+)'", v["svg"])):
                self.assertIn(e, data["equipment"])
                self.assertTrue(data["equipment"][e]["sources"], e)

    def test_every_kit_object_has_a_name_and_illustrative_ones_a_note(self):
        for kind, k in ev_iso.page_data()["kit"].items():
            self.assertTrue(k["name"], kind)
            self.assertEqual(k["note"] is None, k["equipment"] is not None, kind)

    def test_page_embeds_data_without_closing_the_script(self):
        page = ev_iso.render_html()
        self.assertNotIn("/*DATA*/", page)
        data = page.split("const D=", 1)[1].split(";\nconst $=", 1)[0]
        self.assertNotIn("</", data)          # the SVG inside the JSON must not end the <script> element
        self.assertEqual(len(json.loads(data)["variants"]), len(ev_iso.VARIANTS))


class CliTest(unittest.TestCase):
    def test_render_all_writes_one_file_per_variant(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(ev_iso.main(["render", "all", "--out", d]), 0)
            self.assertEqual({p.stem for p in Path(d).glob("*.svg")}, set(ev_iso.VARIANTS))

    def test_unknown_variant_fails(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(ev_iso.main(["render", "nope", "--out", d]), 2)

    def test_html_command_writes_the_page(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "page.html"
            self.assertEqual(ev_iso.main(["html", "--out", str(out)]), 0)
            self.assertIn("Charging site configurations", out.read_text(encoding="utf-8"))

    def test_check_command(self):
        self.assertEqual(ev_iso.main(["check"]), 0)


if __name__ == "__main__":
    unittest.main()
