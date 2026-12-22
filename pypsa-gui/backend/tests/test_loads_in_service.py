# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""A load that is switched off (``active`` False) counts nowhere as demand.

The oracle of every reader: a network with one load off gives what the same
network gives with that load removed, and with every load on nothing moves.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy.demand import loads_in_service, loads_off
from services.solver.adequacy import (
    _wrap_with_ens_cap,
    firm_scope,
    reserve_margin_facts,
)

HOURS = 48


def network(periods=None):
    """Two electric loads on a critical bus (one hourly, one static), one more bus, fed through a Link."""
    n = pypsa.Network()
    hours = pd.date_range("2030-01-01", periods=HOURS, freq="h")
    if periods:
        n.set_snapshots(pd.MultiIndex.from_product([periods, hours]))
        n.investment_periods = periods
    else:
        n.set_snapshots(hours)
    for bus in ("grid", "site"):
        n.add("Bus", bus, carrier="AC", v_nom=33.0)
    n.buses["eh_critical"] = [False, True]
    ramp = np.resize(np.linspace(20.0, 40.0, HOURS), len(n.snapshots))
    n.add(
        "Load", "hourly", bus="site", carrier="AC", p_set=pd.Series(ramp, n.snapshots)
    )
    n.add("Load", "static", bus="site", carrier="AC", p_set=10.0)
    n.add("Load", "far", bus="grid", carrier="AC", p_set=5.0)
    n.add("Generator", "g", bus="site", carrier="gas", p_nom=45.0, marginal_cost=50.0)
    n.add("Link", "imp", bus0="grid", bus1="site", p_nom=30.0, carrier="AC")
    n.generators["outage_rate"] = 0.05
    n.generators["mttr_hours"] = 50.0
    return n


def off(name, **kw):
    n = network(**kw)
    n.loads.loc[name, "active"] = False
    return n


def without(name, **kw):
    n = network(**kw)
    n.remove("Load", name)
    return n


def _residual(n):
    from services.adequacy.copt import fleet_and_residual

    return fleet_and_residual(n)[1].to_numpy()


def _diagram_peak(n):
    from services.adequacy.rbd import _critical_peak

    return _critical_peak(n, {"site"})


def _site_peak(n):
    from services.adequacy.site_peak import _fixed_load

    return _fixed_load(n).to_numpy()


def _named(n):
    from services.adequacy.site_peak import named_load

    return named_load(n, ["hourly", "static"])


def _setup_peaks(n):
    from services.adequacy.eh_setup import _peaks

    return _peaks(n)


def _served(n):
    from services.adequacy.eh_report import served_energy_mwh_from_network

    return served_energy_mwh_from_network(n)


def _annual(n):
    from services.adequacy.levers import annual_electrical_demand_mwh

    return annual_electrical_demand_mwh(n)


def _component(n):
    from services.adequacy.archetypes import _component_load

    return _component_load(n, {"site"})


def _link_load(n):
    from services.adequacy.sizing_loop_runner import _bus1_load

    return _bus1_load(n, "imp", "p_set").to_numpy()


def _delivered(n):
    from services.adequacy.process_loss import _delivered as read

    n.loads_t.p = n.get_switchable_as_dense(
        "Load", "p_set"
    )  # PyPSA writes it for a load that is off too
    return read(n, "site", n.snapshots)


def _firm_demand(n):
    return firm_scope(n, SimpleNamespace())["demand"].to_numpy()


def _pocket(n):
    from services.adequacy.critical_feeders import COMPOSED, pocket_series

    row = {
        "name": "imp",
        "model": COMPOSED,
        "buses": ["site"],
        "pocket_buses": ["site"],
        "feeders": ["imp"],
        "pocket_unavailability": 0.1,
    }
    (p,) = pocket_series(n, [row], demand_scaled_in_place=True)
    return p.load


READERS = [
    _pocket,
    _residual,
    _diagram_peak,
    _site_peak,
    _named,
    _setup_peaks,
    _served,
    _annual,
    _component,
    _link_load,
    _delivered,
    _firm_demand,
]


def _same(a, b):
    if isinstance(a, dict):
        assert a == b
    else:
        np.testing.assert_array_equal(np.asarray(a), np.asarray(b))


