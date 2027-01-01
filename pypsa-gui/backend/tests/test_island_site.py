"""The critical loads of an islanded site are served over its own links and lines (E1-60). Every answer is by hand."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from services.adequacy import island_survival
from services.solver import island_site, line_losses
from services.solver.island import IslandRefusal, island_extra_functionality
from tests.test_island_rows import (
    _BESS,
    TOL,
    _a,
    _genset,
    _island,
    _net,
    _p_nom,
    _solve,
)

CRIT = {"kind": "load", "critical": True}


def _behind(efficiency=1.0, p_nom=100.0, hall="AC", **kw):
    """10 MW of critical load in the hall, behind a feeder; the battery, and the gensets, on the site's main bus. The
    grid reaches the hall by itself, so only the island needs the feeder."""
    n = _net(**kw)
    n.add("Bus", "hall", carrier=hall)
    n.loads.loc["crit", "bus"] = "hall"
    n.add("Generator", "grid-2", bus="hall", p_nom=1000.0, marginal_cost=10.0)
    if p_nom is not None:
        n.add(
            "Link",
            "feeder",
            bus0="site",
            bus1="hall",
            efficiency=efficiency,
            p_nom=p_nom,
        )
    return n


def _with(*gensets, k=0, more=(), **kw):
    units = {"bess": dict(_BESS), "crit": dict(CRIT)}
    units |= {g: _genset() for g in gensets} | {b: dict(_BESS) for b in more}
    return _island(units=units, k=k, **kw)


@pytest.mark.parametrize("max_hours, mw", [(2.0, 40 / 0.98 / 2), (8.0, 10 / 0.98)])
def test_a_load_behind_a_feeder_needs_its_losses_as_well(max_hours, mw):
    n = _solve(_behind(0.98, max_hours=max_hours), _island())
    assert _p_nom(n) == pytest.approx(mw, abs=TOL)


def test_a_site_on_one_bus_keeps_its_rows():
    n = _solve(_net(), _island())
    assert not [c for c in n.model.constraints if c.startswith("Site-")]
    assert "Island-deficit-lower" in n.model.constraints


def test_a_feeder_below_its_load_is_refused_by_name():
    with pytest.raises(
        IslandRefusal, match="at most 8 MW can reach bus “hall”.*“crit” needs 10 MW"
    ):
        _solve(_behind(p_nom=8.0), _island())


def test_the_plan_sizes_the_feeder_too():
    n = _behind(0.98)
    n.links.loc["feeder", ["p_nom", "p_nom_extendable", "capital_cost"]] = [
        0.0,
        True,
        1.0,
    ]
    n = _solve(n, _island())
    assert n.links.at["feeder", "p_nom_opt"] == pytest.approx(10 / 0.98, abs=TOL)


def test_two_loads_share_the_feeder():
    n = _behind(p_nom=14.0, max_hours=8.0)
    n.add("Load", "crit-2", bus="hall", p_set=5.0)
    island = _island(
        units={"bess": dict(_BESS), "crit": dict(CRIT), "crit-2": dict(CRIT)}
    )
    with pytest.raises(
        IslandRefusal, match="at most 14 MW.*“crit”, “crit-2” need 15 MW"
    ):
        _solve(n, island)
    n.links.loc["feeder", "p_nom"] = 15.0
    assert _p_nom(_solve(n, island)) == pytest.approx(15.0, abs=TOL)


@pytest.mark.parametrize(
    "how", ["no way", "one way", "process", "grid", "off", "size 0"]
)
def test_a_load_that_no_source_can_reach_is_refused_by_name(how):
    n = _behind(p_nom=None if how == "no way" else 0.0 if how == "size 0" else 100.0)
    if how == "one way":
        n.links.loc["feeder", ["bus0", "bus1"]] = ["hall", "site"]
    if how == "process":
        n.links["eh_process"] = True
    if how == "grid":
        n.links["eh_role"] = "grid_import"
    if how == "off":
        n.links["active"] = False
    with pytest.raises(IslandRefusal, match="can reach the critical load “crit”"):
        _solve(n, _island())


@pytest.mark.parametrize("how", ["electrolyser", "process", "unknown bus"])
def test_the_check_names_the_load_that_only_such_a_way_reaches(how):
    n = _behind(max_hours=8.0)
    if how == "electrolyser":
        n.links["eh_role"] = "electrolyser"
    if how == "process":
        n.links["eh_process"] = True
    if how == "unknown bus":
        n.buses.loc["site", "carrier"] = "sludge"
    text = "can reach the critical load “crit”"
    with pytest.raises(IslandRefusal, match=text):
        _solve(n.copy(), _island())
    n.optimize(solver_name="highs")
    n.storage_units["p_nom_opt"] = 100.0
    out = island_survival.survival(n, _island())
    assert out["state"] == island_survival.FAILS and text in out["reason"]


def test_a_chiller_needs_a_third_of_the_cooling_it_gives():
    n = _behind(3.0, hall="cooling", max_hours=2.0)
    n.loads["p_set"] = n.loads["p_set"].where(n.loads.index != "crit", 3.0)
    n.loads_t.p_set = n.loads_t.p_set.drop(columns="crit", errors="ignore")
    solved = _solve(n, _island())
    given = solved.model.solution["Island-deficit"]
    assert given.max().item() == pytest.approx(1.0, abs=TOL)


def test_a_link_with_another_role_is_a_way():
    n = _behind(0.98, max_hours=8.0)
    n.links["eh_role"] = "transformer"
    assert _p_nom(_solve(n, _island())) == pytest.approx(10 / 0.98, abs=TOL)


@pytest.mark.parametrize(
    "hall, efficiency", [("DC", 0.95), ("low voltage", 0.95), ("cooling", 4.0)]
)
def test_a_rectifier_and_a_chiller_are_ways(hall, efficiency):
    n = _solve(_behind(efficiency, hall=hall, max_hours=8.0), _island())
    # The grid-forming MVA counts the load itself: 10 MW at a power factor of 0.95.
    assert _p_nom(n) == pytest.approx(max(10 / efficiency, 9.5), abs=TOL)


def test_a_link_that_runs_both_ways_loses_both_ways():
    n = _behind(0.98, max_hours=8.0)
    n.links.loc["feeder", ["bus0", "bus1", "p_min_pu"]] = ["hall", "site", -1.0]
    assert _p_nom(_solve(n, _island())) == pytest.approx(10 / 0.98, abs=TOL)


@pytest.mark.parametrize("empty, sources", [("bus1", "bus2"), ("bus2", "bus1")])
def test_a_link_with_an_output_that_leads_nowhere_does_not_run_backwards(
    empty, sources
):
    """The load stands at ``bus0``, the sources at one output, and nothing at the other. Backwards the link would
    have to draw power at the empty output as well, so nothing reaches the load: never "survives"."""
    n = _behind(0.98, max_hours=8.0)
    n.add("Bus", "yard")
    n.links.loc["feeder", ["bus0", "p_min_pu", "efficiency2"]] = ["hall", -1.0, 0.98]
    n.links.loc["feeder", [empty, sources]] = ["yard", "site"]
    ends = island_site.branches(n, None, set(), {"site"}, {"hall"})
    assert len(ends["Link", "feeder"]) == 2  # the dead end is left out of the ways
    ways = island_site._Ways(n, n.snapshots, ends)
    assert (ways.back["feeder"] == 0.0).all()
    with pytest.raises(IslandRefusal):
        _solve(n, _island())


def _two_halls(feeder=4.0, **kw):
    """One genset in the hall with the load, two on the main bus, a small feeder between them, the battery in the hall."""
    n = _behind(gensets=[("a", 10.0), ("b", 10.0), ("c", 10.0)], p_nom=feeder, **kw)
    n.generators.loc["c", "bus"] = "hall"
    n.storage_units.loc["bess", "bus"] = "hall"
    return n


def test_the_lost_genset_may_be_the_one_behind_the_small_feeder():
    """In the sum, 20 of 30 MW are left for 10 MW. Without the genset in the hall only 4 MW arrive there: the battery
    gives 6 MW for 4 h, so 12 MW at 2 h."""
    n = _solve(_two_halls(), _with("a", "b", "c", k=1))
    assert _p_nom(n) == pytest.approx(12.0, abs=TOL)
    assert (
        _p_nom(_solve(_two_halls(feeder=10.0), _with("a", "b", "c", k=1))) < 12.0 - TOL
    )


def test_a_load_that_only_the_lost_genset_reaches_is_refused_by_name():
    n = _two_halls()
    n.links.loc["feeder", ["bus0", "bus1"]] = ["hall", "site"]
    n.storage_units.loc["bess", "bus"] = "site"
    with pytest.raises(
        IslandRefusal,
        match="only generators on “hall” can reach the critical load “crit”.*one unit",
    ):
        _solve(n, _with("a", "b", "c", k=1))


def test_a_bus_with_sized_gensets_alone_counts_its_lost_unit_in_the_sum_and_says_so():
    said = []
    n = _two_halls()
    n.generators.loc["c", ["p_nom_extendable", "capital_cost", "p_nom_max"]] = [
        True,
        10.0,
        50.0,
    ]
    units = {"bess": dict(_BESS), "crit": dict(CRIT), "a": _genset(), "b": _genset()}
    island = _island(units=units | {"c": _genset(unit_mw=_a(10.0))}, k=1)
    _solve(n, island, emit=said.append)
    assert n._island_facts["only_in_the_sum"] == ["hall"]
    assert "not at bus “hall”" in said[-1]


def test_a_full_battery_does_not_stand_in_for_an_empty_one_behind_a_small_feeder():
    """4 of the 10 MW arrive from the large battery; the other 6 MW for 4 h need 24 MWh in the hall."""
    n = _behind(p_nom=4.0)
    n.add(
        "StorageUnit",
        "big",
        bus="site",
        p_nom=100.0,
        max_hours=8.0,
        cyclic_state_of_charge=True,
    )
    n.storage_units.loc["bess", "bus"] = "hall"
    n = _solve(n, _with(more=["big"], rt=["bess", "big"]))
    assert _p_nom(n) == pytest.approx(12.0, abs=TOL)


def _over_lines(load, r=0.0, **kw):
    """Reactance 1 Ohm straight to the hall, 2 Ohm over the yard: two thirds and one third."""
    n = _behind(p_nom=None, crit=load, max_hours=8.0, **kw)
    n.buses["v_nom"] = 20.0
    n.add("Bus", "yard", v_nom=20.0)
    for name, a, b in (
        ("ab", "site", "hall"),
        ("ac", "site", "yard"),
        ("cb", "yard", "hall"),
    ):
        n.add("Line", name, bus0=a, bus1=b, x=1.0, r=r, s_nom=10.0)
    n.remove("Generator", "grid-2")
    n.generators.loc["grid", "bus"] = "hall"
    return n


def test_power_in_a_ring_splits_as_in_the_solve():
    assert _p_nom(_solve(_over_lines(14.9), _island())) == pytest.approx(14.9, abs=TOL)
    n = _over_lines(15.1)
    rows = island_extra_functionality(_island())
    assert n.optimize(solver_name="highs", extra_functionality=rows)[1] == "infeasible"
    n.lines.loc["cb", "s_max_pu"] = 0.0  # an open switch: no ring, and 10 MW at most
    with pytest.raises(IslandRefusal, match="at most 10 MW can reach bus “hall”"):
        n.optimize(solver_name="highs", extra_functionality=rows)
    n.loads_t.p_set["crit"] = 9.9
    assert _p_nom(_solve(n, _island())) == pytest.approx(9.9, abs=TOL)


def test_a_line_loses_power_only_where_the_solve_counts_losses():
    line_losses.install()
    for on in (False, True):
        n = _over_lines(9.0, r=0.5)
        n.remove("Line", ["ac", "cb"])
        rows = island_extra_functionality(_island())
        kw = {"transmission_losses": True} if on else {}
        assert (
            n.optimize(solver_name="highs", extra_functionality=rows, **kw)[0] == "ok"
        )
        lost = 0.5 / 20.0**2 * 9.0**2 if on else 0.0
        assert lost - TOL <= _p_nom(n) - 9.0 <= lost * 1.05 + TOL


def test_a_feeder_that_is_built_later_serves_nothing_before():
    n = _behind(0.98, max_hours=8.0, hours=6)
    sns = pd.MultiIndex.from_product(
        [[2030, 2040], n.snapshots], names=["period", "timestep"]
    )
    n.set_snapshots(sns)
    n.investment_periods = [2030, 2040]
    n.loads_t.p_set = pd.DataFrame({"crit": 10.0}, index=n.snapshots)
    n.generators_t.p_max_pu = pd.DataFrame(index=n.snapshots)
    n.links.loc["feeder", ["build_year", "lifetime"]] = [2040, 30.0]
    rows = island_extra_functionality(_island())
    with pytest.raises(IslandRefusal, match="can reach the critical load “crit”"):
        n.optimize(
            solver_name="highs", extra_functionality=rows, multi_investment_periods=True
        )
    n.links.loc["feeder", "build_year"] = 2030
    assert (
        n.optimize(
            solver_name="highs", extra_functionality=rows, multi_investment_periods=True
        )[0]
        == "ok"
    )
    assert _p_nom(n) == pytest.approx(10 / 0.98, abs=TOL)


def _with_a_tank(r=None):
    n = _behind(0.98, bess=False)
    n.add("Bus", "diesel", carrier="diesel")
    n.add(
        "Store",
        "tank",
        bus="diesel",
        e_nom_extendable=True,
        capital_cost=1.0,
        e_cyclic=True,
    )
    n.add(
        "Link",
        "g",
        bus0="diesel",
        bus1="site",
        efficiency=0.4,
        p_nom=50.0,
        marginal_cost=1000.0,
    )
    if r is not None:
        n.remove("Link", "feeder")
        n.buses.loc[["site", "hall"], "v_nom"] = 20.0
        n.add("Line", "cable", bus0="site", bus1="hall", x=1.0, r=r, s_nom=8.0)
    return n


def test_the_fuel_covers_the_losses_on_the_way():
    island = _island(units={"crit": dict(CRIT), "g": _genset()}, k=0, fuel_h=24.0)
    n = _solve(_with_a_tank(), island)
    assert n.stores.at["tank", "e_nom_opt"] == pytest.approx(
        10 / 0.98 * 24 / 0.4, abs=1e-3
    )


def test_the_supply_for_the_fuel_goes_beyond_a_rating_and_counts_line_losses():
    """8 MW fit through the cable. The fuel holds for 10 MW and what they lose, all the same."""
    line_losses.install()
    n = _with_a_tank(r=0.5)
    n.optimize.create_model(transmission_losses=True)
    units = _with("g", k=0)["units"]
    got = island_site.supply_at_the_gensets(
        n, n.snapshots, None, units, ["crit"], ["g"]
    )
    lost = 0.5 / 20.0**2 * 10.0**2
    assert 10 + 0.9 * lost < got < 10 + 1.1 * lost


def test_the_check_of_the_plan_names_the_load_that_nothing_reaches():
    n = _behind(0.98, max_hours=8.0)
    n.optimize(solver_name="highs")
    n.storage_units["p_nom_opt"] = 10.0
    out = island_survival.survival(n, _island())
    assert (
        out["state"] == island_survival.FAILS
    )  # 10 MW were enough while the feeder lost nothing
    n.storage_units["p_nom_opt"] = 10.3
    assert island_survival.survival(n, _island())["state"] == island_survival.SURVIVES
    n.links["p_nom"] = 9.0
    out = island_survival.survival(n, _island())
    assert out["state"] == island_survival.FAILS
    assert out["reason"] == (
        "in the island, at most 8.82 MW can reach bus “hall”, and its critical load “crit” needs 10 MW. Raise the "
        "rating of its connections, or add a generator or a battery there."
    )


def test_only_a_site_on_several_buses_reads_out_of_date():
    from types import SimpleNamespace

    from services.solver import solve_rules

    on, off = (
        SimpleNamespace(island_constraints=True),
        SimpleNamespace(island_constraints=False),
    )
    rule = island_site.RULE
    assert rule in solve_rules.touching(_behind(0.98), on)
    assert rule in solve_rules.touching(
        _behind(p_nom=None), on
    )  # nothing reaches the hall
    assert rule not in solve_rules.touching(_behind(0.98), off)
    assert rule not in solve_rules.touching(_net(), on)


@pytest.mark.parametrize(
    "held, now, moved",
    [
        (None, {}, False),
        (None, {"a": 1}, True),
        ({"a": 1}, {"a": 1}, False),
        ({"a": 1}, {}, False),
        ({"a": 1}, {"a": 2}, True),
    ],
)
def test_a_verdict_from_before_a_rule_that_reaches_the_site_no_longer_counts(
    held, now, moved
):
    from services.run_actions import _counts_moved

    stored = None if held is None else {"solve_rules": held, "line_losses": False}
    assert _counts_moved(stored, {"solve_rules": now, "line_losses": False}) == (
        "after the island check ran, the app was updated and now counts more"
        if moved
        else None
    )
    losses = _counts_moved(stored, {"solve_rules": now, "line_losses": True})
    assert losses.endswith("the project's solve started counting transmission losses")
    assert ("the app was updated" in losses) is moved


def test_a_check_without_time_left_says_so_and_gives_no_verdict(monkeypatch):
    from services.solver import run_deadline

    n = _behind(0.98, max_hours=8.0)
    n.optimize(solver_name="highs")
    n.storage_units["p_nom_opt"] = 20.0
    now = iter(range(0, 1000, 30))
    monkeypatch.setattr(run_deadline, "_now", lambda: float(next(now)))
    with run_deadline.one_run(50.0):
        out = island_survival.survival(n, _island())
    assert out["state"] == island_survival.NOT_EVALUATED
    assert out["reason"] == (
        "the island check reached its time limit of 50 s (0 of 1 different hours done), so there is no verdict"
    )
    assert out["solver"]["condition"] == "time_limit"


def test_the_check_loses_the_genset_at_its_own_bus():
    """The hall is left with the 4 MW of its feeder and the battery: it lacks 6 MW for 4 h."""
    n = _two_halls()
    n.optimize(solver_name="highs")
    island = _with("a", "b", "c", k=1)
    for size, state in (
        (11.9, island_survival.FAILS),
        (12.1, island_survival.SURVIVES),
    ):
        n.storage_units["p_nom_opt"] = size
        assert island_survival.survival(n, island)["state"] == state


@pytest.mark.parametrize("losses", [False, True])
def test_the_short_ways_to_the_same_plan(losses, monkeypatch):
    """The critical load repeats after 6 hours, and a genset stands still for a time. Hours that are alike share a
    balance, and what the battery has to give is worked out beforehand."""
    line_losses.install()

    def plan():
        n = _two_halls(hours=24, max_hours=2.0)
        n.remove("Link", "feeder")
        n.buses["v_nom"] = 20.0
        n.add("Line", "feeder", bus0="site", bus1="hall", x=1.0, r=0.5, s_nom=4.0)
        n.loads_t.p_set["crit"] = [6.0, 7.0, 8.0, 10.0, 9.0, 6.5] * 4
        n.generators_t.p_max_pu["a"] = [1.0] * 20 + [0.0] * 4
        rows = island_extra_functionality(_with("a", "b", "c", k=1))
        n.optimize(
            solver_name="highs", extra_functionality=rows, transmission_losses=losses
        )
        return n.objective, _p_nom(n), n.model

    def hours(model):
        return model.constraints["Site-balance-hall"].sizes["snapshot"]

    cost, size, model = plan()
    same = pytest.approx(cost), pytest.approx(size)
    assert size > 1.0 and "Site-balance-hall" not in model.constraints
    monkeypatch.setattr(island_site, "PORTION", 5)
    assert plan()[:2] == same
    with monkeypatch.context() as without:
        without.setattr(island_site, "_least", lambda *_: None)
        *found, model = plan()
        assert tuple(found) == same and hours(model) == 10
        used = abs(model.solution["Island-line-lost-1-hall"]).max().item()
        if losses:
            used += model.solution["Island-line-loss-lost-1-hall"].max().item()
        assert used == pytest.approx(4.0, abs=TOL)  # the feeder at its rating
        without.setattr(
            island_site, "_alike", lambda n, sns, *_: (sns, np.arange(len(sns)))
        )
        *found, model = plan()
        assert tuple(found) == same and hours(model) == 24


@pytest.mark.parametrize("what", ["two buses", "feeder", "genset", "line"])
def test_the_solve_keeps_the_balances_where_an_hour_is_not_on_its_own(
    what, monkeypatch
):
    monkeypatch.setattr(island_site, "_least", lambda *_: pytest.fail("beforehand"))
    n = _behind(gensets=[("g", 1.0)], max_hours=2.0)
    more = []
    if what == "two buses":
        more = ["second"]
        n.add("StorageUnit", "second", bus="hall", p_nom=1.0, max_hours=2.0)
        n.storage_units["cyclic_state_of_charge"] = True
    if what == "feeder":
        n.links.loc["feeder", "p_nom_extendable"] = True
    if what == "genset":
        n.generators.loc["g", ["p_nom_extendable", "capital_cost"]] = [True, 1e6]
    if what == "line":
        n.remove("Link", "feeder")
        n.buses["v_nom"] = 20.0
        ends = {"bus0": "site", "bus1": "hall", "s_nom_extendable": True}
        n.add("Line", "feeder", x=1.0, s_nom_max=100.0, **ends)
    units = {"bess": dict(_BESS), "crit": dict(CRIT), "g": _genset(unit_mw=_a(1.0))}
    units |= {name: dict(_BESS) for name in more}
    _solve(n, _island(units=units, rt=["bess", *more], k=0))
    assert "Site-balance-hall" in n.model.constraints


def test_branches_with_the_same_name_do_not_meet():
    """A link and a line both called "1", and a link called as the way back of another one."""
    n = _behind(p_nom=None, max_hours=8.0)
    n.buses["v_nom"] = 20.0
    n.add("Bus", "yard", v_nom=20.0)
    for name in ("1", "back-1", "on-1"):
        n.add("Link", name, bus0="site", bus1="yard", p_nom=4.0, p_min_pu=-1.0)
    n.add("Line", "1", bus0="yard", bus1="hall", x=1.0, s_nom=20.0)
    n.add("Transformer", "1", bus0="yard", bus1="hall", x=1.0, s_nom=20.0)
    assert _p_nom(_solve(n, _island())) == pytest.approx(10.0, abs=TOL)


def test_power_does_not_vanish_to_relieve_a_full_line_in_a_ring():
    """Ring a-b-c-d of equal lines, the one from d to c with 4 MW. 10 MW in c: all from a puts 5 MW on each side. Of
    x MW from b, 3/4 take the short way, so 5 - x/4 MW come over d and 4 MW are needed in b."""
    n = _net(gensets=[("ga", 50.0)], bess=False)
    n.buses["v_nom"] = 20.0
    n.add("Bus", ["b", "c", "d"], v_nom=20.0)
    ring = {
        "ab": ("site", "b"),
        "bc": ("b", "c"),
        "cd": ("d", "c"),
        "da": ("site", "d"),
    }
    for name, (a, b) in ring.items():
        n.add("Line", name, bus0=a, bus1=b, x=1.0, s_nom=4.0 if name == "cd" else 50.0)
    n.loads.loc["crit", "bus"] = "c"
    n.generators.loc["grid", "bus"] = "c"
    n.add("Generator", "gb", bus="b", p_nom=3.0, marginal_cost=1000.0)
    n.optimize(solver_name="highs")
    units = {"crit": dict(CRIT), "ga": _genset(), "gb": _genset()}
    for size, state in ((3.9, "FAILS"), (4.1, "SURVIVES")):
        n.generators.loc["gb", ["p_nom", "p_nom_opt"]] = size
        out = island_survival.survival(n, _island(units=units, k=0))
        assert out["state"] == getattr(island_survival, state), out["reason"]


def test_a_plan_with_sized_gensets_on_the_only_genset_bus_says_what_it_does_not_count():
    said = []
    n = _behind(p_nom=1.0, gensets=[("a", 2.0), ("b", 0.0)])
    n.loads.loc["crit", "bus"] = "site"
    n.storage_units.loc["bess", "bus"] = "hall"
    n.links.loc["feeder", ["bus0", "bus1"]] = ["hall", "site"]
    n.generators.loc["b", ["p_nom_extendable", "capital_cost", "p_nom_max"]] = [
        True,
        10.0,
        50.0,
    ]
    units = {"bess": dict(_BESS), "crit": dict(CRIT), "a": _genset()}
    island = _island(units=units | {"b": _genset(unit_mw=_a(10.0))}, k=1)
    _solve(n, island, emit=said.append)
    assert n._island_facts["only_in_the_sum"] == ["site"]
    assert "not at bus “site”" in said[-1]


@pytest.mark.parametrize("eta, mw", [(0.5, 20.0), (0.8, 12.5)])
def test_a_link_serves_its_further_buses(eta, mw):
    """The feeder gives nothing to a load at its first bus, and ``eta`` of its power to the hall."""
    n = _behind(p_nom=None, max_hours=8.0)
    n.add("Bus", "yard")
    n.add(
        "Link",
        "feeder",
        bus0="site",
        bus1="yard",
        bus2="hall",
        efficiency=0.3,
        efficiency2=eta,
        p_nom=100.0,
    )
    n = _solve(n, _island())
    assert _p_nom(n) == pytest.approx(mw, abs=TOL)
    n.links["p_nom"] = 9.0 / eta
    with pytest.raises(IslandRefusal, match="at most 9 MW can reach bus “hall”"):
        _solve(n, _island())


def test_a_link_that_draws_at_a_further_bus_takes_it_from_the_battery_there():
    """A chiller of 10 MW that also draws 0.2 MW of pumping power per MW at the site: 12 MW."""
    n = _behind(p_nom=None, max_hours=8.0)
    n.add("Bus", "pumps")
    n.add("Link", "to-pumps", bus0="site", bus1="pumps", p_nom=50.0)
    n.add(
        "Link",
        "feeder",
        bus0="site",
        bus1="hall",
        bus2="pumps",
        efficiency2=-0.2,
        p_nom=50.0,
    )
    assert _p_nom(_solve(n, _island())) == pytest.approx(12.0, abs=TOL)


def test_a_genset_that_is_a_link_or_a_load_on_another_kind_of_bus_reads_out_of_date():
    n = _net(bess=False)
    n.add("Bus", "gas", carrier="gas")
    n.add("Generator", "supply", bus="gas", p_nom=100.0)
    n.add("Link", "engine", bus0="gas", bus1="site", p_nom=20.0, efficiency=0.4)
    assert not island_site.reaches(n)
    hall = n.copy()
    hall.add("Bus", "hall")
    hall.loads["bus"] = "hall"
    hall.generators.loc["grid", "bus"] = "hall"
    assert island_site.reaches(hall)
    n.add("Bus", "cold", carrier="cooling")
    n.add("Load", "cold", bus="cold", p_set=1.0)
    assert island_site.reaches(n)


@pytest.mark.parametrize("facts, fits", [(5, False), ([1], False), (["hall"], True)])
def test_a_damaged_study_reads_as_unreadable(facts, fits):
    from services.solver.island import _facts_readable

    assert _facts_readable({"only_in_the_sum": facts}) is fits


def _chain(lines: int):
    """A generator at one end, 10 MW of critical load at the other."""
    n = _net(bess=False, hours=1)
    buses = ["site", *(f"n{i}" for i in range(lines))]
    n.add("Bus", buses[1:])
    n.buses["v_nom"] = 20.0
    n.add(
        "Line",
        [f"l{i}" for i in range(lines)],
        bus0=buses[:-1],
        bus1=buses[1:],
        x=0.001,
        r=1e-5,
        s_nom=100.0,
    )
    n.loads["bus"] = buses[-1]
    n.add("Generator", "g", bus="site", p_nom=20.0, marginal_cost=1.0)
    return n


def test_a_long_feeder_that_leads_nowhere_goes_in_one_pass(monkeypatch):
    n = _chain(40)
    n.add("Bus", ["x", "y"])
    n.add("Link", "two-ways", bus0="n39", bus1="x", bus2="y", efficiency2=1.0)
    asked = []
    draws = island_site._draws
    monkeypatch.setattr(island_site, "_draws", lambda *a: asked.append(a) or draws(*a))
    assert island_site.branches(n, None, (), {"site"}, set()) == {}
    assert len(asked) == 42  # each branch at each of its ends once
    assert len(island_site.branches(n, None, (), {"site"}, {"y"})) == 41
    assert island_site.branches(n, None, (), {"n39"}, {"y"}) == {
        ("Link", "two-ways"): ("n39", "y")
    }


def test_a_link_that_only_draws_at_its_further_bus_is_no_way_there():
    n = _behind()
    n.add("Bus", ["x", "y"])
    ports = {"bus0": "hall", "bus1": "x", "bus2": "y", "efficiency2": -0.5}
    n.add("Link", "pump", **ports)
    ends = island_site.branches(n, None, (), {"site"}, {"hall"})
    assert list(ends) == [("Link", "feeder")]


def test_the_supply_over_a_few_thousand_lines_stays_small():
    """A full matrix grows with the square of the lines, to gigabytes here."""
    import tracemalloc

    line_losses.install()
    n = _chain(3000)
    n.optimize.create_model(transmission_losses=True)
    tracemalloc.start()
    supply = island_site.supply_at_the_gensets(
        n, n.snapshots, None, ("g",), ["crit"], ["g"]
    )
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert 10.0 < supply < 11.0 and peak < 300e6


@pytest.mark.parametrize("buses, k, fits", [(14, 2, False), (13, 2, True)])
def test_the_ways_to_lose_the_units_have_a_limit(buses, k, fits, monkeypatch):
    """Two units over 13 buses are 91 cases, over 14 buses 105."""
    made = []
    monkeypatch.setattr(
        island_site, "_least", lambda *a: made.append(len(a[2])) or None
    )
    monkeypatch.setattr(
        island_site, "_case", lambda *a: (_ for _ in ()).throw(StopIteration)
    )
    n = _behind(gensets=[(f"g{i}", 30.0) for i in range(buses)])
    names = [f"g{i}" for i in range(buses)]
    for name in names[1:]:
        n.add("Bus", f"b-{name}")
        n.add("Link", name + "-in", bus0=f"b-{name}", bus1="site", p_nom=100.0)
        n.generators.loc[name, "bus"] = f"b-{name}"
    rows = island_extra_functionality(_with(*names, k=k))
    with pytest.raises(StopIteration if fits else IslandRefusal) as stopped:
        n.optimize(solver_name="highs", extra_functionality=rows)
    if fits:
        assert made == [92]
    else:
        assert "give 105 cases" in str(stopped.value) and not made


def test_two_cases_do_not_share_a_name():
    """The buses "a", "b" and "a+b" with two units lost: a and b, and twice a+b's largest."""
    n = _behind(gensets=[(g, 20.0) for g in ("a", "b", "c")], max_hours=8.0)
    n.add("Bus", ["a", "b", "a+b"])
    for name, bus in (("a", "a"), ("b", "b"), ("c", "a+b")):
        n.generators.loc[name, "bus"] = bus
        n.add("Link", f"in-{name}", bus0=bus, bus1="site", p_nom=100.0)
    n = _solve(n, _with("a", "b", "c", k=2))
    cases = [c for c in n.model.variables if c.startswith("Island-deficit-lost")]
    assert len(cases) == 6


