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
    from services.adequacy.eh_report import served_electricity_mwh
    from services.solver_service import SolverConfig

    mwh, reason = served_electricity_mwh(n, SolverConfig())
    assert reason is None and mwh > 0  # two missing figures would read as equal
    return mwh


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


def test_with_every_load_off_no_shortfall_is_allowed_and_the_margin_says_so():
    n = network()
    n.loads["active"] = False
    stash, log = _capped(n)
    assert stash["periods"]["ALL"] == {"cap_mwh": 0.0, "demand_mwh": 0.0, "zones": {}}
    assert (
        "Every load is switched off (“hourly”, “static”, “far”), "
        "so no shortfall is allowed."
    ) in log
    said = []
    cfg = SimpleNamespace(reserve_margin=0.1)
    assert reserve_margin_facts(n, cfg, emit=said.append) is None
    assert said[0].endswith("so the reserve margin is skipped.")


def _with_electrolyser(n):
    """Hydrogen for 50 MW that the site cannot make without unserved supply."""
    n.add("Bus", "h2", carrier="H2")
    n.add("Link", "ely", bus0="site", bus1="h2", carrier="H2", p_nom=100.0)
    n.add("Load", "offtake", bus="h2", carrier="H2", p_set=50.0)
    return n


@pytest.mark.live_solve
def test_an_electrolyser_gets_no_unserved_supply_when_every_electric_load_is_off():
    electric = ["hourly", "static", "far"]
    dark = _with_electrolyser(network())
    dark.loads.loc[electric, "active"] = False
    gone = _with_electrolyser(network())
    gone.remove("Load", electric)
    now, then = (_capped(n)[0]["periods"] for n in (dark, gone))
    assert now == then and now["ALL"]["cap_mwh"] == 0.0
    for n in (dark, gone):
        assert n.model.status == "warning"
        assert n.model.termination_condition == "infeasible"


# ── what a result says about them ─────────────────────────────────────────

NOTE = "switched-off loads are not counted: “hourly”"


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
    from services.adequacy.fuel_tank import ENDLESS
    from services.adequacy.mc import MC_WARNING_V1, mc_adequacy

    said = mc_adequacy(_loop_fleet(off("hourly")), draws=20, seed=1)["warning"]
    standing = f"{MC_WARNING_V1} {ENDLESS}"  # the fleet burns gas
    assert said == f"{standing} Switched-off loads are not counted: “hourly”."
    assert mc_adequacy(_loop_fleet(network()), draws=20, seed=1)["warning"] == standing
    assert with_loads_off(None, []) is None


def test_the_solve_names_them_beside_the_cap_and_the_margin():
    said = []
    reserve_margin_facts(
        off("hourly"), SimpleNamespace(reserve_margin=0.1), emit=said.append
    )
    assert "Switched-off loads are not counted: “hourly”." in said
    assert "Switched-off loads are not counted: “hourly”." in _capped(off("hourly"))[1]


