# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Check the sizing loop's staged solve against the project solve and hand costs."""

import queue
import threading
from dataclasses import replace

import pandas as pd
import pypsa
import pytest
from pypsa.optimization.optimize import OptimizationAccessor

from gridspine.ingest.load_pf import Q_SET_SOURCE

from services.adequacy import sizing_loop_runner as sizing
from services.solver.pcs_statcom import tag_pq_link
from services.solver_service import SolverConfig, run_simulation

YEARS = [2030, 2040]
NO_CUTS = {"cuts": {}, "frozen": {}}
HOURS_PER_YEAR = 8760


def _site(periods=()):
    net = pypsa.Network()
    hours = pd.date_range("2030-01-01", periods=2, freq="h")
    net.set_snapshots(hours)
    net.snapshot_weightings.loc[:, ["objective", "generators"]] = HOURS_PER_YEAR / 2
    net.add("Carrier", "AC")
    net.add("Bus", "grid", carrier="AC")
    net.add("Bus", "site", carrier="AC")
    net.add("Generator", "supply", bus="grid", carrier="AC", p_nom=10, marginal_cost=10)
    net.add(
        "Link",
        "trafo",
        bus0="grid",
        bus1="site",
        carrier="AC",
        p_nom_extendable=True,
        p_nom_max=6,
        capital_cost=100,
        build_year=2030,
        lifetime=20,
    )
    tag_pq_link(
        net,
        "trafo",
        x_pu=0,
        pf=1,
        s_n_mva=6,
        p_cap_mw=6,
        pf_req=1,
        statcom_capital_cost=100,
    )
    net.add("Load", "load", bus="site", p_set=pd.Series([4.0, 4.0], index=hours))
    net.loads.at["load", Q_SET_SOURCE] = "user"  # explicit unity power factor
    if periods:
        net.set_investment_periods(periods)
        net.snapshots.name = "project_snapshots"
    if len(periods) == 2:
        net.investment_period_weightings.loc[:, "years"] = [2.0, 3.0]
        net.investment_period_weightings.loc[:, "objective"] = [2.0, 3.0]
        net.loads_t.p_set.loc[2040, "load"] = 8.0
        net.add(
            "Generator",
            "new",
            bus="site",
            carrier="AC",
            p_nom_extendable=True,
            p_nom_max=2,
            capital_cost=80,
            marginal_cost=5,
            build_year=2040,
            lifetime=5,
        )
    return net


def _inputs():
    return sizing.SizingInputs(
        link="trafo",
        envelope={
            "phases": [{"swing_mw": 0.0}],
            "max": {
                "swing_mw": 0.0,
                "oscillation_amplitude_mw": 0.0,
                "oscillation_period_s": 2.0,
            },
        },
        ramp_mw_per_min=10,
        sk_mva=500,
        pst_limit=0.35,
        transformer_library_mva=(4.0, 6.0),
        reduce=False,
    )


def _config(multi_periods):
    return SolverConfig(
        multi_investment_periods=multi_periods, auto_discount_periods=False
    )


def _expected_cost():
    # The transformer stands for two first-stage years and three second-stage years.
    transformer = 6 * 100 * (2 + 3)  # MW × EUR/(MW·year) × years
    # The 2 MW local unit is available only in the second stage.
    local = 2 * 80 * 3
    first_energy = 4 * HOURS_PER_YEAR * 10 * 2
    second_energy = (6 * 10 + 2 * 5) * HOURS_PER_YEAR * 3
    return transformer + local + first_energy + second_energy


def test_full_round_matches_the_project_and_hand_cost_with_two_stages():
    net = _site(YEARS)
    cfg = _config(True)
    direct = net.copy()
    status, condition = run_simulation(
        cfg,
        direct,
        threading.RLock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **_kwargs: None,
    )
    assert (status, condition) == ("ok", "optimal")
    assert direct.objective == pytest.approx(_expected_cost(), rel=1e-6)

    result = sizing.solve_once(net, cfg, _inputs(), NO_CUTS, reduce=False)

    assert net.snapshots.name == "project_snapshots"
    assert result["status"] == "ok", result
    solved = result["network"]
    assert solved.snapshots.name == "snapshot"
    assert result["cost_eur"] == pytest.approx(_expected_cost(), rel=1e-6)
    assert result["cost_eur"] == pytest.approx(direct.objective, rel=1e-6)
    assert result["sizes"]["trafo"] == pytest.approx(6, rel=1e-6)
    assert result["sizes"]["trafo"] == pytest.approx(
        direct.links.at["trafo", "p_nom_opt"], rel=1e-6
    )
    assert solved.generators.at["new", "p_nom_opt"] == pytest.approx(2, rel=1e-6)
    assert solved.generators.at["new", "p_nom_opt"] == pytest.approx(
        direct.generators.at["new", "p_nom_opt"], rel=1e-6
    )
    assert solved.generators_t.p["new"].tolist() == pytest.approx([0, 0, 2, 2])


def test_full_year_loop_converges_and_leaves_the_project_unchanged(tmp_path):
    net = _site(YEARS)
    before, after = tmp_path / "before.nc", tmp_path / "after.nc"
    net.export_to_netcdf(before)

    result = sizing.run_sizing(
        net, replace(_config(True), solve_strategy="myopic"), _inputs()
    )

    assert result["status"] == "converged", result["verdict"]
    assert (
        "the project solves myopic; the loop sizes one full-horizon LP"
        in result["basis_note"]
    )
    assert result["final"]["cost_eur"] == pytest.approx(_expected_cost(), rel=1e-6)
    assert result["final"]["sizes"]["trafo"] == pytest.approx(6, rel=1e-6)
    assert net.snapshots.name == "project_snapshots"
    net.export_to_netcdf(after)
    assert before.read_bytes() == after.read_bytes()


@pytest.mark.parametrize("periods", [(), (2030,)], ids=["flat", "one_period"])
def test_flat_and_one_period_rounds_have_the_same_sizes_and_cost(periods):
    result = sizing.solve_once(
        _site(periods), _config(bool(periods)), _inputs(), NO_CUTS, reduce=False
    )

    assert result["status"] == "ok", result
    assert result["cost_eur"] == 4 * 100 + 4 * HOURS_PER_YEAR * 10
    assert result["sizes"]["trafo"] == 4


@pytest.mark.parametrize("multi", [False, True])
def test_round_passes_the_configured_period_flag_to_optimization(monkeypatch, multi):
    passed = []

    def probe(_accessor, **keywords):
        passed.append(keywords.get("multi_investment_periods"))
        return "warning", "infeasible"

    monkeypatch.setattr(OptimizationAccessor, "__call__", probe)
    sizing.solve_once(
        _site(YEARS if multi else ()), _config(multi), _inputs(), NO_CUTS, reduce=False
    )

    assert passed == [multi]


def test_reduced_year_stays_refused_for_a_staged_site():
    with pytest.raises(
        sizing.SizingLoopRefusal,
        match="^the sizing loop solves one investment period; run the periods myopically$",
    ):
        sizing.run_sizing(_site(YEARS), _config(True), replace(_inputs(), reduce=True))
