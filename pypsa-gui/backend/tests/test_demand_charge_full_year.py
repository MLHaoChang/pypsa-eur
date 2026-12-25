# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E1-07: a sampled year pays its monthly demand charge for twelve months.

One week weighted to 8 760 h counted its energy for the year and its demand
charge for one month: 10 MW at 12 EUR/kW-month cost 120 000 EUR a year instead
of 1 440 000. The modelled local months now share twelve, by how much of each is covered.
"""

from __future__ import annotations

import queue
import threading
import types

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.commercial import billing as B
from services.commercial import gap as G
from services.commercial import lp_bindings as L
from services.commercial.cost_rows import commercial_cost_terms
from tests.test_lp_bindings_peak_demand import _commercial, _demand, _solve, _tariff

ONE_MONTH = 120_000.0  # 10 MW × 12 EUR/kW


def _flat(index=None, weight=None, load=10.0):
    index = (
        pd.date_range("2030-01-07", periods=168, freq="h") if index is None else index
    )
    n = pypsa.Network()
    n.set_snapshots(index)
    n.snapshot_weightings.loc[:, :] = 8760.0 / len(index) if weight is None else weight
    n.add("Bus", ["grid", "site"])
    n.add("Generator", "supply", bus="grid", p_nom=100.0, marginal_cost=50.0)
    n.add("Link", "import", bus0="grid", bus1="site", p_nom=50.0)
    n.add("Load", "load", bus="site", p_set=load)
    return n


def _item(item_id="demand", rate=12.0, **kw):
    return _demand(item_id, rate, settlement="h", **kw)


def _spec(n, *items, **extra):
    L.materialise_poc_prices(n, {**_commercial(_tariff(*items)), **extra})
    return getattr(n, L.DEMAND_SPEC_ATTR)


def _factors(n, *items, **extra):
    return {k["key"]: k["months_factor"] for k in _spec(n, *items, **extra)["keys"]}


@pytest.mark.live_solve
def test_one_week_for_a_year_pays_twelve_months():
    from services.results.cost_breakdown import compute_cost_breakdown
    from services.results.objective_decomposition import compute_objective_decomposition

    n = _flat()
    _, cfg = _solve(n, _commercial(_tariff(_item())))
    cb = compute_cost_breakdown(n, cfg)
    assert cb["commercial"]["demand_charge"] == pytest.approx(12 * ONE_MONTH)
    assert abs(compute_objective_decomposition(n, cb)["gap_pct"]) < 1e-6
    gap = G.billing_vs_lp_gap(n, cfg.commercial, B.bill_site(n, cfg.commercial))
    (per,) = gap["periods"].values()
    assert per["demand"]["lp"] == pytest.approx(per["demand"]["billed"])
    assert per["demand"]["lp"] == pytest.approx(12 * ONE_MONTH)
    assert gap["gates"] == []


@pytest.mark.live_solve
def test_the_year_charge_changes_what_the_battery_is_worth():
    """The objective carries the factor, not only the reported row."""

    def solved(rate):
        n = _flat(load=5.0)
        n.loads_t.p_set = pd.DataFrame(
            {"load": np.where(n.snapshots.hour == 18, 10.0, 5.0)}, index=n.snapshots
        )
        n.snapshot_weightings["stores"] = 1.0  # the battery fills hour by hour
        # 1 MW of shaving earns 12 000 EUR for one month, 144 000 for twelve.
        n.add(
            "StorageUnit",
            "bess",
            bus="site",
            p_nom_extendable=True,
            p_nom_max=20.0,
            max_hours=1.0,
            capital_cost=50_000.0,
            cyclic_state_of_charge=True,
        )
        _solve(n, _commercial(_tariff(_item(rate=rate))))
        return float(n.storage_units.at["bess", "p_nom_opt"])

    assert solved(12.0) > 1.0
    assert solved(1.0) == pytest.approx(0.0, abs=1e-6)


@pytest.mark.live_solve
def test_rising_demand_tiers_are_scaled_too():
    tiers = [{"threshold": 0.0, "rate": 10.0}, {"threshold": 4000.0, "rate": 20.0}]
    n = _flat()
    _, cfg = _solve(n, _commercial(_tariff(_item(tiers=tiers))))
    from services.results.cost_breakdown import compute_cost_breakdown
    from services.results.objective_decomposition import compute_objective_decomposition

    cb = compute_cost_breakdown(n, cfg)
    assert cb["commercial"]["demand_charge"] == pytest.approx(
        12 * (4000 * 10 + 6000 * 20)
    )
    assert abs(compute_objective_decomposition(n, cb)["gap_pct"]) < 1e-6


def _by_month(n, *items, **extra):
    return {k["month"]: k["months_factor"] for k in _spec(n, *items, **extra)["keys"]}


def test_the_twelve_months_are_shared_by_how_much_of_each_is_covered():
    # 23:00 UTC on 31 January is February in Berlin: 167 h of 744 against 1 h of 672.
    edge = pd.date_range("2030-01-25", periods=168, freq="h")
    assert _by_month(_flat(edge), _item()) == {"2030-01": 12.0}
    jan, feb = 167 / 744, 1 / 672
    shared = _by_month(_flat(edge), _item(), timezone="Europe/Berlin")
    assert shared == {
        "2030-01": pytest.approx(12 * jan / (jan + feb)),
        "2030-02": pytest.approx(12 * feb / (jan + feb)),
    }
    assert shared["2030-01"] == pytest.approx(11.921, abs=5e-4)
    assert sum(shared.values()) == pytest.approx(12.0)


def test_a_week_that_stands_for_more_of_the_year_takes_more_of_the_months():
    winter = pd.date_range("2030-01-07", periods=168, freq="h")
    summer = pd.date_range("2030-07-08", periods=168, freq="h")
    weeks = np.repeat([[39.0], [13.0]], 168, axis=0) * 8760 / 8736
    # January and July have the same hours, so only the weights count: 3 to 1.
    assert _by_month(_flat(winter.append(summer), weeks), _item()) == {
        "2030-01": pytest.approx(9.0),
        "2030-07": pytest.approx(3.0),
    }
    february = pd.date_range("2030-02-04", periods=168, freq="h")
    assert _by_month(_flat(winter.append(february)), _item()) == {
        "2030-01": pytest.approx(12 * 672 / (672 + 744)),
        "2030-02": pytest.approx(12 * 744 / (672 + 744)),
    }


def test_a_full_year_on_another_clock_pays_twelve_months_not_thirteen():
    year = pd.date_range("2030-01-01", periods=8760, freq="h")
    winter = _item("winter", periods=[{"name": "w", "rate": 12.0, "months": [1, 2]}])
    n = _flat(year)
    assert set(_by_month(n, _item()).values()) == {1.0}
    # Berlin reads the last hour as January 2031.
    spec = _spec(n, _item(), winter, timezone="Europe/Berlin")
    by = {(k["item"], k["month"]): k["months_factor"] for k in spec["keys"]}
    of = {m: f for (item, m), f in by.items() if item == "demand"}
    assert len(of) == 13 and sum(of.values()) == pytest.approx(12.0)
    assert of["2030-06"] == pytest.approx(1.0, abs=0.002)
    assert of["2031-01"] == pytest.approx(1 / 744, rel=0.01)
    # Every month is modelled: the winter item is established, its extra January is not a whole one.
    assert spec["info"]["seasonal_items"] == [] and spec["info"]["scaled_months"] == []
    assert by["winter", "2031-01"] == of["2031-01"]
    note = L.demand_year_note(spec["info"])
    assert note.startswith("The year touches 13 billing months")
    assert "assumes" not in note
    assert "bills all 13 months" in L.demand_bill_note(spec["info"])


def test_a_period_that_is_not_a_year_is_not_scaled():
    n = _flat(weight=1.0)
    spec = _spec(n, _item())
    assert {k["months_factor"] for k in spec["keys"]} == {1.0}
    assert L.demand_year_note(spec["info"]) is None


def test_twelve_modelled_months_are_not_scaled():
    year = pd.date_range("2030-01-01", periods=365, freq="D")
    spec = _spec(_flat(year), _item())
    assert len(spec["keys"]) == 12 and {k["months_factor"] for k in spec["keys"]} == {
        1.0
    }
    # Twelve typical weeks model every month: each peak is its own month's.
    weeks = [
        pd.date_range(f"2030-{m:02d}-08", periods=168, freq="h") for m in range(1, 13)
    ]
    typical = _spec(_flat(weeks[0].append(weeks[1:])), _item())
    assert {k["months_factor"] for k in typical["keys"]} == {1.0}


def test_an_item_for_some_months_only_is_not_established():
    winter = _item("winter", periods=[{"name": "w", "rate": 12.0, "months": [1, 2]}])
    n = _flat()
    spec = _spec(n, _item(), winter)
    assert {k["item"]: k["months_factor"] for k in spec["keys"]} == {
        "demand": 12.0,
        "winter": 1.0,
    }
    n.meta[L.META_DEMAND] = {
        k["key"]: {
            "item": k["item"],
            "month": k["month"],
            "inv_period": None,
            "period": k["period"],
            "eur_per_mw": k["eur_per_mw"],
            "peak_mw": 10.0,
            "billed_mw": 10.0,
            "months_factor": k["months_factor"],
        }
        for k in spec["keys"]
    }
    n.meta[L.META_DEMAND_INFO] = spec["info"]
    terms = commercial_cost_terms(n, _commercial(_tariff(_item(), winter)))
    block = terms["block"]
    assert block["demand_charge"] is None
    assert block["by_item"]["demand_charge"] == {
        "demand": {"_": 12 * ONE_MONTH},
        "winter": None,
    }
    assert {
        "demand_charge_seasonal_not_established",
        "demand_months_not_established",
        "demand_months_scaled",
    } <= set(terms["flags"])
    assert "“winter” is not established" in block["demand_charge_note"]
    # The totals keep what the LP charged, so the objective still reconciles.
    assert sum(ox for *_, ox in terms["items"]) == pytest.approx(13 * ONE_MONTH)


def test_a_ratchet_on_months_not_modelled_stays_a_lower_bound():
    spec = _spec(_flat(), _item(ratchet={"lookback_months": 11, "share": 0.8}))
    assert {k["months_factor"] for k in spec["keys"]} == {12.0}
    assert "ratchet_seed_missing" in spec["info"]["notes"]


def test_each_investment_period_has_its_own_factor():
    week = pd.date_range("2030-01-07", periods=168, freq="h")
    span = pd.date_range("2030-01-28", periods=168, freq="h")
    n = _flat()
    n.set_snapshots(
        pd.MultiIndex.from_arrays(
            [[2030] * 168 + [2040] * 168, week.append(span)],
            names=["period", "timestep"],
        )
    )
    n.investment_periods = [2030, 2040]
    n.snapshot_weightings.loc[:, :] = 8760.0 / 168
    spec = _spec(n, _item())
    assert [(k["inv_period"], k["months_factor"]) for k in spec["keys"]] == [
        (2030, 12.0),
        (2040, pytest.approx(12 * (4 / 31) / (4 / 31 + 3 / 28))),
        (2040, pytest.approx(12 * (3 / 28) / (4 / 31 + 3 / 28))),
    ]
    note = L.demand_year_note(spec["info"])
    assert (
        "2030: The monthly demand charge" in note and "January counts 12 times." in note
    )
    assert "January counts 6.56 times, February counts 5.44 times" in note


def test_periods_with_the_same_months_share_one_sentence():
    info = {
        "items": ["a"],
        "month_factors": {
            "2027": {"2027-07": 12.0},
            "2030": {"2030-07": 12.0},
            "2035": {"2035-01": 12.0},
        },
    }
    note = L.demand_bill_note(info)
    assert note.count("covers only the modelled months") == 2
    assert note.startswith("2027, 2030: The monthly") and " 2035: The monthly" in note


def _old_record(n, items):
    spec = _spec(n, *items)
    info = {
        k: v
        for k, v in spec["info"].items()
        if k not in ("month_factors", "scaled_months", "seasonal_items")
    }
    n.meta[L.META_DEMAND_INFO] = {**info, "lp_recipe": 2}
    n.meta[L.META_DEMAND] = {
        k["key"]: {
            "item": k["item"],
            "month": k["month"],
            "inv_period": None,
            "period": k["period"],
            "eur_per_mw": k["eur_per_mw"],
            "peak_mw": 10.0,
            "billed_mw": 10.0,
        }
        for k in spec["keys"]
    }


@pytest.mark.parametrize("weight, stale", [(None, True), (1.0, False)])
def test_a_solve_from_before_reads_out_of_date_only_where_it_would_change(
    weight, stale
):
    n = _flat(weight=weight)
    commercial = _commercial(_tariff(_item()))
    _old_record(n, [_item()])
    terms = commercial_cost_terms(n, commercial)
    # The old solve charged one month: its rows still say so.
    assert terms["block"]["demand_charge"] == pytest.approx(ONE_MONTH)
    assert ("demand_recipe_changed" in terms["flags"]) is stale
    assert "config_changed_since_solve" not in terms["flags"]
    flags, solve = B._drift_flags(n, L._parse(commercial))
    assert ("demand_recipe_changed" in flags) is stale
    assert solve["drift"]["demand"] is False


@pytest.mark.parametrize(
    "weight, commercial, marked",
    [
        (None, _commercial(_tariff(_item())), True),
        (1.0, _commercial(_tariff(_item())), False),
        (None, None, False),
        (None, {"poc_link": 3}, False),  # no tariff, so no demand charge
        (None, {"import_tariff": 3}, True),  # cannot be read: never wrongly current
    ],
)
def test_the_solve_rule_reaches_only_where_the_charge_changes(
    weight, commercial, marked
):
    from services.solver import solve_rules

    def outdated(n):
        return "demand_charge_full_year" in solve_rules.outdated(n, cfg)

    n, cfg = _flat(weight=weight), types.SimpleNamespace(commercial=commercial)
    assert outdated(n) is marked
    solve_rules.record(n, cfg)
    assert not outdated(n)


def test_the_workbook_says_how_the_charge_was_scaled(monkeypatch):
    from services.results import cost_breakdown, economics_by_carrier
    from services.results_workbook import views_network as V

    note = "The monthly demand charge for the full year is estimated from the months covered: January counts 12 times."
    cb = {
        "total": 1.0,
        "capex": 0.0,
        "opex": 1.0,
        "commercial": {"demand_charge_note": note},
    }
    monkeypatch.setattr(cost_breakdown, "compute_cost_breakdown", lambda *a, **k: cb)
    monkeypatch.setattr(
        economics_by_carrier,
        "compute_economics_by_carrier",
        lambda *a, **k: {"available": True, "by_carrier": {}},
    )
    monkeypatch.setattr(V, "run_price_limit", lambda run: None)
    run = types.SimpleNamespace(
        name="base", network=_flat(), cfg=None, lost_load=None, result_df=None
    )
    assert note in V._capex(run).notes
    cb["commercial"] = None
    assert not any("demand charge" in x for x in V._capex(run).notes)


@pytest.mark.live_solve
def test_a_later_period_pays_its_full_year_in_the_objective():
    """The factor multiplies the period's own weight in the objective, it does not replace it."""
    from services.pypsa_service import PyPSAService
    from services.solver_service import SolverConfig, run_simulation

    def objective(rate):
        week = pd.date_range("2030-01-07", periods=168, freq="h")
        n = _flat()
        n.set_snapshots(
            pd.MultiIndex.from_arrays(
                [[2030] * 168 + [2040] * 168, week.append(week)],
                names=["period", "timestep"],
            )
        )
        n.set_investment_periods([2030, 2040])
        n.investment_period_weightings["objective"] = [5.0, 2.0]
        n.investment_period_weightings["years"] = [10.0, 10.0]
        n.snapshot_weightings.loc[:, :] = 8760.0 / 168
        n.generators["build_year"], n.links["build_year"] = 2030, 2030
        n.generators["lifetime"], n.links["lifetime"] = 100.0, 100.0
        PyPSAService.set_network(n)
        cfg = SolverConfig(
            commercial=_commercial(_tariff(_item(rate=rate))),
            multi_investment_periods=True,
        )
        status, condition = run_simulation(
            cfg,
            n,
            PyPSAService.get_lock(),
            threading.Event(),
            queue.SimpleQueue(),
            state_update=lambda **kw: None,
        )
        assert status in ("ok", "optimal"), (status, condition)
        return n.objective

    assert objective(12.0) - objective(0.0) == pytest.approx(
        (5.0 + 2.0) * 12 * ONE_MONTH
    )