def test_the_time_is_read_before_every_case(monkeypatch):
    from services.solver import run_deadline

    n = _two_halls()
    n.optimize(solver_name="highs")
    n.storage_units["p_nom_opt"] = 12.1
    seen = []
    case = island_site._case
    now = [0.0]
    monkeypatch.setattr(run_deadline, "_now", lambda: now[0])

    def slow(*a):
        seen.append(a[4])
        now[0] += 30.0
        return case(*a)

    monkeypatch.setattr(island_site, "_case", slow)
    with run_deadline.one_run(50.0):
        out = island_survival.survival(n, _with("a", "b", "c", k=1))
    assert out["state"] == island_survival.NOT_EVALUATED and len(seen) == 2
    assert "time limit of 50 s" in out["reason"]


def test_the_report_says_both_the_unchecked_pipeline_fuel_and_the_loss_counted_in_the_sum():
    """UX on #3408: one sentence must not push the other out; the fuel comes first."""
    from services.campus_island_report import _outcome
    from services.solver.island import PIPELINE_WORDS, capital, only_in_the_sum_text

    sum_only, pipeline = {"only_in_the_sum": ["hall"]}, {"fuel": {"status": "pipeline"}}
    both = _outcome({"status": "ok", "facts": {**sum_only, **pipeline}})
    assert both == (
        "ok",
        f"{capital(PIPELINE_WORDS)}. {only_in_the_sum_text(sum_only)}",
    )
    assert _outcome({"status": "ok", "facts": pipeline}) == (
        "ok",
        f"{capital(PIPELINE_WORDS)}.",
    )
    assert _outcome({"status": "ok", "facts": sum_only}) == (
        "ok",
        only_in_the_sum_text(sum_only),
    )


