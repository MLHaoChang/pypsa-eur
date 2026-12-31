"""
A minimum bill on the contracted demand (task 92, sites in the United States).

The billed demand of a demand item is at least `share` × the contracted demand, whatever the site
used: 100 MW contracted, 40 MW used, 85 % → 85 MW billed. Grid and generation are two items, each
with its own share. The shares are inputs; the example is the Virginia State Corporation
Commission's Final Order in Case No. PUR-2025-00058 (25 November 2025), "Minimum Demand Charges":
85 % of contracted demand for distribution, 85 % for transmission, 60 % for generation.
"""

from __future__ import annotations

import pandas as pd
import pytest
from pydantic import ValidationError

from models.commercial import Tariff, TariffItem
from services.commercial import hashing as H
from services.commercial import lp_bindings as L
from services.commercial.tariff_engine import rate
from tests.test_ratchet import _commercial, _site, _solve

GRID, GEN = 12.0, 7.0  # USD per kW and month
CONTRACT_KW = 100_000.0


def _item(item_id, price, share, **extra):
    out = {
        "id": item_id,
        "kind": "demand",
        "unit": "per_kw_month",
        "periods": [{"name": "all", "rate": price}],
        "measured_on": "import",
        **extra,
    }
    if share is not None:
        out["minimum_demand"] = {"share": share, "contracted_kw": CONTRACT_KW}
    return out


def _tariff(grid=0.85, gen=0.60, **extra):
    return Tariff.model_validate(
        {
            "id": "t",
            "name": "t",
            "jurisdiction": "US",
            "valid_from": "2029-01-01",
            "items": [
                _item("grid", GRID, grid, **extra),
                _item("generation", GEN, gen),
            ],
        }
    )


def _dispatch(peaks_by_month):
    rows = []
    for month, peak in peaks_by_month.items():
        idx = pd.date_range(f"{month}-01", periods=3, freq="h")
        rows.append(
            pd.DataFrame({"import_mw": [1.0, peak, 1.0], "export_mw": 0.0}, index=idx)
        )
    return pd.concat(rows)


def test_100_mw_contracted_40_mw_used_85_percent_bills_85_mw():
    res = rate(_dispatch({"2030-01": 40.0}), _tariff(), step_hours=1.0, timezone=None)
    dl = res.demand_lines.set_index("tariff_item")
    assert dl.loc["grid", "peak_kw"] == pytest.approx(40_000.0)
    assert dl.loc["grid", "billed_kw"] == pytest.approx(85_000.0)
    assert dl.loc["generation", "billed_kw"] == pytest.approx(60_000.0)
    assert res.per_item["grid"] == pytest.approx(GRID * 85_000.0)
    assert res.per_item["generation"] == pytest.approx(GEN * 60_000.0)


def test_a_peak_above_the_minimum_is_billed_as_used_and_no_minimum_changes_nothing():
    res = rate(
        _dispatch({"2030-01": 95.0, "2030-02": 40.0}),
        _tariff(),
        step_hours=1.0,
        timezone=None,
    )
    dl = res.demand_lines.set_index(["tariff_item", "month"])["billed_kw"]
    assert dl[("grid", "2030-01")] == pytest.approx(95_000.0)
    assert dl[("grid", "2030-02")] == pytest.approx(
        85_000.0
    )  # every month, not the year
    assert dl[("generation", "2030-01")] == pytest.approx(95_000.0)
    plain = rate(
        _dispatch({"2030-01": 40.0}), _tariff(None, None), step_hours=1.0, timezone=None
    )
    assert list(plain.demand_lines["billed_kw"]) == pytest.approx([40_000.0, 40_000.0])


