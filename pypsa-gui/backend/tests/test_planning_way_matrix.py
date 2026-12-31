"""Exercise the native gates and results of a three-stage site."""

import json
import queue
import threading
from datetime import date
from inspect import signature
from unittest.mock import patch

import pandas as pd
import pypsa
import pytest

from services import solver_service as solver
from services import validation_service as v
from services.adequacy import eh_report, solve_basis, sizing_loop_runner as sizing
from services.commercial import connection
from services.cost_totals import horizon_system_cost
from services.solver import pcs_statcom, planning_way as plan

YEARS = [2030, 2031, 2032]
WAYS = {
    "together": ("full", False),
    "stages": ("myopic", False),
    "look_ahead": ("myopic", True),
}


def config(way, **kwargs):
    return solver.SolverConfig(
        **plan.settings_for(way),
        multi_investment_periods=True,
        investment_periods=YEARS,
        discount_rate=0,
        **kwargs,
    )


def site():
    n = pypsa.Network()
    hours = pd.date_range("2030-01-01", periods=2, freq="h")
    n.set_snapshots(
        pd.MultiIndex.from_product([YEARS, hours], names=["period", "timestep"])
    )
    n.investment_periods = YEARS
    n.investment_period_weightings.loc[:, :] = 1.0
    n.snapshot_weightings.loc[:, ["objective", "generators"]] = 4380.0
    n.add("Bus", "site", v_nom=110)
    n.add("Carrier", "gas", co2_emissions=0.5)
    n.add("Carrier", "wind")
    n.add("Load", "demand", bus="site", p_set=[8, 8, 9, 9, 10, 10])
    return n


def run(n, cfg):
    state = {}
    status, why = solver.run_simulation(
        cfg,
        n,
        threading.RLock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **kw: state.update(kw),
    )
    assert (status, why) == ("ok", "optimal")
    return state


@pytest.mark.parametrize("rule", ["co2", "investment"])
def test_annual_limits(rule):
    # Each candidate lasts just its own year. Two blocks of 4380 h at
    # 8, 9, 10 MW. Cheap gas (0.5 t/MWh) may run at 3 MW on average
    # under 13140 t/yr. Flat demand and dear clean capacity make that
    # 5/6/7 MW of clean plant. Reverse the merit order for the budget:
    # every EUR 10,000 buys 1 MW, up to 2/4/6 MW respectively.
    co2 = rule == "co2"
    expected = [5, 6, 7] if co2 else [2, 4, 6]
    limits = (
        dict(co2_limit_t_per_yr=13140)
        if co2
        else dict(capex_budget_per_period={"2030": 20000, "2031": 40000, "2032": 60000})
    )
    for way in WAYS:
        n = site()
        gas_price = 10 if co2 else 100
        n.add(
            "Generator",
            "gas",
            bus="site",
            carrier="gas",
            p_nom=20,
            marginal_cost=gas_price,
        )
        # Future vintages are parked during look ahead. Existing dear
        # clean supply keeps those years feasible until they are decided.
        n.add("Generator", "backup", bus="site", p_nom=20, marginal_cost=500)
        for year in YEARS:
            n.add(
                "Generator",
                str(year),
                bus="site",
                carrier="wind",
                build_year=year,
                lifetime=1,
                overnight_cost=10000,
                p_nom_extendable=True,
                p_nom_max=20,
                marginal_cost=100 if co2 else 10,
            )
        run(n, config(way, **limits))
        matches(rule, way, "works")
        assert n.generators_t.p.backup.abs().max() < 1e-6
        sizes = n.generators.p_nom_opt.loc[list(map(str, YEARS))].tolist()
        assert sizes == pytest.approx(expected, abs=1e-6), way
        if way == "together":
            reference = sizes
        else:
            assert sizes == pytest.approx(reference, abs=1e-6)
        assert n.generators_t.p.gas.groupby(level=0).mean().tolist() == pytest.approx(
            [3, 3, 3] if co2 else [6, 5, 4], abs=1e-6
        )


@pytest.mark.parametrize("way", WAYS)
def test_security_when_nothing_left_to_build(way):
    n = site()
    n.add("Bus", "source", v_nom=110)
    for line in ("a", "b"):
        n.add("Line", line, bus0="source", bus1="site", s_nom=6, x=0.1, r=0.01)
    n.add(
        "Generator", "remote", bus="source", carrier="gas", p_nom=20, marginal_cost=10
    )
    n.add("Generator", "local", bus="site", carrier="gas", p_nom=20, marginal_cost=100)
    run(n, config(way, sclopf=True, sclopf_include_all_lines=True))
    matches("security", way, "works")
    # Either line alone can deliver only 6 MW. Without security, both
    # lines together would allow cheap imports to meet the entire load.
    assert n.generators_t.p.local.tolist() == pytest.approx(
        [2, 2, 3, 3, 4, 4], abs=1e-6
    )


