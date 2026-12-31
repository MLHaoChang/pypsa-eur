"""
Issue 50: the plan's ride-through row and the outage check agree.

The hand case: critical load 10 MW, losses 0.2 MW, two gensets of 6 MW with
one out, so 4.2 MW are missing and 16.8 MWh over 4 h. A battery of 5 MW and
25 MWh with a lowest level of 10 % and a discharge efficiency of 0.95 must
hold 16.8/0.95 + 2.5 = 20.18 MWh; with 20 MWh it fails by 0.175 MWh.
``marginal_cost_storage`` makes stored energy cost something, so a solve
keeps no more than its rows ask.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest
from gridspine.static.outage_check import outage_check

from services.pypsa_service import PyPSAService
from services.solver import solve_rules
from services.solver.island import (
    IslandRefusal,
    island_extra_functionality,
    island_hourly,
)
from services.solver_service import SolverConfig
from tests.test_island_inputs_in_solve_fingerprint import island_file
from tests.test_island_rows import _BESS, _a, _genset, _island, _net, _p_nom, _solve

TOL = 1e-4
RULE = "ride_through_row_takes_more"
ETA, LEVEL = 0.95, 0.1
MUST_HOLD = 16.8 / ETA + 0.1 * 25.0  # 20.18 MWh


def _settings(scenarios=("planned",), *, losses=0.2):
    blocks = [1.0] * 10 if "ups_bridged" in scenarios else None
    units = {
        "bess": dict(_BESS),
        "crit": {"kind": "load", "critical": True},
        "g1": _genset(),
        "g2": _genset(),
    }
    island = _island(
        units=units, k=1, scenarios=scenarios, rocof=1e6, qss=1e6, blocks=blocks
    )
    island["requirements"]["values"]["island_loss_mw"] = losses
    return island


def _site(
    *,
    crit=10.0,
    level=LEVEL,
    cyclic=True,
    soc_init=0.0,
    size=5.0,
    max_hours=5.0,
    import_link=False,
):
    """``size`` None leaves the battery's size to the solve."""
    n = _net(
        crit=crit,
        gensets=[("g1", 6.0), ("g2", 6.0)],
        max_hours=max_hours,
        eta=ETA,
        cyclic=cyclic,
        soc_init=soc_init,
    )
    n.storage_units.at["bess", "marginal_cost_storage"] = 1.0
    if size is not None:  # still extendable, so the rows run; the bounds fix the size
        n.storage_units.loc["bess", ["p_nom_min", "p_nom_max"]] = size, size
    if level is not None:
        n.storage_units["e_min_pu"] = level
    if import_link:
        n.add("Bus", "upstream")
        n.generators.at["grid", "bus"] = "upstream"
        n.add("Link", "imp", bus0="upstream", bus1="site", p_nom=1000.0, efficiency=1.0)
        n.links["eh_role"] = "grid_import"
    return n


def _soc(n):
    return n.storage_units_t.state_of_charge["bess"]


def _check(n, island, **kw):
    unit, hourly = island_hourly(n, island, **kw)
    return outage_check(hourly, unit, sustained_h=4.0)


# ── the floor ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("level, must_hold", [(LEVEL, MUST_HOLD), (0.0, 16.8 / ETA)])
def test_the_row_keeps_the_lowest_level_in_the_battery(level, must_hold):
    n = _solve(_site(level=level), _settings())
    assert _soc(n).to_numpy() == pytest.approx(np.full(24, must_hold), abs=TOL)


def test_the_floor_scales_with_a_size_the_solve_chooses():
    """At 4 h: η·(4p − 0.4p) ≥ 16.8, so p = 4.912 MW (4.42 MW without the floor)."""
    n = _solve(_site(size=None, max_hours=4.0), _settings())
    p = _p_nom(n)
    assert p == pytest.approx(16.8 / (ETA * 3.6), abs=TOL)
    assert _soc(n).min() >= 16.8 / ETA + LEVEL * 4.0 * p - TOL