def test_the_higher_of_the_minimum_and_a_ratchet_is_billed():
    ratchet = {"ratchet": {"lookback_months": 11, "share": 0.9}}
    hist = {f"2029-{m:02d}": 0.0 for m in range(2, 13)}
    res = rate(
        _dispatch({"2030-01": 98.0, "2030-02": 40.0}),
        _tariff(**ratchet),
        step_hours=1.0,
        timezone=None,
        meter_history=hist,
    )
    dl = res.demand_lines.set_index(["tariff_item", "month"])["billed_kw"]
    assert dl[("grid", "2030-02")] == pytest.approx(88_200.0)  # 0.9 × 98 MW beats 85 MW
    low = rate(
        _dispatch({"2030-01": 50.0, "2030-02": 40.0}),
        _tariff(**ratchet),
        step_hours=1.0,
        timezone=None,
        meter_history=hist,
    )
    dl = low.demand_lines.set_index(["tariff_item", "month"])["billed_kw"]
    assert dl[("grid", "2030-02")] == pytest.approx(85_000.0)  # 85 MW beats 0.9 × 50 MW


def test_a_free_window_bills_no_minimum():
    t = Tariff.model_validate(
        {
            "id": "t",
            "name": "t",
            "jurisdiction": "US",
            "valid_from": "2029-01-01",
            "items": [_item("grid", 0.0, 0.85)],
        }
    )
    res = rate(_dispatch({"2030-01": 40.0}), t, step_hours=1.0, timezone=None)
    assert res.per_item["grid"] == 0.0
    assert res.demand_lines["billed_kw"].item() == pytest.approx(40_000.0)


@pytest.mark.parametrize(
    "bad",
    [
        {"share": 0.0, "contracted_kw": 1.0},
        {"share": 1.2, "contracted_kw": 1.0},
        {"share": 0.85, "contracted_kw": 0.0},
        {"share": 0.85, "contracted_kw": float("inf")},
        {"share": 0.85},
        {"share": 0.85, "contracted_kw": 1.0, "contracted_mw": 1.0},
    ],
)
def test_refused_inputs(bad):
    with pytest.raises(ValidationError):
        TariffItem.model_validate(_item("grid", GRID, None) | {"minimum_demand": bad})


def test_only_a_demand_item_takes_a_minimum():
    with pytest.raises(
        ValidationError, match="minimum_demand only applies to demand items"
    ):
        TariffItem.model_validate(
            {
                "id": "e",
                "kind": "energy",
                "unit": "per_kwh",
                "periods": [{"name": "all", "rate": 0.1}],
                "minimum_demand": {"share": 0.85, "contracted_kw": 1.0},
            }
        )


@pytest.mark.parametrize(
    "change,why",
    [
        # Once a month on the contracted demand: two windows would bill it twice.
        (
            {
                "periods": [
                    {"name": "day", "rate": 9.0, "start_hour": 8, "end_hour": 20},
                    {"name": "night", "rate": 3.0},
                ]
            },
            "one window over all hours",
        ),
        (
            {
                "periods": [
                    {"name": "peak", "rate": 9.0, "start_hour": 8, "end_hour": 20}
                ]
            },
            "one window over all hours",
        ),
        (
            {
                "periods": [
                    {"name": "workdays", "rate": 9.0, "weekdays": [0, 1, 2, 3, 4]}
                ]
            },
            "one window over all hours",
        ),
        ({"direction": "revenue"}, "a cost on import"),
        ({"measured_on": "export"}, "a cost on import"),
    ],
)
def test_the_minimum_is_refused_where_it_has_no_meaning(change, why):
    with pytest.raises(ValidationError, match=why):
        TariffItem.model_validate(_item("grid", GRID, 0.85) | change)


def test_named_months_are_allowed_and_the_other_months_bill_nothing():
    t = Tariff.model_validate(
        {
            "id": "t",
            "name": "t",
            "jurisdiction": "US",
            "valid_from": "2029-01-01",
            "items": [
                _item("grid", GRID, 0.85)
                | {"periods": [{"name": "summer", "rate": GRID, "months": [6, 7, 8]}]}
            ],
        }
    )
    res = rate(
        _dispatch({"2030-05": 40.0, "2030-06": 40.0}), t, step_hours=1.0, timezone=None
    )
    assert res.per_item["grid"] == pytest.approx(GRID * 85_000.0)  # June only