def _losses(island, loss):
    """``island`` with ``loss`` MW entered for the site, or None for the assumed share of the peak load."""
    values = island["requirements"]["values"]
    if loss is None:
        del values["island_loss_mw"]
    else:
        values["island_loss_mw"] = loss
    return island


def _seamless(loss):
    """Opened without warning, so the site holds its own losses."""
    return _losses(_island(scenarios=("seamless",)), loss)


@pytest.mark.parametrize("loss, way_alone", [(2.0, False), (0.1, True), (None, True)])
def test_a_site_on_several_buses_holds_the_greater_of_its_own_losses_and_those_on_the_way(
    loss, way_alone
):
    """Second pass and gatekeeper on #3408: the losses entered for the site (or the assumed 1 % of the peak
    load, 0.1 MW here) must not go missing when the load stands behind a feeder. They are what the whole site
    loses and the feeder's 0.204 MW are a part of that, so the greater of the two is held and never the sum."""
    one_bus = _p_nom(_solve(_net(), _seamless(loss), delta_p_plus=0.0))
    way = _p_nom(_solve(_behind(0.98), _seamless(0.0), delta_p_plus=0.0))
    behind = _p_nom(_solve(_behind(0.98), _seamless(loss), delta_p_plus=0.0))
    assert way - _p_nom(
        _solve(_net(), _seamless(0.0), delta_p_plus=0.0)
    ) == pytest.approx((10 / 0.98 - 10) * 4 / 2, abs=TOL)
    assert behind == pytest.approx(way if way_alone else one_bus, abs=TOL)
    assert behind == pytest.approx(max(one_bus, way), abs=TOL)