@pytest.mark.parametrize(
    "info, old",
    [
        ({"items": ["demand"]}, True),  # the first record had no recipe number
        ({"lp_recipe": 2}, True),
        ({"lp_recipe": L.FULL_YEAR_RECIPE}, False),
        ({}, False),
        (None, False),
    ],
)
def test_only_a_record_from_before_the_rule_is_unscaled(info, old):
    n = _flat()
    cfg = L._parse(_commercial(_tariff(_item())))
    assert L.demand_year_unscaled(n, info, cfg) is old
    assert L.demand_year_unscaled(n, info, None) is False


def test_nothing_is_scaled_without_an_item_for_every_month():
    n = _flat()
    winter = _item("winter", periods=[{"name": "w", "rate": 12.0, "months": [1, 2]}])
    assert L.demand_scaled_by_config(n, _commercial(_tariff(_item(), winter)))
    assert not L.demand_scaled_by_config(n, _commercial(_tariff(winter)))
    info = _spec(n, winter)["info"]
    note = L.demand_year_note(info)
    assert "estimated" not in note and "“winter” is not established" in note
    assert info["scaled_months"] == [] and len(info["not_established"]) == 11
    # With an item for every month beside it, the other months are scaled and still missing for the first.
    info = _spec(n, _item(), winter)["info"]
    assert len(info["scaled_months"]) == len(info["not_established"]) == 11
    assert _spec(n, _item())["info"]["not_established"] == []
    assert L.demand_year_note(None) is None and L.demand_year_note({}) is None


