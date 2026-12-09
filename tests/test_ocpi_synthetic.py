"""Synthetic measurement of the OCPI audit rules (plan F8-03, F8-08): clean exchanges of OCPI 2.3.0 and 2.2.1 give no
finding, every injected defect is found by its rule, every finding carries a tag of the OCPI version checked, and the
measurement notices a broken rule."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from evplatform.roaming import exchange  # noqa: E402
from evplatform.roaming import reconcile  # noqa: E402
from evplatform.roaming import synthetic as sy  # noqa: E402


class Synthetic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = sy.evaluate(ROOT)

    def test_no_false_alarms_and_every_defect_found(self):
        for part in ("exchange", "cdr_reconciliation"):
            x = self.r[part]
            self.assertGreater(x["clean"], 0, part)
            self.assertEqual(x["false_alarms_on_clean"], 0, (part, x["false_positives"][:5]))
            self.assertEqual((x["precision"], x["recall"]), (1.0, 1.0), (part, x["false_positives"][:5], x["misses"][:5]))
            self.assertEqual(x["misses"], [], part)
            self.assertEqual(x["tag_mismatches"], 0, part)
            for d, v in x["by_defect"].items():
                self.assertGreater(v["injected"], 0, (part, d))
                self.assertEqual(v["detected"], v["injected"], (part, d))

    def test_every_rule_is_measured(self):
        exchange_rules = {e[0] for e in sy.EXPECTED.values()}
        self.assertEqual(exchange_rules, {"ocpi_required", "ocpi_method", "ocpi_content_type", "ocpi_envelope",
                                          "ocpi_status_code", "ocpi_http_status", "ocpi_patch_last_updated",
                                          "ocpi_record"})
        self.assertEqual({e[0] for e in sy.EXPECTED_CDR.values()},
                         {"cdr_id_length", "cdr_session_dimension", "cdr_energy_periods", "cdr_energy_meter",
                          "cdr_time_window"})

    def test_clean_records_are_routed_to_their_modules(self):
        for version in sy.VERSIONS:
            endpoints, cases = sy.scenarios(version, ROOT)
            records = [r for rs in cases.values() for r in rs]
            res = exchange.audit_exchange(records, endpoints, ROOT, version=version)
            # every record reaches its module; the callback to the response_url is read as a CommandResult
            self.assertEqual((res["routed"], res["unrouted"]), (len(records) - 1, 0), version)

    def test_a_broken_rule_is_noticed(self):
        with mock.patch.object(exchange, "NA", {}):
            r = sy.evaluate(ROOT)["exchange"]
        self.assertEqual(r["by_defect"]["method_na"]["detected"], 0)
        self.assertLess(r["recall"], 1.0)
        with mock.patch.object(reconcile, "SESSION_ONLY", ("CURRENT",)):
            r = sy.evaluate(ROOT)["cdr_reconciliation"]
        self.assertEqual(r["by_defect"]["cdr_session_dimension"]["detected"], 0)
        noisy = exchange.STANDARD_CODES - {1000}
        with mock.patch.object(exchange, "STANDARD_CODES", noisy):
            r = sy.evaluate(ROOT)["exchange"]
        self.assertGreater(r["false_alarms_on_clean"], 0)
        self.assertLess(r["precision"], 1.0)


if __name__ == "__main__":
    unittest.main()
