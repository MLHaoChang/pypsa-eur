# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The MATPOWER case has the sizes that the last run chose, only while that run is up to date."""

import json

import pandas as pd
import pypsa
import pytest

from harness.outcomes import _matpower_holds
from routers import io as io_router
from services.pypsa_service import PyPSAService
from services.vintage_service import set_bounds_for_asset
from tests.test_pg13_edit_keeps_run import _wait_idle
from tests.test_project_flow import site  # noqa: F401

CHOSE = "%% Sizes are the ones the last run chose"
ENTERED = "%% Sizes are the ones entered in the network"


def _plan(load: float) -> pypsa.Network:
    """A unit, a line and a transformer that grow to a flat ``load`` (MW), and one of each that nothing needs."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.snapshot_weightings.loc[:, :] = 4380.0
    n.add("Carrier", "AC")
    n.add("Bus", ["a", "b", "far", "far2"], v_nom=20.0, carrier="AC")
    n.add("Bus", ["low", "low2"], v_nom=0.4, carrier="AC")
    grows = {"capital_cost": 1.0}
    branch = {"s_nom_extendable": True, "s_nom_max": 3 * load + 9, **grows}
    n.add(
        "Generator", "g", bus="a", p_nom=1.0, p_nom_extendable=True, p_nom_max=3 * load + 9, marginal_cost=5, **grows
    )  # fmt: skip
    n.add(
        "Generator", "dear", bus="b", p_nom=3.0, p_nom_extendable=True, p_nom_max=3 * load + 9, marginal_cost=9e3, **grows
    )  # fmt: skip
    line = {"x": 4.0, "r": 0.4, "b": 1e-5, **branch}
    n.add("Line", "ab", bus0="a", bus1="b", s_nom=load / 4, **line)
    n.add("Line", "spare", bus0="b", bus1="far", s_nom=7.0, **line)
    n.add("Line", "empty", bus0="b", bus1="far2", s_nom=0.0, **line)
    unit = {"x": 0.06, "r": 0.01, **branch}
    n.add("Transformer", "t", bus0="b", bus1="low", s_nom=load / 2, **unit)
    n.add("Transformer", "t2", bus0="b", bus1="low2", s_nom=2.0, **unit)
    n.add("Load", "d", bus="low", p_set=load)
    return n


def _run(client):
    assert client.post("/api/simulation/run").status_code == 200
    assert _wait_idle(client)["status"] == "completed"


def _case(client, **asked):
    got = client.get("/api/io/export/matpower", params=asked)
    assert got.status_code == 200, got.text
    parsed = pypsa.Network()
    io_router._parse_matpower(parsed, got.text)
    return got.text, json.loads(got.headers["x-exported-snapshot"]), parsed


@pytest.fixture
def live(client, bound_ctx):
    """The open project's own network."""

    def _live():
        with bound_ctx(client):
            return PyPSAService.get_network()

    return _live


@pytest.fixture
def holds(client, bound_ctx):
    """The assistant's check of a case against the open project."""

    def _holds(parsed, text):
        with bound_ctx(client):
            return _matpower_holds(PyPSAService.get_network(), parsed, text)

    return _holds


