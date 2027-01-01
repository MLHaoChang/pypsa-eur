# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
LG-15: an independent mass/energy and capacity-year check of the shipped `eh_ammonia_staged` template.

Read only: nothing here changes a template, a pack or a pin, and nothing is written to disk. The expected
numbers are literals worked out by hand from the three source figures below; they are never read from
`eh_ammonia`'s constants (GK B P1). The figures are upstream PyPSA-Eur config / technology-data (DECHEMA) values with
no clearance row (LG-15 research map): this test checks the model's arithmetic, not the source.

    NH3 energy content 5.166 MWh_LHV/t; H2 5.93 MWh_H2/t; electricity 0.2473 MWh_el/MWh_NH3

Hand arithmetic (t/d / 24 h = t/h; times MWh/t = MW):
    NH3  MW_NH3 = tpd * 5.166 / 24        50 t/d -> 10.7625   100 -> 21.525   150 -> 32.2875
    el   MW_el  = MW_NH3 * 0.2473         160 t/d -> 160*5.166/24 = 34.44 MW_NH3 -> 8.517012 MW_el
    H2   MW_H2  = tpd * 5.93 / 24         160 t/d -> 39.53333...
    capacity-year: 160 t/d * 365 d = 58,400 t/y; delivery 2035: 150 * 365 = 54,750 t/y = 282,838.5 MWh_NH3/y
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import sys

import numpy as np
import pandas as pd
import pytest

BACKEND = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "project_templates"))
import eh_templates as T  # noqa: E402

TID = "eh_ammonia_staged"
RTOL = 1e-9

# Independent oracle: tonnes/day -> MW_NH3, by hand.
EXPECT_DELIVERY_MW = {2027: 10.7625, 2030: 21.525, 2035: 32.2875}
EXPECT_HB_MW_EL = 8.517012  # 160 t/d, electricity side (bus0)
EXPECT_HB_MW_H2 = 39.533333333333333  # 160 t/d * 5.93 / 24
EXPECT_HB_EFFICIENCY = 4.043671653861707  # 1 / 0.2473
EXPECT_HB_EFFICIENCY2 = -4.6416904582655665  # -(5.93 / 5.166) / 0.2473
EXPECT_KWH_PER_T = 1277.5518  # 5.166 * 0.2473 * 1000
HB_CAPACITY_T_PER_YEAR = 58_400.0  # 160 * 365
DELIVERY_T_PER_YEAR = {2027: 18_250.0, 2030: 36_500.0, 2035: 54_750.0}

HB_FIELDS = (
    "bus0",
    "bus1",
    "bus2",
    "carrier",
    "p_nom",
    "p_nom_extendable",
    "efficiency",
    "efficiency2",
    "committable",
    "p_min_pu",
    "min_up_time",
    "min_down_time",
    "ramp_limit_up",
    "ramp_limit_down",
    "start_up_cost",
    "shut_down_cost",
    "eh_process",
    "criticality_tier",
    "throughput_unit",
    "specific_energy_kwh_per_t",
)

# Pinned build output, taken from master cf5e8a0b before this change (GK B P3).
PIN_BUILD_SHA256 = "0c6b98ae42fac96a14d808e93c7630a2f8fc4ca01d75b7afd05461fa678f0625"
#: The ledger without the three rows REAL-RATE-1 reworded (the rate, and two measurements at it):
#: the same hash on master 5e64adbe and after it.
REAL_RATE_ROWS = (
    "discount rate",
    "unit commitment in planning",
    "wind and PV (existing fleet)",
)
#: The existing NH3 tank came later: one row more, the others as they were.
LATER_ROWS = ("existing NH3 tank",)
#: Library review M7 marked the grey NH3 price "assumed" and reworded its note. With that row put back as
#: master had it the ledger hashed to 7a56d976…0fe66 (measured 2026-12-31); the pin is the ledger without it.
RELABELLED_ROWS = ("grey NH3 buy-in (__buy_nh3)",)
PIN_LEDGER_SHA256 = "e9ec49b770d3b78b6b7cab564e9c76130e96981c880776a5c57f2ea95b40c98c"


@pytest.fixture(scope="module")
def net():
    return T.BUILDERS[TID]()


def _close(actual, expected):
    return bool(np.isclose(actual, expected, rtol=RTOL, atol=0.0))


def _agrees(n) -> bool:
    """Every figure of the oracle against a built network (used by the mutant checks too)."""
    hb = n.links.loc["haber_bosch"]
    load = n.loads_t.p_set["nh3_delivery"].groupby(level=0).mean()
    return all(
        (
            _close(hb["p_nom"], EXPECT_HB_MW_EL),
            _close(hb["efficiency"], EXPECT_HB_EFFICIENCY),
            _close(hb["efficiency2"], EXPECT_HB_EFFICIENCY2),
            _close(hb["specific_energy_kwh_per_t"], EXPECT_KWH_PER_T),
            _close(n.buses.at["nh3", "mwh_per_t"], 5.166),
            *(_close(load[y], mw) for y, mw in EXPECT_DELIVERY_MW.items()),
        )
    )