def test_the_run_log_says_how_the_charge_was_scaled():
    for weight, said in ((None, True), (1.0, False)):
        lines: list[str] = []
        L.materialise_poc_prices(
            _flat(weight=weight), _commercial(_tariff(_item())), log=lines.append
        )
        assert any("January counts 12 times" in x for x in lines) is said


def test_a_charge_of_0_marks_no_old_plan():
    free = _commercial(_tariff(_item(rate=0.0)))
    assert not L.demand_scaled_by_config(_flat(), free)


def test_a_seasonal_item_of_an_old_solve_states_no_figure_either():
    """Its record has no list of such items, and a new solve would charge the same."""
    winter = _item("winter", periods=[{"name": "w", "rate": 12.0, "months": [1, 2]}])
    for weight, unknown in ((None, True), (1.0, False)):
        n = _flat(weight=weight)
        _old_record(n, [winter])
        terms = commercial_cost_terms(n, _commercial(_tariff(winter)))
        block = terms["block"]
        assert (block["demand_charge"] is None) is unknown
        assert ("demand_charge_seasonal_not_established" in terms["flags"]) is unknown
        assert (
            "“winter” is not established" in (block.get("demand_charge_note") or "")
        ) is unknown
        assert "demand_recipe_changed" not in terms["flags"]