@pytest.mark.parametrize("loss, mw", [(2.0, 12.0), (0.1, 10 / 0.98), (None, 10 / 0.98)])
def test_the_fuel_holds_the_greater_of_the_two_losses_as_well(loss, mw):
    island = _island(units={"crit": dict(CRIT), "g": _genset()}, k=0, fuel_h=24.0)
    n = _solve(_with_a_tank(), _losses(island, loss))
    assert n.stores.at["tank", "e_nom_opt"] == pytest.approx(mw * 24 / 0.4, abs=1e-3)


def test_a_load_on_a_fuel_bus_takes_fuel_in_the_years_before_its_genset_is_built():
    """Gatekeeper on #3408: a burner on the diesel bus with its own supply, the genset from 2040. In 2030 no way
    has to reach the burner either."""
    n = _net(hours=6)
    n.add("Bus", "diesel", carrier="diesel")
    n.add("Generator", "supply", bus="diesel", p_nom=100.0, marginal_cost=5.0)
    n.add("Load", "burner", bus="diesel", p_set=2.0)
    n.add("Link", "g", bus0="diesel", bus1="site", efficiency=0.4, p_nom=50.0)
    sns = pd.MultiIndex.from_product(
        [[2030, 2040], n.snapshots], names=["period", "timestep"]
    )
    n.set_snapshots(sns)
    n.investment_periods = [2030, 2040]
    n.loads_t.p_set = pd.DataFrame({"crit": 10.0, "burner": 2.0}, index=n.snapshots)
    n.generators_t.p_max_pu = pd.DataFrame(index=n.snapshots)
    n.links.loc["g", ["build_year", "lifetime"]] = [2040, 30.0]
    units = {
        "bess": dict(_BESS),
        "crit": dict(CRIT),
        "burner": dict(CRIT),
        "g": _genset(),
    }
    rows = island_extra_functionality(_island(units=units, k=0))
    assert island_site.on_site(n, ["crit", "burner"], ["g"]) == ["crit"]
    status = n.optimize(
        solver_name="highs", extra_functionality=rows, multi_investment_periods=True
    )[0]
    assert status == "ok"