def test_the_billed_demand_after_the_minimum_goes_through_the_tiers():
    tiers = {
        "tiers": [{"threshold": 0, "rate": 10.0}, {"threshold": 50_000, "rate": 20.0}],
        "periods": [{"name": "all", "rate": 0.0}],
    }
    t = Tariff.model_validate(
        {
            "id": "t",
            "name": "t",
            "jurisdiction": "US",
            "valid_from": "2029-01-01",
            "items": [_item("grid", 0.0, 0.85) | tiers],
        }
    )
    res = rate(_dispatch({"2030-01": 40.0}), t, step_hours=1.0, timezone=None)
    assert res.demand_lines["billed_kw"].item() == pytest.approx(85_000.0)
    assert res.per_item["grid"] == pytest.approx(10.0 * 50_000 + 20.0 * 35_000)


def test_an_unknown_peak_stays_unknown():
    d = _dispatch({"2030-01": 40.0})
    d.iloc[1, 0] = float("nan")
    res = rate(d, _tariff(), step_hours=1.0, timezone=None)
    assert res.per_item["grid"] is None  # the minimum is a lower bound, not the bill
    assert res.demand_lines["billed_kw"].isna().all()


def test_more_used_or_planned_than_contracted_is_said_beside_the_bill():
    res = rate(_dispatch({"2030-01": 40.0}), _tariff(), step_hours=1.0, timezone=None)
    assert "contracted_demand_exceeded" not in res.notes.get("grid", [])
    over = rate(
        _dispatch({"2030-01": 110.0, "2030-02": 120.0, "2030-03": 105.0}),
        _tariff(),
        step_hours=1.0,
        timezone=None,
    )
    billed = over.demand_lines.set_index(["tariff_item", "month"])["billed_kw"]
    assert billed[("grid", "2030-02")] == pytest.approx(
        120_000.0
    )  # as used, never the contract
    for item in ("grid", "generation"):
        assert over.notes[item].count("contracted_demand_exceeded") == 1
    planned = rate(
        _dispatch({"2030-01": 40.0}),
        _tariff(),
        step_hours=1.0,
        timezone=None,
        capacity_kw=130_000.0,
    )
    assert "contracted_demand_exceeded" in planned.notes["grid"]
    from services.study import report

    assert report.help_for("contracted_demand_exceeded")[1] == "study"


def test_a_tariff_without_a_minimum_keeps_its_hash_and_one_with_it_differs():
    plain = _tariff(None, None)
    explicit = Tariff.model_validate(
        plain.model_dump(mode="json")
        | {
            "items": [
                i.model_dump(mode="json") | {"minimum_demand": None}
                for i in plain.items
            ]
        }
    )
    assert H.digest(list(plain.items)) == H.digest(list(explicit.items))
    assert "minimum_demand" not in H.canonical(plain.items[0])
    assert H.library_item_digest(plain) == H.library_item_digest(explicit)
    assert H.digest(list(plain.items)) != H.digest(list(_tariff().items))
    assert H.digest(list(_tariff(0.85).items)) != H.digest(list(_tariff(0.80).items))
    assert H.FIELDS_AFTER_V1[("TariffItem", "minimum_demand")] is None
    # A full dump of an item without a minimum has the bytes it had before the field.
    assert "minimum_demand" not in plain.items[0].model_dump(mode="json")
    assert "minimum_demand" not in plain.model_dump_json()
    assert _tariff().items[0].model_dump(mode="json")["minimum_demand"] == {
        "share": 0.85,
        "contracted_kw": CONTRACT_KW,
    }


# ── LP ───────────────────────────────────────────────────────────────────────


