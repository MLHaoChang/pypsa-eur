"""A split storage with limits per period keeps its power, hours and C-rate together in each period (E1-21)."""

import math
import queue
import random
import threading

import pandas as pd
import pypsa
import pytest

from services import solver_service, validation_service
from services.pypsa_service import PyPSAService
from services.solver import split_storage as S
from services.vintage_service import set_bounds_for_asset, size_tolerance

CHARGER, DISCHARGER, CELLS = "cells charger", "cells discharger", "cells"
PARTS = {
    CHARGER: ("Link", "p_nom"),
    DISCHARGER: ("Link", "p_nom"),
    CELLS: ("Store", "e_nom"),
}


def _site(periods=(2030, 2035), loads=(20.0, 50.0), hours=(4.0, 4.0), years=5.0):
    """A site behind an extendable grid link, with dear local supply and a split battery."""
    n = pypsa.Network()
    n.set_snapshots(
        pd.MultiIndex.from_product(
            [list(periods), range(24)], names=["period", "timestep"]
        )
    )
    n.investment_periods = list(periods)
    n.investment_period_weightings["years"] = years
    n.investment_period_weightings["objective"] = years
    n.add("Carrier", ["AC", "bess", "gas"])
    n.add("Bus", ["grid", "site"], carrier="AC")
    n.add(
        "Generator",
        "market",
        bus="grid",
        carrier="gas",
        p_nom=500.0,
        marginal_cost=10.0,
    )
    n.add(
        "Generator",
        "local",
        bus="site",
        carrier="gas",
        p_nom=500.0,
        marginal_cost=900.0,
    )
    shape = [1.3 if 8 <= h <= 19 else 0.7 for h in range(24)]
    n.add(
        "Load",
        "load",
        bus="site",
        p_set=pd.Series([x * f for x in loads for f in shape], n.snapshots),
    )
    n.add(
        "Link",
        "imp",
        bus0="grid",
        bus1="site",
        carrier="AC",
        p_nom_extendable=True,
        p_nom_max=300.0,
        capital_cost=2e5,
    )
    n.add(
        "StorageUnit",
        CELLS,
        bus="site",
        carrier="bess",
        p_nom_extendable=True,
        p_nom_max=300.0,
        max_hours=4.0,
        efficiency_store=0.95,
        efficiency_dispatch=0.95,
        capital_cost=20.0,
        cyclic_state_of_charge=True,
    )
    S.migrate_storage_unit(n, CELLS)
    n.links.loc[[CHARGER, DISCHARGER], "p_nom_max"] = 300.0
    n.stores.loc[CELLS, ["e_nom_max", "min_hours", "max_hours"]] = [900.0, *hours]
    n.stores.loc[CELLS, "c_rate_max"] = 1.0 / hours[0]
    return n


def _limit(n, name, *highest, lowest=None):
    cls = "Link" if name in n.links.index else "Store"
    set_bounds_for_asset(
        n,
        cls,
        name,
        {
            str(p): {
                "p_nom_max": hi,
                **({"p_nom_min": lowest} if lowest is not None else {}),
            }
            for p, hi in zip(n.investment_periods, highest)
            if hi is not None
        },
    )


def _solve(n, **cfg):
    PyPSAService.set_network(n)
    log = queue.SimpleQueue()
    status, condition = solver_service.run_simulation(
        solver_service.SolverConfig(
            multi_investment_periods=True,
            investment_periods=list(n.investment_periods),
            voll=0.0,
            **cfg,
        ),
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        log,
        state_update=lambda **kw: None,
    )
    lines = []
    while not log.empty():
        lines.append(str(log.get()))
    return status, condition, lines


def _issues(n):
    return {
        (i.code, i.name): i.message
        for i in validation_service.validate_for_run(n, solver_service.SolverConfig())
        if i.code.startswith("split_storage")
    }


def _standing(n, name, period):
    """The size of one part in one period, read from the stored result alone; None without any asset."""
    cls, nom = PARTS[name]
    frame = n.components[cls].static
    staged = (n.meta.get("vintage_results", {}).get(cls) or {}).get(name)
    if not staged or staged.get("source"):
        return float(frame.at[name, f"{nom}_opt"])
    sizes = [
        e["p_nom_opt"]
        for e in staged["periods"]
        if e["build_year"] <= period < e["build_year"] + e["lifetime"]
    ]
    return sum(sizes) + staged["initial_capacity"] if sizes else None