@pytest.mark.parametrize(
    "told",
    [
        "in the island, no generator and no ride-through storage can reach the critical load “crit”. Connect it.",
        "in the island, only generators on “a” can reach the critical load “crit”, and none is left.",
        "in the island, at most 8 MW can reach bus “hall”, and its critical load “crit” needs 10 MW. Raise it.",
    ],
)
def test_the_design_keeps_the_sentence_of_a_site_that_cannot_serve_a_load(told):
    from services.integrated_design import contracts as C
    from services.integrated_design.normal_operation import _not_kept, plain_reason

    assert island_site.cannot_serve(told)
    assert plain_reason(told) == ("I" + told[1:]).rstrip(".")

    class Found:
        state, ended = (
            C.SOLVED if hasattr(C, "SOLVED") else None,
            f"island_refused: {told}",
        )

    assert _not_kept(Found) == (
        plain_reason(told),
        True,
    )  # these units cannot keep the rule
    assert not island_site.cannot_serve("sustained_h (100 h) is not a whole number")


# ── the longer outage of the fuel, at each bus and in each case ────────────


def _day_of_fuel(units, *, fuel_h=24.0, sustained_h=4.0, **kw):
    """Gas from a pipeline that is stated to hold: the fuel lasts, so the batteries carry what the engines cannot."""
    island = _island(units=units, sustained_h=sustained_h, fuel_h=fuel_h, **kw)
    island["requirements"]["fuel_pipeline_holds"] = True
    return island


