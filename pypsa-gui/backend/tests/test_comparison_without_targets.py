"""E1-16: today's site is not held to the project's climate targets, and a remaining shortfall names its cause."""

import queue
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pypsa
import pytest

from services.results import baseline as B
from services.results import finance_case as FC

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "project_templates"))
import eh_templates as T  # noqa: E402

LIMIT = 2_850.0  # t a year; without a limit the plan emits 2,855 t


def _solved(change):
    import routers.simulation as sim_router
    from routers.projects import _solver_config_from_dict
    from services.pypsa_service import PyPSAService
    from services.solver_service import run_simulation
    from tests.conftest import install_network_into_backend

    install_network_into_backend(T.BUILDERS["eh_microgrid"]())
    cfg = _solver_config_from_dict(T.solver_config("eh_microgrid"))
    n = PyPSAService.get_network()
    change(n, cfg)
    sim_router._state["solver_config"] = cfg
    state = {}
    status, cond = run_simulation(
        cfg,
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **k: state.update(k),
    )
    assert status in ("ok", "optimal"), cond
    return n, cfg, state


def _case(n, cfg, state):
    import routers.results as R
    from models.finance import FinanceInputs

    B.clear_cache()
    base = B.solve_baseline(n, cfg, FC.baseline_plan(n, cfg))
    B.clear_cache()
    return FC.build_finance_case(
        n,
        cfg,
        FinanceInputs.model_validate(cfg.finance),
        result_df=R._result_df,
        lost_load=state.get("last_lost_load"),
        baseline=base,
    ), base


def _comparison(case):
    return {ln.key: ln.amount for t in case.counterfactual for ln in t.lines}


def _typed_row(n, _cfg):
    n.add(
        "GlobalConstraint",
        "my_cap",
        type="primary_energy",
        carrier_attribute="co2_emissions",
        sense="<=",
        constant=LIMIT,
    )


@pytest.fixture
def without_target(reset_backend):
    return _comparison(_case(*_solved(lambda n, cfg: None))[0])


@pytest.mark.live_solve
@pytest.mark.parametrize(
    "change, target",
    [
        (lambda n, cfg: setattr(cfg, "co2_limit_t_per_yr", LIMIT), "co2_limit"),
        (_typed_row, "co2_limit"),
        (
            lambda n, cfg: setattr(cfg, "min_renewable_fraction", 0.82),
            "renewable_share",
        ),
    ],
)
def test_the_comparison_site_is_the_same_with_and_without_a_target(
    without_target, change, target
):
    n, cfg, state = _solved(change)
    case, base = _case(n, cfg, state)
    got = _comparison(case)
    assert float(base.lost_load["lost_load_t"].sum().sum()) == 0.0
    if target == "renewable_share":
        # The plan itself leaves load unserved to reach 82 %: charged to the project and said of the project.
        assert got.pop("counterfactual:shed_at_voll") > 0.0
        assert [f for f in case.flags if f.startswith("project_sheds_more:")]
    assert not [
        f
        for f in case.flags
        if f.startswith(("counterfactual_shed_at_voll", "baseline_shed:"))
    ]
    assert got.keys() == without_target.keys()
    for key, amount in without_target.items():
        assert got[key] == pytest.approx(amount, rel=1e-4, abs=1.0), key
    assert f"baseline_targets_left_out:{target}" in case.flags
    assert base.network.global_constraints.empty
    # The project itself keeps its target.
    assert (
        target != "co2_limit"
        or cfg.co2_limit_t_per_yr == LIMIT
        or "my_cap" in n.global_constraints.index
    )


@pytest.mark.live_solve
def test_a_limit_the_plan_nearly_meets_hardly_moves_the_npv(reset_backend):
    from services.finance.engine import run_case

    npv = []
    for limit in (None, LIMIT):
        case, _base = _case(
            *_solved(
                lambda n, cfg, limit=limit: setattr(cfg, "co2_limit_t_per_yr", limit)
            )
        )
        npv.append(run_case(case).metrics["project_pre_tax_npv"])
    assert abs(npv[1] - npv[0]) < 1.0e6  # it was 152 million


def test_all_three_targets_and_only_they_leave_the_comparison():
    cfg = SimpleNamespace(
        co2_limit_t_per_yr=0.0,
        min_renewable_fraction=0.5,
        min_cfe_share=0.9,
        voll=5_000.0,
        island_constraints=True,
        import_energy_cap_mwh_per_year=10.0,
        reserve_margin=0.15,
    )
    n = pypsa.Network()
    assert B.climate_targets(n, cfg) == (
        "co2_limit",
        "renewable_share",
        "clean_energy_share",
    )
    conf = B._without_targets(cfg)
    assert (
        conf.co2_limit_t_per_yr,
        conf.min_renewable_fraction,
        conf.min_cfe_share,
    ) == (None, None, None)
    assert B.climate_targets(n, conf) == ()
    assert (
        conf.voll,
        conf.island_constraints,
        conf.import_energy_cap_mwh_per_year,
        conf.reserve_margin,
    ) == (5_000.0, True, 10.0, 0.15)
    assert cfg.min_cfe_share == 0.9  # a copy
    assert (
        FC.network_rules(n, cfg) == {"targets_left_out": 1}
        and FC.network_rules(n, conf) == {}
    )


@pytest.mark.parametrize(
    "flow, cause", [([10.0, 4.0], "connection"), ([9.0, 4.0], "supply")]
)
def test_the_shed_names_a_full_connection_only_when_it_is_full(flow, cause):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030", periods=2, freq="h"))
    n.add("Bus", ["grid", "site"])
    n.add("Link", "poc", bus0="grid", bus1="site", p_nom=10.0)
    n.links["p_nom_opt"] = 10.0
    n.links_t.p0["poc"] = flow
    lost = {
        "lost_load_t": pd.DataFrame({"load": [5.0, 0.0]}, index=n.snapshots)
    }  # shed in the first hour only
    parsed = SimpleNamespace(
        poc_link="poc", connection=None, timezone="UTC", import_links=["poc"]
    )
    base = SimpleNamespace(network=n, lost_load=lost)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(FC._lp, "import_links", lambda _parsed: ["poc"])
        assert FC._shed_cause(base, parsed, ["load"], 5_000.0) == cause


def test_the_notes_say_what_is_left_out_and_what_the_shed_costs():
    left = B.flag_text("baseline_targets_left_out:co2_limit,clean_energy_share")
    assert (
        "The CO2 limit and the minimum clean energy share of the project do not apply"
        in left
    )
    assert "may go on as it is" in left
    shed = B.flag_text("baseline_shed:connection:4171.15:20855750")
    assert (
        "4,171 MWh" in shed
        and "€\xa021\xa0m a year" in shed
        and "€\xa05,000/MWh" in shed
    )
    assert "connection is full" in shed and "in favour of the project" in shed
    own = B.flag_text("project_sheds_more:635.24:3176200", "USD")
    assert (
        "635 MWh" in own
        and "$\xa03.2\xa0m a year" in own
        and "against the project" in own
    )