def test_the_lp_spec_has_one_constant_floor_per_key_and_none_without_a_minimum():
    n = _site()
    applied = L.materialise_poc_prices(n, _commercial(tariff=_tariff()))
    spec = getattr(n, L.DEMAND_SPEC_ATTR)
    by_item = {k["key"]: k["item"] for k in spec["keys"]}
    floors = [(by_item[r["key"]], r["share"], r["floor_mw"]) for r in spec["ratchets"]]
    assert sorted(floors) == sorted(
        [("grid", 0.85, 100.0)] * sum(v == "grid" for v in by_item.values())
        + [("generation", 0.60, 100.0)]
        * sum(v == "generation" for v in by_item.values())
    )
    assert floors
    applied.undo()
    m = _site()
    plain = L.materialise_poc_prices(m, _commercial(tariff=_tariff(None, None)))
    assert getattr(m, L.DEMAND_SPEC_ATTR)["ratchets"] == []
    plain.undo()


@pytest.mark.live_solve
def test_the_lp_bills_the_minimum_and_equals_the_engine_bill():
    n = _site()
    _solve(n, _commercial(tariff=_tariff()))
    peaks = n.meta[L.META_DEMAND]
    share = {"grid": 0.85, "generation": 0.60}
    assert peaks
    for v in peaks.values():
        assert v["billed_mw"] == pytest.approx(
            max(v["peak_mw"], share[v["item"]] * 100.0), abs=1e-6
        )
    lp_cost = sum(v["eur_per_mw"] * v["billed_mw"] for v in peaks.values())
    dispatch = pd.DataFrame(
        {"import_mw": n.links_t.p0["import"].to_numpy(), "export_mw": 0.0},
        index=n.snapshots,
    )
    billed = rate(dispatch, _tariff(), step_hours=0.25, timezone=None)
    assert billed.per_item["grid"] + billed.per_item["generation"] == pytest.approx(
        lp_cost, rel=1e-6
    )


# ── hub: who pays the minimum ────────────────────────────────────────────────


def test_a_binding_minimum_is_split_as_the_months_own_peak():
    import numpy as np

    from services.commercial import hub_allocation as HA

    idx = pd.date_range("2029-02-01", periods=96, freq="15min")
    a, b = np.full(96, 30.0), np.full(96, 10.0)  # 40 MW used, 3 : 1
    for extra in ({}, {"ratchet": {"lookback_months": 1, "share": 0.5}}):
        tariff = Tariff.model_validate(
            {
                "id": "t",
                "name": "t",
                "jurisdiction": "US",
                "valid_from": "2029-01-01",
                "items": [_item("grid", GRID, 0.85, **extra)],
            }
        )
        group = rate(
            pd.DataFrame({"import_mw": a + b, "export_mw": np.zeros(96)}, index=idx),
            tariff,
            step_hours=0.25,
            timezone=None,
            meter_history={"2029-01": 60_000.0},
        )
        assert group.demand_lines["billed_kw"].iloc[0] == pytest.approx(85_000.0)
        hp = HA.period_hub(
            idx,
            {"a": a, "b": b},
            np.zeros(96),
            np.full(96, 0.25),
            tariff,
            step_hours=0.25,
            timezone=None,
            billing_period=None,
            represents_hours=None,
            group=group,
        )
        assert hp.flags == [
            "allocation_choice:grid:minimum_demand"
        ]  # the app's rule, said
        assert sum(hp.peak["grid"].values()) == pytest.approx(group.per_item["grid"])
        assert hp.peak["grid"] == pytest.approx(
            {"a": GRID * 85_000.0 * 0.75, "b": GRID * 85_000.0 * 0.25}
        )


# ── LP against the engine: tiers, ratchet, a battery, stages (GK A2) ─────────


def _lp_against_engine(tariff, history=None):
    n = _site()
    _solve(n, _commercial(tariff=tariff, history=history))
    peaks = n.meta[L.META_DEMAND]
    dispatch = pd.DataFrame(
        {"import_mw": n.links_t.p0["import"].to_numpy(), "export_mw": 0.0},
        index=n.snapshots,
    )
    bill = rate(dispatch, tariff, step_hours=0.25, timezone=None, meter_history=history)
    return peaks, bill