@pytest.mark.parametrize("name", ["hourly", "static"])
@pytest.mark.parametrize("periods", [None, [2030, 2040]], ids=["flat", "periods"])
@pytest.mark.parametrize("read", READERS, ids=lambda f: f.__name__)
def test_a_load_that_is_off_reads_as_a_load_that_is_not_there(read, periods, name):
    _same(read(off(name, periods=periods)), read(without(name, periods=periods)))


@pytest.mark.parametrize("read", READERS, ids=lambda f: f.__name__)
def test_switching_the_load_off_moves_the_reader(read):
    """Else the oracle above would pass on a reader that never reads the load."""
    on, now = read(network()), read(off("hourly"))
    assert not (on == now if isinstance(on, dict) else np.array_equal(on, now))


def test_the_grid_side_of_a_study_leaves_its_load_out_too():
    """The grid's area and the hub's read the same function on a copy without the other side."""
    from services.adequacy.eh_stages import _hub_side_copy

    grid, gone = (
        _residual(_hub_side_copy(n, ["site"])) for n in (off("far"), without("far"))
    )
    np.testing.assert_array_equal(grid, gone)
    assert not grid.any() and _residual(_hub_side_copy(network(), ["site"])).all()


def test_the_cost_per_served_energy_counts_a_constant_load_beside_an_hourly_one():
    """It read the hourly loads alone as soon as there was one, so the constant ones went missing."""
    assert _served(network()) == pytest.approx((30.0 + 10.0 + 5.0) * HOURS)


def test_the_names():
    n = off("static")
    assert list(loads_in_service(n)) == ["hourly", "far"] and loads_off(n) == ["static"]
    assert list(loads_in_service(network())) == ["hourly", "static", "far"]
    assert loads_off(network()) == [] == loads_off(pypsa.Network())


def test_the_stress_year_leaves_the_load_out():
    from services.adequacy.stress_bundle import year_from_network

    def year(n):
        return year_from_network(n).load

    def month(make):
        n = make
        idx = pd.date_range("2030-01-01", periods=31 * 24, freq="h")
        ramp = pd.Series(np.resize(np.linspace(20.0, 40.0, 24), len(idx)), idx)
        n.set_snapshots(idx)
        if "hourly" in n.loads.index:
            n.loads_t.p_set = pd.DataFrame({"hourly": ramp})
        return n

    np.testing.assert_array_equal(
        year(month(off("hourly"))), year(month(without("hourly")))
    )


def _capped(n, permyriad=100.0, zone=None):
    cfg = SimpleNamespace(ens_cap_permyriad=permyriad, ens_zone_cap_multiple=zone)
    n.add(
        "Generator",
        "voll",
        bus="site",
        carrier="load_shedding",
        p_nom=1e4,
        marginal_cost=9000.0,
    )
    log = []
    n.optimize(
        solver_name="highs",
        extra_functionality=_wrap_with_ens_cap(
            n, None, cfg, SimpleNamespace(put=log.append, put_nowait=log.append)
        ),
    )
    return getattr(n, "_ens_cap_targets", None), " ".join(map(str, log))


def test_the_solve_allows_shortfall_on_the_demand_in_service_only():
    now, _ = _capped(off("hourly"))
    gone, _ = _capped(without("hourly"))
    full, _ = _capped(network())
    assert now["periods"] == gone["periods"]
    assert now["periods"]["ALL"]["demand_mwh"] == pytest.approx(15.0 * HOURS)
    assert full["periods"]["ALL"]["demand_mwh"] == pytest.approx((15.0 + 30.0) * HOURS)


def test_the_zone_ceiling_follows():
    def zones(n):
        n.buses["country"] = "XX"
        return _capped(n, zone=2.0)[0]["periods"]["ALL"]["zones"]

    assert zones(off("static")) == zones(without("static")) != zones(network())


def test_with_every_load_off_the_cap_and_the_margin_say_so():
    n = network()
    n.loads["active"] = False
    stash, log = _capped(n)
    assert stash is None
    assert (
        "No load in service (switched off: hourly, static, far)" in log
        and "cap skipped" in log
    )
    said = []
    cfg = SimpleNamespace(reserve_margin=0.1)
    assert reserve_margin_facts(n, cfg, emit=said.append) is None
    assert "No load in service" in said[0] and "reserve margin skipped" in said[0]