@pytest.mark.parametrize("way", WAYS)
def test_cost_and_margin(way, request):
    n = site()
    n.loads_t.p_set["demand"] = 8.0
    n.add(
        "Generator",
        "plant",
        bus="site",
        carrier="gas",
        p_nom_extendable=True,
        p_nom_max=20,
        marginal_cost=10,
        build_year=2030,
        lifetime=3,
        overnight_cost=30000,
        outage_rate_value=0.1,
        outage_rate_basis="EFORd",
        mttr_hours=4.0,
    )
    cfg = config(way, reserve_margin=0.125)
    state = run(n, cfg)
    # 90% firm credit, 12.5% margin: 1.25 MW per MW of peak.
    assert n.generators.at["plant", "p_nom_opt"] == pytest.approx(10, abs=1e-6)
    matches("plan", way, "works")
    # Three years of 8 MW at EUR 10/MWh plus 10 MW at EUR 30,000/MW.
    total = 3 * 8 * 8760 * 10 + 10 * 30000
    assert horizon_system_cost(n, cfg) == pytest.approx(total)
    cost, why = solve_basis.study_cost(n, None)
    energy, note = eh_report.served_electricity_mwh(n, cfg)
    tea = eh_report.compute_tea(cost_eur=cost, served_energy_mwh=energy, no_energy=note)
    if way == "together":
        assert cost == pytest.approx(total)
        assert tea.lcoe_eur_per_mwh == pytest.approx(cost / (24 * 8760))
    else:
        assert (cost, why) == (None, solve_basis.MYOPIC)
        assert (
            tea.lcoe_eur_per_mwh is None
            and tea.lcoe_note == eh_report.WINDOWED_SOLVE_NOTE
        )
    matches("study_cost", way, "works")
    matches("energy_cost", way, "works" if tea.lcoe_eur_per_mwh else "refuses")
    matches("reserve_margin", way, "works")
    report = state["last_reserve_margin"]
    periods = [int(r["period"]) for r in report["by_period"]]
    if way != "together":
        request.node.add_marker(
            pytest.mark.xfail(
                strict=True,
                raises=PartialReport,
                reason="Task 95: margin report drops earlier stages",
            )
        )
    if periods == [2032] and report["partial_periods"]:
        raise PartialReport(periods)
    assert periods == YEARS


class PartialReport(AssertionError):
    pass


def grid(n):
    n.add("Bus", "grid", v_nom=110)
    n.add("Generator", "grid_supply", bus="grid", p_nom=20, marginal_cost=10)
    n.add("Link", "import", bus0="grid", bus1="site", p_nom=20)
    n.links["eh_role"] = "grid_import"


def tag_connection(n):
    pcs_statcom.tag_pq_link(
        n,
        "import",
        x_pu=0.1,
        pf=0.98,
        s_n_mva=20,
        p_cap_mw=20,
        pf_req=0.98,
        statcom_capital_cost=1000,
    )


@pytest.fixture(scope="module", params=WAYS)
def sizing_round(request):
    way = request.param
    n = site()
    grid(n)
    tag_connection(n)
    envelope = {
        "max": {"swing_mw": 1, "oscillation_amplitude_mw": 0, "oscillation_period_s": 2}
    }
    inp = sizing.SizingInputs("import", envelope, 10, 2000, 1, (20,))
    cfg = config(way)
    assert not sizing.refusals(cfg)
    # Observe the solve mode passed to the real commercial binding, before
    # PyPSA builds the model on the sizing loop's private network copy.
    apply = connection.apply_commercial_for_solve
    with patch.object(connection, "apply_commercial_for_solve", wraps=apply) as binding:
        result = sizing.solve_once(
            n, cfg, inp, {"cuts": {}, "frozen": {}}, reduce=False
        )
    return way, n, cfg, result, binding.call_args.kwargs["solve_strategy"]


def test_sizing(sizing_round):
    way, _, _, result, _ = sizing_round
    matches("sizing", way, "works")
    message = plan.MATRIX["sizing"][way].message
    assert "all years together" in message and "error" not in message
    assert "full year" in message
    assert "reduced year" in message and "refuses" in message
    assert result["condition"] == "optimal", result
    assert result["status"] == "ok", result


