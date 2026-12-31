# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Planned stops of process units reach the solves that do not go through ``run_simulation`` (task 83, PR 1b):
the island check, the sizing loop, the island variants and the binary operational check.

A unit with on/off states has a start-up cost here, so without the status rows the solve would leave it on through
the stop (0 MW is free there) and save the start after it."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy import island_survival as IS
from services.adequacy import planned_stops as S
from services.adequacy import sizing_loop_runner as slr
from services.adequacy.ram_inputs import Window
from services.solver import island as I
from services.solver import process_uc as PU
from services.solver_service import SolverConfig
from tests.test_island_rows import _island, _net
from tests.test_island_survival import T, _own_solve
from tests.test_island_survival import _island as _template_island
from tests.test_planned_stops_in_plan import _site
from tests.test_sizing_loop_runner import _config, _inputs, _weak_flat_d

ON_OFF = dict(committable=True, p_min_pu=0.4, start_up_cost=1000.0)


@pytest.fixture(autouse=True)
def _link_ports_stay_in_their_test():
    """As in test_island_survival: PyPSA keeps one Link attribute table for the whole process."""
    defaults = pypsa.Network().components.links.defaults
    before = set(defaults.index)
    yield
    defaults.drop(index=[a for a in defaults.index if a not in before], inplace=True)


def _add_mill(n, bus: str, **unit) -> None:
    """A mill of 1 MW on ``bus`` that fills a stock for a contract; a dear other source keeps every case feasible."""
    n.add("Bus", "concentrate", carrier="ore")
    n.add("Link", "mill", bus0=bus, bus1="concentrate", p_nom=1.0, efficiency=10.0, **unit)  # fmt: skip
    n.links["eh_process"] = n.links.index == "mill"
    n.add("Generator", "bought", bus="concentrate", p_nom=100.0, marginal_cost=1e4)
    n.add("Store", "stockpile", bus="concentrate", e_nom=1e5, e_cyclic=True)
    n.add("Load", "contract", bus="concentrate", p_set=5.0)


def _stop(n, first: int, end: int) -> None:
    """A stop of the mill on the snapshots ``first`` to ``end`` (one past the last)."""
    ts = n.snapshots[first]
    hour = int((ts - pd.Timestamp(year=ts.year, month=1, day=1)) / pd.Timedelta("1h"))
    S.carry(n, [Window("mill", hour, hour + end - first)])


def _seen(m) -> dict:
    """What a solved network ``m`` had in it: the flow, the states, the mask and the series."""
    status = m.links_t.status
    return {
        "p0": m.links_t.p0["mill"].copy(),
        "status": status["mill"].copy() if "mill" in status.columns else None,
        "placed": S.placed(m).get("mill"),
        "p_max_pu": m.links_t.p_max_pu.get("mill"),
    }


def _assert_stopped(seen: dict, first: int, end: int, on_off: bool) -> None:
    hours = slice(first, end)
    assert seen["placed"] is not None, "no mask in the network at the solve"
    assert np.flatnonzero(seen["placed"]).tolist() == list(range(first, end))
    assert seen["p_max_pu"].iloc[hours].eq(0.0).all()
    assert seen["p0"].iloc[hours].abs().max() == pytest.approx(0.0, abs=1e-7)
    assert seen["p0"].drop(seen["p0"].index[hours]).max() > 0.0
    if on_off:
        assert seen["status"].iloc[hours].abs().max() == pytest.approx(0.0, abs=1e-7)


@pytest.mark.live_solve
@pytest.mark.parametrize("unit", [{}, ON_OFF], ids=["plain", "on-off"])
def test_the_island_check_solves_with_the_stop(unit):
    n = T.BUILDERS["eh_microgrid"]()
    bus = str(n.buses.index[n.buses.carrier == "AC"][0])
    _add_mill(n, bus, **unit)
    # The template's week stands for the year, so no stop has a date in it: here each hour stands for itself.
    n.snapshot_weightings.loc[:, "generators"] = 1.0
    first, end = 10, 16
    _stop(n, first, end)
    _own_solve(n, "eh_microgrid")
    seen = {}

    def solve(c, extra_functionality, **kw):
        got = IS._solve(c, extra_functionality, **kw)
        seen.update(_seen(c))
        return got

    out = IS.survival(n, _template_island("eh_microgrid"), solve=solve)
    assert out["solver"] == {"status": "ok", "condition": "optimal"}, out["reason"]
    _assert_stopped(seen, first, end, bool(unit))
    assert S.placed(n) == {} and "mill" not in n.links_t.p_max_pu.columns


@pytest.mark.live_solve
@pytest.mark.parametrize("unit", [{}, ON_OFF], ids=["plain", "on-off"])
def test_every_island_variant_solves_with_the_stop(unit):
    n = _net()
    _add_mill(n, "site", **unit)
    _stop(n, 10, 16)
    seen = []

    def solve(m, extra_functionality, **kw):
        got = I._default_solve(m, extra_functionality, **kw)
        seen.append(_seen(m))
        return got

    out = I.island_study(n, _island(), solve=solve)
    assert [v["status"] for v in out["variants"].values()] == ["ok", "ok"], out
    assert len(seen) == 2  # the baseline and the one scenario
    for one in seen:
        _assert_stopped(one, 10, 16, bool(unit))
    assert S.placed(n) == {} and "mill" not in n.links_t.p_max_pu.columns