def test_no_load_in_service_is_not_evaluated_never_zero_hours():
    import contextlib

    from services.adequacy.copt_endpoint import build_copt_payload
    from services.adequacy.demand import NoLoadInService

    n = _all_off(network())
    with pytest.raises(
        NoLoadInService,
        match="not evaluated: every load is switched off .*Switch one on to run this study",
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
    assert row["shown"] == "“hourly”" and row["value"] == ["hourly"]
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


@pytest.mark.parametrize("staged", [False, True])
def test_the_diagram_of_each_period_names_the_loads_that_are_off(staged):
    """The diagram a figure is read from sees one period's own network."""
    from services.adequacy.demand import NoLoadInService
    from services.adequacy.rbd import PeriodDiagramError, period_rbds

    def fed(n):
        n.add("Generator", "grid", bus="grid", carrier="gas", p_nom=99.0)
        n.generators["outage_rate"], n.generators["mttr_hours"] = 0.05, 50.0
        if staged:
            n.set_investment_periods([2030, 2040])
        return n

    models = period_rbds(fed(off("hourly")), balance_of_plant=False)
    assert set(models) == ({2030, 2040} if staged else {"ALL"})
    for model in models.values():
        assert model.assumptions["loads_off"] == ["hourly"]
        assert model.assumptions["critical_peak_mw"] == 10.0
    n = off("hourly")
    n.loads.loc["static", "active"] = False
    with pytest.raises(
        PeriodDiagramError if staged else NoLoadInService,
        match="every load on the critical bus site is switched off",
    ):
        period_rbds(fed(n), balance_of_plant=False)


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
    assert r[0]["upper_bound"] is False
    assert r[0]["reason"] == (
        "not evaluated: every load behind it is switched off (“hourly”, “static”)"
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


def test_the_battery_sizing_of_a_project_refuses_with_every_critical_load_off():
    from services.adequacy.dc_backup import DcBackupError, project_bess_sizing

    island = {"units": {"hourly": {"kind": "load", "critical": True}}}
    spec = SimpleNamespace(backup=None, redundancy=None)
    years = SimpleNamespace(analysis_years=[2030])
    with pytest.raises(DcBackupError, match="every critical load is switched off"):
        project_bess_sizing(off("hourly"), island, "x", spec, years, None)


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
    with pytest.raises(
        FirmPowerRefusal, match="nothing to supply. Switch one on, or turn"
    ):
        facts(_all_off(network()), cfg)


# ── the refusal follows the engine's own choice of loads ──────────────────


def test_a_load_on_an_electric_bus_counts_whatever_its_own_carrier():
    n = network()
    n.loads["carrier"] = ["cooling", "AC", "heat"]
    n.loads.loc["static", "active"] = False
    fleet = _loop_fleet(n)  # two loads are on: no refusal
    assert fleet.loads_off == ("static",) and _residual(n).max() == 45.0


@pytest.mark.parametrize("carrier", ["cooling", "H2", "AC"])
def test_every_load_off_is_refused_whatever_the_loads_carrier(carrier):
    from services.adequacy.demand import NoLoadInService

    n = _all_off(network())
    n.loads["carrier"] = carrier
    with pytest.raises(NoLoadInService):
        _loop_fleet(n)


def test_a_network_without_electric_loads_is_not_refused():
    from services.adequacy.demand import refuse_no_load

    n = network()
    n.remove("Load", ["hourly", "static", "far"])
    refuse_no_load(n)
    n.add("Bus", "h2", carrier="H2")
    n.add("Load", "h2 offtake", bus="h2", carrier="H2", p_set=1.0, active=False)
    refuse_no_load(n)


def test_the_portfolio_fingerprint_sees_a_load_switched_off():
    from services.adequacy.portfolio import network_fingerprint

    plain = network()
    explicit = network()
    explicit.loads["active"] = True
    assert network_fingerprint(plain) == network_fingerprint(explicit)
    assert (
        len({network_fingerprint(x) for x in (plain, off("hourly"), off("static"))})
        == 3
    )


def test_the_frontier_refuses_before_its_first_solve(monkeypatch):
    import threading

    from fastapi import HTTPException

    from services.adequacy import frontier_loop_runner as f

    n = _all_off(network())
    monkeypatch.setattr(f.PyPSAService, "get_network", lambda *a, **k: n)
    lock = threading.RLock()
    monkeypatch.setattr(f.PyPSAService, "get_lock", lambda *a, **k: lock)
    with pytest.raises(HTTPException) as exc:
        f.start_frontier(
            f.FrontierRequest(),
            solver_state={"solver_config": SimpleNamespace(voll=5000.0)},
            state_update=None,
            publish_study=None,
        )
    assert exc.value.status_code == 422
    assert exc.value.detail.startswith("not evaluated: every load is switched off")


# ── a check with nothing to compare is not a pass ─────────────────────────


def test_the_site_peak_with_every_load_off_is_unknown(tmp_path):
    from services.adequacy import grid_readiness as G
    from tests.test_grid_readiness import PROFILE
    from tests.test_grid_readiness_motor_start import _site

    def peak(n):
        n.links["eh_role"] = ["import", ""]
        rows = G.grid_readiness(tmp_path, n, PROFILE)["rows"]
        (row,) = [r for r in rows if r["id"].startswith("energization_peak")]
        return row

    n = _site()
    n.add("Load", "a", bus="mv", p_set=5.0)
    n.add("Load", "b", bus="mv", p_set=5.0)
    assert peak(n)["verdict"] == "pass" and "switched-off" not in peak(n)["note"]
    n.loads.loc["a", "active"] = False
    assert peak(n)["verdict"] == "pass"
    assert "switched-off loads are not counted: “a”" in peak(n)["note"]
    n.loads["active"] = False
    assert peak(n)["verdict"] == "unknown"
    assert (
        peak(n)["note"]
        == "Not evaluated: every load is switched off (“a”, “b”). Switch one on to check the peak."
    )


def test_a_site_whose_only_electric_load_is_off_has_no_peak():
    from services.adequacy.site_peak import peak_check

    n = network()
    n.links["eh_role"] = "import"
    n.add("Bus", "h2", carrier="H2")
    n.add("Load", "offtake", bus="h2", p_set=1.0)
    assert not peak_check(n, None)[0]["all_off"]
    n.loads.loc[["hourly", "static", "far"], "active"] = False
    assert peak_check(n, None)[0]["all_off"]
    # Only a product offtake is off, and there is no electric load at all.
    n.remove("Load", ["hourly", "static", "far"])
    n.loads["active"] = False
    assert not peak_check(n, None)[0]["all_off"]


def test_a_cooling_screen_with_every_load_off_gives_no_verdict():
    from services.dc_architecture import _peak

    def check(m, island, unset):
        return [
            {"all_off": True, "headroom_mw": 9.0, "loads_off": ["it_load", "cooling"]}
        ]

    n = network()
    n.add("Load", ["it_load", "cooling"], bus="site")
    n.loads_t.p_set[["it_load", "cooling"]] = 0.0
    out = _peak(n, None, pd.Series(1.0, n.snapshots), 0.75, None, check)
    assert out["verdict"] == "unknown"
    assert out["note"] == (
        "not evaluated: every load is switched off (“it_load”, “cooling”). "
        "Switch one on to screen the cooling."
    )


@pytest.mark.parametrize("on, floors", [(True, ["ups"]), (False, [])])
def test_the_ride_through_floor_is_unknown_never_zero(tmp_path, on, floors):
    from services.solver import reserve_products as RP
    from tests.test_reserve_products import _ups_site

    n = _ups_site(tmp_path, 5.0)
    n.loads["active"] = on
    assert list(RP.derive_backup(n, tmp_path)[0]) == floors


# ── the studies that had no line for it ───────────────────────────────────


def test_the_outage_tables_name_them():
    import queue
    import threading

    from models.energy_hub import DtcConfig
    from services.adequacy.dtc import run_dtc_planning, run_dtc_stress
    from services.solver_service import SolverConfig

    dtc = DtcConfig(critical_bus_ids=["site"], islanding_contingencies=["imp"])

    def tables(n):
        kw = dict(
            lock=threading.RLock(),
            stop_event=threading.Event(),
            log_queue=queue.SimpleQueue(),
            dtc=dtc,
            max_solves=0,
        )
        return (
            run_dtc_stress(n, SolverConfig(voll=500.0), **kw),
            run_dtc_planning(n, SolverConfig(ens_cap_permyriad=1.0), **kw),
        )

    for table in tables(off("hourly")):
        assert table["loads_off"] == ["hourly"]
        assert "switched_off_loads_not_counted" in table["honesty_notes"]
    for table in tables(network()):
        assert "loads_off" not in table
        assert "switched_off_loads_not_counted" not in table["honesty_notes"]


def test_the_sizing_loop_names_them():
    from services.adequacy.sizing_loop_runner import run_sizing
    from tests.test_sizing_loop_runner import _config, _inputs, _tiny

    n = _tiny()
    n.add("Load", "spare", bus=n.loads["bus"].iloc[0], p_set=1.0, active=False)
    said = "Switched-off loads are not counted: “spare”."
    assert said in run_sizing(n, _config(), _inputs())["notes"]
    assert not any(
        "witched-off" in x for x in run_sizing(_tiny(), _config(), _inputs())["notes"]
    )


# ── the edges of the shared reader and of its words ───────────────────────


def test_a_network_without_a_load_table_or_an_active_column_reads_as_all_on():
    from services.adequacy.demand import refuse_no_load

    bare = SimpleNamespace()
    assert list(loads_in_service(bare)) == [] and loads_off(bare) == []
    refuse_no_load(bare)
    table = SimpleNamespace(loads=pd.DataFrame({"p_set": [1.0]}, index=["a"]))
    assert list(loads_in_service(table)) == ["a"] and loads_off(table) == []
    refuse_no_load(table)


def test_a_long_list_of_names_is_cut_after_five():
    from services.adequacy.demand import off_words

    assert off_words("abcde") == "“a”, “b”, “c”, “d”, “e”"
    assert off_words("abcdefg") == "“a”, “b”, “c”, “d”, “e” and 2 more"


def test_the_served_energy_of_constant_loads():
    def constant(n):
        n.remove("Load", "hourly")
        return n

    assert _served(constant(network())) == 15.0 * HOURS
    assert _served(constant(off("static"))) == 5.0 * HOURS


def test_the_solve_says_nothing_of_loads_when_none_is_off():
    said = []
    cfg = SimpleNamespace(reserve_margin=0.1)
    reserve_margin_facts(network(), cfg, emit=said.append)
    assert None not in said and not any("witched" in x for x in said)
    reserve_margin_facts(off("hourly"), cfg)  # nowhere to say it: no crash
    log = _capped(network())[1]
    assert "None" not in log and "witched" not in log


def test_no_electric_load_at_all_is_not_called_switched_off():
    from services.solver.adequacy import firm_scope

    n = network()
    n.remove("Load", ["hourly", "static", "far"])
    n.add("Bus", "h2", carrier="H2")
    n.add("Load", "offtake", bus="h2", p_set=0.0)
    scope = firm_scope(n, SimpleNamespace(reserve_margin=0.1))
    assert scope is None or not scope["all_off"]
    assert "Every load is switched off" not in _capped(n)[1]


def test_the_flow_item_names_the_switch_not_a_default():
    from services.adequacy.run_assumptions import loads_off_rows
    from services.flow_service import _run_default_items

    one = off("hourly")
    two = off("hourly")
    two.loads.loc["static", "active"] = False
    assert [r["entity"] for r in loads_off_rows(one)] == ["hourly"]
    assert [r["entity"] for r in loads_off_rows(two)] == [""]
    fallback = {**loads_off_rows(one)[0], "key": "voll"}
    item, other = _run_default_items([*loads_off_rows(one), fallback], None)
    assert item["code"] == "loads_switched_off"
    assert item["message"].startswith("Loads switched off: “hourly”. They draw nothing")
    assert other["code"] == "assumed_run_voll"


def test_a_pocket_that_never_had_a_load_keeps_its_figure():
    from services.adequacy.critical_feeders import COMPOSED, pocket_series

    n = off("hourly")
    n.add("Bus", "empty", carrier="AC")
    row = {
        "name": "imp",
        "model": COMPOSED,
        "buses": ["empty"],
        "pocket_buses": ["empty"],
        "feeders": ["imp"],
        "pocket_unavailability": 0.1,
        "reason": None,
    }
    assert len(pocket_series(n, [row], demand_scaled_in_place=True)) == 1
    assert row["reason"] is None