def _energy_row(n, island):
    """``{hour: {variable label: coefficient}}`` and the right sides of ``Island-energy``."""
    n.optimize.create_model()
    island_extra_functionality(island, delta_p_plus=10.0)(n, n.snapshots)
    row = n.model.constraints["Island-energy"]
    terms = []
    for labels, coeffs in zip(row.vars.values, row.coeffs.values):
        by_var: dict = {}
        for v, c in zip(labels, coeffs):
            if v >= 0 and c != 0:
                by_var[int(v)] = by_var.get(int(v), 0.0) + float(c)
        terms.append(by_var)
    p_nom = int(n.model.variables["StorageUnit-p_nom"].labels.values.ravel()[0])
    return terms, row.rhs.values.copy(), p_nom


def test_a_level_of_zero_leaves_the_seamless_row_as_it_was():
    """No column at all is the row before the floor term: the same variables,
    coefficients and right side, and no size in it. A level puts the size in."""
    island = _settings(("seamless",))
    before, rhs_before, p_nom = _energy_row(_site(level=None, size=None), island)
    zero, rhs_zero, _ = _energy_row(_site(level=0.0, size=None), island)
    assert zero == before and rhs_zero == pytest.approx(rhs_before)
    assert all(p_nom not in row for row in zero)
    held, rhs_held, _ = _energy_row(_site(level=LEVEL, size=None), island)
    assert [row[p_nom] for row in held] == pytest.approx([-ETA * LEVEL * 5.0] * 24)
    assert [{v: c for v, c in row.items() if v != p_nom} for row in held] == before
    assert rhs_held == pytest.approx(rhs_before)


def test_a_time_varying_lowest_level_is_refused():
    n = _site()
    n.storage_units_t["e_min_pu"] = pd.DataFrame({"bess": LEVEL}, index=n.snapshots)
    with pytest.raises(IslandRefusal, match="time-varying e_min_pu"):
        _solve(n, _settings())


# ── the losses ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "scenarios, missing",
    [
        (("planned",), 4.2),
        (("seamless",), 4.2),
        (("planned", "ups_bridged"), 4.2),
        (("ups_bridged",), 4.0),
    ],
)
def test_the_deficit_holds_the_losses_where_a_live_site_opens_the_tie(
    scenarios, missing
):
    # seamless reads the import step, and needs headroom for it: the size is the solve's
    n = _solve(_site(size=None, import_link=True), _settings(scenarios))
    rhs = n.model.constraints["Island-deficit-lower"].rhs.values
    # the row is d ≥ L + kU − G(fixed): 6 MW of U_max out of 12 MW fixed
    assert rhs == pytest.approx(np.full(24, missing))
    start = (
        10.2 * 15.0 / 3600.0 if "seamless" in scenarios else 0.0
    )  # load and losses until the gensets join
    must_hold = (missing * 4 + start) / ETA + LEVEL * 5.0 * _p_nom(n)
    assert _soc(n).to_numpy() == pytest.approx(np.full(24, must_hold), abs=TOL)
    _, hourly = island_hourly(n, _settings(scenarios))
    assert hourly["outage_lacks_mw"].to_numpy() == pytest.approx(missing)


# ── the solve rule ─────────────────────────────────────────────────────────


def _touched(tmp_path, *, level, scenarios, losses=None, cfg=None):
    raw = island_file()
    raw["requirements"]["scenarios"] = list(scenarios)
    if losses is None:
        raw["requirements"].pop("island_loss_mw", None)  # not stated: the assumed share
    else:
        raw["requirements"]["island_loss_mw"] = _a(losses)
    (tmp_path / "island_config.json").write_text(json.dumps(raw))
    ctx = PyPSAService.build_context()
    ctx.storage_dir, ctx.network = str(tmp_path), _site(level=level)
    ctx.solver_state["solver_config"] = cfg or SolverConfig(island_constraints=True)
    with PyPSAService.solving_context(ctx):
        return RULE in solve_rules.touching_in(ctx)


