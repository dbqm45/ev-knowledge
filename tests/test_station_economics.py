"""Tests for skills/ev-product-designer/scripts/station_economics.py (stdlib unittest).

All numbers are SYNTHETIC round values chosen so that results can be checked by hand; they are not prices, costs
or utilisation of any market (the calculator has no market data). Expected values are derived in the comments.

Scenario B (utilisation mode, used by most tests):
  2 points x 10 kW x 1000 h (hours_per_year override) x utilisation 0.1 = 2000 kWh/year
  charging revenue 2000 x 0.5 = 1000; energy + grid 2000 x (0.2 + 0.05) = 500; payment fees 10 % x 1000 = 100;
  fixed grid fee 50 + OPEX 150 = 200  ->  EBITDA = 1000 - 500 - 100 - 200 = 200 per year, years = 4
  CAPEX 300 + 300 - subsidies 200 = net 400  ->  CF = [-400, 200, 200, 200, 200]
  NPV(10 %) = -400 + 200 x a4, a4 = sum 1/1.1^t (t = 1..4) = 3.1698654  ->  233.9731
  simple payback: cumulative -400, -200, 0 -> exactly 2.0 years
  discounted payback: -400 + 181.8182 + 165.2893 = -52.8926; year 3 adds 150.2630 -> 2 + 52.8926/150.2630 = 2.35200
  contribution per kWh = 0.5 x (1 - 0.1) - 0.2 - 0.05 = 0.2  ->  EBITDA(k) = 400 k - 200 for volume factor k
  NPV break-even volume: 400 k - 200 = 400 / a4 = 126.1883 -> k = 0.815471, utilisation 0.0815471
  EBITDA break-even volume: k = 0.5 -> utilisation 0.05 each year
  price factor m: EBITDA = 900 m - 700; NPV = 0 at 900 m - 700 = 126.1883 -> m = 0.917987, price 0.4589937
  EBITDA break-even price: m = 7/9 -> 0.388889
Scenario A (sessions mode, IRR): sessions [40, 240] x 10 kWh, price 1, energy 0.4, grid 0.1, OPEX 100 ->
  EBITDA [100, 1100], CAPEX 1000: CF = [-1000, 100, 1100] = a bond at 10 % -> IRR = 10 % exactly;
  NPV(5 %) = -1000 + 100/1.05 + 1100/1.1025 = 92.97052; payback = 1 + 900/1100 = 1.81818
"""
import copy
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True  # do not leave __pycache__ inside the skill directory

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "ev-product-designer" / "scripts" / "station_economics.py"


def load():
    spec = importlib.util.spec_from_file_location("station_economics", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


M = load()
A4 = sum(1 / 1.1 ** t for t in range(1, 5))

B = {"years": 4, "discount_rate": 0.10, "capex": {"a": 300, "b": 300}, "subsidies": 200,
     "points": 2, "avg_power_kw": 10, "hours_per_year": 1000, "utilisation": 0.1,
     "selling_price_per_kwh": 0.5, "energy_price_per_kwh": 0.2, "grid_fee_per_kwh": 0.05,
     "payment_fee_share": 0.1, "fixed_grid_fee_per_year": 50, "opex_per_year": 150}
A = {"years": 2, "discount_rate": 0.05, "capex": 1000, "sessions_per_year": [40, 240], "kwh_per_session": 10,
     "selling_price_per_kwh": 1, "energy_price_per_kwh": 0.4, "grid_fee_per_kwh": 0.1, "opex_per_year": 100}


def with_(base, **kw):
    d = copy.deepcopy(base)
    d.update(kw)
    return d


def run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, encoding="utf-8", errors="replace")


