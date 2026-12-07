"""Process automaton and trace simulation (tools/ev_process_fsm.py, F6-03, F5-02)."""
import re
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import ev_kb_model  # noqa: E402
import ev_process_fsm as fsm  # noqa: E402

TOY = {"steps": [{"id": s, "name": s.upper()} for s in ("a", "b", "c", "d", "e")],
       "variants": [{"id": "main", "condition": "status Accepted", "sequence": ["a", "b", "c"]},
                    {"id": "alt", "condition": "status Rejected", "sequence": ["a", "b", "d"]}]}


class Automaton(unittest.TestCase):
    def test_transitions_come_only_from_variants(self):
        m = fsm.automaton(TOY)
        pairs = {(t["from"], t["to"]) for t in m["transitions"]}
        self.assertEqual(pairs, {("start", "a"), ("a", "b"), ("b", "c"), ("b", "d")})
        self.assertEqual(m["steps_not_in_any_variant"], ["e"])
        self.assertEqual({a["state"] for a in m["accepting"]}, {"c", "d"})

    def test_a_branch_quotes_the_variant_conditions(self):
        [branch] = fsm.automaton(TOY)["branches"]
        self.assertEqual(branch["state"], "b")
        self.assertEqual({o["next"]: o["conditions"] for o in branch["options"]},
                         {"c": ["status Accepted"], "d": ["status Rejected"]})

    def test_unknown_step_in_a_variant_is_reported(self):
        bad = dict(TOY, variants=TOY["variants"] + [{"id": "x", "condition": "", "sequence": ["a", "zz"]}])
        self.assertEqual(fsm.automaton(bad)["unknown_steps_in_variants"], [{"variant": "x", "step": "zz"}])


class Simulation(unittest.TestCase):
    def test_complete_incomplete_and_deviation(self):
        self.assertEqual(fsm.simulate(TOY, ["a", "b", "c"])["complete_variants"], ["main"])
        r = fsm.simulate(TOY, ["a", "b"])
        self.assertEqual((r["verdict"], r["consistent_variants"]), ("incomplete", ["main", "alt"]))
        r = fsm.simulate(TOY, ["a", "c"])
        self.assertEqual(r["verdict"], "no_variant_matches")
        self.assertEqual({(v["variant"], v["at_index"], v["expected"]) for v in r["variants"]},
                         {("main", 1, "b"), ("alt", 1, "b")})
        r = fsm.simulate(TOY, ["a", "b", "c", "e"])
        self.assertEqual(r["variants"][0]["expected"], "end of the variant")
        self.assertEqual(fsm.simulate(TOY, ["a", "q"])["unknown_steps"], ["q"])


class ReferenceProcesses(unittest.TestCase):
    def test_every_reference_process_gives_a_consistent_automaton(self):
        for name, p in ev_kb_model.load_model(ROOT)["processes"].items():
            m = fsm.cmd_process_automaton(name)
            self.assertFalse(m["unknown_steps_in_variants"], name)
            self.assertTrue(m["accepting"], name)
            for v in p.get("variants") or []:
                self.assertEqual(fsm.simulate(p, v["sequence"])["verdict"], "complete", (name, v["id"]))

    def test_mermaid_names_every_state_and_transition(self):
        m = fsm.cmd_process_automaton("cold-boot")
        lines = m["mermaid"].splitlines()
        self.assertEqual(lines[0], "stateDiagram-v2")
        arrows = [ln for ln in lines if "-->" in ln and not ln.rstrip().endswith("[*]")]
        self.assertEqual(len(arrows), len(m["transitions"]))
        for ln in lines[1:]:
            self.assertRegex(ln, r'^    (state "[^"]*" as \w+|(\[\*\]|\w+) --> (\w+|\[\*\])( : [\w, -]+)?)$')

    def test_unknown_process(self):
        self.assertIn("error", fsm.cmd_process_automaton("no-such-process"))


if __name__ == "__main__":
    unittest.main()