@pytest.mark.live_solve
def test_lp_and_engine_agree_with_tiers_after_the_minimum():
    tiers = {
        "tiers": [{"threshold": 0, "rate": 10.0}, {"threshold": 50_000, "rate": 20.0}],
        "periods": [{"name": "all", "rate": 0.0}],
    }
    t = Tariff.model_validate(
        {
            "id": "t",
            "name": "t",
            "jurisdiction": "US",
            "valid_from": "2029-01-01",
            "items": [_item("grid", 0.0, 0.85) | tiers],
        }
    )
    peaks, bill = _lp_against_engine(t)
    assert peaks and all(
        v["billed_mw"] == pytest.approx(85.0, abs=1e-6) for v in peaks.values()
    )
    assert all(v["minimum_mw"] == pytest.approx(85.0) for v in peaks.values())
    assert sum(L.demand_amount(v) for v in peaks.values()) == pytest.approx(
        bill.per_item["grid"], rel=1e-6
    )
    months = len(peaks)
    assert bill.per_item["grid"] == pytest.approx(
        months * (10.0 * 50_000 + 20.0 * 35_000)
    )


@pytest.mark.live_solve
@pytest.mark.parametrize("metered_kw,billed_mw", [(120_000.0, 108.0), (50_000.0, 85.0)])
def test_lp_and_engine_bill_the_largest_of_peak_ratchet_and_minimum(
    metered_kw, billed_mw
):
    t = _tariff(ratchet={"lookback_months": 11, "share": 0.9})
    history = {f"2029-{m:02d}": metered_kw for m in range(1, 13)}
    peaks, bill = _lp_against_engine(t, history)
    grid = [v for v in peaks.values() if v["item"] == "grid"]
    assert grid and all(
        v["billed_mw"] == pytest.approx(billed_mw, abs=1e-6) for v in grid
    )
    lp_cost = sum(v["eur_per_mw"] * v["billed_mw"] for v in peaks.values())
    assert bill.per_item["grid"] + bill.per_item["generation"] == pytest.approx(
        lp_cost, rel=1e-6
    )


@pytest.mark.live_solve
def test_no_battery_is_built_for_a_demand_charge_the_minimum_already_fixes():
    def built(tariff):
        n = _site()
        n.storage_units.loc["bess", ["p_nom", "p_nom_extendable", "capital_cost"]] = [
            0.0,
            True,
            1.0,
        ]
        n.storage_units.loc["bess", "p_nom_max"] = 50.0
        _solve(n, _commercial(tariff=tariff))
        return float(n.storage_units.at["bess", "p_nom_opt"])

    free = Tariff.model_validate(
        {
            "id": "t",
            "name": "t",
            "jurisdiction": "US",
            "valid_from": "2029-01-01",
            "items": [_item("grid", 0.0, None)],
        }
    )
    without_charge = built(free)  # what the site builds for its energy alone
    assert (
        built(_tariff(None, None)) > without_charge + 1.0
    )  # the demand charge pays for more
    # Billed 85 MW whatever the peak: nothing is built for the demand charge.
    assert built(_tariff()) == pytest.approx(without_charge, abs=1e-6)


def test_one_contracted_figure_for_all_stages_is_said():
    n = _site()
    applied = L.materialise_poc_prices(n, _commercial(tariff=_tariff()))
    assert "minimum_demand_one_contract_for_all_stages" not in applied.facts["notes"]
    staged = _site()
    staged.set_investment_periods([2030, 2040])
    many = L.materialise_poc_prices(staged, _commercial(tariff=_tariff()))
    assert many.facts["notes"].count("minimum_demand_one_contract_for_all_stages") == 1
    floors = getattr(staged, L.DEMAND_SPEC_ATTR)["ratchets"]
    assert {r["key"].split("|")[2] for r in floors} == {
        "2030",
        "2040",
    }  # the same 100 MW in both
    assert {r["floor_mw"] for r in floors} == {100.0}
    many.undo()
    one = _site()
    one.set_investment_periods([2030])
    single = L.materialise_poc_prices(one, _commercial(tariff=_tariff()))
    assert "minimum_demand_one_contract_for_all_stages" not in single.facts["notes"]
    single.undo()
    assert all(
        r["kind"] == "minimum_demand"
        for r in getattr(n, L.DEMAND_SPEC_ATTR)["ratchets"]
    )
    applied.undo()