def _holds(n, hours=(4.0, 4.0)):
    """Every limit in every period, on the stored sizes; returns the cells of each period."""
    out = []
    for period in n.investment_periods:
        ch, dis, cells = (_standing(n, x, period) for x in PARTS)
        assert ch == pytest.approx(0.95 * dis, abs=2e-3)
        assert hours[0] * ch - 5e-3 <= cells <= hours[1] * ch + 5e-3
        out.append(cells)
    return out


MODES = [
    {},
    {"solve_strategy": "myopic"},
    {"solve_strategy": "myopic", "lf_aggregate_future": True},
]
BATTERY = {CHARGER: (12.0, 20.0), DISCHARGER: (12.0, 20.0), CELLS: (40.0, 200.0)}


@pytest.mark.parametrize("cfg", MODES)
@pytest.mark.parametrize(
    "limits",
    [
        {"imp": (30.0, 140.0), **BATTERY},
        {"imp": (19.0, 40.0), **BATTERY},
        {CELLS: (40.0, 200.0)},
        {CHARGER: (12.0, 20.0)},
        {DISCHARGER: (12.0, 20.0)},
    ],
)
def test_the_battery_holds_together_in_each_period(limits, cfg):
    n = _site()
    for name, highest in limits.items():
        _limit(n, name, *highest)
    status, condition, lines = _solve(n, **cfg)
    assert status == "ok", (condition, lines[-5:])
    assert _holds(n)[-1] > 1.0
    assert not any("stored sizes break" in x for x in lines)


@pytest.mark.parametrize("cfg", MODES)
def test_random_limits_hold_in_each_period(cfg):
    rng = random.Random(21)
    solved = 0
    for _ in range(12):
        hours = (rng.uniform(0.5, 3.0), rng.uniform(3.0, 8.0))
        n = _site(periods=(2030, 2035, 2040), loads=(20.0, 35.0, 50.0), hours=hours)
        for name in ("imp", *PARTS):
            if rng.random() < 0.7:
                scale = 4.0 if name == CELLS else 1.0
                _limit(n, name, *(rng.uniform(5.0, 40.0) * scale for _ in range(3)))
        status, condition, _lines = _solve(n, **cfg)
        assert status == "ok", condition
        solved += sum(x > 0.1 for x in _holds(n, hours))
    assert solved > 12  # the cases build batteries, so the limits were at work


def test_a_look_ahead_is_not_held_at_0_by_cells_it_has_not_decided_yet():
    """2030 needs the battery most. Its look ahead sees 2035 without cells, because those are decided in 2035."""
    n = _site()
    n.stores.loc[CELLS, ["build_year", "lifetime"]] = [2030, 5.0]
    n.loads_t.p_set.loc[(2035, slice(None)), "load"] *= 0.3
    _limit(n, CELLS, 200.0, 200.0)
    status, condition, _lines = _solve(n, **MODES[2])
    assert status == "ok", condition
    ch, dis = _standing(n, CHARGER, 2030), _standing(n, DISCHARGER, 2030)
    assert ch > 1.0 and ch == pytest.approx(0.95 * dis, abs=2e-3)
    for period in (2030, 2035):
        assert _standing(n, CELLS, period) == pytest.approx(4.0 * ch, abs=5e-3)


@pytest.mark.parametrize("cfg", MODES)
@pytest.mark.parametrize("c_rate, shortest", [(1.0, 4.0), (0.2, 5.0)])
def test_short_peaks_meet_the_minimum_hours_or_the_c_rate(c_rate, shortest, cfg):
    """One dear hour a day and priced cells: the plan wants as few hours as it may have."""
    n = _site(hours=(4.0, 8.0))
    n.stores.loc[CELLS, ["c_rate_max", "capital_cost"]] = [c_rate, 5000.0]
    n.links.loc["imp", ["p_nom_extendable", "p_nom"]] = [False, 30.0]
    spike = [60.0 if h == 12 else 20.0 for h in range(24)] * 2
    n.loads_t.p_set["load"] = pd.Series(spike, n.snapshots)
    _limit(n, CELLS, 40.0, 200.0)
    _limit(n, CHARGER, 100.0, 100.0)
    status, condition, _lines = _solve(n, **cfg)
    assert status == "ok", condition
    ch, cells = _standing(n, CHARGER, 2030), _standing(n, CELLS, 2030)
    assert ch > 1.0 and cells == pytest.approx(shortest * ch, abs=1e-2)


