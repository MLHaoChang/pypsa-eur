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

GRID, GEN = 12.0, 7.0          # USD per kW and month
CONTRACT_KW = 100_000.0


def _item(item_id, price, share, **extra):
    out = {"id": item_id, "kind": "demand", "unit": "per_kw_month",
           "periods": [{"name": "all", "rate": price}], "measured_on": "import", **extra}
    if share is not None:
        out["minimum_demand"] = {"share": share, "contracted_kw": CONTRACT_KW}
    return out


def _tariff(grid=0.85, gen=0.60, **extra):
    return Tariff.model_validate({"id": "t", "name": "t", "jurisdiction": "US",
                                  "valid_from": "2029-01-01",
                                  "items": [_item("grid", GRID, grid, **extra),
                                            _item("generation", GEN, gen)]})


def _dispatch(peaks_by_month):
    rows = []
    for month, peak in peaks_by_month.items():
        idx = pd.date_range(f"{month}-01", periods=3, freq="h")
        rows.append(pd.DataFrame({"import_mw": [1.0, peak, 1.0], "export_mw": 0.0}, index=idx))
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
    res = rate(_dispatch({"2030-01": 95.0, "2030-02": 40.0}), _tariff(), step_hours=1.0,
               timezone=None)
    dl = res.demand_lines.set_index(["tariff_item", "month"])["billed_kw"]
    assert dl[("grid", "2030-01")] == pytest.approx(95_000.0)
    assert dl[("grid", "2030-02")] == pytest.approx(85_000.0)   # every month, not the year
    assert dl[("generation", "2030-01")] == pytest.approx(95_000.0)
    plain = rate(_dispatch({"2030-01": 40.0}), _tariff(None, None), step_hours=1.0, timezone=None)
    assert list(plain.demand_lines["billed_kw"]) == pytest.approx([40_000.0, 40_000.0])


def test_the_higher_of_the_minimum_and_a_ratchet_is_billed():
    ratchet = {"ratchet": {"lookback_months": 11, "share": 0.9}}
    hist = {f"2029-{m:02d}": 0.0 for m in range(2, 13)}
    res = rate(_dispatch({"2030-01": 98.0, "2030-02": 40.0}), _tariff(**ratchet), step_hours=1.0,
               timezone=None, meter_history=hist)
    dl = res.demand_lines.set_index(["tariff_item", "month"])["billed_kw"]
    assert dl[("grid", "2030-02")] == pytest.approx(88_200.0)   # 0.9 × 98 MW beats 85 MW
    low = rate(_dispatch({"2030-01": 50.0, "2030-02": 40.0}), _tariff(**ratchet), step_hours=1.0,
               timezone=None, meter_history=hist)
    dl = low.demand_lines.set_index(["tariff_item", "month"])["billed_kw"]
    assert dl[("grid", "2030-02")] == pytest.approx(85_000.0)   # 85 MW beats 0.9 × 50 MW


def test_a_free_window_bills_no_minimum():
    t = Tariff.model_validate({"id": "t", "name": "t", "jurisdiction": "US",
                               "valid_from": "2029-01-01", "items": [_item("grid", 0.0, 0.85)]})
    res = rate(_dispatch({"2030-01": 40.0}), t, step_hours=1.0, timezone=None)
    assert res.per_item["grid"] == 0.0
    assert res.demand_lines["billed_kw"].item() == pytest.approx(40_000.0)


@pytest.mark.parametrize("bad", [
    {"share": 0.0, "contracted_kw": 1.0}, {"share": 1.2, "contracted_kw": 1.0},
    {"share": 0.85, "contracted_kw": 0.0}, {"share": 0.85, "contracted_kw": float("inf")},
    {"share": 0.85}, {"share": 0.85, "contracted_kw": 1.0, "contracted_mw": 1.0},
])
def test_refused_inputs(bad):
    with pytest.raises(ValidationError):
        TariffItem.model_validate(_item("grid", GRID, None) | {"minimum_demand": bad})