# ── gaps the mutant runs found ───────────────────────────────────────────────


def test_two_windows_are_refused_even_when_the_first_has_no_hours():
    two = {
        "periods": [
            {"name": "summer", "rate": 9.0, "months": [6, 7, 8]},
            {"name": "rest", "rate": 3.0},
        ]
    }
    with pytest.raises(ValidationError, match="one window over all hours"):
        TariffItem.model_validate(_item("grid", GRID, 0.85) | two)


def test_a_yearly_demand_unit_is_refused():
    with pytest.raises(ValidationError, match="per_kw_month"):
        TariffItem.model_validate(_item("grid", GRID, 0.85) | {"unit": "per_kw_year"})


def test_an_unbounded_planned_connection_adds_no_note():
    res = rate(
        _dispatch({"2030-01": 40.0}),
        _tariff(),
        step_hours=1.0,
        timezone=None,
        capacity_kw=float("inf"),
    )
    assert "contracted_demand_exceeded" not in res.notes.get("grid", [])


def _hub(a, b, tariff, history=None, month="2029-02"):
    import numpy as np

    from services.commercial import hub_allocation as HA

    idx = pd.date_range(f"{month}-01", periods=96, freq="15min")
    group = rate(
        pd.DataFrame({"import_mw": a + b, "export_mw": np.zeros(96)}, index=idx),
        tariff,
        step_hours=0.25,
        timezone=None,
        meter_history=history,
    )
    hp = HA.period_hub(
        idx,
        {"a": a, "b": b},
        np.zeros(96),
        np.full(96, 0.25),
        tariff,
        step_hours=0.25,
        timezone=None,
        billing_period=None,
        represents_hours=None,
        group=group,
    )
    return group, hp


def _grid_only(**extra):
    return Tariff.model_validate(
        {
            "id": "t",
            "name": "t",
            "jurisdiction": "US",
            "valid_from": "2029-01-01",
            "items": [_item("grid", GRID, 0.85, **extra)],
        }
    )


def test_a_peak_above_the_minimum_is_split_without_the_minimum_flag():
    import numpy as np

    group, hp = _hub(np.full(96, 60.0), np.full(96, 30.0), _grid_only())  # 90 MW used
    assert group.demand_lines["billed_kw"].iloc[0] == pytest.approx(90_000.0)
    assert hp.flags == []
    assert hp.peak["grid"] == pytest.approx(
        {"a": GRID * 60_000.0, "b": GRID * 30_000.0}
    )


def test_a_ratchet_above_the_minimum_keeps_the_ratchets_own_rule():
    import numpy as np

    # 0.9 × 120 MW metered last month = 108 MW beats the 85 MW minimum: the floor comes from
    # meter history, which has no split, and the minimum's rule is not used for it.
    tariff = _grid_only(ratchet={"lookback_months": 1, "share": 0.9})
    group, hp = _hub(
        np.full(96, 30.0), np.full(96, 10.0), tariff, {"2029-01": 120_000.0}
    )
    assert group.demand_lines["billed_kw"].iloc[0] == pytest.approx(108_000.0)
    assert hp.peak["grid"] is None
    assert hp.flags == [
        "allocation_not_established:grid:ratchet_floor_from_meter_history"
    ]


def test_a_minimum_in_a_month_without_any_import_has_no_split():
    import numpy as np

    group, hp = _hub(np.zeros(96), np.zeros(96), _grid_only())
    assert group.demand_lines["billed_kw"].iloc[0] == pytest.approx(85_000.0)
    assert hp.peak["grid"] is None
    assert hp.flags == [
        "allocation_not_established:grid:minimum_demand_month_without_peak"
    ]