@pytest.mark.parametrize("load", [0.1, 40.0], ids=["100 kW", "40 MW"])
def test_the_case_of_a_plan_has_the_sizes_and_impedances_it_was_built_with(
    client, site, live, holds, load  # noqa: F811
):  # fmt: skip
    site(_plan(load), name="sized")
    text, hour, entered = _case(client)
    assert ENTERED in text and CHOSE not in text
    assert (hour["extendable"], hour["solved_sizes"], hour["not_built"]) == (True, False, 0)  # fmt: skip
    assert entered.lines.at["line_1", "s_nom"] == pytest.approx(load / 4)
    assert holds(entered, text) is True

    _run(client)
    before = {c: live().static(c).copy() for c in ("Generator", "Line", "Transformer")}
    text, hour, built = _case(client)
    assert CHOSE in text and ENTERED not in text
    assert (hour["solved_sizes"], hour["not_built"]) == (True, 4)
    assert "did not build these, so they are switched off here: “dear”, “spare”, “empty”, “t2”" in text  # fmt: skip
    assert built.generators.active.tolist() == [True, False]
    assert built.lines.active.tolist() == [True, False, False]
    assert built.transformers.active.tolist() == [True, False]
    assert built.generators.at["gen_1", "p_nom"] == pytest.approx(load, abs=1e-4)
    size = built.lines.at["line_1", "s_nom"]
    assert size == pytest.approx(load, rel=1e-4)
    # Four times the size is four lines side by side: a quarter of the impedance.
    assert built.lines.at["line_1", "x"] == pytest.approx(4.0 / 4, rel=1e-3)
    assert built.lines.at["line_1", "b"] == pytest.approx(4e-5, rel=1e-3)
    # A transformer's is per unit of its own size.
    assert built.transformers.at["transformer_1", "s_nom"] == pytest.approx(load, rel=1e-4)  # fmt: skip
    assert built.transformers.at["transformer_1", "x"] == pytest.approx(0.06, rel=1e-3)
    # “empty” was entered with size 0 and is not built: it has no impedance to explain.
    assert "keep the entered impedance" not in text
    # A line that is off is not "not limited".
    assert "“empty”" not in text.split("Sizes are")[0] and hour["unrated"] == 0
    assert holds(built, text) is True
    for cls, table in before.items():
        pd.testing.assert_frame_equal(live().static(cls), table)


def test_an_edit_after_the_run_takes_the_chosen_sizes_out_of_the_case(
    client,
    site,  # noqa: F811
    holds,
):
    site(_plan(40.0), name="edited")
    entered = _case(client)[0]
    _run(client)
    chosen, _hour, parsed = _case(client)
    row = next(g for g in client.get("/api/network/generators").json() if g["name"] == "g")  # fmt: skip
    edit = client.put("/api/network/generators/g", json={**row, "p_max_pu": 0.9})
    assert edit.status_code == 200, edit.text
    text, hour, _ = _case(client)
    assert (hour["solved_sizes"], hour["not_built"]) == (False, 0)
    assert ENTERED in text and CHOSE not in text
    assert text.split("mpc.branch = ")[1] == entered.split("mpc.branch = ")[1]
    # A file that still says so is not what the network holds.
    assert holds(parsed, chosen) is False


def test_the_check_reads_an_edit_that_the_case_does_not_show(client, site, holds):  # noqa: F811
    """A cost is in no column of the case, and still the run is not up to date any more."""
    site(_plan(40.0), name="cost")
    _run(client)
    text, _hour, parsed = _case(client)
    assert holds(parsed, text) is True
    row = next(g for g in client.get("/api/network/generators").json() if g["name"] == "g")  # fmt: skip
    edit = client.put("/api/network/generators/g", json={**row, "capital_cost": 2.0})
    assert edit.status_code == 200, edit.text
    assert holds(parsed, text) is False


def test_the_check_refuses_other_sizes_than_the_run_chose(client, site, holds):  # noqa: F811
    site(_plan(40.0), name="wrong")
    _run(client)
    text, _hour, parsed = _case(client)
    parsed.lines.loc["line_1", "s_nom"] = 10.0
    assert holds(parsed, text) is False
    parsed = _case(client)[2]
    parsed.lines.loc["line_2", "active"] = True
    assert holds(parsed, text) is False


def test_a_network_without_a_size_to_choose_says_nothing_of_a_run(client, site, holds):  # noqa: F811
    n = _plan(40.0)
    for cls, size in io_router._SIZED:
        n.static(cls)[f"{size}_extendable"] = False
        n.static(cls)[size] = 60.0
    site(n, name="fixed")
    before = _case(client)[0]
    _run(client)
    text, hour, parsed = _case(client)
    # The check could not read a network that held its solver model: "uncertain" after every run.
    assert holds(parsed, text) is True
    assert "%% Sizes are the ones entered in the network.\n" in text
    assert (hour["extendable"], hour["solved_sizes"]) == (False, False)
    assert text.split("mpc.bus = ")[1] == before.split("mpc.bus = ")[1]


def test_a_line_entered_with_size_0_is_named_with_its_entered_impedance(
    client,
    site,  # noqa: F811
    holds,
):
    n = _plan(40.0)
    n.lines.loc["ab", "s_nom"] = 0.0
    site(n, name="from_nothing")
    _run(client)
    text, _hour, built = _case(client)
    assert (
        "%% These lines were entered with size 0, so they keep the entered impedance: “ab”\n"
        in text
    )
    assert built.lines.at["line_1", "s_nom"] == pytest.approx(40.0, rel=1e-4)
    assert built.lines.at["line_1", "x"] == pytest.approx(4.0, rel=1e-6)
    assert holds(built, text) is True


