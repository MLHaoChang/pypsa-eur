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


def _case(client):
    got = client.get("/api/io/export/matpower")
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
