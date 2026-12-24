# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8-36: an adequacy result is the same share at every size. Four equal units, the first out 30 % of the time, the
others 10 %, under a load that scales with them; the reference enumerates every outage state."""

import itertools
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from services.adequacy import copt as C
from services.adequacy import elcc as E
from services.adequacy.mc_zonal import _grid_expected_shortfall

from tests.test_adequacy_elcc import _inputs

UNIT_MW = (0.1, 0.5, 1.5, 5.0, 50.0)
RATES = (0.3, 0.1, 0.1, 0.1)
PROFILE = 2.0 + 0.8 * np.sin(np.arange(168) * 2 * np.pi / 24)  # of one unit's size


def _units(size, rates=RATES):
    return tuple(
        C.CoptUnit(name=f"u{i}", capacity_mw=size, q=q, basis="FOR", mttr_hours=6.0)
        for i, q in enumerate(rates)
    )


def _exact(units, load, firm=0.0):
    """(expected hours short, expected MWh short) over every outage state."""
    hours = energy = 0.0
    for up in itertools.product((0, 1), repeat=len(units)):
        p = np.prod([1.0 - u.q if s else u.q for u, s in zip(units, up)])
        short = load - firm - sum(u.capacity_mw * s for u, s in zip(units, up))
        hours += p * np.count_nonzero(short > 1e-9)
        energy += p * np.maximum(short, 0.0).sum()
    return hours, energy


def _screen(units, load, **kw):
    idx = pd.date_range("2030", periods=len(load), freq="h")
    return C.screening_analysis(
        list(units),
        pd.Series(load, index=idx),
        weights=pd.Series(1.0, index=idx),
        voll=1.0,
        **kw,
    )


@pytest.mark.parametrize("size", UNIT_MW)
def test_the_firm_credit_does_not_depend_on_the_size(size):
    units, load = _units(size), size * PROFILE
    target = _exact(units, load)[0]
    exact = next(
        d
        for d in np.linspace(0.0, 1.0, 1001)
        if _exact(units[1:], load, d * size)[0] <= target + 1e-9
    )
    row = E.elcc_for_asset(
        _inputs(load, units=units), "generator", "u0", seed=1, draws=600
    )
    assert row["status"] == "ok"
    assert row["elcc_share"] == pytest.approx(exact, abs=0.01)


def test_the_credit_returned_restores_the_baseline(monkeypatch):
    """The upper end of the bracket: a step below it is not proven, so it is never what the row says."""
    from services.adequacy.mc import mc_adequacy

    units, load = _units(0.1), 0.1 * PROFILE
    inputs = _inputs(load, units=units)
    row = E.elcc_for_asset(inputs, "generator", "u0", seed=1, draws=250)
    base = mc_adequacy(inputs, draws=250, seed=1)

    def lole(firm):
        return mc_adequacy(
            inputs,
            draws=250,
            max_draws=base["n_samples"],
            seed=1,
            cov_target=-1.0,
            exclude=frozenset({0}),
            extra_firm_mw=firm,
        )["lole_hours"]

    assert (
        lole(row["elcc_mw"])
        <= base["lole_hours"]
        < lole(row["elcc_mw"] - 1.01 * E.default_tol_mw(0.1))
    )


@pytest.mark.parametrize("size", UNIT_MW)
def test_the_analytic_table_does_not_depend_on_the_size(size):
    units, load = _units(size), size * PROFILE
    hours, energy = _exact(units, load)
    out = _screen(units, load)
    assert out["metrics"]["lole_hours"] == pytest.approx(hours, rel=1e-9)
    assert out["metrics"]["eue_mwh"] == pytest.approx(energy, rel=1e-9)
    for row in out[
        "rows"
    ]:  # what the unit's outages cost: this fleet against one where it never fails
        sure = [u if u.name != row["name"] else replace(u, q=0.0) for u in units]
        assert row["delta_eue_mwh"] == pytest.approx(
            energy - _exact(sure, load)[1], rel=1e-6
        ), row["name"]


@pytest.mark.parametrize("size", UNIT_MW)
def test_the_grid_import_of_the_zonal_engine_does_not_depend_on_the_size(size):
    units, load = _units(size), size * PROFILE
    short = _grid_expected_shortfall(list(units), load, (("ALL", 0, len(load)),))
    assert short.sum() == pytest.approx(_exact(units, load)[1], rel=1e-9)


@pytest.mark.parametrize(
    "sizes, step",
    [
        ((50.0, 5.0), 1.0),  # whole MW: the table as it was
        ((50.0, 2.5), 0.1),
        ((0.15, 0.1), 0.01),
        ((30_000.0, 0.5), None),  # would need more states than MAX_CELLS
        ((0.1234567,), None),
        ((), 1.0),
    ],
)
def test_the_step_fits_the_units(sizes, step):
    assert (
        C.grid_step_mw(
            [
                C.CoptUnit(
                    name=str(i), capacity_mw=c, q=0.1, basis="FOR", mttr_hours=6.0
                )
                for i, c in enumerate(sizes)
            ]
        )
        == step
    )


@pytest.mark.parametrize(
    "sizes",
    [
        (2.4, 7.5, 7.5, 1.15),
        (2.4, 7.5, 7.5, 1.1234567),
        (0.1234567, 0.0987654, 0.1111113, 0.1357911),
    ],
)
def test_sizes_that_fit_no_whole_mw_are_exact(sizes):
    units = tuple(replace(u, capacity_mw=c) for u, c in zip(_units(1.0), sizes))
    load = sum(sizes) / 4 * PROFILE
    out, (hours, energy) = _screen(units, load), _exact(units, load)
    assert out["metrics"]["lole_hours"] == pytest.approx(hours, rel=1e-9)
    assert out["metrics"]["eue_mwh"] == pytest.approx(energy, rel=1e-9)
    assert out["fidelity_note"] is None
    for row in out["rows"]:
        sure = [u if u.name != row["name"] else replace(u, q=0.0) for u in units]
        assert row["delta_eue_mwh"] == pytest.approx(
            energy - _exact(sure, load)[1], rel=1e-6
        ), row["name"]


def test_a_plan_sized_exactly_to_its_load_has_no_shortfall_with_every_unit_running():
    """What a solve does: its sizes add up to the load. Rounded to steps, the state with every unit running fell
    short of that load with the probability of the rounding."""
    units = tuple(
        replace(u, capacity_mw=c)
        for u, c in zip(_units(1.0), (3.3333333, 2.7182818, 1.4142135))
    )
    load = np.full(10, sum(u.capacity_mw for u in units))
    hours = 10 * (1.0 - np.prod([1.0 - u.q for u in units]))
    assert _screen(units, load)["metrics"]["lole_hours"] == pytest.approx(
        hours, rel=1e-9
    )


def _many(n):
    rng = np.random.default_rng(7)
    return tuple(
        C.CoptUnit(
            name=f"u{i}", capacity_mw=float(c), q=0.1, basis="FOR", mttr_hours=6.0
        )
        for i, c in enumerate(rng.uniform(0.5, 1.5, n))
    )


def test_a_fleet_too_large_for_an_exact_table_says_how_far_off_it_can_be(monkeypatch):
    units = _many(10)
    load = 0.42 * sum(u.capacity_mw for u in units) * PROFILE
    hours, energy = _exact(units, load)
    monkeypatch.setattr(C, "MAX_CELLS", 400)
    out = _screen(units, load)
    rough = out["metrics"]["rough_table"]
    assert len(out["dist"].probs) <= 400 + 2 * len(units) + 1
    assert rough["lole_hours"][0] <= hours <= rough["lole_hours"][1]
    assert rough["eue_mwh"][0] <= energy <= rough["eue_mwh"][1]
    assert (
        "too many different unit sizes for an exact calculation" in out["fidelity_note"]
    )
    assert f"{rough['lole_hours'][1]:.4g} h" in out["fidelity_note"]


@pytest.mark.parametrize("size", [1.0, 0.01, 0.0123456])
def test_a_load_that_a_state_meets_up_to_rounding_is_met(size):
    """On a table with steps and on one that keeps every state, as in the Monte Carlo."""
    units = _units(size)
    met = 3 * size
    exact = _screen(units, np.full(24, met))["metrics"]["lole_hours"]
    for above, same in ((1e-9, True), (1e-5, False)):
        got = _screen(units, np.full(24, met + above))["metrics"]["lole_hours"]
        assert (got == pytest.approx(exact, rel=1e-9)) is same


def test_the_screening_panel_gets_the_range_as_a_note_of_its_own(monkeypatch):
    from routers import results
    from services.pypsa_service import PyPSAService
    from tests.test_adequacy_occurrence import _two_farm_network

    n = _two_farm_network()
    n.generators.loc["gas1", "p_nom"] = 80.123456
    PyPSAService.set_network(n)
    assert results.get_copt()["rough_table_note"] is None
    monkeypatch.setattr(C, "MAX_CELLS", 1)
    out = results.get_copt()
    assert "too many different unit sizes" in out["rough_table_note"]
    assert out["fidelity_note"].endswith(out["rough_table_note"])


def test_the_range_is_as_wide_as_the_rounding_of_every_unit(monkeypatch):
    """Three units of odd size in steps of 1 MW: a state can be up to 3 MW off, not less."""
    monkeypatch.setattr(C, "MAX_CELLS", 1)
    units = [*_many(3), C.CoptUnit("even", 2.0, 0.1, basis="FOR", mttr_hours=6.0)]
    dist = C.build_copt(units)
    assert dist.delta_mw == 1.0
    assert C.grid_error_mw(units, dist) == 3.0
    load = pd.Series(0.5 * sum(u.capacity_mw for u in units) * PROFILE)
    ends = [
        C.hourly_adequacy(dist, load + by, weights=pd.Series(1.0, index=load.index))
        for by in (-3.0, 3.0)
    ]
    got = _screen(units, load.to_numpy())["metrics"]["rough_table"]
    assert got["lole_hours"] == pytest.approx([e["lole_hours"] for e in ends])
    assert got["eue_mwh"] == pytest.approx([e["eue_mwh"] for e in ends])


def test_a_plan_over_two_periods_keeps_the_range(monkeypatch):
    monkeypatch.setattr(C, "MAX_CELLS", 400)
    hours = pd.date_range("2030", periods=len(PROFILE), freq="h")
    idx = pd.MultiIndex.from_product(
        [(2030, 2040), hours], names=["period", "timestep"]
    )
    units = [
        replace(u, capacity_series=u.capacity_mw * np.repeat([1.0, 0.9], len(PROFILE)))
        for u in _many(10)
    ]
    load = pd.Series(4.2 * np.tile(PROFILE, 2), index=idx)
    out = C.screening_analysis(units, load, weights=pd.Series(1.0, index=idx), voll=1.0)
    rough = out["metrics"]["rough_table"]
    alone = [
        _screen(
            [
                replace(u, capacity_mw=f * u.capacity_mw, capacity_series=None)
                for u in units
            ],
            4.2 * PROFILE,
        )["metrics"]["rough_table"]
        for f in (1.0, 0.9)
    ]
    for key in ("lole_hours", "eue_mwh"):
        assert rough[key] == pytest.approx(np.sum([a[key] for a in alone], axis=0))
    assert C.rough_table_note(out["metrics"]) in out["fidelity_note"]


def test_the_widest_step_of_several_tables_is_the_one_stated():
    from services.adequacy.copt_endpoint import _step_mw

    tables = {
        k: C.CapacityDistribution(np.ones(1), step)
        for k, step in enumerate((0.1, 0.02))
    }
    assert _step_mw(tables[1]) == 0.02 and _step_mw(tables) == 0.1
    states = C.CapacityDistribution(np.ones(1), None, np.zeros(1))
    assert _step_mw({**tables, 2: states}) is None
    parts = [
        (
            0.5,
            {"rough_table": {"step_mw": s, "lole_hours": [1, 2], "eue_mwh": [3, 4]}},
        )
        for s in (0.1, 0.02)
    ]
    assert C.merge_rough(parts)["rough_table"]["step_mw"] == 0.1


def test_the_bounds_of_two_periods_add_up():
    exact = {"lole_hours": 2.0, "eue_mwh": 5.0}
    rough = {
        "lole_hours": 3.0,
        "eue_mwh": 7.0,
        "rough_table": {
            "step_mw": 0.1,
            "lole_hours": [2.5, 4.0],
            "eue_mwh": [6.0, 9.0],
        },
    }
    assert C.merge_rough([(1.0, exact)]) == {}
    assert C.merge_rough([(0.5, exact), (1.0, rough)])["rough_table"] == {
        "step_mw": 0.1,
        "lole_hours": [3.5, 5.0],
        "eue_mwh": [8.5, 11.5],
    }


@pytest.mark.parametrize("size", UNIT_MW)
def test_the_exact_import_does_not_depend_on_the_size(size):
    """The first unit is the import Link; no grid behind it, so it delivers whenever it is up."""
    from services.adequacy import mc_zonal as Z

    units, load = _units(size), size * PROFILE
    area = Z.GridArea(
        grid=None,
        import_idx=(0,),
        firm_import_mw=np.zeros(len(load)),
        delivery_ratio=np.ones(len(load)),
    )
    out = Z.exact_import_metrics(
        Z.ZonalInputs(hub=_inputs(load, units=units), areas=(area,))
    )
    hours, energy = _exact(units, load)
    assert out["lole_hours"] == pytest.approx(hours, rel=1e-9)
    assert out["eue_mwh"] == pytest.approx(energy, rel=1e-9)


@pytest.mark.parametrize(
    "caps",
    [
        (0.1,),
        (0.3,),
        (1.5,),
        (2.4, 7.5),
        (13.0,),
        (40.0,),
        (128.0,),
        (300.0,),
        (0.1234567,),
    ],
)
def test_the_import_is_rounded_by_a_64th_at_most(caps):
    from services.adequacy import mc_zonal as Z

    step = Z._import_step_mw(caps)
    assert sum(caps) / Z.MAX_IMPORT_LEVELS <= step * (1 + 1e-9) and step <= sum(
        caps
    ) / 64 * (1 + 1e-9)
    if all(c == round(c) for c in caps) and sum(caps) <= Z.MAX_IMPORT_LEVELS:
        assert 1.0 / step == pytest.approx(round(1.0 / step))  # whole MW stay exact


def test_odd_sizes_beside_profiled_units_give_the_same_on_both_routes(monkeypatch):
    """The route that sorts the hours once, and the direct one."""
    hours = np.arange(168)
    units = [
        replace(u, capacity_mw=c)
        for u, c in zip(_units(1.0), (2.4, 7.5, 7.5, 1.1234567))
    ]
    units += [
        C.CoptUnit(
            name=f"pv{i}",
            capacity_mw=3.3,
            q=0.05,
            basis="FOR",
            mttr_hours=6.0,
            profile=np.abs(np.sin(hours / (5.0 + i))),
        )
        for i in range(3)
    ]
    load = 6.0 * PROFILE
    binned = _screen(units, load)
    monkeypatch.setattr(C, "BIN_MIN_MIXED", 99)
    direct = _screen(units, load)
    assert binned["metrics"] == direct["metrics"] and binned["metrics"]["eue_mwh"] > 1.0
    eue = {r["name"]: r["delta_eue_mwh"] for r in direct["rows"]}
    assert {r["name"]: r["delta_eue_mwh"] for r in binned["rows"]} == pytest.approx(
        eue, rel=1e-9
    )