def _hall_with_its_own_battery():
    """An engine of 10 MW and a large battery on the main bus, a feeder of 5 MW, the sized battery in the hall."""
    n = _behind(p_nom=5.0, gensets=[("a", 10.0)])
    n.generators.loc["a", ["carrier", "efficiency"]] = ["gas", 0.4]
    n.add(
        "StorageUnit",
        "big",
        bus="site",
        p_nom=100.0,
        max_hours=8.0,
        cyclic_state_of_charge=True,
    )
    n.storage_units.loc["bess", "bus"] = "hall"
    units = {b: dict(_BESS) for b in ("bess", "big")}
    return n, units | {"crit": dict(CRIT), "a": _genset()}


@pytest.mark.parametrize("sustained_h", [4.0, 24.0])
def test_the_battery_behind_a_small_feeder_lasts_as_long_as_the_fuel(sustained_h):
    """Gatekeeper on #3408: 5 of 10 MW arrive, so the hall needs 5 MW for 24 h, 60 MW at 2 h. The large battery fills
    the sum of the site, but not the feeder."""
    n, units = _hall_with_its_own_battery()
    island = _day_of_fuel(units, k=0, sustained_h=sustained_h, rt=["bess", "big"])
    assert _p_nom(_solve(n, island)) == pytest.approx(60.0, abs=TOL)