class CashFlow(unittest.TestCase):
    def test_year_rows(self):
        r = M.compute(B)
        y = r["years"][1]
        self.assertAlmostEqual(y["kwh"], 2000)
        self.assertAlmostEqual(y["charging_revenue"], 1000)
        self.assertAlmostEqual(y["energy_cost"] + y["grid_fee_variable"], 500)
        self.assertAlmostEqual(y["payment_fees"], 100)
        self.assertAlmostEqual(y["fixed_grid_fee"] + y["opex"], 200)
        self.assertAlmostEqual(y["ebitda"], 200)
        self.assertAlmostEqual(r["years"][0]["cash_flow"], -400)
        self.assertAlmostEqual(r["net_capex"], 400)

    def test_npv_and_payback(self):
        r = M.compute(B)
        self.assertAlmostEqual(r["npv"], -400 + 200 * A4, places=6)
        self.assertAlmostEqual(r["npv"], 233.9731, places=3)
        self.assertAlmostEqual(r["payback_years"], 2.0)
        self.assertAlmostEqual(r["discounted_payback_years"], 2.35200, places=4)

    def test_npv_zero_rate(self):
        self.assertAlmostEqual(M.compute(with_(B, discount_rate=0))["npv"], 400)

    def test_default_hours_are_calendar(self):
        d = with_(B, points=1, avg_power_kw=1, utilisation=0.5)
        d.pop("hours_per_year")
        self.assertAlmostEqual(M.compute(d)["years"][1]["kwh"], 8760 * 0.5)  # 365 x 24 x 0.5

    def test_yearly_list_and_opex_items(self):
        d = with_(B, utilisation=[0.05, 0.1, 0.1, 0.1], opex_per_year={"x": 100, "y": [50, 50, 60, 70]})
        r = M.compute(d)
        self.assertAlmostEqual(r["years"][1]["kwh"], 1000)
        self.assertAlmostEqual(r["years"][1]["ebitda"], 0)    # 400 x 0.5 - 200
        self.assertAlmostEqual(r["years"][4]["opex"], 170)
        self.assertAlmostEqual(r["years"][4]["ebitda"], 180)  # 400 - 50 - 170

    def test_other_revenue_without_payment_fee(self):
        self.assertAlmostEqual(M.compute(with_(B, other_revenue_per_year=30))["years"][1]["ebitda"], 230)

    def test_tax_and_depreciation(self):
        # D = 400 / 4 = 100; tax = 20 % x (200 - 100) = 20; CF = 180; NPV(0) = -400 + 720 = 320
        r = M.compute(with_(B, discount_rate=0, tax_rate=0.2, depreciation_years=4))
        self.assertAlmostEqual(r["years"][1]["depreciation"], 100)
        self.assertAlmostEqual(r["years"][1]["tax"], 20)
        self.assertAlmostEqual(r["npv"], 320)
        # taxable profit below zero -> no tax (no loss carry-forward): D = 1000/4 = 250 > 200
        r = M.compute(with_(B, tax_rate=0.2, depreciation_years=4, depreciable_base=1000))
        self.assertAlmostEqual(r["years"][1]["tax"], 0)

    def test_residual_value_in_last_year(self):
        r = M.compute(with_(B, discount_rate=0, residual_value=100))
        self.assertAlmostEqual(r["years"][4]["cash_flow"], 300)
        self.assertAlmostEqual(r["npv"], 500)

    def test_sessions_mode_and_session_fee(self):
        r = M.compute(A)
        self.assertAlmostEqual(r["npv"], 92.97052, places=4)
        self.assertAlmostEqual(r["payback_years"], 1 + 900 / 1100, places=9)
        # session fee 1 per session, 40 sessions -> +40 revenue in year 1
        self.assertAlmostEqual(M.compute(with_(A, session_fee=1))["years"][1]["ebitda"], 140)

    def test_not_given_listed(self):
        r = M.compute(A)
        self.assertIn("payment_fee_share", r["inputs_not_given_counted_as_zero"])
        self.assertNotIn("grid_fee_per_kwh", r["inputs_not_given_counted_as_zero"])