def test_a_period_that_lists_all_twelve_months_is_billed_all_year():
    def spec(*months):
        periods = [{"name": str(m[0]), "rate": 12.0, "months": m} for m in months]
        return _spec(_flat(), _item(periods=periods))["info"]

    assert spec(list(range(1, 13)))["seasonal_items"] == []
    assert (
        spec(list(range(1, 13)))["scaled_months"]
        == _spec(_flat(), _item())["info"]["scaled_months"]
    )
    # Two half years have their own rates, and only one of them is modelled.
    assert spec([1, 2, 3, 4, 5, 6], [7, 8, 9, 10, 11, 12])["seasonal_items"]


def test_the_note_names_at_most_five_items():
    def said(count):
        return L.demand_year_note({"seasonal_items": [f"d{i}" for i in range(count)]})

    assert said(1).startswith("The full-year demand charge of “d0” is not")
    assert "of “d0” and “d1” is not" in said(2)
    assert "of “d0”, “d1”, “d2”, “d3” and “d4” is not" in said(5)
    assert "“d3”, “d4” and 2 more is not" in said(7)


def test_the_bill_and_the_report_say_that_the_plan_counts_more():
    from services.reports.network_chapters import _prices

    info = _spec(_flat(), _item())["info"]
    note = L.demand_bill_note(info)
    assert (
        "covers only the modelled months" in note and "January counts 12 times." in note
    )
    assert L.demand_bill_note(None) is None
    assert L.demand_bill_note(_spec(_flat(weight=1.0), _item())["info"]) is None
    cost = {"by_component": [{"component": "Commercial", "total": 1.0}]}
    assert "demand_charge_note" not in _prices(None, {"cost_breakdown": cost})
    cost["commercial"] = {"demand_charge_note": "why"}
    assert _prices(None, {"cost_breakdown": cost})["demand_charge_note"] == "why"


