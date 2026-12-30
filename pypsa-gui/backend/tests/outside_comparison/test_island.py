# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""An island on a diesel plant, PV, wind and a battery: the app against oemof.solph and OpenDSS."""

import gzip
import json
import math
import queue
import threading

import pandas as pd
import pypsa
import pytest

from services.solver.pf_seed import run_pf
from services.solver_service import SolverConfig, run_simulation
from tests.outside_comparison import harness

CASE = harness.figures("published/island_case.json")
ALLOWED = CASE["allowed"]


@pytest.fixture(scope="module")
def outside():
    return harness.figures("published/island_outside.json")


def year_network(fixed: dict | None) -> pypsa.Network:
    """The case as a network: sizes to be built, or ``fixed`` ones."""
    with gzip.open(harness.HERE / "published" / "island_inputs.csv.gz", "rt") as fh:
        series = pd.read_csv(fh)
    units = CASE["units"]
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=len(series), freq="h"))
    n.add("Bus", "island")
    n.add("Load", "load", bus="island", p_set=series["load_mw"].to_numpy())

    def build(name):
        u = units[name]
        if fixed is not None:
            return {"p_nom": fixed[name]}
        return {
            "p_nom_extendable": True,
            "p_nom_max": CASE["ceiling_mw"],
            "overnight_cost": u["capex_usd_per_mw"],
            "fom_cost": u["fom_usd_per_mw_year"],
            "lifetime": u["life_years"],
        }

    n.add(
        "Generator",
        "diesel",
        bus="island",
        marginal_cost=CASE["diesel_usd_per_mwh"],
        **build("diesel"),
    )
    for name in ("pv", "wind"):
        n.add(
            "Generator",
            name,
            bus="island",
            p_max_pu=series[f"{name}_pu"].to_numpy(),
            **build(name),
        )
    b = units["battery"]
    n.add(
        "StorageUnit",
        "battery",
        bus="island",
        max_hours=b["hours"],
        efficiency_store=b["efficiency_store"],
        efficiency_dispatch=b["efficiency_dispatch"],
        cyclic_state_of_charge=fixed is None,
        state_of_charge_initial=0.0,
        **build("battery"),
    )
    return n


def solve(n: pypsa.Network) -> pypsa.Network:
    status, condition = run_simulation(
        SolverConfig(discount_rate=CASE["discount_rate"]),
        n,
        threading.Lock(),
        threading.Event(),
        queue.SimpleQueue(),
    )
    assert condition == "optimal", (status, condition)
    return n


@pytest.fixture(scope="module")
def sized():
    return solve(year_network(None))


def test_the_yearly_cost(sized, outside):
    harness.assert_within(
        "yearly cost, $",
        [sized.objective + (sized.objective_constant or 0.0)],
        [outside["size"]["objective_usd"]],
        rel=ALLOWED["cost_rel"],
    )


def test_the_built_sizes(sized, outside):
    names = list(outside["size"]["sizes_mw"])
    app = {
        **sized.generators.p_nom_opt.to_dict(),
        **sized.storage_units.p_nom_opt.to_dict(),
    }
    expected = [outside["size"]["sizes_mw"][k] for k in names]
    # a size at zero or at its ceiling would compare nothing
    assert all(0.0 < v < CASE["ceiling_mw"] for v in expected), expected
    harness.assert_within(
        f"sizes {names}, MW",
        [app[k] for k in names],
        expected,
        rel=ALLOWED["size_rel"],
        abs_=ALLOWED["size_abs_mw"],
    )


@pytest.mark.parametrize("run", ["size", "dispatch"])
def test_the_diesel_energy(run, request, outside):
    if run == "size":
        n = request.getfixturevalue("sized")
    else:
        n = solve(year_network(CASE["notebook_sizes_mw"]))
    # no unserved demand on either side: neither network has anything that sheds load
    harness.assert_within(
        "diesel energy, MWh",
        [n.generators_t.p["diesel"].sum()],
        [outside[run]["diesel_mwh"]],
        rel=ALLOWED["energy_rel"],
    )


def flow_network(hour: dict) -> pypsa.Network:
    """One hour of the outside dispatch on the data sheet's network."""
    net = CASE["network"]
    cable, trafo = net["cable"], net["transformer"]
    n = pypsa.Network()
    n.add("Bus", net["slack_bus"], v_nom=net["kv"])
    for site in net["transformers"]:
        n.add("Bus", site, v_nom=net["kv"])
        n.add("Bus", f"{site}_lv", v_nom=net["lv_kv"])
    for a, z, km in net["cables"]:
        n.add(
            "Line",
            f"{a}_{z}",
            bus0=a,
            bus1=z,
            r=cable["r_ohm_per_km"] * km,
            x=cable["x_ohm_per_km"] * km,
            b=2 * math.pi * 50 * cable["c_nf_per_km"] * 1e-9 * km,
            s_nom=10.0,
        )
    r = trafo["vkr_percent"] / 100
    x = math.sqrt((trafo["vk_percent"] / 100) ** 2 - r**2)
    for site, count in net["transformers"].items():
        n.add(
            "Transformer",
            site,
            bus0=site,
            bus1=f"{site}_lv",
            r=r,
            x=x,
            s_nom=count * trafo["sn_mva"],
        )
    n.add("Generator", "plant", bus=net["slack_bus"], control="Slack", p_set=0.0)
    q_load = hour["load"] * math.tan(math.acos(net["load_power_factor"]))
    n.add("Load", "town", bus="town_lv", p_set=hour["load"], q_set=q_load)
    for name, p in (
        ("pv", hour["pv"]),
        ("wind", hour["wind"]),
        ("battery", hour["discharge"] - hour["charge"]),
    ):
        n.add("Generator", name, bus=f"{name}_lv", control="PQ", p_set=p)
    return n


@pytest.mark.parametrize("name", ["peak_load", "lowest_load", "highest_export"])
def test_the_load_flow(name, outside):
    ref = harness.figures("published/island_loadflow_outside.json")["hours"][name]
    n = flow_network(outside["flow_hours"][name])
    run_pf(n, x_tol=1e-10)
    buses = list(ref["v_pu"])
    harness.assert_within(
        f"voltages {buses}, pu",
        n.buses_t.v_mag_pu.iloc[0][buses],
        ref["v_pu"].values(),
        abs_=ALLOWED["v_pu"],
    )
    cables = list(ref["cable_mw"])
    harness.assert_within(
        f"cable flows {cables}, MW",
        n.lines_t.p0.iloc[0][cables],
        ref["cable_mw"].values(),
        rel=ALLOWED["flow_rel"],
        abs_=ALLOWED["flow_abs_mw"],
    )
    harness.assert_within(
        "plant output, MW",
        [n.generators_t.p["plant"].iloc[0]],
        [ref["slack_mw"]],
        rel=ALLOWED["flow_rel"],
        abs_=ALLOWED["flow_abs_mw"],
    )
    losses = sum(
        float((t.p0 + t.p1).iloc[0].sum()) for t in (n.lines_t, n.transformers_t)
    )
    harness.assert_within(
        "losses, MW", [losses], [ref["losses_mw"]], rel=ALLOWED["loss_rel"]
    )