@pytest.mark.parametrize(
    "level, scenarios, losses, reached",
    [
        (LEVEL, ("seamless",), None, True),
        (0.0, ("seamless",), None, False),
        (None, ("seamless",), None, False),
        (0.0, ("planned",), None, True),  # losses: the assumed share of the peak
        (0.0, ("planned",), 0.2, True),
        (0.0, ("planned",), 0.0, False),
        (0.0, ("seamless", "planned"), 0.2, False),
        (0.0, ("ups_bridged",), 0.2, False),
        (LEVEL, ("planned",), 0.0, True),
    ],
)
def test_the_rule_reaches_the_plans_the_row_now_takes_more_from(
    tmp_path, level, scenarios, losses, reached
):
    assert (
        _touched(tmp_path, level=level, scenarios=scenarios, losses=losses) is reached
    )


@pytest.mark.parametrize(
    "cfg", [SolverConfig(), SolverConfig(island_constraints=True, mode="pf")]
)
def test_the_rule_does_not_reach_a_solve_without_island_rows(tmp_path, cfg):
    assert _touched(tmp_path, level=LEVEL, scenarios=("planned",), cfg=cfg) is False


# ── the plan and the check ─────────────────────────────────────────────────


def _as_stored(energy=20.0):
    """A plan solved without the island rows, the battery held at ``energy`` MWh."""
    n = _site()
    n.storage_units.at["bess", "p_nom_extendable"] = False
    n.storage_units.at["bess", "p_nom"] = 5.0
    n.storage_units_t.state_of_charge_set = pd.DataFrame(
        {"bess": energy}, index=n.snapshots
    )
    status, condition = n.optimize(solver_name="highs")
    assert (status, condition) == ("ok", "optimal")
    return n


def test_a_battery_left_too_empty_fails_by_hand():
    out = _check(_as_stored(), _settings())
    assert len(out) == 24 and set(out["verdict"]) == {"fail"}
    assert out["mwh_short"].to_numpy() == pytest.approx(0.175)
    assert out["mw_short"].to_numpy() == pytest.approx(0.0)


def test_the_hand_plan_solved_with_the_row_passes():
    out = _check(_solve(_site(), _settings()), _settings())
    assert len(out) == 24 and set(out["verdict"]) == {"pass"}


@pytest.mark.parametrize("cyclic", [True, False])
def test_a_plan_with_a_varying_load_solved_with_the_row_passes_every_hour(cyclic):
    """The stored energy follows the windows ahead up and down, so e(t) is
    below what hour t itself needs wherever the battery discharges in it."""
    crit = np.random.default_rng(50).uniform(3.0, 10.8, 24)
    n = _solve(_site(crit=crit, cyclic=cyclic, soc_init=22.0), _settings())
    assert np.ptp(_soc(n).to_numpy()) > 1.0
    out = _check(n, _settings())
    assert len(out) == 24 and set(out["verdict"]) == {"pass"}, out[
        out["verdict"] != "pass"
    ]


def test_a_seamless_plan_with_an_import_step_passes_every_hour_with_its_start():
    crit = np.random.default_rng(51).uniform(7.0, 10.8, 24)
    island = _settings(("seamless", "planned"))
    n = _solve(_site(crit=crit, size=None, max_hours=2.0, import_link=True), island)
    out = _check(n, island)
    assert len(out) == 48 and set(out["verdict"]) == {"pass"}, out[
        out["verdict"] != "pass"
    ]
    assert (out.loc[out["scenario"] == "seamless", "start_mwh"] > 0.0).all()
    assert (out.loc[out["scenario"] == "planned", "start_mwh"] == 0.0).all()


@pytest.mark.parametrize("energy", [20.0, 21.0])
def test_a_battery_split_over_two_campus_units_answers_as_the_whole_one(energy):
    n, island = _as_stored(energy), _settings(("seamless", "planned"))
    whole = _check(n, island)
    split = _check(n, island, unit_ids={"bess": [("B1", 0.3), ("B2", 0.7)]})
    assert set(whole["verdict"]) == {"fail" if energy == 20.0 else "pass"}
    pd.testing.assert_frame_equal(split, whole, check_exact=False, atol=1e-9)