def test_only_a_demand_item_takes_a_minimum():
    with pytest.raises(ValidationError, match="minimum_demand only applies to demand items"):
        TariffItem.model_validate({"id": "e", "kind": "energy", "unit": "per_kwh",
                                   "periods": [{"name": "all", "rate": 0.1}],
                                   "minimum_demand": {"share": 0.85, "contracted_kw": 1.0}})


def test_a_tariff_without_a_minimum_keeps_its_hash_and_one_with_it_differs():
    plain = _tariff(None, None)
    explicit = Tariff.model_validate(plain.model_dump(mode="json")
                                     | {"items": [i.model_dump(mode="json") | {"minimum_demand": None}
                                                  for i in plain.items]})
    assert H.digest(list(plain.items)) == H.digest(list(explicit.items))
    assert "minimum_demand" not in H.canonical(plain.items[0])
    assert H.library_item_digest(plain) == H.library_item_digest(explicit)
    assert H.digest(list(plain.items)) != H.digest(list(_tariff().items))
    assert H.digest(list(_tariff(0.85).items)) != H.digest(list(_tariff(0.80).items))
    assert H.FIELDS_AFTER_V1[("TariffItem", "minimum_demand")] is None


# ── LP ───────────────────────────────────────────────────────────────────────


def test_the_lp_spec_has_one_constant_floor_per_key_and_none_without_a_minimum():
    n = _site()
    applied = L.materialise_poc_prices(n, _commercial(tariff=_tariff()))
    spec = getattr(n, L.DEMAND_SPEC_ATTR)
    by_item = {k["key"]: k["item"] for k in spec["keys"]}
    floors = [(by_item[r["key"]], r["share"], r["floor_mw"]) for r in spec["ratchets"]]
    assert sorted(floors) == sorted(
        [("grid", 0.85, 100.0)] * sum(v == "grid" for v in by_item.values())
        + [("generation", 0.60, 100.0)] * sum(v == "generation" for v in by_item.values()))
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
        assert v["billed_mw"] == pytest.approx(max(v["peak_mw"], share[v["item"]] * 100.0), abs=1e-6)
    lp_cost = sum(v["eur_per_mw"] * v["billed_mw"] for v in peaks.values())
    dispatch = pd.DataFrame({"import_mw": n.links_t.p0["import"].to_numpy(), "export_mw": 0.0},
                            index=n.snapshots)
    billed = rate(dispatch, _tariff(), step_hours=0.25, timezone=None)
    assert billed.per_item["grid"] + billed.per_item["generation"] == pytest.approx(lp_cost, rel=1e-6)


# ── hub: who pays the minimum ────────────────────────────────────────────────


def test_a_binding_minimum_is_split_as_the_months_own_peak():
    import numpy as np

    from services.commercial import hub_allocation as HA

    idx = pd.date_range("2029-02-01", periods=96, freq="15min")
    a, b = np.full(96, 30.0), np.full(96, 10.0)                 # 40 MW used, 3 : 1
    for extra in ({}, {"ratchet": {"lookback_months": 1, "share": 0.5}}):
        tariff = Tariff.model_validate({"id": "t", "name": "t", "jurisdiction": "US",
                                        "valid_from": "2029-01-01",
                                        "items": [_item("grid", GRID, 0.85, **extra)]})
        group = rate(pd.DataFrame({"import_mw": a + b, "export_mw": np.zeros(96)}, index=idx),
                     tariff, step_hours=0.25, timezone=None, meter_history={"2029-01": 60_000.0})
        assert group.demand_lines["billed_kw"].iloc[0] == pytest.approx(85_000.0)
        hp = HA.period_hub(idx, {"a": a, "b": b}, np.zeros(96), np.full(96, 0.25), tariff,
                           step_hours=0.25, timezone=None, billing_period=None,
                           represents_hours=None, group=group)
        assert hp.flags == []
        assert hp.peak["grid"] == pytest.approx({"a": GRID * 85_000.0 * 0.75,
                                                 "b": GRID * 85_000.0 * 0.25})