#: 10 MW of demand in the first, 40 MW in the second.
PERIODS = [2030, 2040]


def _staged(periods=PERIODS) -> pypsa.Network:
    """Limits per period on a unit, a line and a transformer that grow, and a unit only for the second period."""
    n = pypsa.Network()
    n.set_snapshots(pd.MultiIndex.from_product([periods, range(2)], names=["period", "timestep"]))  # fmt: skip
    n.investment_periods = periods
    n.snapshot_weightings.loc[:, :] = 4380.0
    n.add("Carrier", "AC")
    n.add("Bus", ["a", "b"], v_nom=20.0, carrier="AC")
    n.add("Bus", "low", v_nom=0.4, carrier="AC")
    more = {"build_year": 2030, "lifetime": 40.0}
    unit = {"p_nom_extendable": True, "p_nom_max": 500.0, "capital_cost": 1e4, **more}
    branch = {"s_nom_extendable": True, "s_nom_max": 500.0, "capital_cost": 1e4, **more}
    n.add("Generator", "g", bus="a", marginal_cost=5, **unit)
    n.add("Generator", "late", bus="a", marginal_cost=1, **{**unit, "capital_cost": 1.0})  # fmt: skip
    n.add("Generator", "dear", bus="low", p_nom=500.0, marginal_cost=9e4, **more)
    n.add("Line", "ab", bus0="a", bus1="b", s_nom=20.0, x=4.0, r=0.4, **branch)
    n.add("Transformer", "t", bus0="b", bus1="low", s_nom=10.0, x=0.06, r=0.01, **branch)  # fmt: skip
    n.add("Load", "d", bus="low", p_set=pd.Series([10.0, 10.0, 40.0, 40.0], n.snapshots))  # fmt: skip
    for cls, name, first, then in (
        ("Generator", "g", 100.0, 100.0),
        ("Generator", "late", 0.0, 5.0),
        ("Line", "ab", 100.0, 100.0),
        ("Transformer", "t", 100.0, 100.0),
    ):
        steps = {str(periods[0]): {"p_nom_max": first}, str(periods[1]): {"p_nom_max": then}}  # fmt: skip
        set_bounds_for_asset(n, cls, name, steps)
    return n


def test_the_case_of_a_period_has_the_sizes_built_by_then(
    client, site, live, holds  # noqa: F811
):  # fmt: skip
    """A unit is built in steps. A run builds a line once, for the whole plan; stored steps of one are read too."""
    site(_staged(), name="staged")
    config = client.get("/api/simulation/solver_config").json()
    config |= {"multi_investment_periods": True, "investment_periods": PERIODS}
    put = client.put("/api/simulation/solver_config", json=config)
    assert put.status_code == 200, put.text
    _run(client)
    # The sum of the steps, which is what the case of 2030 had.
    assert live().generators.at["g", "p_nom_opt"] == pytest.approx(35.0, abs=1e-2)
    for line_2030 in (40.0, 10.0):
        if line_2030 < 40.0:
            steps = [{"build_year": 2030, "p_nom_opt": 10.0}, {"build_year": 2040, "p_nom_opt": 30.0}]  # fmt: skip
            live().meta["vintage_results"]["Line"] = {"ab": {"initial_capacity": 0.0, "periods": steps}}  # fmt: skip
        cases = {}
        for period, unit, late, line in ((2030, 10.0, 0.0, line_2030), (2040, 35.0, 5.0, 40.0)):  # fmt: skip
            text, hour, built = cases[period] = _case(client, period=period)
            assert CHOSE in text and hour["solved_sizes"] is True
            assert built.generators.at["gen_1", "p_nom"] == pytest.approx(unit, abs=1e-2)  # fmt: skip
            assert bool(built.generators.at["gen_2", "active"]) is (late > 0)
            assert (f"did not build these by {period}, so they are switched off here: “late”" in text) is (late == 0)  # fmt: skip
            assert hour["not_built"] == (0 if late else 1)
            assert built.lines.at["line_1", "s_nom"] == pytest.approx(line, abs=1e-2)
            # A line's impedance is that of the size it has in the period: 4 ohm at 20 MVA.
            assert built.lines.at["line_1", "x"] == pytest.approx(80.0 / line, rel=1e-2)
            assert built.transformers.at["transformer_1", "s_nom"] == pytest.approx(40.0, abs=1e-2)  # fmt: skip
            assert holds(built, text) is True
        # The check knows the period too: the sizes of 2040 are not those of 2030.
        assert holds(cases[2040][2], cases[2030][0]) is False