def test_a_battery_without_limits_per_period_keeps_its_rows():
    seen = {}
    for staged_import in (False, True):
        n = _site()
        if staged_import:
            _limit(n, "imp", 19.0, 40.0)
        status, condition, _ = _solve(n)
        assert status == "ok", condition
        seen[staged_import] = {
            c for c in n.model.constraints if c.startswith("split_storage")
        }
        _holds(n)
    rows = {
        f"split_storage_{kind}-cells"
        for kind in ("tie", "min_hours", "max_hours", "c_rate")
    }
    assert seen == {False: rows, True: rows}


def test_periods_with_the_same_assets_share_their_rows():
    n = _site()
    _limit(n, CELLS, 40.0, None)
    assert _solve(n)[0] == "ok"
    assert {
        c.rsplit("-", 1)[1]
        for c in n.model.constraints
        if c.startswith("split_storage")
    } == {"2030"}


# ── parts that end or are not built yet ──────────────────────────────────────


@pytest.mark.parametrize("cfg", MODES)
def test_only_the_cells_that_still_stand_count(cfg):
    """Cells of 2030 with a life of 5 years are gone in 2035: the power of 2035 leans on the new ones alone."""
    n = _site()
    n.stores.loc[CELLS, ["build_year", "lifetime"]] = [2030, 5.0]
    _limit(n, CELLS, 200.0, 8.0)
    status, condition, _ = _solve(n, **cfg)
    if (
        cfg == MODES[1]
    ):  # the converters of 2030 are built by then, and 8 MWh of cells are too few for them
        assert (
            status == "error"
            and "in 2035" in condition
            and "cells hold 0–8 MWh" in condition
        )
        return
    assert status == "ok", condition
    ch, cells = _standing(n, CHARGER, 2035), _standing(n, CELLS, 2035)
    assert cells <= 8.0 + 1e-6 and cells == pytest.approx(4.0 * ch, abs=5e-3)


@pytest.mark.parametrize(
    "highest, lifetime, grid, line",
    [
        (
            (200.0, None),
            5.0,
            22.0,
            "no storage in 2035: its cells have reached the end of their life",
        ),
        (
            (None, 200.0),
            math.inf,
            55.0,
            "no storage in 2030: its cells are not built yet",
        ),
    ],
)
@pytest.mark.parametrize("cfg", MODES)
def test_a_period_without_cells_is_named_and_the_converters_stay_tied(
    highest, lifetime, grid, line, cfg
):
    n = _site()
    n.stores.loc[CELLS, ["build_year", "lifetime"]] = [2030, lifetime]
    n.links.loc["imp", ["p_nom_extendable", "p_nom"]] = [False, grid]
    _limit(n, CELLS, *highest)
    assert line in _issues(n)[("split_storage_gap", CELLS)]
    status, condition, lines = _solve(n, **cfg)
    assert status == "ok", condition
    assert any(line in x for x in lines)
    ch, dis = _standing(n, CHARGER, 2030), _standing(n, DISCHARGER, 2030)
    assert ch == pytest.approx(0.95 * dis, abs=2e-3)
    if (
        highest[0] is not None or not cfg
    ):  # a myopic 2030 without cells has no use for converters
        assert ch > 1.0


def test_cells_without_a_build_year_stand_as_long_as_the_solve_lets_them():
    """A life of 5 years from year 0 ends before the first period; the solve then keeps the cells to the end."""
    n = _site()
    n.stores.loc[CELLS, "lifetime"] = 5.0
    _limit(n, CELLS, 200.0, 8.0)
    assert not _issues(n)
    assert _solve(n)[0] == "ok"
    assert _standing(n, CELLS, 2035) > 8.0
    _holds(n)


def test_a_part_that_stands_at_size_0_holds_the_others_at_0():
    n = _site()
    _limit(n, CELLS, 0.0, 200.0)
    assert not _issues(n)
    status, condition, _ = _solve(n)
    assert status == "ok", condition
    assert _standing(n, CHARGER, 2030) == pytest.approx(0.0, abs=1e-3)


# ── sizes that cannot hold ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    "limits, lowest, why",
    [
        (
            {CHARGER: (12.0, 20.0), CELLS: (10.0, 10.0)},
            5.0,
            "in 2030 its power is 5–12 MW and its cells hold 5–10 MWh",
        ),
        ({CHARGER: (5.0, 5.0), CELLS: (900.0, 900.0)}, 0.0, None),
        ({CHARGER: (12.0, 12.0), DISCHARGER: (1.0, 1.0)}, 10.0, "both must be equal"),
    ],
)
def test_limits_that_leave_no_size_are_named_before_the_solve(limits, lowest, why):
    n = _site()
    for name, highest in limits.items():
        _limit(n, name, *highest, lowest=min(lowest, *highest))
    said = _issues(n).get(("split_storage_sizes", CELLS))
    assert (said is None) if why is None else (why in said)