@pytest.mark.parametrize(
    "size, state",
    [
        (10.0, island_survival.FAILS),
        (59.9, island_survival.FAILS),
        (60.1, island_survival.SURVIVES),
    ],
)
def test_the_check_holds_the_battery_behind_a_small_feeder_to_the_hours_of_the_fuel(
    size, state
):
    n, units = _hall_with_its_own_battery()
    n.optimize(solver_name="highs")
    n.storage_units.loc["bess", "p_nom_opt"] = size
    island = _day_of_fuel(units, k=0, rt=["bess", "big"])
    assert island_survival.survival(n, island)["state"] == state


def test_the_longer_outage_loses_the_genset_at_its_own_bus():
    """Without the engine in the hall 4 MW arrive: 6 MW for 24 h, 72 MW at 2 h. The sum of the site lacks nothing."""
    n = _two_halls()
    n.generators.loc[["a", "b", "c"], "carrier"] = "gas"
    n.generators.loc[["a", "b", "c"], "efficiency"] = 0.4
    units = {"bess": dict(_BESS), "crit": dict(CRIT)}
    units |= {g: _genset() for g in ("a", "b", "c")}
    assert _p_nom(_solve(n, _day_of_fuel(units, k=1))) == pytest.approx(72.0, abs=TOL)