def test_sizing_follows_the_way(sizing_round, request):
    way, n, cfg, _, strategy = sizing_round
    if way != "together":
        assert any(
            "full-horizon" in reason for reason in sizing.basis_lines(cfg, n)
        ) == (strategy == "full")
        request.node.add_marker(
            pytest.mark.xfail(
                strict=True,
                raises=AssertionError,
                reason="Task 97: sizing ignores the way",
            )
        )
    assert strategy == cfg.solve_strategy


def test_way_contract():
    assert set(plan.Way) == set(WAYS)
    for way, (strategy, ahead) in WAYS.items():
        assert plan.settings_for(way) == {
            "solve_strategy": strategy,
            "lf_aggregate_future": ahead,
        }
        assert plan.way_of(config(way)) == way
    assert plan.way_of(solver.SolverConfig(lf_aggregate_future=True)) == "together"
    assert plan.way_of(solver.SolverConfig(solve_strategy="rolling")) is None
    with pytest.raises(ValueError):
        plan.settings_for("rolling")
    n = pypsa.Network()
    assert not plan.applies(n)
    n.set_investment_periods([2030])
    assert not plan.applies(n)
    assert plan.applies(site())
    with pytest.raises(ValueError, match="^Unknown solve strategy unknown$"):
        plan.way_of(solver.SolverConfig(solve_strategy="unknown"))


def matches(row, way, actual):
    cell = plan.MATRIX[row][way]
    assert cell.status == actual, (row, way, cell)
    assert cell.message.strip().endswith(".")


def gate(issues, code):
    errors = [i.code for i in issues if i.severity == "error"]
    assert errors in ([], [code]), errors
    return "refuses" if errors else "works"


GATES = {
    "ens": (
        v._check_ens_cap_coherence,
        dict(ens_cap_permyriad=1, voll=5000),
        "ens_cap",
    ),
    "imports": (
        v._check_import_energy_cap,
        dict(import_energy_cap_mwh_per_year=500, import_energy_links=["import"]),
        "import_energy_cap",
    ),
    "renewables": (
        v._check_min_renewable_fraction,
        dict(min_renewable_fraction=0.6),
        "min_renewable_fraction",
    ),
    "carbon_free": (
        v._check_min_cfe_share,
        dict(min_cfe_share=0.7, commercial={"poc_link": "import"}),
        "min_cfe_share",
    ),
    "firm_power": (v._check_firm_power, dict(firm_power_k=1), "firm_power"),
}


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("row", GATES)
def test_yearly_rule(row, way):
    check, options, code = GATES[row]
    cfg = config(way, **options)
    if row == "imports":
        n = site()
        grid(n)
        issues = check(n, cfg)
    else:
        issues = check(cfg)
    matches(row, way, gate(issues, code + "_unsupported_strategy"))


@pytest.mark.parametrize("way", WAYS)
def test_grid(way):
    n = site()
    n.buses.at["site", "control"] = "Slack"
    n.add(
        "Generator",
        "local",
        bus="site",
        p_nom_extendable=True,
        p_nom=20,
        marginal_cost=100,
        control="Slack",
    )
    cfg = config(way, run_ac_pf_after_lopf=True)
    issues = v.validate_for_run(n, cfg)
    assert any(i.code == "myopic_with_ac_pf" for i in issues) == (way != "together")
    locked = [
        i.severity
        for i in issues
        if i.code == "myopic_capacity_locked_after_first_period"
    ]
    assert locked == ([] if way == "together" else ["warning"])
    matches("first_stage", way, "works")
    matches(
        "flow_after", way, gate(v._check_stage2_ac_pf(n, cfg), "stage2_multi_period")
    )
    matches("flow_alone", way, gate(v._check_pf(n), "stage2_multi_period"))
    n.add("Bus", "remote", v_nom=110)
    for year in YEARS:
        n.add(
            "Line",
            str(year),
            bus0="remote",
            bus1="site",
            x=0.1,
            r=0.01,
            s_nom=20,
            build_year=year,
        )
    for scope in ("horizon", "current_period"):
        cfg = config(
            way, sclopf=True, sclopf_include_all_lines=True, sclopf_scope=scope
        )
        matches(
            "changing_grid_" + scope,
            way,
            gate(v._check_sclopf(n, cfg), "sclopf_grid_changes"),
        )


