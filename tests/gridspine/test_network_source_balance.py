# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
What a solved project holds beyond the detailed grid's machines and loads
(GridSpine coherence 10): a battery or a process link has no row in either
table, so it is refused by name, and the hour has to balance.

Every case is a real 3-hour LP solve, saved and read back as the driver does.
"""

import hashlib
import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pypsa
import pytest

from gridspine.drivers.status import stage_status
from gridspine.drivers.study import StudyConfig, run_study
from gridspine.drivers.year_study import res_cf_for, year_load_shape
from gridspine.ingest.pandapower_source import load_case39_res, registry_from_net
from gridspine.producers.pypsa_nodal import (
    check_balance,
    hour_label,
    left_out,
    load_solved_network,
    tables_from_network,
    to_dispatch_table,
    to_loads_table,
    to_pypsa,
)
from gridspine.schema.contracts import ContractError

HOURS = 3
BUS = "BUS_16"
OLD_RUN = Path(__file__).parent / "fixtures" / "run_before_balance_record"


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
        (_battery, ["storage unit 'BESS'", BUS, "injects"]),
        (_battery_as_links, ["link 'BESS out'", BUS, "injects"]),
        (_store_on_the_grid, ["store 'GRID STORE'", BUS, "injects"]),
        (_electrolyser, ["link 'electrolyser'", BUS, "draws 500.0 MW"]),
        (_electrolyser_with_load, ["link 'electrolyser'", BUS, "draws 500.0 MW"]),
        (_grid_to_grid, ["link 'HVDC'", "draws 200.0 MW", "injects 200.0 MW", "BUS_01"]),
        (_third_port, ["link 'CHP'", BUS, "injects 200.0 MW"]),
        (_behind_a_transformer, ["storage unit 'BESS'", "BESS LV", "injects"]),
    ],
)  # fmt: skip
def test_an_element_with_power_and_no_row_is_refused_by_name(edit, said, grid, solve):
    with pytest.raises(ContractError) as refused:
        _tables(solve(edit), grid)
    for text in said:
        assert text in str(refused.value)


def test_the_battery_is_named_even_when_the_generators_do_not_match(grid, solve):
    def edit(n):
        _battery_as_links(n)
        n.add("Generator", "NEW PV", bus=BUS, p_nom=100)

    with pytest.raises(ContractError, match="link 'BESS out'"):
        _tables(solve(edit), grid)


@pytest.mark.parametrize(
    "frame, edit", [("storage_units", _battery), ("links", _electrolyser)]
)
def test_a_missing_value_in_the_solved_power_is_refused(frame, edit, grid, solve):
    n = load_solved_network(solve(edit))
    name, attr = ("BESS", "p") if frame == "storage_units" else ("electrolyser", "p0")
    getattr(n, f"{frame}_t")[attr].loc[2, name] = np.nan
    with pytest.raises(
        ContractError, match=rf"{name}' on {BUS} has no solved value at hour 2"
    ):
        tables_from_network(n, *grid)


# ---------------------------------------------------------------------------
# the hourly balance
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def plain(grid):
    """The unedited network, solved once; tests change a copy of its series."""
    net, _ = grid
    n = to_pypsa(net, snapshots=HOURS, res_cf=res_cf_for(net, HOURS))
    n.generators["committable"] = False
    n.generators["p_min_pu"] = 0.0
    assert (
        n.optimize(solver_name="highs", solver_options={"output_flag": False})[0]
        == "ok"
    )
    return n, to_dispatch_table(n), to_loads_table(n, net)


def _short_by(loads, hour, mw):
    out = loads.copy()
    out.loc[out.index[(out.hour == hour) & (out.bus == BUS)], "p_mw"] += mw
    return out


def test_the_balance_tolerance_holds_on_both_sides(grid, plain):
    n, dispatch, loads = plain
    net, _ = grid
    record = check_balance(n, net, dispatch, _short_by(loads, 1, 0.099))
    assert record["checked"] is True and record["hour"] == 1
    assert record["largest_gap_mw"] == pytest.approx(-0.099, abs=1e-5)
    for mw in (0.101, -0.101):
        with pytest.raises(ContractError, match="1 of 3 hours"):
            check_balance(n, net, dispatch, _short_by(loads, 1, mw))


@pytest.mark.parametrize("mw, refused", [(0.099, False), (0.101, True), (-0.101, True)])
def test_the_element_tolerance_holds_on_both_sides(mw, refused, grid, solve):
    n = load_solved_network(
        solve(lambda n: n.add("StorageUnit", "BESS", bus=BUS, p_nom=5))
    )
    n.storage_units_t.p["BESS"] = [0.0, mw, 0.0]
    if refused:
        with pytest.raises(ContractError, match="BESS"):
            tables_from_network(n, *grid)
    else:
        tables_from_network(n, *grid)
        assert "exchanges at most 0.099 MW" in left_out(n, grid[0])[0]


def test_small_exchanges_that_add_up_are_caught_by_the_balance(grid, solve):
    def edit(n):
        n.add("StorageUnit", ["A", "B", "C"], bus=BUS, p_nom=0.09, max_hours=9,
              state_of_charge_initial=0.8)  # fmt: skip

    with pytest.raises(
        ContractError, match=r"does not balance at hour \d.*gap -0\.3 MW"
    ):
        _tables(solve(edit), grid)


def test_demand_edited_after_the_solve_is_refused_naming_hour_and_mw(grid, solve):
    def grow(n):
        n.loads_t.p_set.loc[1, "LD_BUS_16"] += 40.0

    with pytest.raises(
        ContractError, match=r"hour 1 \(snapshot 1\).*gap -40\.0 MW \(1 of 3 hours"
    ):
        _tables(solve(after=grow), grid)


def test_the_hour_is_named_by_period_and_snapshot():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01 16:00", periods=2, freq="h"))
    assert hour_label(n, 1) == "hour 1 (snapshot 2030-01-01 17:00:00)"
    n.set_investment_periods([2030, 2040])
    assert hour_label(n, 3) == "hour 3 (period 2040, snapshot 2030-01-01 17:00:00)"


@pytest.mark.parametrize("losses", [True, 2])
def test_the_plans_own_losses_are_not_an_imbalance(losses, grid, solve):
    """
    Losses in lines and in transformers. PyPSA leaves the transformers' out of
    p0 + p1, so the branches alone would show a gap; `L DEAD` carries nothing.
    """

    def edit(n):
        n.transformers["r"] = 0.01
        n.add("Bus", "DEAD END", v_nom=345)
        n.add("Line", "L DEAD", bus0=BUS, bus1="DEAD END", x=5, r=1, s_nom=100)

    n = load_solved_network(solve(edit, transmission_losses=losses))
    dispatch, loads, _ = tables_from_network(n, *grid)
    surplus = (
        dispatch.groupby("hour").p_mw.sum() - loads.groupby("hour").p_mw.sum()
    ).to_numpy()
    in_lines = (n.lines_t.p0 + n.lines_t.p1).sum(axis=1).to_numpy()
    assert (in_lines > 1.0).all() and (surplus - in_lines > 1.0).all()


def test_a_missing_bus_value_is_a_gap(grid, solve):
    n = load_solved_network(solve())
    n.buses_t.p.loc[1, BUS] = np.nan
    with pytest.raises(ContractError, match="does not balance at hour 1"):
        tables_from_network(n, *grid)


# ---------------------------------------------------------------------------
# loads with one constant value
# ---------------------------------------------------------------------------


def test_a_constant_load_keeps_its_row(grid, solve):
    def constant(n):
        n.loads_t.p_set = n.loads_t.p_set.drop(columns=["LD_BUS_16"])
        n.loads.loc["LD_BUS_16", "p_set"] = 300.0

    _, loads, _ = _tables(solve(constant), grid)
    assert loads.loc[loads.bus == BUS, "p_mw"].tolist() == [300.0] * HOURS


def test_a_zero_load_on_a_bus_the_grid_does_not_know_is_refused_as_before(grid, solve):
    def edit(n):
        n.add("Bus", "h2")
        n.add("Load", "h2 demand", bus="h2", p_set=0.0)

    with pytest.raises(ContractError, match="no load for: .'h2'"):
        _tables(solve(edit), grid)


@pytest.mark.parametrize(
    "shape, sha256",
    [
        (None, "4941d97b6e125c86b784632c356fec1d566bf28b6063de0c6e6ecd7f883b358e"),
        (
            year_load_shape(24),
            "ba589630e717fc08b57989e940be932eec981777886946fea3ef9af84e42c5de",
        ),
    ],
    ids=["project", "generated"],
)
def test_the_loads_table_is_byte_for_byte_what_it_was(shape, sha256, grid):
    """Digests taken before constant loads were read."""
    net, _ = grid
    n = to_pypsa(net, snapshots=24, load_shape=shape, res_cf=res_cf_for(net, 24))
    written = to_loads_table(n, net).to_csv(index=False).encode()
    assert hashlib.sha256(written).hexdigest() == sha256


# ---------------------------------------------------------------------------
# elements that exchange nothing
# ---------------------------------------------------------------------------


def _quiet(n):
    n.add("StorageUnit", "UNBUILT", bus=BUS, p_nom_extendable=True, capital_cost=1e9)
    n.add("StorageUnit", "EMPTY", bus=BUS, p_nom=50)
    n.add("Bus", "h2")
    n.add("Link", "OFF LINK", bus0=BUS, bus1="h2", p_nom=50, active=False)
    n.add("Store", "tank", bus="h2", e_nom=10)


def test_quiet_elements_leave_the_tables_alone_and_are_named(grid, solve):
    before = _tables(solve(), grid)
    n = load_solved_network(solve(_quiet))
    after = tables_from_network(n, *grid)
    pd.testing.assert_frame_equal(before[1], after[1])
    assert after[0].p_mw.sum() == pytest.approx(before[0].p_mw.sum(), abs=1e-3)
    unbuilt, empty, off = left_out(n, grid[0])  # not the tank: it is not on the grid
    assert "'UNBUILT' on BUS_16 has a size of 0 MW" in unbuilt and "no part" in unbuilt
    assert "'EMPTY' on BUS_16 (50 MW) has no solved power" in empty
    assert "leaves out its fault contribution and its outage" in empty
    assert "'OFF LINK' on BUS_16 is switched off" in off and "no part" in off


# ---------------------------------------------------------------------------
# the driver
# ---------------------------------------------------------------------------


def _study(out, **source):
    run_study(StudyConfig(outdir=out, k=1, screen=False, **source))
    return json.loads((out / "manifest.json").read_text())


def test_quiet_elements_reach_manifest_ledger_status_and_a_reuse(solve, tmp_path):
    first = _study(tmp_path / "first", from_network=solve(_quiet))
    source = first["dispatch_source"]
    assert source["balance"]["checked"] is True
    assert [n for n in source["notes"] if "EMPTY" in n]
    assert first["ledger"][-3:] == source["notes"]
    assert stage_status(tmp_path / "first")["source_notes"] == source["notes"]
    # a reuse carries them, also from a source that lost its manifest
    (tmp_path / "first" / "manifest.json").unlink()
    second = _study(tmp_path / "second", from_dispatch=tmp_path / "first")[
        "dispatch_source"
    ]
    assert (second["balance"], second["notes"]) == (source["balance"], source["notes"])


def test_a_run_made_before_the_record_says_what_may_be_missing(tmp_path):
    """
    The fixture is a run of the 3-hour project with an 800 MW battery, made by
    the code before this check: its tables are short by what the battery gave.
    """
    source = _study(tmp_path / "reuse", from_dispatch=OLD_RUN)["dispatch_source"]
    assert source["balance"]["checked"] is False
    assert source["balance"]["largest_gap_mw"] == pytest.approx(-800.0, abs=1.0)
    (note,) = source["notes"]
    assert (
        "batteries, stores and process links" in note
        and "800.0 MW below load, so something that supplied power is missing" in note
    )


def test_an_old_run_with_a_surplus_says_it_may_be_losses(tmp_path):
    old = tmp_path / "old"
    shutil.copytree(OLD_RUN, old)
    loads = pd.read_csv(old / "loads.csv")
    loads["p_mw"] *= 0.8
    loads.to_csv(old / "loads.csv", index=False)
    (note,) = _study(tmp_path / "reuse", from_dispatch=old)["dispatch_source"]["notes"]
    assert "MW above load, which may be grid losses" in note


@pytest.mark.parametrize("source", [None, {"external": "client.csv"}])
def test_an_old_run_that_no_project_fed_has_nothing_missing(source, tmp_path):
    old = tmp_path / "old"
    shutil.copytree(OLD_RUN, old)
    (old / "manifest.json").write_text(json.dumps({"dispatch_source": source}))
    assert (
        _study(tmp_path / "reuse", from_dispatch=old)["dispatch_source"]["notes"] == []
    )


def test_a_record_of_other_tables_is_not_believed(solve, tmp_path):
    _study(tmp_path / "first", from_network=solve())
    for name in ("dispatch.csv", "loads.csv"):
        shutil.copy(OLD_RUN / name, tmp_path / "first" / name)
    source = _study(tmp_path / "reuse", from_dispatch=tmp_path / "first")[
        "dispatch_source"
    ]
    assert source["balance"]["checked"] is False and source["notes"]


def test_a_refused_battery_ends_the_dispatch_stage_and_writes_no_tables(
    solve, tmp_path
):
    out = tmp_path / "out"
    with pytest.raises(ContractError, match="BESS"):
        _study(out, from_network=solve(_battery))
    error = json.loads((out / "error_dispatch.json").read_text())
    assert error["element_ids"] == ["BESS"] and "BESS" in error["cause"]
    assert not (out / "dispatch.csv").exists() and not (out / "loads.csv").exists()