def test_lg15_01_tonnes_per_day_balance_from_literals(net):
    """LG-15-01: 160 t/d from electricity and H2 closes to MW, with the units named."""
    hb = net.links.loc["haber_bosch"]
    load = net.loads_t.p_set["nh3_delivery"].groupby(level=0).mean()
    for y, mw in EXPECT_DELIVERY_MW.items():
        assert load[y] == pytest.approx(mw, rel=RTOL)
    # Full-load NH3 out (bus1) and H2 in (bus2) at the electricity the loop is sized on.
    assert hb["p_nom"] * hb["efficiency"] == pytest.approx(
        34.44, rel=RTOL
    )  # 160 t/d in MW_NH3
    assert -hb["p_nom"] * hb["efficiency2"] == pytest.approx(EXPECT_HB_MW_H2, rel=RTOL)
    assert hb["p_nom"] == pytest.approx(EXPECT_HB_MW_EL, rel=RTOL)
    assert hb["throughput_unit"] == "t/d"
    assert hb["specific_energy_kwh_per_t"] == pytest.approx(EXPECT_KWH_PER_T, rel=RTOL)
    assert net.buses.at["nh3", "mwh_per_t"] == 5.166


@pytest.mark.parametrize(
    "attr,factor",
    [
        ("MWH_PER_T", 1.01),
        ("H2_MWH_PER_T", 1.01),
        ("EL_MWH_PER_MWH", 1.01),
        ("HB_TPD", 1.01),
    ],
)
def test_lg15_01_each_figure_has_a_killing_mutant(monkeypatch, attr, factor):
    """A hand mutant per figure (+1 %) makes the oracle disagree, so the check is not vacuous."""
    live = T.BUILDERS[
        TID
    ].__globals__  # eh_templates loads its own copy of eh_ammonia, outside sys.modules
    monkeypatch.setitem(live, attr, live[attr] * factor)
    assert _agrees(T.BUILDERS[TID]()) is False


def test_lg15_03_capacity_year_and_period_units(net):
    """LG-15-03: per period, annual tonnes follow the stated t/d once; no period is counted twice."""
    w = net.snapshot_weightings.objective
    assert w.sum() == pytest.approx(
        3 * 8760.0, rel=RTOL
    )  # three periods, one year of hours each
    load = net.loads_t.p_set["nh3_delivery"]
    for y, tpy in DELIVERY_T_PER_YEAR.items():
        energy_mwh = float(
            (load.loc[y] * w.loc[y]).sum()
        )  # MWh_NH3 per year at the period's weights
        assert energy_mwh / 5.166 == pytest.approx(tpy, rel=RTOL)
        assert float(w.loc[y].sum()) == pytest.approx(8760.0, rel=RTOL)
    assert (
        max(DELIVERY_T_PER_YEAR.values()) < HB_CAPACITY_T_PER_YEAR
    )  # 2035 stays inside 160 t/d * 365
    # a period appears once: no "total" row in the index
    assert sorted(set(load.index.get_level_values(0))) == [2027, 2030, 2035]


def test_lg15_02_control_limits_are_labelled_synthetic_in_shipped_output():
    """LG-15-02: min load, min up/down and ramp ship as `synthetic`; only the energy fields are `sourced`."""
    ledger = {r["item"]: r for r in T.TEMPLATE_META[TID]["ledger"]}
    for item in (
        "Haber-Bosch minimum load",
        "Haber-Bosch min up / min down",
        "Haber-Bosch ramp",
    ):
        assert ledger[item]["source"] == "synthetic", item
    for item in ("NH3 energy content", "H2 per t NH3", "Haber-Bosch electricity (D3)"):
        assert ledger[item]["source"] == "sourced", item
    # nothing in the ledger claims a source for a restart cost
    assert not [
        r
        for r in ledger.values()
        if "start-up cost" in r["item"].lower() and r["source"] == "sourced"
    ]


def test_lg15_p3_template_output_is_byte_identical_to_master(net):
    """GK B P3: the built network and ledger equal master's, as pinned literals."""
    hb = net.links.loc["haber_bosch"]
    payload = {
        # an explicit field list: the pypsa version in CI adds link columns the template does not set
        "hb": {
            k: (
                None
                if pd.isna(hb[k])
                else hb[k].item()
                if hasattr(hb[k], "item")
                else hb[k]
            )
            for k in HB_FIELDS
        },
        "loads": {
            c: [round(float(x), 9) for x in net.loads_t.p_set[c].to_numpy()]
            for c in sorted(net.loads_t.p_set)
        },
        "buses": sorted(net.buses.index),
        "links": sorted(net.links.index),
    }
    blob = json.dumps(payload, sort_keys=True, default=str).encode()
    assert hashlib.sha256(blob).hexdigest() == PIN_BUILD_SHA256
    rows = T.TEMPLATE_META[TID]["ledger"]
    left_out = REAL_RATE_ROWS + LATER_ROWS + RELABELLED_ROWS
    kept = [r for r in rows if r["item"] not in left_out]
    assert len(kept) == len(rows) - len(left_out)
    ledger = json.dumps(kept, sort_keys=True).encode()
    assert hashlib.sha256(ledger).hexdigest() == PIN_LEDGER_SHA256
