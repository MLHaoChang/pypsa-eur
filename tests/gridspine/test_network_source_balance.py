# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""What a solved project holds beyond the detailed grid's machines and loads
(GridSpine coherence 10): a battery or a process link has no row in either
table, so it is refused by name, and the hour has to balance.

Every case is a real 3-hour LP solve, saved and read back as the driver does.
"""

import json

import pandas as pd
import pytest

from gridspine.drivers.study import StudyConfig, run_study
from gridspine.drivers.year_study import res_cf_for
from gridspine.ingest.pandapower_source import load_case39_res, registry_from_net
from gridspine.producers.pypsa_nodal import (
    load_solved_network,
    tables_from_network,
    to_pypsa,
)
from gridspine.schema.contracts import ContractError

HOURS = 3
BUS = "BUS_16"


@pytest.fixture(scope="module")
def grid():
    net = load_case39_res()
    return net, registry_from_net(net)


@pytest.fixture
def solve(grid, tmp_path):
    """Edit the grid's network, solve it, optionally edit again, save: the path."""
    net, _ = grid

    def _solve(edit=None, after=None, **kwargs):
        n = to_pypsa(net, snapshots=HOURS, res_cf=res_cf_for(net, HOURS))
        n.generators["committable"] = False
        n.generators["p_min_pu"] = 0.0
        if edit:
            edit(n)
        status = n.optimize(
            solver_name="highs", solver_options={"output_flag": False}, **kwargs
        )
        assert status == ("ok", "optimal")
        if after:
            after(n)
        path = tmp_path / "network.nc"
        n.export_to_netcdf(str(path))
        return path

    return _solve


def _tables(path, grid):
    return tables_from_network(load_solved_network(path), *grid)


def _battery(n):
    n.add("StorageUnit", "BESS", bus=BUS, p_nom=800, max_hours=4,
          state_of_charge_initial=3200)  # fmt: skip


def _battery_as_links(n):
    n.add("Bus", "batt")
    n.add("Store", "BESS energy", bus="batt", e_nom=3200, e_initial=3200)
    n.add("Link", "BESS out", bus0="batt", bus1=BUS, p_nom=800, efficiency=0.9)
    n.add("Link", "BESS in", bus0=BUS, bus1="batt", p_nom=800, efficiency=0.9)


def _store_on_the_grid(n):
    n.add("Store", "GRID STORE", bus=BUS, e_nom=900, e_initial=900)


def _electrolyser(n):
    n.add("Bus", "h2")
    n.add("Link", "electrolyser", bus0=BUS, bus1="h2", p_nom=500, p_min_pu=1,
          efficiency=0.7)  # fmt: skip
    n.add("Store", "tank", bus="h2", e_nom=1e6)


def _electrolyser_with_load(n):
    n.add("Bus", "h2")
    n.add("Link", "electrolyser", bus0=BUS, bus1="h2", p_nom=500, efficiency=0.7)
    n.add("Load", "h2 demand", bus="h2", p_set=350)


def _grid_to_grid(n):
    n.add("Link", "HVDC", bus0=BUS, bus1="BUS_01", p_nom=200, p_min_pu=1)


def _third_port(n):
    n.add("Bus", ["gas", "heat"])
    n.add("Store", "gas store", bus="gas", e_nom=1e6, e_initial=1e6)
    n.add("Store", "heat store", bus="heat", e_nom=1e6)
    n.add("Link", "CHP", bus0="gas", bus1="heat", bus2=BUS, p_nom=500, p_min_pu=1,
          efficiency=0.5, efficiency2=0.4)  # fmt: skip


def _behind_a_transformer(n):
    n.add("Bus", "BESS LV", v_nom=33)
    n.add("Transformer", "BESS TR", bus0=BUS, bus1="BESS LV", s_nom=900, x=0.1)
    n.add("StorageUnit", "BESS", bus="BESS LV", p_nom=800, max_hours=4,
          state_of_charge_initial=3200)  # fmt: skip


@pytest.mark.parametrize(
    "edit, said",
    [
        (_battery, ["StorageUnit 'BESS'", BUS, "injects"]),
        (_battery_as_links, ["Link 'BESS out'", BUS, "injects"]),
        (_store_on_the_grid, ["Store 'GRID STORE'", BUS, "injects"]),
        (_electrolyser, ["Link 'electrolyser'", BUS, "draws 500.0 MW"]),
        (_electrolyser_with_load, ["Link 'electrolyser'", BUS, "draws 500.0 MW"]),
        (_grid_to_grid, ["Link 'HVDC'", "draws 200.0 MW", "injects 200.0 MW", "BUS_01"]),
        (_third_port, ["Link 'CHP'", BUS, "injects 200.0 MW"]),
        (_behind_a_transformer, ["StorageUnit 'BESS'", "BESS LV", "injects"]),
    ],
)  # fmt: skip
def test_an_element_with_power_and_no_row_is_refused_by_name(edit, said, grid, solve):
    with pytest.raises(ContractError) as refused:
        _tables(solve(edit), grid)
    for text in said:
        assert text in str(refused.value)


def test_demand_edited_after_the_solve_is_refused_naming_hour_and_mw(grid, solve):
    def grow(n):
        n.loads_t.p_set.loc[1, "LD_BUS_16"] += 40.0

    with pytest.raises(ContractError, match=r"hour 1: .*-40\.0 MW"):
        _tables(solve(after=grow), grid)


def test_the_plans_own_line_losses_are_not_an_imbalance(grid, solve):
    dispatch, loads, _ = _tables(solve(transmission_losses=2), grid)
    assert dispatch.p_mw.sum() - loads.p_mw.sum() > 1.0


def test_a_constant_load_keeps_its_row(grid, solve):
    def constant(n):
        n.loads_t.p_set = n.loads_t.p_set.drop(columns=["LD_BUS_16"])
        n.loads.loc["LD_BUS_16", "p_set"] = 300.0

    _, loads, _ = _tables(solve(constant), grid)
    assert loads.loc[loads.bus == BUS, "p_mw"].tolist() == [300.0] * HOURS


def _idle(n):
    n.add("StorageUnit", "UNUSED BESS", bus=BUS, p_nom=0)
    n.add("Bus", "h2")
    n.add("Link", "OFF LINK", bus0=BUS, bus1="h2", p_nom=50, active=False)


def test_idle_elements_leave_the_tables_alone(grid, solve):
    plain = _tables(solve(), grid)
    idle = _tables(solve(_idle), grid)
    pd.testing.assert_frame_equal(plain[0], idle[0])
    pd.testing.assert_frame_equal(plain[1], idle[1])


def test_idle_elements_are_named_in_the_manifest(solve, tmp_path):
    out = tmp_path / "out"
    run_study(StudyConfig(outdir=out, from_network=solve(_idle), k=1, screen=False))
    manifest = json.loads((out / "manifest.json").read_text())
    named = manifest["dispatch_source"]["left_out"]
    assert [s for s in named if "UNUSED BESS" in s] and [s for s in named if "OFF LINK" in s]
    assert any("UNUSED BESS" in line and "OFF LINK" in line for line in manifest["ledger"])


def test_a_refused_battery_ends_the_dispatch_stage_and_writes_no_tables(solve, tmp_path):
    out = tmp_path / "out"
    with pytest.raises(ContractError, match="BESS"):
        run_study(StudyConfig(outdir=out, from_network=solve(_battery), k=1, screen=False))
    error = json.loads((out / "error_dispatch.json").read_text())
    assert error["element_ids"] == ["BESS"] and "BESS" in error["cause"]
    assert not (out / "dispatch.csv").exists() and not (out / "loads.csv").exists()