@pytest.mark.live_solve
def test_the_gap_scales_only_what_the_solve_scaled():
    winter = _item("winter", periods=[{"name": "w", "rate": 12.0, "months": [1, 2]}])

    def demand(weight, *items):
        n = _flat(weight=weight)
        _, cfg = _solve(n, _commercial(_tariff(*items)))
        gap = G.billing_vs_lp_gap(n, cfg.commercial, B.bill_site(n, cfg.commercial))
        assert gap["gates"] == []
        (per,) = gap["periods"].values()
        d = per["demand"]
        assert d["lp"] == pytest.approx(d["billed"])
        return d["lp"], [c for c in d["causes"] if c["cause"] == "months_scaled"]

    def demand_of_a_week_in_two_months():
        n = _flat(pd.date_range("2030-01-25", periods=168, freq="h"))
        n.loads_t.p_set = pd.DataFrame(
            {"load": [10.0] * 167 + [2.0]}, index=n.snapshots
        )
        _, cfg = _solve(
            n, {**_commercial(_tariff(_item())), "timezone": "Europe/Berlin"}
        )
        gap = G.billing_vs_lp_gap(n, cfg.commercial, B.bill_site(n, cfg.commercial))
        assert gap["gates"] == []
        return next(iter(gap["periods"].values()))["demand"]

    d = demand_of_a_week_in_two_months()
    # GK finance's own figure: 11.921 x 120 000 + 0.079 x 24 000.
    assert d["lp"] == pytest.approx(d["billed"]) == pytest.approx(1_432_400, abs=100)

    amount, (cause,) = demand(None, _item(), winter)
    assert amount == pytest.approx((12 + 1) * ONE_MONTH)
    assert (
        cause["factors"] == {"2030-01": 12.0}
        and cause["amount"] == 0.0
        and len(cause["months"]) == 11
    )
    assert demand(None, winter) == (pytest.approx(ONE_MONTH), [])
    assert demand(1.0, _item()) == (pytest.approx(ONE_MONTH), [])


