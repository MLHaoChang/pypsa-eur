# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-50: a load named like a bus does not decide whether that bus is electric."""

import re
from pathlib import Path

import pandas as pd
import pypsa
import pytest

from services.adequacy import copt, mc, metrics, sweep
from services.adequacy.report import build_adequacy_report

BACKEND = Path(__file__).resolve().parent.parent


def _network(electric="site load", hydrogen="filling station"):
    """70 MW on two units, 60 MW (out 10 %) and 40 MW (out 20 %), so a
    shortfall in 28 % of the hours; beside it a hydrogen bus with a 500 MW
    source, which carries no electric load. The names of the two loads are given."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=48, freq="h"))
    n.add("Carrier", "gas")
    n.add("Bus", "power", carrier="AC")
    n.add("Bus", "h2", carrier="H2")
    n.add("Load", electric, bus="power", p_set=70.0, carrier="AC")
    n.add("Load", hydrogen, bus="h2", p_set=5.0, carrier="H2")
    for name, bus, mw, q in (
        ("u1", "power", 60.0, 0.1),
        ("u2", "power", 40.0, 0.2),
        ("h2 source", "h2", 500.0, 0.1),
    ):
        n.add(
            "Generator",
            name,
            bus=bus,
            carrier="gas",
            p_nom=mw,
            outage_rate_value=q,
            outage_rate_basis="EFORd",
            mttr_hours=10.0,
        )
    return n


CLASHES = [
    {"electric": "h2"},
    {"hydrogen": "power"},
    {"electric": "h2", "hydrogen": "power"},
]


@pytest.mark.parametrize("names", CLASHES)
def test_the_bus_keeps_its_own_carrier(names):
    n = _network(**names)
    assert metrics.electrical_buses(n, ["power", "h2"]) == ["power"]


def test_the_rule_is_that_of_the_load_columns():
    n = pypsa.Network()
    n.add("Bus", "blank", carrier="")
    n.add("Bus", "heat", carrier="heat")
    assert metrics.electrical_buses(n, ["blank", "heat", "not a bus"]) == [
        "blank",
        "not a bus",
    ]
    n.buses = n.buses.drop(columns="carrier")
    assert metrics.electrical_buses(n, ["blank", "heat"]) == ["blank", "heat"]


@pytest.mark.parametrize("names", CLASHES)
def test_a_load_column_is_still_judged_as_the_load(names):
    n = _network(**names)
    loads = [str(x) for x in n.loads.index]
    assert metrics.electrical_columns(n, loads) == loads[:1]  # the electric one


@pytest.mark.parametrize("names", CLASHES)
def test_the_loss_of_load_is_that_with_the_load_renamed(names):
    clash, renamed = _network(**names), _network()
    units, residual, weights = copt.fleet_and_residual(clash)
    assert sorted(u.name for u in units) == ["u1", "u2"]
    assert list(residual) == pytest.approx([70.0] * 48)
    out = copt.screening_analysis(units, residual, weights=weights, voll=1000.0)
    assert out["metrics"]["lole_hours"] == pytest.approx(0.28 * 48)
    a, b = (
        mc.mc_adequacy(mc.snapshot_inputs(n), draws=200, seed=3)
        for n in (clash, renamed)
    )
    assert a["lole_hours"] == b["lole_hours"] == pytest.approx(0.28 * 48, rel=0.1)
    assert a["eue_mwh"] == b["eue_mwh"] == pytest.approx(5.6 * 48, rel=0.15)


@pytest.mark.parametrize("names", [{}, *CLASHES])
def test_the_battery_on_the_electric_bus_counts_and_the_other_does_not(names):
    n = _network(**names)
    for name, bus in (("battery", "power"), ("tank", "h2")):
        n.add("StorageUnit", name, bus=bus, p_nom=30.0, max_hours=4.0)
    assert [s.name for s in mc.snapshot_inputs(n).storage] == ["battery"]


@pytest.mark.parametrize("names", [{}, *CLASHES])
def test_unserved_energy_by_bus_counts_the_electric_bus(names):
    n = _network(**names)
    capture = {
        "lost_load_bus_period_mwh": pd.DataFrame(
            {"power": [10.0], "h2": [3.0]}, index=["ALL"]
        )
    }
    assert sweep._electrical_eue_mwh(capture, n) == 10.0
    from services.solver_service import SolverConfig

    targets = {"periods": {"ALL": {"cap_mwh": 20.0}}}
    report = build_adequacy_report(n, SolverConfig(), targets, capture)
    assert report["target"]["system"]["achieved_ens_mwh"] == 10.0


def test_no_caller_asks_the_load_lookup_about_buses():
    asked = re.compile(r"electrical_columns\(\s*\w+,[^)]*\b(buses|ends|bp)\b")
    found = [
        str(p.relative_to(BACKEND))
        for d in ("services", "harness")
        for p in (BACKEND / d).rglob("*.py")
        if asked.search(p.read_text(encoding="utf-8"))
    ]
    assert found == []
