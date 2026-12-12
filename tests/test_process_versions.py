"""Every OCPP 2.0.1 step of a reference process also lists OCPP 2.1 with the same messages, unless it is a known exception.

The processes of knowledge/processes/ were extended to OCPP 2.1 one by one, with each difference checked in the text of
21-P2. This test keeps new processes and new steps in line: a step that names OCPP 2.0.1 also names OCPP 2.1 and the 2.1
cards of the same messages, or it is listed below with the reason, which the step itself states in not_specified.
"""
import sys
import unittest
from pathlib import Path

import yaml

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
PROCESSES = ROOT / "knowledge" / "processes"

# (process, step) -> the 2.1 use case that explains why the step stays 2.0.1 only; the step cites it in not_specified.
# Empty since the payment card step lists OCPP 2.1 (C03 became C24, which also uses RequestStartTransaction).
EXCEPTIONS = {}


def ocpp_steps():
    for path in sorted(PROCESSES.glob("*.yaml")):
        process = yaml.safe_load(path.read_text(encoding="utf-8"))
        for step in process.get("steps") or []:
            if "ocpp-2.0.1" in (step.get("protocols") or []):
                yield path.stem, step


def names(step, protocol):
    return {m.split("/", 1)[1] for m in step.get("messages") or [] if m.startswith(protocol + "/")}


class ProcessVersions(unittest.TestCase):
    def test_every_2_0_1_step_lists_2_1(self):
        missing = [(p, s["id"]) for p, s in ocpp_steps()
                   if "ocpp-2.1" not in s.get("protocols", []) and (p, s["id"]) not in EXCEPTIONS]
        self.assertEqual(missing, [], "steps with OCPP 2.0.1 but without OCPP 2.1; add 2.1 or an exception with reason")

    def test_same_messages_in_both_versions(self):
        diff = [(p, s["id"], sorted(names(s, "ocpp-2.0.1") ^ names(s, "ocpp-2.1"))) for p, s in ocpp_steps()
                if "ocpp-2.1" in s.get("protocols", []) and names(s, "ocpp-2.0.1") != names(s, "ocpp-2.1")]
        self.assertEqual(diff, [])

    def test_exceptions_are_current_and_explained(self):
        steps = {(p, s["id"]): s for p, s in ocpp_steps()}
        for key, tag in EXCEPTIONS.items():
            self.assertIn(key, steps, f"exception {key} names no OCPP 2.0.1 step any more")
            step = steps[key]
            self.assertNotIn("ocpp-2.1", step.get("protocols", []), f"{key} lists OCPP 2.1 now; drop the exception")
            self.assertTrue(any(tag in note for note in step.get("not_specified") or []),
                            f"{key} does not state its reason {tag} in not_specified")

    def test_every_2_1_card_exists(self):
        cards = {p.stem for p in (ROOT / "knowledge" / "messages" / "ocpp-2.1").glob("*.yaml")}
        absent = sorted({n for _, s in ocpp_steps() for n in names(s, "ocpp-2.1")} - cards)
        self.assertEqual(absent, [])


if __name__ == "__main__":
    unittest.main()
