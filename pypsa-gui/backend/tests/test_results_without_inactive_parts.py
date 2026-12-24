"""
No result counts a switched-off part: the same network is solved without and with
such parts, and every figure read from the two runs is the same.
"""

import math
import queue
import threading

import pandas as pd
import pypsa
import pytest

from services.solver_service import SolverConfig, run_simulation

OFF = {"active": False}


def _net(dead: bool, staged: bool) -> pypsa.Network:
    n = pypsa.Network()
    age = {}
    if staged:
        n.set_snapshots(
            pd.MultiIndex.from_product(
                [[2030, 2040], range(4)], names=["period", "timestep"]
            )
        )
        n.investment_periods = [2030, 2040]
        age = {"build_year": 2030, "lifetime": 40.0}
    else:
        n.set_snapshots(pd.date_range("2030-01-01", periods=4, freq="h"))
        age = {"build_year": 2028, "lifetime": 40.0}
    stages = len(n.snapshots) // 4
    for carrier in ("wind", "gas", "AC", "battery", "hydrogen"):
        n.add("Carrier", carrier, co2_emissions=0.2 if carrier == "gas" else 0.0)
    n.add("Bus", ["a", "b"], v_nom=110.0, carrier="AC")
    n.add("Bus", "h", carrier="hydrogen")
    n.add(
        "Generator",
        "gas",
        bus="a",
        carrier="gas",
        p_nom=300.0,
        marginal_cost=10.0,
        capital_cost=5.0,
        **age,
    )
    n.add(
        "Generator",
        "wind",
        bus="a",
        carrier="wind",
        p_nom=40.0,
        capital_cost=7.0,
        p_max_pu=[1, 0.5, 0, 1] * stages,
        **age,
    )
    # A must-take block larger than the load, so some wind is curtailed too.
    n.add(
        "Generator",
        "wind b",
        bus="b",
        carrier="wind",
        p_nom_extendable=True,
        p_nom_min=160.0,
        p_nom_max=170.0,
        capital_cost=9.0,
        p_max_pu=[1, 0, 0, 0] * stages,
        **age,
    )
    n.add("Load", "d", bus="b", p_set=130.0, carrier="AC")
    n.add("Load", "h2", bus="h", p_set=6.0, carrier="hydrogen")
    n.add(
        "Line",
        "l",
        bus0="a",
        bus1="b",
        x=1.0,
        r=0.01,
        s_nom=300.0,
        capital_cost=1.0,
        carrier="AC",
        **age,
    )
    n.add(
        "Link",
        "ely",
        bus0="b",
        bus1="h",
        p_nom=10.0,
        efficiency=0.7,
        capital_cost=4.0,
        fom_cost=1.0,
        carrier="hydrogen",
        **age,
    )
    n.add(
        "StorageUnit",
        "s",
        bus="b",
        carrier="battery",
        p_nom=10.0,
        max_hours=2,
        capital_cost=3.0,
        **age,
    )
    n.add("Store", "e", bus="b", carrier="battery", e_nom=5.0, capital_cost=1.0, **age)
    if dead:
        age["build_year"] -= 8
        n.add(
            "Generator",
            "wind off",
            bus="a",
            carrier="wind",
            p_nom=300.0,
            capital_cost=11.0,
            p_max_pu=[1.0] * 4 * stages,
            **age,
            **OFF,
        )
        n.add(
            "Generator",
            "gas off",
            bus="a",
            carrier="gas",
            p_nom=100.0,
            p_nom_min=100.0,
            p_nom_max=110.0,
            p_nom_extendable=True,
            marginal_cost=1.0,
            capital_cost=11.0,
            **age,
            **OFF,
        )
        n.add("Load", "d off", bus="b", p_set=77.0, carrier="AC", **OFF)
        n.add(
            "Line",
            "l off",
            bus0="a",
            bus1="b",
            x=1.0,
            r=0.01,
            s_nom=300.0,
            capital_cost=11.0,
            carrier="AC",
            **age,
            **OFF,
        )
        n.add(
            "Link",
            "ely off",
            bus0="b",
            bus1="h",
            p_nom=50.0,
            efficiency=0.7,
            capital_cost=11.0,
            fom_cost=2.0,
            carrier="hydrogen",
            **age,
            **OFF,
        )
        n.add(
            "StorageUnit",
            "s off",
            bus="b",
            carrier="battery",
            p_nom=60.0,
            max_hours=2,
            state_of_charge_initial=20.0,
            capital_cost=11.0,
            **age,
            **OFF,
        )
        n.add(
            "Store",
            "e off",
            bus="b",
            carrier="battery",
            e_nom=55.0,
            e_initial=5.0,
            capital_cost=11.0,
            **age,
            **OFF,
        )
    return n


def _solved(dead: bool, staged: bool):
    n = _net(dead, staged)
    cfg = SolverConfig(multi_investment_periods=staged)
    status = run_simulation(
        cfg,
        n,
        threading.Lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **_: None,
    )
    assert tuple(status) == ("ok", "optimal")
    return n, cfg