@pytest.mark.parametrize("way", WAYS)
def test_other_gates(way):
    from services.integrated_design import engine
    from services.solver import fixed_sizes, island, contingency_dispatch as cd
    from tests.test_island_rows import _island, _net

    n = site()
    grid(n)
    cfg = config(way)
    for row, settings in [
        ("reduced_year", cfg),
        ("linked_days", config(way, lf_time_base="monthly_linked")),
    ]:
        reasons = sizing.refusals(settings)
        if reasons:
            assert row == "linked_days" and "linked representative days" in reasons[0]
        else:
            with pytest.raises(sizing.SizingLoopRefusal, match="one investment period"):
                sizing.reduce_year(n, settings)
        matches(row, way, "refuses")
    with pytest.raises(engine.job.Refused, match="site in stages"):
        engine.refuse(n, engine.C.Goal(engine.C.CAPEX))
    matches("integrated_design", way, "refuses")
    with pytest.raises(island.IslandMultiPeriodRefusal, match="2030, 2031 and 2032"):
        island.island_study(n, _island())
    matches("islanding_study", way, "refuses")
    outages = [dict(kind="grid_loss", frequency_per_year=1, duration_h=1)]
    data = {"units": {"demand": {"kind": "load", "critical": True}}}
    with pytest.raises(
        cd.ContingencyDispatchError,
        match="multi-period networks" if way == "together" else "myopic",
    ):
        cd._wrap_with_contingency_dispatch(
            n,
            None,
            config(way, contingency_scenarios=outages, voll=5000),
            inputs=(data, ()),
        )
    matches("outages", way, "refuses")
    fixed = fixed_sizes.issues(n, config(way, fixed_sizes="nameplate"))
    assert not fixed or fixed[0][1] == "fixed_sizes_with_myopic"
    matches("fixed", way, "refuses" if fixed else "works")
    n = _net(hours=4)
    n.set_investment_periods(YEARS)
    try:
        fn = island._wrap_with_island(
            n, None, config(way, island_constraints=True), island=_island()
        )
    except island.IslandRefusal as exc:
        assert "myopic" in str(exc)
        matches("island", way, "refuses")
    else:
        n.optimize.create_model(multi_investment_periods=True)
        fn(n, n.snapshots)
        assert set(n._island_facts["periods"]) == set(map(str, YEARS))
        matches("island", way, "works")


@pytest.mark.parametrize("way", WAYS)
def test_fee_and_converters(way):
    from models.commercial import ConnectionAgreement, TariffItem, TariffPeriod
    from services.solver import myopic

    n = site()
    grid(n)
    fee = TariffItem(
        id="cap",
        kind="capacity",
        unit="per_kw_year",
        periods=[TariffPeriod(name="all", rate=2)],
    )
    agreement = ConnectionAgreement(
        kind="firm", import_cap_mw=20, capacity_fee=fee, available_from=date(2030, 1, 1)
    )
    cfg = config(way)
    try:
        applied = connection.apply_connection_agreement(
            n,
            agreement,
            poc_link="import",
            solve_strategy=cfg.solve_strategy,
            multi_period=True,
        )
    except connection.CommercialBindingError as exc:
        assert "capacity fee" in str(exc)
        matches("fee", way, "refuses")
    else:
        assert applied.facts["connection"]["fee_eur_per_mw_year"] == 2000
        applied.undo()
        matches("fee", way, "works")
    tag_connection(n)
    snaps = (
        n.snapshots
        if way == "together"
        else myopic._build_iteration_snapshots(n, 2031, YEARS, cfg)[0]
    )
    n.optimize.create_model(snapshots=snaps, multi_investment_periods=True)
    try:
        pcs_statcom._wrap_with_pcs_statcom(n, None)(n, snaps)
    except pcs_statcom.PcsStatcomRefusal as exc:
        assert "Limited foresight" in str(exc)
        matches("converters", way, "refuses")
    else:
        assert any("statcom" in k.lower() for k in n.model.variables)
        matches("converters", way, "works")


@pytest.mark.parametrize("way", WAYS)
def test_loop_entry_points(way, monkeypatch):
    from fastapi import HTTPException
    from services import site_location
    from services.adequacy import (
        coupling_loop_runner as cap,
        margin_loop_runner as margin,
        site_shortfall,
    )
    from services.pypsa_service import PyPSAService

    # Stop both workers at their first fleet read, after the synchronous
    # strategy checks. The standard itself is solved in test_cost_and_margin.
    class ReadingFleet(Exception):
        pass

    n = site()
    cfg = config(way, voll=5000)

    def stop(network, settings, island):
        assert network is n and settings is cfg
        raise ReadingFleet

    monkeypatch.setattr(site_location, "active_refusal", lambda: None)
    monkeypatch.setattr(PyPSAService, "get_network", lambda: n)
    monkeypatch.setattr(site_shortfall, "read_loop", stop)
    for row, start, body in [
        ("reliability_loop", cap.start_coupling_loop, cap.CouplingLoopRequest),
        ("margin_loop", margin.start_margin_loop, margin.MarginLoopRequest),
    ]:
        try:
            start(
                body(target_lole_h=3, draws=10),
                solver_state={"solver_config": cfg},
                state_update=None,
                publish_study=None,
            )
        except ReadingFleet:
            matches(row, way, "works")
            assert "can start" in plan.MATRIX[row][way].message
        except HTTPException as exc:
            assert exc.status_code == 422 and "myopic" in str(exc.detail)
            matches(row, way, "refuses")
        else:
            pytest.fail("The loop bypassed the fleet read")