def test_built_sizes_that_break_a_limit_stop_the_run_by_name():
    """The check in the solve itself, for what validation cannot see: 30 MW stand already."""
    n = _site()
    _limit(n, CELLS, 10.0, 10.0)
    n.links.loc[CHARGER, ["p_nom_extendable", "p_nom"]] = [False, 28.5]
    n.links.loc[DISCHARGER, ["p_nom_extendable", "p_nom"]] = [False, 30.0]
    status, condition, _ = _solve(
        n,
    )
    assert status == "error"
    assert "in 2030" in str(
        _issues(n)[("split_storage_sizes", CELLS)]
    ) and "minimum of 4 h" in str(_issues(n))


def test_a_chain_of_three_periods_runs_through_on_slightly_different_sizes(monkeypatch):
    """Each period reads what the last one built, here 0.2 kW off, as a stored result can be."""
    from services.solver import myopic

    real = myopic._freeze_period_capacities

    def off(n, *args):
        built = (n.links.index == f"{CHARGER}@2030") & n.links["p_nom_extendable"]
        n.links.loc[built, "p_nom_opt"] += 2e-4
        return real(n, *args)

    monkeypatch.setattr(myopic, "_freeze_period_capacities", off)
    n = _site(periods=(2030, 2035, 2040), loads=(20.0, 35.0, 50.0))
    for name in (CHARGER, DISCHARGER):
        _limit(
            n, name, 7.77777, 0.0, 0.0
        )  # later periods may add nothing: only the built sizes are left
    _limit(n, CELLS, 200.0, 0.0, 0.0)
    status, condition, lines = _solve(n, solve_strategy="myopic")
    assert status == "ok", (condition, lines[-5:])
    assert _holds(n)[-1] > 1.0


@pytest.mark.parametrize(
    "sizes, most",
    [((100.0,), 1e-3), ((1000.0, 5.0), 1e-2), ((0.0014,), 1.5e-5), ((), 1e-6)],
)
def test_the_tolerance_follows_the_size(sizes, most):
    assert size_tolerance(*sizes) == pytest.approx(most, rel=0.1)


# ── the check after the solve, and what stays refused ────────────────────────


def test_a_stored_plan_that_does_not_hold_together_is_no_result(monkeypatch):
    n = _site()
    _limit(n, CELLS, 40.0, 200.0)
    real = S._add_stage_rows

    def without_rows(n, emit, s, snapshots, limits, held):
        before = set(n.model.constraints)
        real(n, emit, s, snapshots, limits, held)
        for name in set(n.model.constraints) - before:
            n.model.remove_constraints(name)
        return 0

    monkeypatch.setattr(S, "_add_stage_rows", without_rows)
    status, condition, _ = _solve(n)
    assert status == "error" and condition.startswith(
        "split_storage_check: cells: in 2030"
    )


def _smoothing(n):
    from services.solver.envelope_floors import tag_store

    tag_store(n, CELLS, smoothing_tier=True)


def _oversize(n):
    from services.solver.pcs_statcom import tag_pcs

    tag_pcs(n, CELLS, r=0.2, capital_cost=1.0)


def _grid_forming(n):
    from services.solver.sizing_cuts import tag_cuts, tag_gfm

    tag_gfm(n, CELLS)
    tag_cuts(n, "imp", {"gfm_mva_min": 1.0})


@pytest.mark.parametrize(
    "switch, feature",
    [
        (_smoothing, "the smoothing or backup reserve"),
        (_oversize, "the converter's reactive power oversize"),
        (_grid_forming, "the grid-readiness sizing limits"),
    ],
)
def test_a_feature_that_sizes_one_asset_only_is_named(switch, feature):
    n = _site()
    switch(n)
    assert ("split_storage_stages", CELLS) not in _issues(n)
    _limit(n, CHARGER, 12.0, 20.0)
    assert feature in _issues(n)[("split_storage_stages", CELLS)]


def test_only_a_plan_with_such_a_battery_reads_out_of_date():
    from services.solver import solve_rules

    def reached(n):
        return "split_storage_per_period" in solve_rules.touching(n, None)

    n = _site()
    _limit(n, "imp", 19.0, 40.0)
    assert not reached(n)
    _limit(n, CELLS, 40.0, 200.0)
    assert reached(n)