@pytest.mark.live_solve
@pytest.mark.parametrize("unit", [{}, ON_OFF], ids=["plain", "on-off"])
def test_a_round_of_the_sizing_loop_solves_with_the_stop(unit, monkeypatch):
    n = _weak_flat_d()
    hours, first, end = 8, 3, 5
    n.set_snapshots(n.snapshots[:hours])
    load = {a: n.loads_t[a].to_numpy().copy() for a in ("p_set", "q_set")}
    n.set_snapshots(pd.date_range("2030-01-01", periods=hours, freq="h"))
    for attr, values in load.items():
        n.loads_t[attr] = pd.DataFrame(values, n.snapshots, ["gpu"])
    n.snapshot_weightings.loc[:, "objective"] = 8760 / hours
    _add_mill(n, "mv", **unit)
    _stop(n, first, end)
    at_the_call = []
    accessor = type(n.optimize)
    real = accessor.__call__

    def capture(self, *a, **kw):
        at_the_call.append(S.placed(self._n).get("mill"))
        return real(self, *a, **kw)

    monkeypatch.setattr(accessor, "__call__", capture)
    got = slr.solve_once(
        n, _config(), _inputs(), {"cuts": {}, "frozen": {}}, reduce=False
    )
    assert got["status"] == "ok", got["condition"]
    assert at_the_call and all(m is not None for m in at_the_call)
    solved = got["network"]
    p0 = solved.links_t.p0["mill"]
    assert p0.iloc[first:end].abs().max() == pytest.approx(0.0, abs=1e-7)
    assert p0.drop(p0.index[first:end]).max() > 0.0
    if unit:
        assert solved.links_t.status["mill"].iloc[first:end].abs().max() == (
            pytest.approx(0.0, abs=1e-7)
        )
    # The copy's series are given back after the round; the input network never had them.
    for m in (solved, n):
        assert S.placed(m) == {} and "mill" not in m.links_t.p_max_pu.columns


def _binary_check_of(n) -> list:
    """Plan ``n`` with its stops as ``run_simulation`` does, then check it while the mask is still in it; what
    each solve of the check had."""
    undo = S.apply(n)
    status, condition = n.optimize(
        solver_name="highs",
        linearized_unit_commitment=True,
        extra_functionality=S.wrap_lp(n, None),
        multi_investment_periods=isinstance(n.snapshots, pd.MultiIndex),
    )
    assert (status, condition) == ("ok", "optimal")
    seen = []

    def solve(m, sns, multi, cfg, opts, kw):
        got = PU._solve_window(m, sns, multi, cfg, opts, kw)
        assert got[0] == "ok", got
        seen.append(
            {
                "uc": "lin" if kw else "bin",
                "period": sns[0][0] if multi else None,
                "p0": m.links_t.p0["mill"].loc[sns],
                "status": m.links_t.status["mill"].loc[sns],
            }
        )
        return got

    check = PU.binary_check(n, SolverConfig(), solve=solve)
    undo()
    assert check["status"] == "ok", check["periods"]
    return seen


def _assert_off(one: dict, first: int, end: int) -> None:
    hours = slice(first, end)
    where = f"{one['uc']} solve, period {one['period']}"
    assert one["p0"].iloc[hours].abs().max() == pytest.approx(0.0, abs=1e-7), where
    assert one["status"].iloc[hours].abs().max() == pytest.approx(0.0, abs=1e-7), where
    assert one["p0"].drop(one["p0"].index[hours]).max() > 0.0, where


@pytest.mark.live_solve
def test_both_solves_of_the_binary_check_hold_the_unit_off_in_the_stop():
    n = _site(**ON_OFF)
    S.carry(n, [Window("mill", 20, 30)])
    seen = _binary_check_of(n)
    assert [s["uc"] for s in seen] == ["lin", "bin"]
    for one in seen:
        _assert_off(one, 20, 30)


@pytest.mark.live_solve
def test_the_binary_check_holds_the_unit_off_in_the_stop_of_a_later_period():
    """The second period's check solves a copy whose snapshots start at that period."""
    n = _site(24, **ON_OFF)
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2040], n.snapshots]))
    n.investment_periods = [2030, 2040]
    S.carry(n, [Window("mill", 8, 14)])
    seen = _binary_check_of(n)
    assert [(s["period"], s["uc"]) for s in seen] == [
        (2030, "lin"),
        (2030, "bin"),
        (2040, "lin"),
        (2040, "bin"),
    ]
    for one in seen:
        _assert_off(one, 8, 14)


@pytest.mark.live_solve
def test_the_binary_check_holds_the_stop_where_it_is_when_the_periods_differ():
    """The second period's snapshots start six hours later, so the same dates are six positions earlier in it."""
    n = _site(48, **ON_OFF)
    first = pd.date_range("2030-01-01", periods=24, freq="h")
    second = first + pd.Timedelta("6h")
    n.set_snapshots(
        pd.MultiIndex.from_arrays([[2030] * 24 + [2040] * 24, first.append(second)])
    )
    n.investment_periods = [2030, 2040]
    S.carry(n, [Window("mill", 8, 14)])
    seen = _binary_check_of(n)
    assert len(seen) == 4
    for one in seen:
        _assert_off(one, *((8, 14) if one["period"] == 2030 else (2, 8)))
        if one["period"] == 2040:
            # After the stop the cheap mill runs again: nothing may hold it off there.
            assert one["p0"].iloc[8:14].min() > 0.0, f"{one['uc']} solve, period 2040"