def _differences(a, b, at=""):
    """Where two payloads differ; a figure of 0 for a switched-off part is no difference."""
    number = (int, float)
    if isinstance(a, dict) and isinstance(b, dict):
        for key in sorted(set(a) | set(b), key=str):
            yield from _differences(a.get(key), b.get(key), f"{at}.{key}")
    elif isinstance(a, list) and isinstance(b, list):
        off = [
            r
            for r in b
            if isinstance(r, dict)
            and str(r.get("name", r.get("asset"))).endswith(" off")
        ]
        for row in off:
            for key, value in row.items():
                if key.endswith("_eur") and value:
                    yield f"{at}[{row.get('name')}].{key}", 0, value
        b = [r for r in b if not any(r is o for o in off)]
        if len(a) != len(b):
            yield f"{at}[length]", len(a), len(b)
        for i, (x, y) in enumerate(zip(a, b)):
            yield from _differences(x, y, f"{at}[{i}]")
    elif isinstance(a, number) and isinstance(b, number):
        if not math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-6):
            yield at, a, b
    elif a != b and not (a is None and isinstance(b, list) and not any(b)):
        yield at, a, b


@pytest.fixture(scope="module", params=[False, True], ids=["one stage", "two stages"])
def runs(request):
    return [_solved(dead, request.param) for dead in (False, True)]


ROUTES = (
    "asset_economics",
    "carrier_kpis",
    "cost_breakdown",
    "curtailment",
    "curtailment/by_cause",
    "economics_by_carrier",
    "energy_flows",
    "lcoh",
    "load_shape",
    "objective_decomposition",
    "statistics",
)


@pytest.mark.parametrize("route", ROUTES)
def test_a_result_is_the_same_with_and_without_switched_off_parts(
    route, runs, client, install_network, session_state
):
    answers = []
    for n, cfg in runs:
        install_network(n, name="P")
        state = session_state(client)
        state["status"] = "completed"
        state["solver_config"] = cfg
        answer = client.get(f"/api/results/{route}")
        assert answer.status_code == 200, answer.text
        answers.append(answer.json())
    assert list(_differences(*answers)) == []


def test_the_energy_flows_add_up_and_export(runs, client, install_network):
    """A switched-off store does not lose the level it would start with."""
    for n, _ in runs:
        install_network(n, name="P")
        checks = client.get("/api/results/energy_flows").json()["conservation"]
        assert checks["status"] == "ok", checks
        answer = client.get("/api/results/energy_flows.csv")
        assert answer.status_code == 200, answer.text


def test_the_losses_count_the_demand_that_is_served(runs, client, install_network):
    totals = []
    for n, _ in runs:
        install_network(n, name="P")
        totals.append(client.get("/api/results/losses").json()["total_demand_mwh"])
    assert totals[0] == totals[1] > 0


def test_compare_is_the_same_with_and_without_switched_off_parts(runs):
    from services.compare.capacity import _compute_capacity_summary
    from services.compare.curtailment import _compute_curtailment_summary
    from services.compare.economics import _compute_economics_summary

    views = []
    for n, cfg in runs:
        staged = isinstance(n.snapshots, pd.MultiIndex)
        periods = [2030, 2040] if staged else []
        views.append(
            [
                f(n, periods, staged, True).model_dump()
                for f in (
                    _compute_capacity_summary,
                    _compute_curtailment_summary,
                    _compute_economics_summary,
                )
            ]
        )
    assert list(_differences(*views)) == []


def test_fixed_cost_of_one_asset(runs):
    """The table behind the reports and Asset Detail: nothing charged for a part that is off."""
    from services.asset_results.compute import build_ctx, horizon_years
    from services.period_utils import years_in_service

    n, _ = runs[1]
    for name, link_years in (("ely off", 0.0), ("ely", None)):
        ctx = build_ctx(n, "Link", name, source="lopf", sns=n.snapshots)
        assert horizon_years(ctx) == (
            link_years
            if link_years is not None
            else pytest.approx(years_in_service(n, "Link")[name])
        )
    years = years_in_service(n, "Link")
    assert years["ely off"] == 0.0 and years["ely"] > 0


def test_the_firm_power_cost_split_leaves_them_out(runs):
    from services.solver.firm_power import cost_split

    if isinstance(runs[0][0].snapshots, pd.MultiIndex):
        pytest.skip("the split reads networks of one stage only")
    without, with_off = (cost_split(n, cfg) for n, cfg in runs)
    assert list(_differences(without, with_off)) == []
    assert not [r["name"] for r in with_off["rows"] if r["name"].endswith(" off")]
    assert with_off["residual"]["unexplained"] == pytest.approx(0.0, abs=1e-5)


@pytest.mark.parametrize("runs_at_all", [True, False])
def test_the_hydrogen_cost_charges_a_link_for_its_years_in_service(
    runs, client, install_network, runs_at_all
):
    solved = runs[1][0]
    solved.model.solver_model = None  # PyPSA copies no network with an open solver
    n = solved.copy()
    staged = isinstance(n.snapshots, pd.MultiIndex)
    if staged:
        n.investment_period_weightings["years"] = [10.0, 5.0]
    if not runs_at_all:
        for table in (n.links_t.p0, n.links_t.p1):
            table["ely"] = 0.0
    install_network(n, name="P")
    rows = {r["name"]: r for r in client.get("/api/results/lcoh").json()["rows"]}
    row, years = rows["ely"], 15.0 if staged else 1.0
    assert row["capex_eur_per_year"] > 0.0
    assert row["capex_eur"] == pytest.approx(row["capex_eur_per_year"] * years)
    assert rows["ely off"]["capex_eur"] == 0.0
    if runs_at_all:
        cost = row["capex_eur"] + row["vom_cost_eur"] + row["electricity_cost_eur"]
        assert row["lcoh_eur_per_mwh_h2"] == pytest.approx(
            cost / row["h2_produced_mwh"]
        )
    else:
        assert row["lcoh_eur_per_mwh_h2"] is None
