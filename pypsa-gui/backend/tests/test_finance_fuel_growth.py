# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The fuel in a generator's running cost grows at the fuel rate (E5-03, FUEL-RATE-1)."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pypsa
import pytest
from models.finance import FinanceInputs
from services.finance.investment_case_runner import case_rules
from services.results.fuel_growth import burns_fuel, fuel_fractions, unused_shares
from tests.test_finance_case_adapter import (
    COD,
    F6_VF,
    _case,
    _f6_com,
    _f6_network,
    _fin,
    _layer,
    _lines,
    _solve,
)

OPEX, FUEL = "asset:opex:Generator:genset", "asset:fuel:Generator:genset"
RATES = {c: 0.02 for c in ("opex", "fuel", "tariff", "ppa", "export", "capex")}


# ── which part is fuel ───────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "carrier",
    "gas CCGT OCGT biogas oil diesel HVO coal lignite biomass nuclear uranium hydrogen H2 "
    "ammonia methanol chp gas_chp".split()
    + ["gas chp", "solid biomass", "natural gas", "H2 fuel cell"],
)
def test_a_carrier_that_burns_fuel(carrier):
    assert burns_fuel(carrier) is True


def test_a_carrier_without_fuel_and_an_unknown_one():
    assert [burns_fuel(c) for c in ("solar", "onwind", "offwind-ac", "grid")] == [
        False
    ] * 4
    assert [burns_fuel(c) for c in ("", "my plant", None)] == [None] * 3


def _net_of(**gen):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=3, freq="h"))
    n.snapshot_weightings.loc[:, "objective"] = [1.0, 2.0, 3.0]
    n.add("Bus", "b")
    n.add(
        "Generator",
        "g",
        **{
            "bus": "b",
            "carrier": "diesel",
            "p_nom": 10.0,
            "marginal_cost": 50.0,
            **gen,
        },
    )
    n.generators_t.p["g"] = [10.0, 0.0, 5.0]
    return n


def _parts(n, opex, mask=(True, True, True), **shares):
    flags: list[str] = []
    asset = SimpleNamespace(component="Generator", name="g", opex={None: opex})
    fin = SimpleNamespace(fuel_share_by_asset=shares)
    return fuel_fractions(n, [asset], fin, None, np.array(mask), flags), flags


def test_without_a_curve_all_of_the_cost_per_mwh_is_fuel_and_the_case_says_so():
    # Energy 10 + 3·5 = 25 MWh at 50 = 1,250; the ledger's 1,500 holds 250 of start costs.
    parts, flags = _parts(_net_of(), 1_500.0)
    assert parts == {"g": pytest.approx(1_250.0 / 1_500.0)}
    assert flags == ["fuel_share_assumed:g", "fuel_growth_keeps_dispatch"]


def test_a_typed_share_takes_that_part_only():
    parts, flags = _parts(_net_of(), 1_250.0, g=0.6)
    assert parts == {"g": pytest.approx(0.6)}
    assert flags == ["fuel_growth_keeps_dispatch"]
    assert _parts(_net_of(), 1_250.0, g=0.0) == ({"g": 0.0}, [])


def test_the_period_mask_and_an_hourly_cost_are_followed():
    n = _net_of()
    n.generators_t.marginal_cost["g"] = [50.0, 50.0, 80.0]
    assert _parts(n, 1_200.0, (False, False, True))[0] == {"g": pytest.approx(1.0)}


def test_a_quadratic_cost_is_part_of_the_cost_per_mwh():
    # 1,250 + 2·(1·100 + 3·25) = 1,600.
    parts, _ = _parts(_net_of(marginal_cost_quadratic=2.0), 1_600.0)
    assert parts == {"g": pytest.approx(1.0)}


def test_a_carrier_that_burns_nothing_or_is_unknown_keeps_the_operating_rate():
    assert _parts(_net_of(carrier="solar"), 1_250.0) == ({}, [])
    parts, flags = _parts(_net_of(carrier="my plant"), 1_250.0)
    assert parts == {}
    assert flags == ["fuel_carrier_unknown:g:my plant"]


def test_a_fuel_curve_tells_the_fuel_whatever_the_carrier_and_the_typed_share():
    n = _net_of(carrier="my plant", fuel_curve_slope=2.0, fuel_price=20.0)
    # 25 MWh x 2.0 x 20 = 1,000 of the 1,250.
    parts, flags = _parts(n, 1_250.0, g=0.1)
    assert parts == {"g": pytest.approx(0.8)}
    assert flags == ["fuel_growth_keeps_dispatch"]


