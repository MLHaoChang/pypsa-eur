# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Reference values for the economic engines, worked out without them (engine check E5,
`.scratch/engine-check-2026-12-22/e5-economics.md`). SAM parity is in `test_finance_engine.py`."""
from __future__ import annotations

import calendar
import dataclasses
from datetime import date
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from models.commercial import Tariff
from models.finance import FinanceInputs
from services.commercial.tariff_engine import rate
from services.finance.case import AssetFinance, AssetPart, FinanceCase, LpBasis, Template, TemplateLine
from services.finance.engine import run_case
from services.finance.packs.base import load_pack
from services.finance.report import _party_npv


def _german_case(**over) -> FinanceCase:
    fin = FinanceInputs(
        financial_close=date(2029, 1, 1), acquisition_date=date(2030, 1, 1), analysis_years=5,
        contingency_share=0.0, capex_phasing=[1.0],
        escalation={c: 0.02 for c in ("opex", "tariff", "export", "capex")},
        degradation_by_asset={"plant": 0.0}, depreciation_class_by_asset={"plant": "slm_5"},
        tax_pack_id="eu_de", hebesatz_pct=400.0, tax_losses="offset_other_income",
        financing_fee_tax="not_deducted", wacc_nominal=0.07, cost_of_equity=0.07, inflation=0.02,
        replacement_rule="part_lifetimes", terminal_value={"method": "remaining_life_annuity"})
    case = FinanceCase(
        inputs=fin, owner="owner", base_year=2030, cod=date(2030, 1, 1),
        templates=(Template(2030, (
            TemplateLine("sale", "energy_export", 3_000_000.0, "export", counterparty="buyer"),
            TemplateLine("staff", "fom", -500_000.0, "opex", counterparty="operator"))),),
        assets=(AssetFinance("plant", "Generator", 1e7, 10.0, "solar",
                             (AssetPart("plant", 1e7, 10.0, None),)),),
        lp_basis=LpBasis(discount_rate=0.07))
    return dataclasses.replace(case, **over)


def test_a_german_project_year_by_year():
    """10 m EUR paid in 2029, five years of 2.5 m EUR from 2030 growing 2 %, written off over
    five years, sold with five of ten years left at 10 m x a(5)/a(10) = 5 837 758.72 (7 %).
    Trade tax 3.5 % x 400 %; corporate tax 12, 11, 10 % (2030-2032) x 1.055 (KStG s. 23)."""
    r = run_case(_german_case(), load_pack("eu_de", as_of=date(2029, 1, 1)))
    assert r.sections["tax"] == "ok"
    assert r.op.terminal[-1] == pytest.approx(5_837_758.72, abs=0.01)
    assert r.cash["project_post_tax"] == pytest.approx(
        [-1e7, 2_366_700.00, 2_409_172.50, 2_453_454.50, 2_492_703.59, 6_937_326.61], abs=0.01)
    assert r.metrics["project_post_tax_npv"] == pytest.approx(3_166_773.05, abs=0.01)
    assert r.metrics["project_post_tax_irr"] == pytest.approx(0.162963281, abs=1e-9)


def test_a_partys_npv_is_its_side_of_the_owners_cash():
    """The buyer pays 3 m EUR growing 2 %, the operator receives 0.5 m: five payments from year 1
    at 7 % are worth amount x (1 - (1.02 / 1.07)^5) / 0.05."""
    case = _german_case(party_scope=(("buyer", None), ("operator", None)))
    got = {p["participant"]: p["npv"] for p in _party_npv(
        run_case(case, load_pack("eu_de", as_of=date(2029, 1, 1))), case)}
    factor = (1 - (1.02 / 1.07) ** 5) / 0.05
    assert got == {"buyer": pytest.approx(-3e6 * factor), "operator": pytest.approx(5e5 * factor)}


BERLIN = ZoneInfo("Europe/Berlin")


def _band(name, value, **window):
    return {"name": name, "rate": value, **window}


TARIFF = Tariff.model_validate({
    "id": "t", "name": "t", "jurisdiction": "DE", "valid_from": "2024-01-01", "items": [
        {"id": "energy", "kind": "energy", "unit": "per_kwh", "measured_on": "import",
         "settlement": "15min", "periods": [
             _band("peak", 0.31, weekdays=[0, 1, 2, 3, 4], start_hour=8, end_hour=20),
             _band("night", 0.12, start_hour=0, end_hour=6), _band("rest", 0.19)]},
        {"id": "tiers", "kind": "energy", "unit": "per_kwh", "measured_on": "import",
         "settlement": "15min", "periods": [_band("all", 0.0)], "tiers": [
             {"threshold": 0, "rate": 0.05}, {"threshold": 300_000, "rate": 0.03}]},
        {"id": "demand", "kind": "demand", "unit": "per_kw_month", "measured_on": "import",
         "settlement": "h", "periods": [_band("all", 9.5)],
         "ratchet": {"share": 0.8, "lookback_months": 1}},
        {"id": "fixed", "kind": "fixed", "unit": "per_month", "measured_on": "import",
         "periods": [_band("all", 350.0)]}]})


@pytest.mark.parametrize("year", [2028, 2030])
def test_a_years_bill_against_a_meter_readers_loop(year):
    """Every quarter hour of a German year (leap and ordinary, both clock changes) added up by
    hand rules: price by local clock, monthly volume steps, highest hour of the month but at
    least 80 % of the month before."""
    ts = pd.date_range(f"{year}-01-01", f"{year + 1}-01-01", freq="15min", tz=BERLIN, inclusive="left")
    imp = np.clip(1.2 + 0.8 * np.sin(np.arange(len(ts)) / 96 * 2 * np.pi)
                  + np.random.default_rng(year).normal(0, 0.7, len(ts)), 0, None)
    energy = tiers = 0.0
    month_kwh: dict[int, float] = {}
    hours: dict[tuple, list[float]] = {}
    for t, mw in zip(ts, imp):
        kwh = mw * 250.0
        price = 0.31 if t.weekday() < 5 and 8 <= t.hour < 20 else 0.12 if t.hour < 6 else 0.19
        energy += kwh * price
        used = month_kwh.get(t.month, 0.0)
        cheap = max(0.0, used + kwh - max(used, 300_000.0))
        tiers += 0.05 * (kwh - cheap) + 0.03 * cheap
        month_kwh[t.month] = used + kwh
        hours.setdefault((t.month, t.timestamp() // 3600), []).append(mw * 1000)
    peak = {m: max(np.mean(v) for (mm, _), v in hours.items() if mm == m) for m in month_kwh}
    peak[0] = 5200.0                                             # last December, from the meter
    demand = sum(9.5 * max(peak[m], 0.8 * peak[m - 1]) for m in range(1, 13))
    assert len(ts) == (366 if calendar.isleap(year) else 365) * 96

    bill = rate(pd.DataFrame({"import_mw": imp, "export_mw": 0.0}, index=ts), TARIFF, step_hours=0.25,
                timezone="Europe/Berlin", meter_history={f"{year - 1}-12": 5200.0}).per_item
    assert bill["energy"] == pytest.approx(energy, rel=1e-9)
    assert bill["tiers"] == pytest.approx(tiers, rel=1e-9)
    assert bill["demand"] == pytest.approx(demand, rel=1e-9)
    assert bill["fixed"] == pytest.approx(12 * 350.0)