def test_twelve_labels_with_a_month_twice_leave_one_out():
    """December is missing and January comes twice: no year of twelve peaks."""
    days = [
        pd.date_range(f"2030-{m:02d}-08", periods=24, freq="h") for m in range(1, 12)
    ]
    days.append(pd.date_range("2031-01-08", periods=24, freq="h"))
    spec = _spec(_flat(days[0].append(days[1:])), _item())
    of = {k["month"]: k["months_factor"] for k in spec["keys"]}
    assert len(of) == 12 and sum(of.values()) == pytest.approx(12.0)
    assert of["2030-02"] / of["2030-01"] == pytest.approx(31 / 28)
    assert L.demand_year_note(spec["info"]).endswith("as the modelled ones.")


def test_an_old_seasonal_item_keeps_its_figure_where_every_month_is_modelled():
    winter = _item("winter", periods=[{"name": "w", "rate": 12.0, "months": [1, 2]}])
    n = _flat(pd.date_range("2030-01-01", periods=8760, freq="h"))
    cfg = L._parse({**_commercial(_tariff(winter)), "timezone": "Europe/Berlin"})
    assert L.demand_month_factors(n, cfg)
    assert L.seasonal_items(n, {"items": ["winter"]}, cfg) == []


def test_a_sliver_of_a_month_is_said_as_less_than_a_hundredth():
    info = {
        "items": ["a"],
        "month_factors": {"_": {"2030-01": 11.997, "2030-02": 0.003}},
    }
    note = L.demand_year_note(info)
    assert "January counts 12 times, February counts less than 0.01 times" in note