def test_a_typed_share_nothing_can_use_is_named():
    def unused(asset_flags=(), name="g", **gen):
        assets = [SimpleNamespace(name="g", flags=list(asset_flags))]
        fin = SimpleNamespace(fuel_share_by_asset={name: 0.5})
        return unused_shares(_net_of(**gen), assets, fin)

    assert unused() == []
    want = ["fuel_share_not_used:g"]
    assert unused(carrier="solar") == unused(carrier="my plant") == want
    assert unused(fuel_curve_slope=2.0, fuel_price=20.0) == want
    assert unused(["fuel_supply_generator"]) == want
    assert unused(name="typo") == ["fuel_share_not_used:typo"]


# ── the case ─────────────────────────────────────────────────────────────────


def _site(owner="site", co2_price=0.0, **gen):
    """The F6 site with a 0.5 MW genset at full load; ``owner`` None: no party is named for it."""
    n = _f6_network()
    n.add(
        "Generator",
        "genset",
        **{
            "bus": "site",
            "carrier": "diesel",
            "p_nom": 0.5,
            "marginal_cost": 40.0,
            "p_min_pu": 1.0,
            "overnight_cost": 1e5,
            "discount_rate": 0.07,
            "lifetime": 25.0,
            **gen,
        },
    )
    n.add("Carrier", "diesel", co2_emissions=0.27)
    owned = [{"asset_id": "genset", "component": "Generator", "owner": owner}]
    owners = F6_VF["asset_owners"] + (owned if owner else [])
    return _solve(n, _f6_com(vf={**F6_VF, "asset_owners": owners}), co2_price=co2_price)


def _finance(owner="site", **over):
    cod = {"pv": COD, **({"genset": COD} if owner == "site" else {})}
    return _fin(
        **{
            "cod_by_asset": cod,
            "degradation_by_asset": {"pv": 0.005, "genset": 0.0},
            **over,
        }
    )


@pytest.mark.live_solve
def test_the_fuel_line_grows_at_the_fuel_rate_and_the_rest_at_the_operating_rate(
    reset_backend,
):
    from services.finance.engine import run_case

    n, cfg = _site()
    cost = 0.5 * 40.0 * 8760  # 175,200 a year
    fast = {**RATES, "fuel": 0.05}
    case = _case(
        n, cfg, _finance(escalation=fast, fuel_share_by_asset={"genset": 0.75})
    )
    lines = _lines(case.templates[0])
    assert lines[FUEL].amount == pytest.approx(-0.75 * cost)
    assert lines[OPEX].amount == pytest.approx(-0.25 * cost)
    assert (lines[FUEL].esc_class, lines[OPEX].esc_class) == ("fuel", "opex")
    assert lines[FUEL].stream == lines[OPEX].stream == "vom"
    got = run_case(case, layers=_layer())
    even = run_case(
        _case(n, cfg, _finance(fuel_share_by_asset={"genset": 0.75})), layers=_layer()
    )
    for k in (1, 2, 10):
        assert got.op_incremental["net"][k] - even.op_incremental["net"][
            k
        ] == pytest.approx(-0.75 * cost * (1.05 ** (k - 1) - 1.02 ** (k - 1)), abs=0.01)


@pytest.mark.live_solve
def test_with_a_fuel_curve_its_fuel_is_the_fuel_and_run_hours_and_starts_are_not(
    reset_backend,
):
    n, cfg = _site(
        fuel_curve_slope=2.0,
        fuel_curve_no_load=0.4,
        fuel_price=20.0,
        om_cost_per_run_hour=3.0,
        start_up_cost=50.0,
        committable=True,
        marginal_cost=0.0,
    )
    case = _case(n, cfg, _finance())
    lines = _lines(case.templates[0])
    # It is off in the four sunny hours, so it runs 20 h and starts once a day. Each hour on:
    # 0.5 MW x 2.0 + 0.4 x 0.5 MW = 1.2 MWh of fuel at 20.
    assert lines[FUEL].amount == pytest.approx(-1.2 * 20.0 * 20 * 365)
    assert lines[OPEX].amount == pytest.approx(-(3.0 * 20 + 50.0) * 365, abs=50.0)
    assert "fuel_share_assumed:genset" not in case.flags


@pytest.mark.live_solve
def test_gas_bought_for_a_boiler_grows_at_the_fuel_rate(reset_backend):
    """The ledger books this supply as running cost, not as a fuel purchase."""
    n = _f6_network()
    n.add("Bus", ["gas", "heat"], carrier=["gas", "heat"])
    n.add(
        "Generator", "gas_supply", bus="gas", carrier="gas", p_nom=9, marginal_cost=20
    )
    n.add("Link", "boiler", bus0="gas", bus1="heat", p_nom=5.0, efficiency=0.9)
    n.add("Load", "heat_load", bus="heat", p_set=0.9)
    n, cfg = _solve(n, _f6_com())
    case = _case(n, cfg, _finance(None))
    lines = _lines(case.templates[0])
    (line,) = [ln for key, ln in lines.items() if key.endswith(":gas_supply")]
    assert (line.stream, line.esc_class) == ("vom", "fuel")


