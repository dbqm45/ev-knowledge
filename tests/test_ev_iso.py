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


class AppViewTest(unittest.TestCase):
    """The site configuration views of the knowledge browser (tools/render_site.py, served by tools/ev_web.py)."""

    @classmethod
    def setUpClass(cls):
        import render_site
        cls.rs = render_site
        cls.data = render_site.build_data(ROOT)
        cls.views = dict(render_site._views(cls.data))

    def test_every_site_configuration_has_a_view_and_the_index_links_it(self):
        sites = ev_iso.site_ids()
        self.assertIn("konfiguracje", self.views)
        for sid in sites:
            self.assertIn(f"konfiguracja--{sid}", self.views)
            self.assertIn(f'href="#konfiguracja--{sid}"', self.views["konfiguracje"])

    def test_every_object_in_a_picture_has_a_panel(self):
        for v in ev_iso.VARIANTS.values():
            html = self.views[f"konfiguracja--{v.site}"]
            self.assertIn(f"data-variant='{v.id}'", html)
            panels = set(re.findall(r'class="iso-entry" data-key="([^"]+)"', html))
            for kind in ev_iso.kinds_in(v.id):
                key = ev_iso.KIT[kind] or f"kit:{kind}"
                self.assertIn(key, panels, (v.id, kind))
            items = set(re.findall(r'<li data-key="([^"]+)"', html))
            self.assertEqual(items, panels, v.id)

    def test_configuration_without_a_picture_still_lists_its_equipment(self):
        html = self.views["konfiguracja--der-controlled-station"]
        self.assertNotIn("class=\"iso\"", html)
        self.assertIn('data-key="ac-dc-converter"', html)

    def test_process_view_links_its_site_configurations(self):
        html = self.views["proces--smart-charging-local-external"]
        self.assertIn('href="#konfiguracja--ems-local-generation"', html)

    def test_navigation_has_the_view(self):
        self.assertIn('href="#konfiguracje"', self.rs.tree(self.data))

    def test_page_script_has_the_picture_handlers(self):
        self.assertIn("function isoPick", self.rs.render(self.data))


class ProcessSceneTest(unittest.TestCase):
    """The step-by-step process presentation: the actor scene and its view in the knowledge browser."""

    @classmethod
    def setUpClass(cls):
        import render_site
        import yaml
        cls.rs = render_site
        cls.data = render_site.build_data(ROOT)
        cls.html = dict(render_site._views(cls.data))["prezentacja"]
        cls.procs = {f.stem: yaml.safe_load(f.read_text(encoding="utf-8"))
                     for f in sorted((ROOT / "knowledge" / "processes").glob("*.yaml"))}

    def test_scene_is_valid_svg_with_a_group_and_anchor_per_role(self):
        svg = ev_iso.render_process_scene()
        ElementTree.fromstring(svg)
        _, anchors = ev_iso.process_scene()
        self.assertEqual(set(anchors), set(ev_iso.PROCESS_ACTORS))
        for a in ev_iso.PROCESS_ACTORS:
            self.assertIn(f"class='pill' data-actor='{a}'", svg)
            self.assertIn(f"<g data-actor='{a}'>", svg)

    def test_every_role_used_by_a_process_is_drawn(self):
        used = {a for p in self.procs.values() for a in p.get("actors") or []}
        used |= {s[k] for p in self.procs.values() for s in p.get("steps") or [] for k in ("from", "to") if s.get(k)}
        self.assertLessEqual(used, set(ev_iso.PROCESS_ACTORS))

    def test_every_process_step_and_variant_has_a_panel(self):
        for pid, p in self.procs.items():
            self.assertIn(f'<option value="{pid}">', self.html)
            self.assertIn(f'class="pr-p" data-pid="{pid}"', self.html)
            for s in p.get("steps") or []:
                self.assertIn(f'class="pr-st" data-sid="{s["id"]}"', self.html, (pid, s["id"]))
            for v in p.get("variants") or []:
                self.assertIn(f'class="pr-v" data-vid="{v["id"]}"', self.html, (pid, v["id"]))

    def test_step_panels_link_messages_and_sources(self):
        self.assertIn('href="#komunikat--ocpp-2.0.1--TransactionEvent"', self.html)
        self.assertIn('class="tag" href="#zrodlo--201-P2"', self.html)
        self.assertNotIn("tag-bad", self.html)

    def test_navigation_process_link_and_script(self):
        self.assertNotIn('href="#prezentacja"', self.rs.tree(self.data))   # UX v3.2 U8: opened from the process page
        views = dict(self.rs._views(self.data))
        self.assertIn('data-pres="ac-charging-16"', views["proces--ac-charging-16"])
        page = self.rs.render(self.data)
        self.assertIn("function prSet", page)
        self.assertIn("prInit(s)", page)


WARM = re.compile(r"#f28c00|#eeeae4|rgba\(70,52,34|rgba\(242,140,0", re.I)


class LineArtStyleTest(unittest.TestCase):
    """UX v4: the site shows the drawings as blue line art like the canvas, not the warm grey picture with orange."""

    def test_site_pictures_carry_no_warm_palette(self):
        for vid in ev_iso.VARIANTS:
            with self.subTest(vid=vid):
                svg = ev_iso.render(vid, framed=False)
                self.assertIsNone(WARM.search(svg))
                self.assertIn("stroke='#2a4a6b'", svg)
        self.assertIsNone(WARM.search(ev_iso.render_process_scene()))

    def test_line_art_keeps_the_hooks_of_the_page_script(self):
        for vid in ev_iso.VARIANTS:
            with self.subTest(vid=vid):
                line, fill = ev_iso.render(vid, framed=False), ev_iso.render(vid, framed=False, style="fill")
                ElementTree.fromstring(line)
                kits = lambda s: re.findall(r"data-(?:kit|equipment)='([^']+)'", s)
                self.assertEqual(kits(line), kits(fill))
        line, fill = ev_iso.render_process_scene(), ev_iso.render_process_scene(style="fill")
        ElementTree.fromstring(line)
        self.assertEqual(re.findall(r"data-actor='([^']+)'", line), re.findall(r"data-actor='([^']+)'", fill))
        self.assertIn("<g class='pr-flow'></g>", line)

    def test_text_is_never_outlined(self):
        svg = ev_iso.render("ems-pv-storage", framed=False) + ev_iso.render_process_scene()
        for t in re.findall(r"<text[^>]*>", svg):
            self.assertNotIn("stroke=", t)

    def test_fill_style_is_the_earlier_picture_and_unknown_style_fails(self):
        self.assertIn(ev_iso.ORANGE, ev_iso.render("local-controller", style="fill"))
        with self.assertRaises(ValueError):
            ev_iso.render("local-controller", style="neon")


class CliTest(unittest.TestCase):
    def test_render_all_writes_one_file_per_variant(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(ev_iso.main(["render", "all", "--out", d]), 0)
            self.assertEqual({p.stem for p in Path(d).glob("*.svg")}, set(ev_iso.VARIANTS))

    def test_render_fill_style(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(ev_iso.main(["render", "local-controller", "--out", d, "--style", "fill"]), 0)
            self.assertIn(ev_iso.ORANGE, (Path(d) / "local-controller.svg").read_text(encoding="utf-8"))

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