class Irr(unittest.TestCase):
    def test_bond_irr_ten_percent(self):
        self.assertAlmostEqual(M.compute(A)["irr"], 0.10, places=9)

    def test_irr_zeroes_npv(self):
        r = M.compute(B)
        cfs = [y["cash_flow"] for y in r["years"]]
        self.assertAlmostEqual(M.npv(r["irr"], cfs), 0, places=6)

    def test_irr_zero_when_undiscounted_sum_is_zero(self):
        self.assertAlmostEqual(M.irr_roots([-400, 100, 100, 100, 100])[0], 0.0, places=9)

    def test_multiple_irr(self):
        # -100 + 230/(1+r) - 132/(1+r)^2 = 0 -> x = 1/(1+r) in {10/11, 10/12} -> r = 10 % and 20 %
        roots = M.irr_roots([-100, 230, -132])
        self.assertEqual(len(roots), 2)
        self.assertAlmostEqual(roots[0], 0.10, places=8)
        self.assertAlmostEqual(roots[1], 0.20, places=8)

    def test_irr_undefined_warning(self):
        r = M.compute(with_(B, selling_price_per_kwh=0.1))   # EBITDA < 0 every year
        self.assertIsNone(r["irr"])
        self.assertIn("irr-undefined", [w["code"] for w in r["warnings"]])
        self.assertIsNone(r["payback_years"])


class BreakEven(unittest.TestCase):
    def test_volume(self):
        be = M.compute(B)["breakeven"]
        k = (200 + 400 / A4) / 400
        self.assertAlmostEqual(be["volume_factor"], k, places=8)
        self.assertAlmostEqual(be["volume_year1"], 0.1 * k, places=8)
        self.assertAlmostEqual(be["volume_year1"], 0.0815471, places=6)
        self.assertAlmostEqual(be["kwh_year1"], 2000 * k, places=5)
        for v in be["ebitda_zero_volume_by_year"]:
            self.assertAlmostEqual(v, 0.05, places=9)

    def test_price(self):
        be = M.compute(B)["breakeven"]
        m = (700 + 400 / A4) / 900
        self.assertAlmostEqual(be["price_factor"], m, places=8)
        self.assertAlmostEqual(be["selling_price_per_kwh_year1"], 0.4589937, places=6)
        self.assertAlmostEqual(be["ebitda_zero_price_by_year"][0], 0.5 * 7 / 9, places=9)

    def test_sessions_mode_volume(self):
        be = M.compute(A)["breakeven"]
        self.assertEqual(be["volume_parameter"], "sessions_per_year")
        # margin 0.5/kWh; EBITDA_1 = 200k - 100, EBITDA_2 = 1200k - 100
        # NPV(k) = -1000 + (200k - 100)/1.05 + (1200k - 100)/1.1025 = 0 -> k = 1185.941/1278.912 = 0.927305
        k = (1000 + 100 / 1.05 + 100 / 1.1025) / (200 / 1.05 + 1200 / 1.1025)
        self.assertAlmostEqual(be["volume_factor"], 0.927305, places=6)
        self.assertAlmostEqual(be["volume_factor"], k, places=8)

    def test_above_full_utilisation(self):
        # at utilisation 1: 20000 kWh x 0.2 = 4000 < fixed 50 + 5000 -> threshold above 100 %
        r = M.compute(with_(B, utilisation=0.01, opex_per_year=5000))
        self.assertGreater(r["breakeven"]["volume_year1"], 1)
        self.assertIn("breakeven-utilisation-above-1", [w["code"] for w in r["warnings"]])

    def test_no_margin(self):
        r = M.compute(with_(B, energy_price_per_kwh=0.5))   # contribution 0.45 - 0.55 < 0
        self.assertIsNone(r["breakeven"]["volume_factor"])
        self.assertIn("no-volume-breakeven", [w["code"] for w in r["warnings"]])


class Sensitivity(unittest.TestCase):
    def test_table(self):
        r = M.compute(B, ["volume", "selling_price_per_kwh", "capex"], [-10, 20])
        cells = {(c["parameter"], c["step_pct"]): c for c in r["sensitivity"]}
        self.assertEqual(len(cells), 6)
        # utilisation +20 %: EBITDA = 400 x 1.2 - 200 = 280 -> NPV = -400 + 280 a4
        self.assertAlmostEqual(cells[("utilisation", 20.0)]["npv"], -400 + 280 * A4, places=6)
        # price -10 %: EBITDA = 900 x 0.9 - 700 = 110 -> NPV = -400 + 110 a4 = -51.315
        self.assertAlmostEqual(cells[("selling_price_per_kwh", -10.0)]["npv"], -400 + 110 * A4, places=6)
        # gross capex -10 %: 540 - 200 = 340 -> NPV = -340 + 200 a4; payback 1.7
        self.assertAlmostEqual(cells[("capex", -10.0)]["npv"], -340 + 200 * A4, places=6)
        self.assertAlmostEqual(cells[("capex", -10.0)]["payback_years"], 1.7)

    def test_from_json_config_and_domain(self):
        d = with_(B, utilisation=0.9, sensitivity={"parameters": ["utilisation"], "steps_pct": [20]})
        c = M.compute(d)["sensitivity"][0]
        self.assertIsNone(c["npv"])
        self.assertIn("utilisation > 1", c["note"])

    def test_no_sensitivity_by_default(self):
        self.assertEqual(M.compute(B)["sensitivity"], [])


