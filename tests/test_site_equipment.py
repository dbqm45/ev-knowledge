"""Site equipment and site configurations (todo/plan-gaps.md G-059, todo/plan-site-equipment.md S1 and S2)."""
from __future__ import annotations

import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import ev_kb_model  # noqa: E402
import knowledge_check  # noqa: E402

CACHE = ROOT / ".cache" / "ev-kb"


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


class TestFiles(unittest.TestCase):
    def test_every_equipment_cites_both_appendices_with_one_section(self):
        model = ev_kb_model.load_model(ROOT)["equipment"]
        self.assertEqual(len(model), 55)
        for eid, e in model.items():
            s201 = [s for s in e["sources"] if s.startswith("[201-APP §3.2.")]
            s21 = [s for s in e["sources"] if s.startswith("[21-APP §3.2.")]
            self.assertEqual((len(s201), len(s21)), (1, 1), eid)
            self.assertEqual(s201[0][len("[201-APP "):], s21[0][len("[21-APP "):], eid)

    def test_catalogue_matches_the_appendix(self):
        """Every physical component of the appendix (§3.2.N headings) has exactly one equipment file."""
        path = CACHE / "201-APP.txt"
        if not path.is_file():
            self.skipTest("no local text of 201-APP (python3 tools/ev_kb.py index)")
        heads = {m.group(2): m.group(1) for m in re.finditer(r"^3\.2\.(\d+)\. (\w+)", path.read_text(encoding="utf-8"), re.M)}
        model = ev_kb_model.load_model(ROOT)["equipment"]
        by_comp = {e["ocpp_component"]: e for e in model.values()}
        self.assertEqual(set(by_comp), set(heads))
        for comp, sec in heads.items():
            self.assertIn(f"[201-APP §3.2.{sec}]", by_comp[comp]["sources"], comp)

    def test_descriptions_are_paraphrases(self):
        """Licence CC BY-ND: no 8 consecutive words of the appendix or Part 1/Part 2 in a description or summary."""
        docs = [CACHE / f"{d}.txt" for d in ("201-APP", "21-APP", "201-P1", "21-P2")]
        if not all(p.is_file() for p in docs):
            self.skipTest("no local text of 201-APP, 21-APP, 201-P1 and 21-P2")
        grams: set[tuple] = set()
        for p in docs:
            w = _words(p.read_text(encoding="utf-8"))
            grams |= {tuple(w[i:i + 8]) for i in range(len(w) - 7)}
        model = ev_kb_model.load_model(ROOT)
        texts = [(i, e.get("description") or "") for i, e in model["equipment"].items()]
        texts += [(i, c.get("summary") or "") for i, c in model["site-configurations"].items()]
        for ident, text in texts:
            w = _words(text)
            copied = [" ".join(w[i:i + 8]) for i in range(len(w) - 7) if tuple(w[i:i + 8]) in grams]
            self.assertEqual(copied, [], ident)

    def test_topologies_of_part_1_are_described(self):
        configs = ev_kb_model.load_model(ROOT)["site-configurations"]
        cited = {s for c in configs.values() for s in c["sources"]}
        for sec in ("8.1", "8.2", "8.3", "8.4", "8.5", "8.6", "7.1", "7.2"):
            self.assertIn(f"[201-P1 §{sec}]", cited)