def test_a_unit_whose_first_step_has_retired_is_on_with_its_later_step(
    client, site, holds  # noqa: F811
):  # fmt: skip
    n = _staged()
    n.generators.loc["g", "lifetime"] = 10.0  # built in 2030, so gone in 2040
    site(n, name="retired")
    config = client.get("/api/simulation/solver_config").json()
    config |= {"multi_investment_periods": True, "investment_periods": PERIODS}
    assert client.put("/api/simulation/solver_config", json=config).status_code == 200
    _run(client)
    text, _hour, built = _case(client, period=2040)
    assert bool(built.generators.at["gen_1", "active"])
    assert built.generators.at["gen_1", "p_nom"] == pytest.approx(35.0, abs=1e-2)
    assert holds(built, text) is True


def test_a_step_without_a_lifetime_is_on_in_its_own_period(
    client, site, holds  # noqa: F811
):  # fmt: skip
    """An upfront cost and no lifetime: the solve assumes 25 years (E1-49), for each step from its own year."""
    periods = [2030, 2060]
    n = _staged(periods)
    for table in (n.generators, n.lines, n.transformers):
        table["lifetime"] = float("inf")
    n.generators.loc[["g", "late"], ["capital_cost", "overnight_cost"]] = [0.0, 1e4]
    site(n, name="steps")
    config = client.get("/api/simulation/solver_config").json()
    config |= {"multi_investment_periods": True, "investment_periods": periods}
    assert client.put("/api/simulation/solver_config", json=config).status_code == 200
    _run(client)
    text, _hour, built = _case(client, period=2060)
    assert built.generators.loc[["gen_1", "gen_2"], "active"].astype(bool).all()
    assert built.generators.at["gen_2", "p_nom"] == pytest.approx(5.0, abs=1e-2)
    assert holds(built, text) is True


@pytest.mark.parametrize("entered", [40.0, 10.0, 0.0])
def test_a_transformer_with_a_type_has_the_chosen_size_as_its_limit(
    client, site, holds, entered  # noqa: F811
):  # fmt: skip
    """80 MW through a type of 40 MVA: two of them side by side, whatever size was entered."""
    kind = "40 MVA 110/20 kV"
    n = pypsa.Network()
    n.snapshot_weightings.loc[:, :] = 8760.0
    n.add("Carrier", "AC")
    n.add("Bus", "high", v_nom=110.0, carrier="AC")
    n.add("Bus", "low", v_nom=20.0, carrier="AC")
    n.add("Generator", "g", bus="high", p_nom=200.0, marginal_cost=5)
    n.add("Transformer", "t", bus0="high", bus1="low", type=kind, x=0.1, s_nom=entered,
          s_nom_extendable=True, s_nom_max=500.0, capital_cost=1.0)  # fmt: skip
    n.add("Load", "d", bus="low", p_set=80.0)
    vsc, vscr = n.transformer_types.loc[kind, ["vsc", "vscr"]]
    site(n, name="typed")
    _run(client)
    text, _hour, built = _case(client)
    row = text.split("mpc.branch = [")[1].split(";")[0].split()
    # Per unit on 100 MVA, of two units of 40 MVA.
    assert float(row[2]) == pytest.approx(vscr / 100 * 100 / 80, rel=1e-3)
    assert float(row[3]) == pytest.approx((vsc**2 - vscr**2) ** 0.5 / 100 * 100 / 80, rel=1e-3)  # fmt: skip
    assert float(row[5]) == pytest.approx(80.0, rel=1e-3)
    assert holds(built, text) is True
    # The check reads the limit from the solve: the type's own rating is not it.
    wrong = _case(client)[2]
    wrong.transformers.loc["transformer_1", "s_nom"] = 40.0
    assert holds(wrong, text) is False