class Validation(unittest.TestCase):
    def bad(self, d, *a):
        with self.assertRaises(M.InputError):
            M.compute(d, *a)

    def test_no_market_defaults(self):
        for key in ("discount_rate", "capex", "selling_price_per_kwh", "energy_price_per_kwh", "opex_per_year",
                    "years"):
            d = copy.deepcopy(B)
            d.pop(key)
            self.bad(d)

    def test_volume_mode(self):
        self.bad(with_(B, sessions_per_year=10))                    # both modes
        d = copy.deepcopy(B)
        for k in ("points", "avg_power_kw", "utilisation", "hours_per_year"):
            d.pop(k)
        self.bad(d)                                                 # no mode
        d = copy.deepcopy(B)
        d.pop("avg_power_kw")
        self.bad(d)                                                 # incomplete mode
        self.bad(with_(B, session_fee=1))                           # session fee in utilisation mode

    def test_ranges(self):
        for kw in ({"utilisation": 1.2}, {"utilisation": [0.1, 0.1]}, {"payment_fee_share": 1.5},
                   {"years": 0}, {"years": 2.5}, {"discount_rate": -1}, {"selling_price_per_kwh": -0.1},
                   {"capex": {}}, {"capex": True}, {"tax_rate": 0.2}, {"depreciation_years": 4},
                   {"colour": "red"}, {"currency": 5}, {"sensitivity": []}):
            with self.subTest(kw=kw):
                self.bad(with_(B, **kw))

    def test_sensitivity_args(self):
        self.bad(B, ["unknown"], [10])
        self.bad(B, ["capex"], [])
        self.bad(B, ["capex"], [-100])
        self.bad(B, ["kwh_per_session"], [10])                     # not in utilisation mode

    def test_comment_keys_ignored(self):
        self.assertAlmostEqual(M.compute(with_(B, _source="own offer, 2026"))["npv"], 233.9731, places=3)


class Cli(unittest.TestCase):
    def test_file_text_and_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "b.json"
            f.write_text(json.dumps(B), encoding="utf-8")
            p = run(str(f))
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("NPV 233.97", p.stdout)
            self.assertIn("bez danych rynkowych", p.stdout)
            p = run(str(f), "--json", "--sensitivity", "volume,capex", "--steps=-10,10")
            self.assertEqual(p.returncode, 0, p.stderr)
            out = json.loads(p.stdout)
            self.assertAlmostEqual(out["npv"], 233.9731, places=3)
            self.assertEqual(len(out["sensitivity"]), 4)

    def test_set_only_and_override(self):
        args = []
        for k, v in A.items():
            args += ["--set", f"{k}={json.dumps(v)}"]
        p = run(*args, "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertAlmostEqual(json.loads(p.stdout)["irr"], 0.1, places=6)
        p = run(*args, "--set", "discount_rate=0.1", "--json")
        self.assertAlmostEqual(json.loads(p.stdout)["npv"], 0, places=5)

    def test_input_errors_exit_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "x.json"
            f.write_text("{not json", encoding="utf-8")
            self.assertEqual(run(str(f)).returncode, 2)
            f.write_text("{}", encoding="utf-8")
            p = run(str(f))
            self.assertEqual(p.returncode, 2)
            self.assertIn("brak pól", p.stderr)
            self.assertEqual(run(str(Path(tmp) / "missing.json")).returncode, 2)
        self.assertEqual(run().returncode, 2)
        self.assertEqual(run("--set", "years").returncode, 2)
        self.assertEqual(run("--set", "years=abc").returncode, 2)


if __name__ == "__main__":
    unittest.main()
