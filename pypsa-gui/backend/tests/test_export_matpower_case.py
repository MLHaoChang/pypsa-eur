"""The MATPOWER file holds one moment of the network, and says which and what it leaves out."""

from __future__ import annotations

import pandas as pd
import pypsa
import pytest

from routers.io import _matpower_text


def _table(text: str, name: str) -> list[list[float]]:
    body = text.split(f"mpc.{name} = [")[1].split("];")[0].strip()
    return [[float(x) for x in row.strip(" ;\t").split()] for row in body.splitlines()]


def _network(scale: float) -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(range(3))
    n.add("Bus", ["a", "b"], v_nom=20.0)
    n.add("Line", "l", bus0="a", bus1="b", r=0.1, x=0.4, s_nom=50.0 * scale)
    n.add(
        "Load",
        "d",
        bus="b",
        p_set=pd.Series([4.0, 9.0, 6.0], n.snapshots) * scale,
        q_set=scale,
    )
    n.add(
        "Generator",
        "g",
        bus="a",
        p_nom_extendable=True,
        capital_cost=10.0,
        marginal_cost=5.0,
    )
    return n


@pytest.mark.parametrize("scale", [1.0, 0.01])  # 10 MW and 100 kW sites
def test_the_case_holds_the_highest_load_at_the_solved_sizes(scale, tmp_path):
    n = _network(scale)
    assert n.optimize()[0] == "ok"
    n.export_to_netcdf(str(tmp_path / "n.nc"))
    n = pypsa.Network(str(tmp_path / "n.nc"))  # as an opened project
    text = _matpower_text(n)
    assert [row[2] for row in _table(text, "bus")] == pytest.approx([0.0, 9.0 * scale])
    assert _table(text, "bus")[1][3] == scale
    (gen,) = _table(text, "gen")
    assert gen[8] == pytest.approx(9.0 * scale, abs=1e-4)
    assert "%% Load: hour 1, the highest of the network." in text
    assert "%% Generator sizes: as solved." in text and "WARNING" not in text


def test_the_assistants_read_back_holds_a_solved_case_and_sees_a_wrong_one():
    from harness.outcomes import _matpower_holds, _read_file

    n = _network(1.0)
    assert n.optimize()[0] == "ok"
    text = _matpower_text(n)
    read = _read_file("matpower", text.encode(), filename="n.m", export=True)
    assert _matpower_holds(n, read, text) is True
    n.loads_t.p_set.loc[2, "d"] = 9.5  # another hour is now the highest
    assert _matpower_holds(n, read, text) is False


def test_the_case_names_what_it_leaves_out():
    n = _network(1.0)
    n.remove("Line", "l")
    n.add("Link", ["k1", "k2"], bus0="a", bus1="b")
    n.add("StorageUnit", "s", bus="a")
    text = _matpower_text(n)
    assert "%% Generator sizes: as entered." in text
    assert "%% WARNING: not in this file: 2 links, 1 storage units." in text
    assert "%% WARNING: the network has no lines, so the case has no branches." in text
    assert _table(text, "bus")[1][2] == 9.0


def test_an_empty_network_still_exports():
    assert "mpc.bus" in _matpower_text(pypsa.Network())


def test_a_template_whose_loads_are_series_exports_its_demand():
    from project_templates._build import build_ieee14

    n = build_ieee14()
    assert not n.loads.p_set.any()  # the entered values say nothing
    demand = sum(row[2] for row in _table(_matpower_text(n), "bus"))
    assert demand == pytest.approx(n.loads_t.p_set.sum(axis=1).max(), abs=1e-2)