@pytest.mark.live_solve
def test_a_fuel_share_of_0_needs_no_fuel_rate(reset_backend):
    n, cfg = _site()
    fin = _finance(
        escalation={c: r for c, r in RATES.items() if c != "fuel"},
        fuel_share_by_asset={"genset": 0.0},
    )
    lines = _lines(_case(n, cfg, fin).templates[0])
    assert FUEL not in lines
    assert lines[OPEX].amount == pytest.approx(-0.5 * 40.0 * 8760)


@pytest.mark.live_solve
def test_equal_rates_leave_npv_and_lcoe_as_they_were(reset_backend):
    from services.finance.engine import run_case

    n, cfg = _site()
    whole, split = (
        run_case(
            _case(n, cfg, _finance(fuel_share_by_asset={"genset": s})), layers=_layer()
        )
        for s in (0.0, 1.0)
    )
    for k, v in whole.metrics.items():
        if isinstance(v, float):
            assert split.metrics[k] == pytest.approx(v, rel=1e-9), k


@pytest.mark.live_solve
def test_a_missing_fuel_rate_is_not_established(reset_backend):
    from services.finance.engine import run_case

    n, cfg = _site()
    rates = {c: r for c, r in RATES.items() if c != "fuel"}
    got = run_case(_case(n, cfg, _finance(escalation=rates)), layers=_layer())
    assert got.metrics["lcoe_nominal_per_mwh"] is None
    assert f"escalation_missing:fuel:{FUEL}" in str(got)


@pytest.mark.live_solve
def test_another_owners_fuel_is_no_cost_of_this_owner(reset_backend):
    n, cfg = _site(owner="neighbour")
    case = _case(n, cfg, _finance("neighbour"), owner="site")
    assert not {FUEL, OPEX} & set(_lines(case.templates[0]))
    assert "fuel_share_assumed:genset" not in case.flags


@pytest.mark.live_solve
def test_the_fuel_of_a_plant_outside_the_investment_is_in_the_comparison(reset_backend):
    """The site pays a plant that is no asset of the case: its fuel exists without the case."""
    n, cfg = _site(owner=None)
    fin = _finance(None, fuel_share_by_asset={"genset": 0.75})
    case = _case(n, cfg, fin)
    act, cf = _lines(case.templates[0]), _lines(case.counterfactual[0])
    assert act[FUEL].amount == pytest.approx(-0.75 * 0.5 * 40.0 * 8760)
    assert (cf[FUEL], cf[OPEX]) == (act[FUEL], act[OPEX])


@pytest.mark.live_solve
def test_the_co2_price_of_the_solve_is_no_fuel(reset_backend):
    n, cfg = _site(co2_price=100.0)
    lines = _lines(_case(n, cfg, _finance()).templates[0])
    assert lines[FUEL].amount == pytest.approx(-0.5 * 40.0 * 8760)
    assert OPEX not in lines  # all of it is fuel, so there is no rest


# ── inputs and rules ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("share", [-0.1, 1.1, float("nan")])
def test_a_share_outside_0_to_100_percent_is_refused(share):
    with pytest.raises(ValueError, match="fuel share"):
        FinanceInputs(financial_close="2029-01-01", fuel_share_by_asset={"g": share})


def test_the_stored_inputs_hold_a_share_only_when_one_is_typed():
    without = FinanceInputs(financial_close="2029-01-01").model_dump(mode="json")
    assert "fuel_share_by_asset" not in without
    typed = FinanceInputs.model_validate({**without, "fuel_share_by_asset": {"g": 0.6}})
    assert typed.model_dump(mode="json")["fuel_share_by_asset"] == {"g": 0.6}


def test_an_undo_brings_back_the_share_of_a_removed_unit():
    from services.dc_candidates import _put_back

    then = {"finance": {"fuel_share_by_asset": {"ccgt_new": 0.7}}}
    assert _put_back({"finance": {}}, then, ["ccgt_candidate"]) == then
    assert _put_back({"finance": {}}, {"finance": {}}, ["ccgt_candidate"]) == {
        "finance": {}
    }


def test_stored_cases_read_out_of_date():
    assert case_rules({"poc_link": "import"})["fuel_growth"] == 1


def test_no_shipped_template_has_a_generator_of_an_unknown_carrier():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "project_templates"))
    import eh_templates

    unknown = {
        (t, name, carrier)
        for t, build in eh_templates.BUILDERS.items()
        for name, carrier in build().generators.carrier.items()
        if burns_fuel(carrier) is None
        and not name.startswith("__")  # the products' own buy-in and shortfall terms
        and carrier != "ore"
    }
    assert unknown == set()