@pytest.mark.live_solve
def test_a_sampled_period_does_not_undo_the_twelve_months_of_a_full_one():
    """2030 is a whole year that Berlin reads as thirteen months, 2035 one week for
    a year; the item's windows name months, so only 2035 is not established."""
    year = pd.date_range("2030-01-01", periods=8760, freq="h")
    week = pd.date_range("2035-01-08", periods=168, freq="h")
    n = _flat()
    n.set_snapshots(
        pd.MultiIndex.from_arrays(
            [[2030] * 8760 + [2035] * 168, year.append(week)],
            names=["period", "timestep"],
        )
    )
    n.investment_periods = [2030, 2035]
    n.snapshot_weightings.loc[:, :] = np.r_[np.ones(8760), np.full(168, 8760 / 168)][
        :, None
    ]
    halves = _item(
        periods=[
            {"name": "winter", "rate": 12.0, "months": [1, 2, 3, 10, 11, 12]},
            {"name": "summer", "rate": 12.0, "months": [4, 5, 6, 7, 8, 9]},
        ]
    )
    _, cfg = _solve(n, {**_commercial(_tariff(halves)), "timezone": "Europe/Berlin"})
    gap = G.billing_vs_lp_gap(n, cfg.commercial, B.bill_site(n, cfg.commercial))
    assert gap["gates"] == []
    got = {str(p): d["demand"] for p, d in gap["periods"].items()}
    assert (
        got["2030"]["lp"]
        == pytest.approx(got["2030"]["billed"])
        == pytest.approx(12 * ONE_MONTH)
    )
    assert (
        got["2035"]["lp"]
        == pytest.approx(got["2035"]["billed"])
        == pytest.approx(ONE_MONTH)
    )
    assert "months_scaled" in [c["cause"] for c in got["2030"]["causes"]]
    assert "months_scaled" not in [c["cause"] for c in got["2035"]["causes"]]
    note = L.demand_year_note(n.meta[L.META_DEMAND_INFO])
    assert "2030: The year touches 13 billing months" in note
    assert "2035:" not in note and "is not established" in note
