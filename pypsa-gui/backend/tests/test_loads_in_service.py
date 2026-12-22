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


# ── what a result says about them ─────────────────────────────────────────

NOTE = "switched-off loads are not counted: hourly"


def _all_off(n):
    n.loads["active"] = False
    return n


def _loop_fleet(n):
    from services.adequacy.link_supply import sampled_fleet

    return sampled_fleet(n)


def test_the_fleet_every_study_samples_names_the_loads_that_are_off():
    fleet = _loop_fleet(off("hourly"))
    assert fleet.loads_off == ("hourly",) and NOTE in fleet.fleet_notes
    on = _loop_fleet(network())
    assert on.loads_off == () and not any("switched-off" in x for x in on.fleet_notes)


def test_the_monte_carlo_result_names_them():
    from services.adequacy.mc import mc_adequacy

    assert mc_adequacy(_loop_fleet(off("hourly")), draws=20, seed=1)["loads_off"] == [
        "hourly"
    ]
    assert "loads_off" not in mc_adequacy(_loop_fleet(network()), draws=20, seed=1)


def test_the_panels_warning_ends_with_them():
    from services.adequacy.demand import with_loads_off
    from services.adequacy.mc import MC_WARNING_V1, mc_adequacy

    said = mc_adequacy(_loop_fleet(off("hourly")), draws=20, seed=1)["warning"]
    assert said == f"{MC_WARNING_V1} Switched-off loads are not counted: hourly."
    assert (
        mc_adequacy(_loop_fleet(network()), draws=20, seed=1)["warning"]
        == MC_WARNING_V1
    )
    assert with_loads_off(None, []) is None


def test_the_solve_names_them_beside_the_cap_and_the_margin():
    said = []
    reserve_margin_facts(
        off("hourly"), SimpleNamespace(reserve_margin=0.1), emit=said.append
    )
    assert "Switched-off loads are not counted: hourly." in said
    assert "Switched-off loads are not counted: hourly." in _capped(off("hourly"))[1]


def test_no_load_in_service_is_not_evaluated_never_zero_hours():
    import contextlib

    from services.adequacy.copt_endpoint import build_copt_payload
    from services.adequacy.demand import NoLoadInService

    n = _all_off(network())
    with pytest.raises(
        NoLoadInService, match="not evaluated: every load is switched off"
    ):
        _loop_fleet(n)
    with pytest.raises(NoLoadInService):
        build_copt_payload(n, SimpleNamespace(), get_lock=contextlib.nullcontext)


def test_the_screening_and_the_assumption_rows_name_them():
    import contextlib

    from services.adequacy.copt_endpoint import build_copt_payload
    from services.adequacy.run_assumptions import loads_off_rows

    rows = build_copt_payload(
        off("hourly"), SimpleNamespace(), get_lock=contextlib.nullcontext
    )["assumptions"]
    (row,) = [r for r in rows if r["key"] == "loads_off"]
    assert row["shown"] == "hourly" and row["value"] == ["hourly"]
    assert loads_off_rows(network()) == []


def test_a_bus_with_one_load_off_stays_critical_and_only_that_load_is_named():
    from services.adequacy.rbd import template_rbd

    def fed(n):
        n.add("Generator", "grid", bus="grid", carrier="gas", p_nom=99.0)
        n.generators["outage_rate"], n.generators["mttr_hours"] = 0.05, 50.0
        return n

    model = template_rbd(fed(off("hourly")), balance_of_plant=False)
    assert model.assumptions["loads_off"] == ["hourly"]
    assert model.assumptions["critical_peak_mw"] == 10.0
    assert (
        "loads_off"
        not in template_rbd(fed(network()), balance_of_plant=False).assumptions
    )
    n = off("hourly")
    n.loads.loc["static", "active"] = False
    with pytest.raises(
        ValueError, match="every load on the critical bus site is switched off"
    ):
        template_rbd(n)


def test_a_pocket_with_every_load_off_has_no_figure_and_says_why():
    from services.adequacy.critical_feeders import COMPOSED, pocket_series

    def rows():
        return [
            {
                "name": "imp",
                "model": COMPOSED,
                "buses": ["site"],
                "pocket_buses": ["site"],
                "feeders": ["imp"],
                "pocket_unavailability": 0.1,
                "reason": None,
            }
        ]

    n = off("hourly")
    r = rows()
    assert len(pocket_series(n, r, demand_scaled_in_place=True)) == 1 and r == rows()
    n.loads.loc["static", "active"] = False
    assert pocket_series(n, r, demand_scaled_in_place=True) == []
    assert r[0]["reason"] == (
        "not evaluated: every load behind it is switched off (hourly, static)"
    )


@pytest.mark.parametrize("attribution", ["per_load", "bus_aggregate_not_per_load"])
def test_an_outage_stress_with_every_critical_load_off_is_refused(attribution):
    import threading

    from models.energy_hub import DtcConfig
    from services.adequacy.dtc import (
        DtcPlanningError,
        DtcStressError,
        apply_retained_critical_demand,
        run_dtc_stress,
    )

    dtc = DtcConfig(
        critical_bus_ids=["site"],
        islanding_contingencies=["imp"],
        attribution=attribution,
    )
    n = off("hourly")
    apply_retained_critical_demand(n, dtc)[0]()  # one is on: not refused
    n.loads.loc["static", "active"] = False
    with pytest.raises(DtcStressError, match="every critical load is switched off"):
        run_dtc_stress(n, None, lock=None, stop_event=threading.Event(), dtc=dtc)
    with pytest.raises(DtcPlanningError, match="every critical load is switched off"):
        apply_retained_critical_demand(n, dtc)


def test_the_backup_is_sized_for_the_critical_loads_in_service():
    from services.adequacy.dc_backup import DcBackupError, critical_in_service

    island = {
        "units": {x: {"kind": "load", "critical": True} for x in ("hourly", "static")}
    }
    mw, notes = critical_in_service(off("hourly"), island)
    assert mw.max() == 10.0 and notes == [NOTE]
    assert critical_in_service(network(), island)[1] == []
    with pytest.raises(DcBackupError, match="every critical load is switched off"):
        critical_in_service(_all_off(network()), island)


def test_the_site_peak_names_them():
    from services.adequacy.site_peak import peak_check

    n = off("hourly")
    n.links["eh_role"] = "import"
    (row,) = peak_check(n, None)
    assert row["loads_off"] == ["hourly"] and row["peak_mw"] == 15.0


def test_firm_power_with_every_load_off_is_refused_not_met():
    from services.solver.firm_power import FirmPowerRefusal, facts

    cfg = SimpleNamespace(
        firm_power_k=1,
        firm_power_availability_target=None,
        firm_power_bess_duration_h=None,
        firm_power_unit_mw={},
    )
    with pytest.raises(FirmPowerRefusal, match="no load in service"):
        facts(_all_off(network()), cfg)