class TestGate(unittest.TestCase):
    EQ = ("id: demo-sensor\ntitle: Demo\nocpp_component: DemoSensor\ncategory: tamper\ndescription: A demo.\n"
          "device_model_variables: [Enabled, Active]\nconfidence: verified\nlast_verified: 2026-12-12\n"
          "sources: ['[201-APP §3.2.47]']\n")
    SITE = ("id: demo-site\ntitle: Demo\nsummary: A demo.\ntopology: direct\nprotocols: [ocpp-2.0.1]\nactors: [csms]\n"
            "equipment: [demo-sensor]\nconfidence: verified\nlast_verified: 2026-12-12\nsources: ['[201-P1 §8.1]']\n")

    def check(self, equipment: str, site: str | None = None, name: str = "demo-sensor") -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for d in ("sources", "taxonomy"):
                shutil.copytree(ROOT / d, root / d)
            eq = root / "knowledge" / "equipment" / f"{name}.yaml"
            eq.parent.mkdir(parents=True)
            eq.write_text(equipment, encoding="utf-8")
            if site is not None:
                sp = root / "knowledge" / "site-configurations" / "demo-site.yaml"
                sp.parent.mkdir(parents=True)
                sp.write_text(site, encoding="utf-8")
            return knowledge_check.validate(root)

    def test_valid_records_pass(self):
        self.assertEqual(self.check(self.EQ, self.SITE), [])

    def test_equipment_rules(self):
        self.assertTrue(any("category" in p for p in self.check(self.EQ.replace("tamper", "gadgets"))))
        self.assertTrue(any("differs from the file name" in p for p in self.check(self.EQ, name="other")))
        self.assertTrue(any("repeats" in p for p in self.check(self.EQ.replace("[Enabled, Active]", "[Enabled, Enabled]"))))
        problems = self.check(self.EQ + "variables: [EVSE.AllowReset]\n")
        self.assertTrue(any("no file knowledge/variables" in p for p in problems), problems)
        self.assertTrue(any("sources" in p for p in self.check(self.EQ.replace("sources: ['[201-APP §3.2.47]']\n", ""))))

    def test_site_configuration_rules(self):
        problems = self.check(self.EQ, self.SITE.replace("[demo-sensor]", "[no-such-box]").replace("[csms]", "[robot]")
                              + "processes: [no-such-process]\n")
        self.assertTrue(any("no file knowledge/equipment/no-such-box.yaml" in p for p in problems), problems)
        self.assertTrue(any("not a known actor" in p for p in problems), problems)
        self.assertTrue(any("no file knowledge/processes/no-such-process.yaml" in p for p in problems), problems)


class TestTools(unittest.TestCase):
    def test_equipment_by_id_or_component_lists_its_configurations(self):
        e = ev_kb_model.cmd_equipment("LocalController", root=ROOT)["equipment"]
        self.assertEqual(e["id"], "local-controller")
        self.assertEqual(sorted(e["site_configurations"]), ["local-controller", "non-ocpp-via-local-controller"])
        self.assertEqual(ev_kb_model.cmd_equipment("evse", root=ROOT)["equipment"]["ocpp_component"], "EVSE")

    def test_equipment_category_and_query(self):
        power = {e["id"] for e in ev_kb_model.cmd_equipment(category="power", root=ROOT)["equipment"]}
        self.assertIn("ac-dc-converter", power)
        self.assertNotIn("rcd", power)
        hits = ev_kb_model.cmd_equipment(query="earth fault", root=ROOT)["equipment"]
        self.assertEqual(hits[0]["id"], "rcd")

    def test_unknown_records_say_not_described(self):
        self.assertIn("memory", ev_kb_model.cmd_equipment("power-cabinet", root=ROOT)["note"])
        self.assertIn("memory", ev_kb_model.cmd_site_configuration("no-such-site", root=ROOT)["note"])

    def test_site_configuration_resolves_equipment_and_processes(self):
        c = ev_kb_model.cmd_site_configuration("local-controller", root=ROOT)["site_configuration"]
        self.assertEqual(c["equipment"][0], {"id": "local-controller", "title": "Local controller",
                                             "ocpp_component": "LocalController", "category": "station"})
        self.assertIn("smart-charging-local-external", [p["id"] for p in c["processes"]])

    def test_unavailable_standard_is_annotated(self):
        r = ev_kb_model.cmd_site_configuration("dso-signals-to-csms", root=ROOT)
        self.assertTrue(r["site_configuration"].get("unavailable_details"), r)


if __name__ == "__main__":
    unittest.main()
