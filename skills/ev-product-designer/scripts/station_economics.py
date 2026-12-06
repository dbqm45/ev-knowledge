#!/usr/bin/env python3
"""Charging-station economics as a pure calculator: yearly cash flow, NPV, IRR, simple and discounted payback,
break-even volume (utilisation or sessions) and price, and a sensitivity table for parameters you choose.

  python3 station_economics.py [<scenario.json>] [--set KEY=JSON ...] [--sensitivity P1,P2,...]
      [--steps=-20,-10,10,20] [--json]

(--steps takes '=' because the list starts with '-'.)

NO MARKET DATA. Every market number is an input you supply with its own source: CAPEX, OPEX, energy purchase
price, grid fees, selling price, utilisation or sessions, energy per session, payment fees, discount rate, tax
rate, depreciation period, horizon, subsidies, residual value. The script has no default prices, costs,
utilisation, rates or benchmarks, and no data preset (the source register holds no CAPEX/OPEX/utilisation/price
per kWh data: skills/ev-product-designer/references/rynek-dane.md, section 7). The formulas below are standard
finance arithmetic chosen as the METHOD of this tool; they are not facts taken from a source.
Rules (AFIR price display, Polish tax and energy law, subsidy conditions) are not encoded: see
skills/ev-billing-tariff-expert and skills/ev-compliance-expert. Not investment advice.
Exit code: 0 — calculated, 2 — input error. Standard library only. Network: none.

Input (JSON object, amounts net in one currency; "yearly" = a number or a list with one value per year 1..N):
  required  years (1..100), discount_rate (> -1, e.g. 0.07 = 7 %/year; your number), capex (number or
            {item: amount}), selling_price_per_kwh (yearly), energy_price_per_kwh (yearly),
            opex_per_year (yearly number, or {item: yearly}),
            and exactly one volume mode:
              utilisation mode: points, avg_power_kw (mean power while charging), utilisation (yearly, 0..1 share
                of hours_per_year); hours_per_year defaults to 8760 = 365 x 24 (calendar arithmetic, override it)
              sessions mode:    sessions_per_year (yearly), kwh_per_session (yearly), session_fee (yearly, optional)
  optional  grid_fee_per_kwh (yearly), payment_fee_share (yearly, share of charging revenue 0..1),
  (absent = fixed_grid_fee_per_year (yearly), other_revenue_per_year (yearly), subsidies, residual_value,
  0, listed  tax_rate (0..1) with depreciation_years and optional depreciable_base,
  in output) currency (label only), sensitivity {"parameters": [...], "steps_pct": [...]}.
  Keys starting with "_" are comments. Unknown keys are an input error (typo protection).
  --set KEY=JSON overrides or adds a key (e.g. --set discount_rate=0.07 --set utilisation=[0.05,0.08]); a
  scenario can be given entirely with --set.

Formulas (year t = 1..N; all values per year t; method of this tool):
  kWh_t       = points x avg_power_kw x hours_per_year x utilisation_t          (utilisation mode)
              = sessions_t x kwh_per_session_t                                 (sessions mode)
  R_t         = kWh_t x selling_price_t + sessions_t x session_fee_t           (charging revenue)
  fees_t      = payment_fee_share_t x R_t
  EBITDA_t    = R_t + other_revenue_t - kWh_t x (energy_price_t + grid_fee_t) - fees_t
                - fixed_grid_fee_t - opex_t
  D_t         = depreciable_base / depreciation_years for t <= depreciation_years, else 0
                (depreciable_base defaults to capex - subsidies; straight line — a tool choice, check tax law)
  tax_t       = tax_rate x max(0, EBITDA_t - D_t)       (no loss carry-forward, no financing, no VAT)
  CF_0        = -(capex - subsidies)                    (subsidy assumed received at t = 0)
  CF_t        = EBITDA_t - tax_t (+ residual_value in year N)
  NPV(r)      = sum_{t=0..N} CF_t / (1 + r)^t, r = discount_rate (nominal or real: match it to your prices)
  IRR         = r with NPV(r) = 0. Numeric method: NPV is evaluated on a grid r in [-0.99, 10] (step 0.01 up
                to 1, then 0.05); every sign change is refined by bisection to |dr| < 1e-10 (max 200 steps).
                One root -> irr; several roots -> irr = null, all roots in irr_candidates (non-conventional
                cash flow); none in the interval -> null with a warning.
  payback     = first t where cumulative CF >= 0, linear inside the year: (t-1) + (-cum_{t-1}) / CF_t;
                discounted payback the same on CF_t / (1 + r)^t; null if not reached in N years.
  break-even  = factor k on the volume input (utilisation_t or sessions_t, every year) or on selling_price_t
                (every year) with NPV = 0, by bisection (k >= 0); reported as k and as the year-1 value.
                Operational break-even per year: k_t with EBITDA_t = 0 (EBITDA is linear in k).
  sensitivity = for each chosen parameter and step s %: parameter x (1 + s/100) in every year (dict items
                together; capex is gross, subsidies stay fixed; "volume" = the volume input of the mode), then
                NPV, IRR and payback; cells outside the input domain (utilisation > 1, share
                > 1) are null with a note.
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path

HOURS_PER_YEAR = 365 * 24  # calendar arithmetic, not market data; override with hours_per_year

YEARLY = ("utilisation", "sessions_per_year", "kwh_per_session", "session_fee", "selling_price_per_kwh",
          "energy_price_per_kwh", "grid_fee_per_kwh", "payment_fee_share", "fixed_grid_fee_per_year",
          "opex_per_year", "other_revenue_per_year")
SCALAR = ("years", "discount_rate", "capex", "subsidies", "residual_value", "points", "avg_power_kw",
          "hours_per_year", "tax_rate", "depreciation_years", "depreciable_base")
OTHER = ("currency", "sensitivity")
REQUIRED = ("years", "discount_rate", "capex", "selling_price_per_kwh", "energy_price_per_kwh", "opex_per_year")
OPTIONAL_ZERO = ("grid_fee_per_kwh", "payment_fee_share", "fixed_grid_fee_per_year", "other_revenue_per_year",
                 "subsidies", "residual_value", "session_fee", "tax_rate")
SHARES = ("utilisation", "payment_fee_share")
UTIL_KEYS = ("points", "avg_power_kw", "utilisation", "hours_per_year")
SESS_KEYS = ("sessions_per_year", "kwh_per_session", "session_fee")
SENS_ALLOWED = ("capex", "subsidies", "residual_value", "points", "avg_power_kw", "utilisation",
                "sessions_per_year", "kwh_per_session", "session_fee", "selling_price_per_kwh",
                "energy_price_per_kwh", "grid_fee_per_kwh", "payment_fee_share", "fixed_grid_fee_per_year",
                "opex_per_year", "other_revenue_per_year", "discount_rate", "tax_rate")
IRR_LO, IRR_HI, IRR_TOL, BISECT_MAX = -0.99, 10.0, 1e-10, 200


class InputError(Exception):
    pass


def _is_num(v) -> bool:
    return not isinstance(v, bool) and isinstance(v, (int, float))


def _number(key, v, lo=None, hi=None, lo_open=False):
    if not _is_num(v):
        raise InputError(f"{key} musi być liczbą: {v!r}")
    v = float(v)
    if lo is not None and (v <= lo if lo_open else v < lo):
        raise InputError(f"{key} poza zakresem ({'>' if lo_open else '≥'} {lo}): {v}")
    if hi is not None and v > hi:
        raise InputError(f"{key} poza zakresem (≤ {hi}): {v}")
    return v


def _yearly(key, v, years, hi=None) -> list[float]:
    """Number or list of `years` numbers -> list of floats (all >= 0, <= hi)."""
    if isinstance(v, list):
        if len(v) != years:
            raise InputError(f"{key}: lista musi mieć {years} wartości (ma {len(v)})")
        return [_number(f"{key}[rok {i}]", x, 0, hi) for i, x in enumerate(v, 1)]
    return [_number(key, v, 0, hi)] * years


def _amount(key, v) -> float:
    if isinstance(v, dict):
        if not v:
            raise InputError(f"{key}: pusty obiekt")
        return sum(_number(f"{key}.{k}", x, 0) for k, x in v.items())
    return _number(key, v, 0)


def normalize(d: dict) -> dict:
    """Validate the scenario and return parameters as floats / per-year lists (no defaults for market data)."""
    if not isinstance(d, dict):
        raise InputError("wejście musi być obiektem JSON")
    unknown = [k for k in d if not k.startswith("_") and k not in YEARLY + SCALAR + OTHER]
    if unknown:
        raise InputError(f"nieznane pola: {', '.join(sorted(unknown))}")
    missing = [k for k in REQUIRED if k not in d]
    if missing:
        raise InputError(f"brak pól: {', '.join(missing)} (narzędzie nie ma wartości domyślnych)")
    util = [k for k in UTIL_KEYS if k in d]
    sess = [k for k in SESS_KEYS if k in d]
    if util and sess:
        raise InputError(f"dwa tryby wolumenu naraz: {', '.join(util)} i {', '.join(sess)} — wybierz jeden")
    if not util and not sess:
        raise InputError("brak wolumenu: podaj points, avg_power_kw, utilisation albo sessions_per_year, "
                         "kwh_per_session")
    mode = "utilisation" if util else "sessions"
    need = ("points", "avg_power_kw", "utilisation") if mode == "utilisation" else ("sessions_per_year",
                                                                                   "kwh_per_session")
    miss = [k for k in need if k not in d]
    if miss:
        raise InputError(f"tryb {mode}: brak pól {', '.join(miss)}")

    years = d["years"]
    if not _is_num(years) or int(years) != years or not 1 <= years <= 100:
        raise InputError(f"years musi być liczbą całkowitą 1–100: {years!r}")
    years = int(years)
    p = {"mode": mode, "years": years,
         "discount_rate": _number("discount_rate", d["discount_rate"], -1, lo_open=True),
         "capex": _amount("capex", d["capex"]),
         "currency": d.get("currency", "")}
    if not isinstance(p["currency"], str):
        raise InputError("currency musi być tekstem")
    for k in ("subsidies", "residual_value"):
        p[k] = _number(k, d.get(k, 0), 0)
    other_mode = SESS_KEYS if mode == "utilisation" else ("utilisation",)
    for k in YEARLY:
        if k in other_mode:
            continue
        if k == "opex_per_year" and isinstance(d[k], dict):
            if not d[k]:
                raise InputError("opex_per_year: pusty obiekt")
            items = [_yearly(f"opex_per_year.{name}", v, years) for name, v in d[k].items()]
            p[k] = [sum(col) for col in zip(*items)]
        elif k in d:
            p[k] = _yearly(k, d[k], years, 1 if k in SHARES else None)
        else:
            p[k] = [0.0] * years
    if mode == "utilisation":
        p["points"] = _number("points", d["points"], 0)
        p["avg_power_kw"] = _number("avg_power_kw", d["avg_power_kw"], 0)
        p["hours_per_year"] = _number("hours_per_year", d.get("hours_per_year", HOURS_PER_YEAR), 0)
    p["tax_rate"] = _number("tax_rate", d.get("tax_rate", 0), 0, 1)
    if p["tax_rate"] > 0:
        if "depreciation_years" not in d:
            raise InputError("tax_rate > 0 wymaga depreciation_years (okres amortyzacji podajesz sam)")
        dy = d["depreciation_years"]
        if not _is_num(dy) or int(dy) != dy or dy < 1:
            raise InputError(f"depreciation_years musi być liczbą całkowitą ≥ 1: {dy!r}")
        p["depreciation_years"] = int(dy)
        p["depreciable_base"] = _number("depreciable_base", d.get("depreciable_base", max(0.0, p["capex"] - p["subsidies"])), 0)
    elif "depreciation_years" in d or "depreciable_base" in d:
        raise InputError("depreciation_years / depreciable_base mają sens tylko z tax_rate > 0")
    p["not_given"] = [k for k in OPTIONAL_ZERO if k not in d and not (k == "session_fee" and mode == "utilisation")]
    return p


def cash_flows(p: dict) -> list[dict]:
    """Rows for year 0..N (formulas in the module docstring)."""
    n = p["years"]
    rows = [{"year": 0, "capex": p["capex"], "subsidies": p["subsidies"], "cash_flow": -(p["capex"] - p["subsidies"])}]
    for i in range(n):
        if p["mode"] == "utilisation":
            sessions = None
            kwh = p["points"] * p["avg_power_kw"] * p["hours_per_year"] * p["utilisation"][i]
            revenue = kwh * p["selling_price_per_kwh"][i]
        else:
            sessions = p["sessions_per_year"][i]
            kwh = sessions * p["kwh_per_session"][i]
            revenue = kwh * p["selling_price_per_kwh"][i] + sessions * p["session_fee"][i]
        r = {"year": i + 1, "kwh": kwh, "charging_revenue": revenue,
             "other_revenue": p["other_revenue_per_year"][i],
             "energy_cost": kwh * p["energy_price_per_kwh"][i], "grid_fee_variable": kwh * p["grid_fee_per_kwh"][i],
             "payment_fees": revenue * p["payment_fee_share"][i], "fixed_grid_fee": p["fixed_grid_fee_per_year"][i],
             "opex": p["opex_per_year"][i]}
        if sessions is not None:
            r["sessions"] = sessions
        else:
            r["utilisation"] = p["utilisation"][i]
        r["ebitda"] = (revenue + r["other_revenue"] - r["energy_cost"] - r["grid_fee_variable"] - r["payment_fees"]
                       - r["fixed_grid_fee"] - r["opex"])
        dep = 0.0
        if p["tax_rate"] > 0 and i < p["depreciation_years"]:
            dep = p["depreciable_base"] / p["depreciation_years"]
        r["depreciation"] = dep
        r["tax"] = p["tax_rate"] * max(0.0, r["ebitda"] - dep)
        r["residual_value"] = p["residual_value"] if i == n - 1 else 0.0
        r["cash_flow"] = r["ebitda"] - r["tax"] + r["residual_value"]
        rows.append(r)
    return rows


def npv(rate: float, cfs: list[float]) -> float:
    return sum(cf / (1 + rate) ** t for t, cf in enumerate(cfs))


def _bisect(f, lo: float, hi: float, flo: float) -> float:
    for _ in range(BISECT_MAX):
        mid = (lo + hi) / 2
        fm = f(mid)
        if fm == 0:
            return mid
        if (fm > 0) == (flo > 0):
            lo, flo = mid, fm
        else:
            hi = mid
        if hi - lo < IRR_TOL * max(1.0, abs(hi)):
            break
    return (lo + hi) / 2


def irr_roots(cfs: list[float]) -> list[float]:
    """All IRR roots in [IRR_LO, IRR_HI] (grid scan + bisection; see docstring)."""
    grid = [IRR_LO + 0.01 * i for i in range(int(round((1 - IRR_LO) / 0.01)) + 1)]
    grid += [1 + 0.05 * i for i in range(1, int(round((IRR_HI - 1) / 0.05)) + 1)]
    f = lambda r: npv(r, cfs)  # noqa: E731
    roots, prev_r, prev_f = [], grid[0], f(grid[0])
    if prev_f == 0:
        roots.append(prev_r)
    for r in grid[1:]:
        fr = f(r)
        if fr == 0:
            roots.append(r)
        elif prev_f != 0 and (fr > 0) != (prev_f > 0):
            roots.append(_bisect(f, prev_r, r, prev_f))
        prev_r, prev_f = r, fr
    return roots


def payback(cfs: list[float], rate: float | None = None) -> float | None:
    vals = cfs if rate is None else [cf / (1 + rate) ** t for t, cf in enumerate(cfs)]
    cum = vals[0]
    if cum >= 0:
        return 0.0
    for t in range(1, len(vals)):
        if cum + vals[t] >= 0:
            return (t - 1) + (-cum) / vals[t]
        cum += vals[t]
    return None


def _scale(p: dict, key: str, k: float) -> dict:
    q = copy.deepcopy(p)
    q[key] = [x * k for x in q[key]] if isinstance(q[key], list) else q[key] * k
    return q


def metrics(p: dict) -> dict:
    rows = cash_flows(p)
    cfs = [r["cash_flow"] for r in rows]
    roots = irr_roots(cfs)
    return {"rows": rows, "cfs": cfs, "npv": npv(p["discount_rate"], cfs),
            "irr": roots[0] if len(roots) == 1 else None, "irr_roots": roots,
            "payback": payback(cfs), "dpayback": payback(cfs, p["discount_rate"])}


def breakeven_factor(p: dict, key: str) -> float | None:
    """k >= 0 with NPV(p with key x k) = 0; None when no k up to 1e9 gives NPV >= 0."""
    f = lambda k: npv(p["discount_rate"], [r["cash_flow"] for r in cash_flows(_scale(p, key, k))])  # noqa: E731
    f0 = f(0.0)
    if f0 >= 0:
        return 0.0
    hi = 1.0
    while f(hi) < 0:
        hi *= 2
        if hi > 1e9:
            return None
    return _bisect(f, 0.0, hi, f0)


def ebitda_breakeven(p: dict, key: str) -> list[float | None]:
    e0 = [r["ebitda"] for r in cash_flows(_scale(p, key, 0.0))[1:]]
    e1 = [r["ebitda"] for r in cash_flows(p)[1:]]
    return [(-a / (b - a)) if b - a > 0 and -a >= 0 else (0.0 if a >= 0 else None) for a, b in zip(e0, e1)]


def _domain_note(p: dict) -> str | None:
    for k in SHARES:
        if isinstance(p.get(k), list) and any(x > 1 for x in p[k]):
            return f"{k} > 1"
    return None


def compute(d: dict, sens_params: list[str] | None = None, steps: list[float] | None = None) -> dict:
    p = normalize(d)
    m = metrics(p)
    warnings = []
    if p["subsidies"] > p["capex"]:
        warnings.append({"code": "subsidies-exceed-capex", "msg": "dotacje większe niż CAPEX — sprawdź dane"})
    if len(m["irr_roots"]) > 1:
        warnings.append({"code": "irr-multiple", "msg": "przepływy zmieniają znak więcej niż raz: kilka IRR, "
                         "patrz irr_candidates; decyduj według NPV"})
    elif not m["irr_roots"]:
        warnings.append({"code": "irr-undefined", "msg": f"NPV nie zmienia znaku dla stopy w [{IRR_LO}, {IRR_HI}]: "
                         "IRR nieokreślone w tym przedziale"})
    if m["payback"] is None:
        warnings.append({"code": "no-payback", "msg": "brak zwrotu w horyzoncie"})

    vkey = "utilisation" if p["mode"] == "utilisation" else "sessions_per_year"
    kv, kp = breakeven_factor(p, vkey), breakeven_factor(p, "selling_price_per_kwh")
    y1 = m["rows"][1]
    be = {"volume_parameter": vkey,
          "volume_factor": kv, "volume_year1": None if kv is None else kv * p[vkey][0],
          "kwh_year1": None if kv is None else kv * y1["kwh"],
          "price_factor": kp, "selling_price_per_kwh_year1": None if kp is None else kp * p["selling_price_per_kwh"][0],
          "ebitda_zero_volume_by_year": [None if k is None else k * v for k, v in
                                         zip(ebitda_breakeven(p, vkey), p[vkey])],
          "ebitda_zero_price_by_year": [None if k is None else k * v for k, v in
                                        zip(ebitda_breakeven(p, "selling_price_per_kwh"), p["selling_price_per_kwh"])]}
    if kv is None:
        warnings.append({"code": "no-volume-breakeven", "msg": "żaden wolumen nie daje NPV ≥ 0 (marża na kWh ≤ 0?)"})
    elif vkey == "utilisation" and be["volume_year1"] is not None and be["volume_year1"] > 1:
        warnings.append({"code": "breakeven-utilisation-above-1", "msg": "próg wykorzystania dla NPV = 0 powyżej "
                         "100 % — przy tych cenach i kosztach projekt nie osiąga NPV = 0"})
    if kp is None:
        warnings.append({"code": "no-price-breakeven", "msg": "żadna cena sprzedaży nie daje NPV ≥ 0"})

    sens_cfg = d.get("sensitivity", {})
    if not isinstance(sens_cfg, dict):
        raise InputError("sensitivity musi być obiektem {parameters, steps_pct}")
    params = sens_params if sens_params is not None else sens_cfg.get("parameters", [])
    stp = steps if steps is not None else sens_cfg.get("steps_pct", [])
    if not isinstance(params, list) or not all(isinstance(x, str) for x in params):
        raise InputError("sensitivity.parameters musi być listą nazw pól")
    if not isinstance(stp, list) or not all(_is_num(x) and x > -100 for x in stp):
        raise InputError("sensitivity.steps_pct musi być listą liczb > -100 (procent)")
    if params and not stp:
        raise InputError("wrażliwość: podaj kroki w procentach (--steps albo sensitivity.steps_pct)")
    sens = []
    for name in params:
        key = vkey if name == "volume" else name
        if key not in SENS_ALLOWED:
            raise InputError(f"wrażliwość: nieobsługiwany parametr {name!r} (dozwolone: volume, "
                             f"{', '.join(SENS_ALLOWED)})")
        if key not in p:
            raise InputError(f"wrażliwość: parametru {key!r} nie ma w tym trybie wolumenu")
        for s in stp:
            q = _scale(p, key, 1 + float(s) / 100)
            note = _domain_note(q)
            cell = {"parameter": key, "step_pct": float(s)}
            if note:
                cell.update(npv=None, irr=None, payback_years=None, note=f"poza dziedziną: {note}")
            else:
                mq = metrics(q)
                cell.update(npv=mq["npv"], irr=mq["irr"], payback_years=mq["payback"])
            sens.append(cell)

    return {"currency": p["currency"], "mode": p["mode"], "discount_rate": p["discount_rate"],
            "net_capex": p["capex"] - p["subsidies"], "npv": m["npv"], "irr": m["irr"],
            "irr_candidates": m["irr_roots"] if len(m["irr_roots"]) > 1 else [],
            "payback_years": m["payback"], "discounted_payback_years": m["dpayback"],
            "breakeven": be, "years": m["rows"], "sensitivity": sens,
            "inputs_not_given_counted_as_zero": p["not_given"], "warnings": warnings,
            "method": "arytmetyka finansowa narzędzia (wzory w docstringu); brak danych rynkowych — "
                      "wszystkie liczby pochodzą z wejścia; to nie jest porada inwestycyjna"}


def _round(o, nd=6):
    if isinstance(o, float):
        return round(o, nd)
    if isinstance(o, list):
        return [_round(x, nd) for x in o]
    if isinstance(o, dict):
        return {k: _round(v, nd) for k, v in o.items()}
    return o


def _f(v, fmt=".2f", none="—"):
    return none if v is None else format(v, fmt)


def describe(r: dict) -> str:
    cur = f" {r['currency']}" if r["currency"] else ""
    be = r["breakeven"]
    out = [f"CAPEX netto {r['net_capex']:.2f}{cur} · stopa {r['discount_rate'] * 100:.2f} % · NPV {r['npv']:.2f}{cur}"
           f" · IRR {_f(None if r['irr'] is None else r['irr'] * 100)} %",
           f"  zwrot prosty {_f(r['payback_years'], '.3f', 'brak w horyzoncie')} lat · zwrot zdyskontowany "
           f"{_f(r['discounted_payback_years'], '.3f', 'brak w horyzoncie')} lat",
           f"  próg NPV = 0: {be['volume_parameter']} rok 1 = {_f(be['volume_year1'], '.6g')} "
           f"(×{_f(be['volume_factor'], '.4f')}, {_f(be['kwh_year1'], '.0f')} kWh) · cena rok 1 = "
           f"{_f(be['selling_price_per_kwh_year1'], '.4f')}{cur}/kWh (×{_f(be['price_factor'], '.4f')})"]
    hdr = (f"  {'rok':>3} {'kWh':>11} {'przychód':>12} {'energia+sieć':>12} {'prowizje':>10} {'stałe+OPEX':>11}"
           f" {'EBITDA':>11} {'podatek':>9} {'CF':>11}")
    out.append(hdr)
    out.append(f"  {0:>3} {'':>11} {'':>12} {'':>12} {'':>10} {'':>11} {'':>11} {'':>9} {r['years'][0]['cash_flow']:>11.2f}")
    for y in r["years"][1:]:
        out.append(f"  {y['year']:>3} {y['kwh']:>11.0f} {y['charging_revenue'] + y['other_revenue']:>12.2f} "
                   f"{y['energy_cost'] + y['grid_fee_variable']:>12.2f} {y['payment_fees']:>10.2f} "
                   f"{y['fixed_grid_fee'] + y['opex']:>11.2f} {y['ebitda']:>11.2f} {y['tax']:>9.2f} {y['cash_flow']:>11.2f}")
    if r["sensitivity"]:
        out.append("  wrażliwość (parametr, krok %, NPV, IRR %, zwrot lat):")
        for c in r["sensitivity"]:
            out.append(f"    {c['parameter']:<24} {c['step_pct']:+7.1f} {_f(c['npv']):>13} "
                       f"{_f(None if c['irr'] is None else c['irr'] * 100):>8} {_f(c['payback_years'], '.3f'):>8}"
                       + (f"  ({c['note']})" if c.get("note") else ""))
    if r["inputs_not_given_counted_as_zero"]:
        out.append("  nie podano (liczone jako 0): " + ", ".join(r["inputs_not_given_counted_as_zero"]))
    for w in r["warnings"]:
        out.append(f"  ⚠ [{w['code']}] {w['msg']}")
    out.append("  Metoda: arytmetyka finansowa; wszystkie liczby z wejścia, bez danych rynkowych. Nie jest to porada "
               "inwestycyjna.")
    return "\n".join(out)


def _csv(s: str, conv):
    return [conv(x.strip()) for x in s.split(",") if x.strip()]


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Ekonomika stacji ładowania — kalkulator bez danych rynkowych "
                                             "(NPV, IRR, zwrot, progi, wrażliwość).")
    ap.add_argument("scenario", nargs="?", help="plik JSON ze scenariuszem")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=JSON", help="nadpisz lub dodaj pole")
    ap.add_argument("--sensitivity", help="parametry wrażliwości po przecinku (np. volume,selling_price_per_kwh)")
    ap.add_argument("--steps", help="kroki wrażliwości w %% po przecinku, z '=' (np. --steps=-20,-10,10,20)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        d = {}
        if args.scenario:
            try:
                d = json.loads(Path(args.scenario).read_text(encoding="utf-8"))
            except OSError as e:
                raise InputError(f"nie można odczytać {args.scenario}: {e}") from e
            except json.JSONDecodeError as e:
                raise InputError(f"błędny JSON w {args.scenario}: {e}") from e
            if not isinstance(d, dict):
                raise InputError("wejście musi być obiektem JSON")
        elif not args.set:
            raise InputError("podaj plik scenariusza albo pola przez --set KEY=JSON")
        for item in args.set:
            key, sep, val = item.partition("=")
            if not sep or not key.strip():
                raise InputError(f"--set wymaga postaci KEY=JSON: {item!r}")
            try:
                d[key.strip()] = json.loads(val)
            except json.JSONDecodeError as e:
                raise InputError(f"--set {key}: wartość nie jest JSON-em: {val!r}") from e
        try:
            sp = _csv(args.sensitivity, str) if args.sensitivity is not None else None
            st = _csv(args.steps, float) if args.steps is not None else None
        except ValueError as e:
            raise InputError(f"--steps: {e}") from e
        if sp is not None and st is None:
            st = d.get("sensitivity", {}).get("steps_pct") if isinstance(d.get("sensitivity"), dict) else None
        r = compute(d, sp, st)
    except InputError as e:
        print(f"✗ {e}", file=sys.stderr)
        return 2
    r = _round(r)
    print(json.dumps(r, ensure_ascii=False, indent=1) if args.json else describe(r))
    return 0


if __name__ == "__main__":
    import sys as _sys
    for _stream in (_sys.stdin, _sys.stdout, _sys.stderr):   # Windows: konsola/rura bywa w cp125x, a narzędzia mówią UTF-8
        if _stream is not None and hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main(sys.argv[1:]))