def test_reliability_checks_the_same_design_in_every_way():
    from services.adequacy import mc

    n = site()
    n.add(
        "Generator",
        "local",
        bus="site",
        p_nom=9,
        outage_rate_value=0.1,
        outage_rate_basis="EFORd",
        mttr_hours=4,
    )
    results = {}
    for way in WAYS:
        inputs = mc.snapshot_inputs(n, cfg=config(way))
        lost, energy = mc.simulate(inputs, draws=2, seed=4)
        assert len(lost) == len(energy) == 2
        assert (energy > 0).all()
        matches("reliability", way, "not needed")
        results[way] = lost.tolist(), energy.tolist()
    for way in WAYS:
        assert results[way] == results["together"], way


def test_grid_code_checks_the_same_saved_design_in_every_way(tmp_path):
    from services.adequacy import grid_readiness
    from tests.test_campus_electrical_service import hub_network

    hub = hub_network()
    hub.set_investment_periods(YEARS)
    cards = {}
    settings = tmp_path / "solver_config.json"
    for way in WAYS:
        settings.write_text(json.dumps(plan.settings_for(way)), encoding="utf-8")
        card = grid_readiness.grid_readiness(tmp_path, hub, "eu_rfg_dcc_ce")
        assert not card["profile"]["error"] and card["rows"]
        matches("grid_code", way, "not needed")
        cards[way] = card
    for way in WAYS:
        assert cards[way] == cards["together"], way


@pytest.mark.parametrize("dated", [False, True])
def test_campus_and_short_circuit_take_only_design_inputs(dated):
    from gridspine.drivers import campus_study
    from gridspine.static.branch_years import at_period
    from gridspine.static.campus_sc import campus_fault_levels
    from gridspine.schema.contracts import ContractError
    from tests.test_campus_electrical_service import hub_network

    assert tuple(signature(campus_study.draft_campus).parameters) == (
        "n",
        "island",
        "f_hz",
        "layout",
    )
    assert tuple(signature(campus_study.check_campus).parameters) == ("spec",)
    assert tuple(signature(campus_study.build_campus).parameters) == ("spec", "reader")
    assert tuple(signature(campus_fault_levels).parameters) == (
        "campus",
        "installed",
        "island",
        "minimum",
        "end_of_fault",
    )

    hub = hub_network()
    if dated:
        hub.set_investment_periods(YEARS)
        hub.links.loc["grid_import", "build_year"] = YEARS[0]
    spec = campus_study.draft_campus(hub).spec
    campus_study.check_campus(spec)
    campus = campus_study.build_campus(spec)
    assert bool(campus.branch_years) is dated
    if dated:
        with pytest.raises(ContractError, match="needs the period"):
            campus_fault_levels(campus, installed=set())
        campus = at_period(campus, YEARS[0])
    levels = campus_fault_levels(campus, installed=set())
    assert (levels.ikss_max_ka > 0).all()
    for way in WAYS:
        matches("campus", way, "not needed")
        matches("short_circuit", way, "not needed")
        for row in ("campus", "short_circuit"):
            assert "choose the period" in plan.MATRIX[row][way].message.lower()


def test_complete_table():
    rows = """first_stage flow_after flow_alone changing_grid_current_period
        changing_grid_horizon linked_days reduced_year integrated_design
        islanding_study outages fixed island fee converters reliability_loop
        margin_loop reliability grid_code campus short_circuit plan security
        study_cost energy_cost reserve_margin sizing co2 investment"""
    assert set(plan.MATRIX) == set(rows.split()) | set(GATES)
    for row in plan.MATRIX.values():
        assert set(row) == set(WAYS)


def test_rolling_is_separate():
    cfg = solver.SolverConfig(solve_strategy="rolling", multi_investment_periods=True)
    assert (
        gate(v._check_rolling_horizon(site(), cfg), "rolling_with_multi_period")
        == "refuses"
    )