@pytest.mark.parametrize("loss, mw", [(0.0, 19.0), (1.0, 21.0)])
def test_batteries_on_two_buses_hold_the_losses_of_the_site_as_well(loss, mw):
    """10 MW and the loss entered for the site for 4 h; 2 MWh of it are in the hall."""
    n = _behind()
    n.add(
        "StorageUnit",
        "small",
        bus="hall",
        p_nom=10.0,
        max_hours=0.2,
        cyclic_state_of_charge=True,
    )
    island = _with(more=["small"], rt=["bess", "small"], scenarios=("seamless",))
    n = _solve(n, _losses(island, loss), delta_p_plus=0.0)
    assert _p_nom(n) == pytest.approx(mw, abs=TOL)


def test_the_tank_of_a_year_does_not_hold_a_burner_that_waits_for_its_genset():
    """The burner stands on the diesel bus, whose genset comes in 2040. The tank of the engine that runs from 2030
    holds the 10 MW on the site's bus, not the burner's 2 MW: 10 MW x 24 h / 0.4."""
    n = _net(hours=24)
    n.add("Bus", ["diesel", "oil"], carrier="diesel")
    n.add("Generator", "supply", bus="diesel", p_nom=100.0, marginal_cost=5.0)
    n.add("Load", "burner", bus="diesel", p_set=2.0)
    n.add("Store", "full", bus="diesel", e_nom=1e4, e_cyclic=True)
    n.add(
        "Store",
        "tank",
        bus="oil",
        e_nom_extendable=True,
        capital_cost=1.0,
        e_cyclic=True,
    )
    n.add(
        "Link",
        ["g", "old"],
        bus0=["diesel", "oil"],
        bus1="site",
        efficiency=0.4,
        p_nom=[0.1, 50.0],
    )
    sns = pd.MultiIndex.from_product(
        [[2030, 2040], n.snapshots], names=["period", "timestep"]
    )
    n.set_snapshots(sns)
    n.investment_periods = [2030, 2040]
    n.loads_t.p_set = pd.DataFrame({"crit": 10.0, "burner": 2.0}, index=n.snapshots)
    n.generators_t.p_max_pu = pd.DataFrame(index=n.snapshots)
    n.links.loc["g", ["build_year", "lifetime"]] = [2040, 30.0]
    units = {"bess": dict(_BESS), "crit": dict(CRIT), "burner": dict(CRIT)}
    units |= {"g": _genset(), "old": _genset()}
    rows = island_extra_functionality(_island(units=units, k=0, fuel_h=24.0))
    status = n.optimize(
        solver_name="highs", extra_functionality=rows, multi_investment_periods=True
    )[0]
    assert status == "ok"
    assert n.stores.at["tank", "e_nom_opt"] == pytest.approx(600.0, abs=0.01)
