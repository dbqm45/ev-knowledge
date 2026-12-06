"""Tests of the "no losses" gate (evplatform/db/inventory.py, plan task F2-10e). No database is needed."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from evplatform.db import inventory as inv  # noqa: E402

INV = inv.inventory(ROOT)


class TestInventory(unittest.TestCase):
    def test_inventory_covers_records_registers_and_taxonomy(self):
        for kind in ("process", "action", "message", "requirement", "variable", "skill", "skill_reference",
                     "source_document", "unavailable_document", "taxonomy", "taxonomy_domain", "facet_value", "source_group"):
            self.assertTrue(INV.get(kind), kind)
        self.assertIn("BNETZA-LIS-20261206", INV["source_document"])
        self.assertIn("D07.04", INV["taxonomy_domain"])

    def test_a_removal_fails_unless_approved(self):
        head = {k: set(v) for k, v in INV.items()}
        head["requirement"].discard(sorted(INV["requirement"])[0])
        head["skill"].add("ev-new-skill")
        res = inv.compare(INV, head, set())
        self.assertEqual(res["removed"], [{"kind": "requirement", "key": sorted(INV["requirement"])[0]}])
        self.assertEqual(res["added"], {"skill": 1})
        ok = inv.compare(INV, head, {("requirement", sorted(INV["requirement"])[0])})
        self.assertEqual((ok["removed"], len(ok["approved"])), ([], 1))

    def test_approvals_need_a_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / inv.APPROVALS
            path.parent.mkdir(parents=True)
            path.write_text("removals:\n  - {kind: skill, key: x, reason: merged into y}\n", encoding="utf-8")
            self.assertEqual(inv.approvals(Path(tmp)), {("skill", "x")})
            path.write_text("removals:\n  - {kind: skill, key: x}\n", encoding="utf-8")
            with self.assertRaises(SystemExit):
                inv.approvals(Path(tmp))

    def test_the_repository_file_is_valid(self):
        inv.approvals(ROOT)

    def test_the_committed_tree_loses_nothing_against_itself(self):
        res = inv.check(ROOT, "HEAD")
        self.assertEqual(res["removed"], [])

    def test_an_unknown_revision_is_an_error(self):
        self.assertEqual(inv.main(["--base", "no-such-revision-xyz"]), 2)


if __name__ == "__main__":
    unittest.main()
