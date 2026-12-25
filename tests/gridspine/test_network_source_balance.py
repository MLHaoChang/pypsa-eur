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
import re
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pypsa
import pytest

from gridspine.drivers import year_study
from gridspine.drivers.freshness import (
    BALANCE_JSON,
    RECORD_VERSION,
    SUPERSEDED_ARTIFACTS,
    project_now,
    project_of,
    read_balance,
    run_inputs,
    said_of_dispatch,
    write_record,
)
from gridspine.drivers.status import stage_status
from gridspine.drivers.study import StudyConfig, run_study
from gridspine.drivers.year_study import (
    PROJECT_NOTES,
    res_cf_for,
    with_project_note,
    year_load_shape,
)
from gridspine.ingest.pandapower_source import load_case39_res, registry_from_net
from gridspine.producers.pypsa_nodal import (
    check_balance,
    hour_label,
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


def _solve_and_save(net, path, edit=None, after=None, **kwargs):
    """Edit the grid's network, solve it, optionally edit again, save: the path."""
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
    n.export_to_netcdf(str(path))
    return path


@pytest.fixture
def solve(grid, tmp_path):
    def _solve(edit=None, after=None, **kwargs):
        return _solve_and_save(grid[0], tmp_path / "network.nc", edit, after, **kwargs)

    return _solve


@pytest.fixture(scope="module")
def plain_path(grid, tmp_path_factory):
    """The unedited network, solved once."""
    return _solve_and_save(grid[0], tmp_path_factory.mktemp("plain") / "network.nc")


@pytest.fixture
def plain(plain_path):
    """The unedited solved network as saved: the test's own copy."""
    return load_solved_network(plain_path)


def _lossy(n):
    n.transformers["r"] = 0.01


@pytest.fixture(scope="module")
def lossy_path(grid, tmp_path_factory):
    path = tmp_path_factory.mktemp("lossy") / "network.nc"
    return _solve_and_save(grid[0], path, _lossy, transmission_losses=True)


@pytest.fixture
def lossy(lossy_path):
    return load_solved_network(lossy_path)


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
    # a second one, off the grid: PyPSA cannot solve with every store switched off
    n.add("Bus", "aux")
    n.add("Store", "spare", bus="aux", e_nom=1)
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
        (_battery, ["Storage unit “BESS”", BUS, "injects"]),
        (_battery_as_links, ["Link “BESS out”", BUS, "injects"]),
        (_store_on_the_grid, ["Store “GRID STORE”", BUS, "injects"]),
        (_electrolyser, ["Link “electrolyser”", BUS, "draws 500.0 MW"]),
        (_electrolyser_with_load, ["Link “electrolyser”", BUS, "draws 500.0 MW"]),
        (_grid_to_grid, ["Link “HVDC”", "draws 200.0 MW", "injects 200.0 MW", "BUS_01"]),
        (_third_port, ["Link “CHP”", BUS, "injects 200.0 MW"]),
        (_behind_a_transformer, ["Storage unit “BESS”", "BESS LV", "injects"]),
    ],
)  # fmt: skip
def test_an_element_with_power_and_no_row_is_refused_by_name(edit, said, grid, solve):
    with pytest.raises(ContractError) as refused:
        _tables(solve(edit), grid)
    for text in said:
        assert text in str(refused.value)


def test_each_refused_element_has_its_sentence_and_five_are_named(grid, solve):
    def edit(n):
        for k in range(7):
            n.add("Link", f"L{k}", bus0=BUS, bus1="BUS_01", p_nom=20, p_min_pu=1)

    with pytest.raises(ContractError) as refused:
        _tables(solve(edit), grid)
    said = str(refused.value)
    assert "is given. Link “L0” on BUS_16 draws 20.0 MW at hour 0 (snapshot 0)" in said
    assert ". Link “L4” on" in said and "L5" not in said and ". And 2 more. The" in said
    assert refused.value.element_ids == [f"L{k}" for k in range(7)]


def test_the_battery_is_named_even_when_the_generators_do_not_match(grid, solve):
    def edit(n):
        _battery_as_links(n)
        n.add("Generator", "NEW PV", bus=BUS, p_nom=100)

    with pytest.raises(ContractError, match="Link “BESS out”"):
        _tables(solve(edit), grid)


@pytest.mark.parametrize(
    "frame, edit", [("storage_units", _battery), ("links", _electrolyser)]
)
def test_a_missing_value_in_the_solved_power_is_refused(frame, edit, grid, solve):
    n = load_solved_network(solve(edit))
    name, attr = ("BESS", "p") if frame == "storage_units" else ("electrolyser", "p0")
    getattr(n, f"{frame}_t")[attr].loc[2, name] = np.nan
    with pytest.raises(
        ContractError, match=rf"{name}” on {BUS} has no solved value at hour 2"
    ):
        tables_from_network(n, *grid)


# ---------------------------------------------------------------------------
# the hourly balance
# ---------------------------------------------------------------------------


def _short_by(loads, hour, mw):
    out = loads.copy()
    out.loc[out.index[(out.hour == hour) & (out.bus == BUS)], "p_mw"] += mw
    return out


def test_the_balance_tolerance_holds_on_both_sides(grid, plain):
    n, net = plain, grid[0]
    dispatch, loads = to_dispatch_table(n), to_loads_table(n, net)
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
        notes = tables_from_network(n, *grid)[2]["notes"]
        assert "exchanges at most 0.099 MW" in notes[0]


def test_small_exchanges_that_add_up_are_caught_by_the_balance(grid, solve):
    def edit(n):
        n.add("StorageUnit", ["A", "B", "C"], bus=BUS, p_nom=0.09, max_hours=9,
              state_of_charge_initial=0.8)  # fmt: skip

    with pytest.raises(
        ContractError, match=r"does not balance at hour \d.*gap -0\.3 MW"
    ):
        _tables(solve(edit), grid)


def test_demand_edited_after_the_solve_is_refused_naming_hour_and_mw(grid, plain):
    plain.loads_t.p_set.loc[1, "LD_BUS_16"] += 40.0
    with pytest.raises(ContractError) as refused:
        tables_from_network(plain, *grid)
    said = str(refused.value)
    assert "edited after the solve. Load “LD_BUS_16” states" in said
    assert "hour 1 (snapshot 1)" in said and "differ" not in said.split("states")[1]
    stated, served = map(
        float, re.search(r"states (\S+) MW.*with (\S+) MW", said).groups()
    )
    assert stated - served == pytest.approx(40.0, abs=0.11)
    assert refused.value.element_ids == ["LD_BUS_16"]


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


def test_a_missing_loss_value_is_a_gap(grid, lossy):
    n = lossy
    n.lines_t.loss.iloc[1, 0] = np.nan
    with pytest.raises(ContractError, match="does not balance at hour 1"):
        tables_from_network(n, *grid)


@pytest.mark.parametrize("left", ["old values", "all NaN"])
def test_a_later_solve_without_losses_has_none(left, grid, lossy):
    n = lossy
    _again(n)
    assert n.lines_t.loss.max().max() > 1.0  # what makes it a trap
    if left == "all NaN":  # as the app clears it
        for branches in (n.lines_t, n.transformers_t):
            branches.loss = branches.loss * np.nan
    balance = tables_from_network(n, *grid)[2]["balance"]
    assert balance["checked"] is True
    assert balance["largest_gap_mw"] == pytest.approx(0.0, abs=0.01)


def test_the_hour_named_is_one_that_is_refused(grid, lossy):
    """Without the losses a surplus is let through, and may be the larger gap."""
    n = lossy
    for branches in (n.lines_t, n.transformers_t):
        branches.loss = branches.loss.iloc[:, :0]
    dispatch, loads = to_dispatch_table(n), to_loads_table(n, grid[0])
    gap = dispatch.groupby("hour").p_mw.sum() - loads.groupby("hour").p_mw.sum()
    unit = dispatch[dispatch.hour == 2].p_mw.idxmax()
    dispatch.loc[unit, "p_mw"] -= gap[2] + 5.0
    assert gap[[0, 1]].min() > 5.0
    with pytest.raises(ContractError, match=r"at hour 2.*gap -5\.0 MW \(1 of 3") as e:
        check_balance(n, grid[0], dispatch, loads)
    assert "hour 0" not in str(e.value) and "hour 1" not in str(e.value)


def test_transformer_losses_left_behind_without_line_losses_are_refused(grid, solve):
    """Lines without resistance show no trace of the later solve."""

    def lossless_lines(n):
        n.lines["r"] = 0.0
        n.transformers["r"] = 0.01

    n = load_solved_network(
        solve(lossless_lines, after=_again, transmission_losses=True)
    )
    with pytest.raises(ContractError, match="does not balance") as refusal:
        tables_from_network(n, *grid)
    said = str(refusal.value)
    assert "still holds grid losses of an earlier solve" in said
    assert "Solve the project again, save it and run the study again." in said


@pytest.mark.parametrize("bus_table", ["kept", "emptied"])
def test_the_losses_do_not_come_from_the_bus_balance(bus_table, grid, lossy):
    """
    `buses_t.p` is generation minus load, so it would close any gap; and the
    app empties it for some older projects, which would read as no losses.
    """
    n = lossy
    if bus_table == "emptied":
        n.buses_t.p = n.buses_t.p.iloc[:, :0]
    assert tables_from_network(n, *grid)[2]["balance"]["checked"] is True
    n.generators_t.p.loc[1, "G_BUS_30"] += 50.0
    n.buses_t.p = n.buses_t.p.assign(BUS_30=n.buses_t.p.get("BUS_30", 0.0))
    n.buses_t.p.loc[1, "BUS_30"] += 50.0
    with pytest.raises(ContractError, match=r"at hour 1 .*gap \+50\.0 MW"):
        tables_from_network(n, *grid)


def test_losses_the_file_does_not_hold_leave_the_balance_unchecked(grid, lossy):
    n = lossy
    for branches in (n.lines_t, n.transformers_t):
        branches.loss = branches.loss.iloc[:, :0]
    record = tables_from_network(n, *grid)[2]
    assert record["balance"]["checked"] is False
    assert record["balance"]["largest_gap_mw"] > 1.0
    (note,) = record["unchecked"]
    assert record["notes"] == [] and note.startswith("Not checked: ")
    assert "could not check that generation and load balance" in note
    # less generation than load cannot be losses
    n.generators_t.p *= 0.8
    with pytest.raises(ContractError, match="does not balance.*gap -"):
        tables_from_network(n, *grid)


def test_an_ac_power_flow_that_replaced_the_dispatch_is_refused(grid, solve):
    """Its flows show losses too, but the dispatch is no longer the solve's."""

    def soft(n):  # the template's own flow does not converge
        n.transformers["x"] *= 0.1
        n.generators["control"] = "PV"

    def flow(n):
        n.optimize.fix_optimal_dispatch()
        assert n.pf()["converged"].all().all()

    path = solve(soft, after=flow)
    with pytest.raises(ContractError, match=r"gap \+.*an AC power flow"):
        _tables(path, grid)


# ---------------------------------------------------------------------------
# switched off, and solved again: the earlier solve's values stay in the file
# ---------------------------------------------------------------------------


def _again(n):
    assert n.optimize(solver_name="highs", solver_options={"output_flag": False}) == (
        "ok",
        "optimal",
    )


def test_a_unit_switched_off_and_solved_again_gives_nothing(grid, solve):
    def off(n):
        assert n.generators_t.p["G_BUS_30"].min() > 1
        n.generators.loc["G_BUS_30", "active"] = False
        _again(n)
        assert n.generators_t.p["G_BUS_30"].min() > 1  # what makes it a trap

    dispatch, _, record = _tables(solve(after=off), grid)
    unit = dispatch[dispatch.unit_id == "G_BUS_30"]
    assert unit.p_mw.tolist() == [0.0] * HOURS and unit.status.tolist() == [0] * HOURS
    assert record["balance"]["checked"] is True


def test_a_unit_switched_off_without_a_new_solve_is_a_gap(grid, plain):
    plain.generators.loc["G_BUS_30", "active"] = False
    with pytest.raises(ContractError, match="does not balance"):
        tables_from_network(plain, *grid)


def test_a_committed_unit_switched_off_has_status_0(plain):
    plain.generators.loc["G_BUS_30", "committable"] = True
    plain.generators.loc["G_BUS_30", "active"] = False
    plain.generators_t["status"] = pd.DataFrame(1.0, plain.snapshots, ["G_BUS_30"])
    table = to_dispatch_table(plain)
    assert table.loc[table.unit_id == "G_BUS_30", "status"].tolist() == [0] * HOURS


def test_a_load_switched_off_has_no_demand(grid, solve):
    def off(n):
        n.loads.loc["LD_BUS_16", "active"] = False

    _, loads, _ = _tables(solve(off), grid)
    assert loads.loc[loads.bus == BUS, "p_mw"].tolist() == [0.0] * HOURS


@pytest.mark.parametrize(
    "edit, frame, name",
    [
        (_battery, "storage_units", "BESS"),
        (_store_on_the_grid, "stores", "GRID STORE"),
        (_electrolyser, "links", "electrolyser"),
    ],
)
def test_an_element_switched_off_and_solved_again_is_no_refusal(
    edit, frame, name, grid, solve
):
    def off(n):
        getattr(n, frame).loc[name, "active"] = False
        _again(n)

    (note,) = _tables(solve(edit, after=off), grid)[2]["notes"]
    assert f"“{name}” on {BUS} is switched off in the project" in note


def _tie(n):
    """A link whose two ends are on the grid, made to carry its 200 MW."""
    n.add("Link", "TIE", bus0=BUS, bus1="BUS_01", p_nom=200, p_min_pu=1.0)


def _tie_off(n):
    n.links.loc["TIE", "active"] = False


def test_a_link_between_grid_buses_switched_off_after_the_solve_is_not_vouched_for(
    grid, solve
):
    record = _tables(solve(_tie, after=_tie_off), grid)[2]
    assert record["balance"]["checked"] is True and record["notes"] == []
    (note,) = record["unchecked"]
    assert note.startswith(
        "Not checked: Link “TIE” on BUS_16 and BUS_01 is switched off"
    )
    assert "up to 200.0 MW" in note and "cannot tell" in note


@pytest.mark.parametrize("mw, said", [(0.099, False), (0.101, True)])
def test_the_tolerance_of_power_left_behind_holds_on_both_sides(mw, said, grid, solve):
    n = load_solved_network(solve(_tie, after=_tie_off))
    n.links_t.p0["TIE"], n.links_t.p1["TIE"] = mw, -mw
    record = tables_from_network(n, *grid)[2]
    assert bool(record["unchecked"]) is said and bool(record["notes"]) is not said


@pytest.mark.parametrize("known", [True, False])
def test_power_left_behind_by_a_battery_is_settled_by_the_balance(known, grid, lossy):
    n = lossy
    n.add("StorageUnit", "OLD", bus=BUS, p_nom=800, active=False)
    n.storage_units_t.p["OLD"] = 700.0
    if not known:  # the file does not hold the losses: nothing settles it
        n.lines_t.loss = n.lines_t.loss.iloc[:, :0]
        n.transformers_t.loss = n.transformers_t.loss.iloc[:, :0]
    record = tables_from_network(n, *grid)[2]
    assert record["balance"]["checked"] is known
    assert any("“OLD”" in u for u in record["unchecked"]) is not known
    assert any("“OLD”" in u for u in record["notes"]) is known


def _pair(n):
    """A DC line made of two links: each alone would leave a gap, both leave none."""
    n.add("Bus", "DC", carrier="DC")
    n.add("Link", "DC1", bus0=BUS, bus1="DC", p_nom=200, p_min_pu=1.0)
    n.add("Link", "DC2", bus0="DC", bus1="BUS_01", p_nom=200, p_min_pu=1.0)


def _pair_off(n):
    n.links.loc[["DC1", "DC2"], "active"] = False


def _not_checked(record):
    return [
        name
        for u in record["unchecked"]
        for name in ("DC1", "DC2", "OLD")
        if f"“{name}”" in u
    ]


def test_two_links_in_series_switched_off_after_the_solve_are_not_vouched_for(
    grid, solve
):
    record = _tables(solve(_pair, after=_pair_off), grid)[2]
    assert record["balance"]["checked"] is True and record["notes"] == []
    assert _not_checked(record) == ["DC1", "DC2"]


def test_a_battery_that_was_solved_out_does_not_hide_the_pair(grid, solve):
    n = load_solved_network(solve(_pair, after=_pair_off))
    n.add("StorageUnit", "OLD", bus=BUS, p_nom=800, active=False)
    n.storage_units_t.p["OLD"] = 700.0
    assert sorted(_not_checked(tables_from_network(n, *grid)[2])) == [
        "DC1",
        "DC2",
        "OLD",
    ]


@pytest.mark.parametrize(
    "component, frame", [("Generator", "generators"), ("Load", "loads")]
)
def test_a_battery_switched_off_with_what_it_served_is_not_vouched_for(
    component, frame, grid, plain
):
    """Both off after the solve: together they leave no gap."""
    n, name = plain, {"Generator": "G_BUS_30", "Load": "LD_BUS_16"}[component]
    n.add("StorageUnit", "OLD", bus=BUS, p_nom=800, active=False)
    served = getattr(n, f"{frame}_t").p[name]
    assert served.abs().max() > 1
    n.storage_units_t.p["OLD"] = served if component == "Load" else -served
    getattr(n, frame).loc[name, "active"] = False
    # another unit gave what the solve with both of them would have left to it
    other = n.generators_t.p.min().drop(name, errors="ignore").idxmax()
    n.generators_t.p[other] += served if component == "Generator" else -served
    record = tables_from_network(n, *grid)[2]
    assert record["balance"]["checked"] is True and record["notes"] == []
    assert _not_checked(record) == ["OLD"]


def test_power_left_behind_outside_the_lifetime_is_named_too(grid, grown):
    n = grown
    _tie(n)
    n.links.loc["TIE", ["build_year", "lifetime"]] = 2035, 100
    n.links_t.p0["TIE"], n.links_t.p1["TIE"] = 0.0, 0.0
    first = n.snapshots.get_level_values("period") == n.investment_periods[0]
    n.links_t.p0.loc[first, "TIE"], n.links_t.p1.loc[first, "TIE"] = 200.0, -200.0
    record = tables_from_network(n, *grid)[2]
    assert any("“TIE”" in u and "at least one period" in u for u in record["unchecked"])
    assert any("“TIE”" in u and "has no solved power" in u for u in record["notes"])


# ---------------------------------------------------------------------------
# the demand a project was solved with
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mw, refused", [(0.0009, False), (0.0011, True)])
def test_the_demand_tolerance_holds_on_both_sides(mw, refused, grid, plain):
    plain.loads_t.p_set.loc[1, "LD_BUS_16"] += mw
    if refused:
        with pytest.raises(ContractError, match="edited after the solve"):
            tables_from_network(plain, *grid)
    else:
        tables_from_network(plain, *grid)


def test_a_uniform_edit_without_periods_is_refused_with_its_ratio(grid, plain):
    plain.loads_t.p_set *= 1.25
    with pytest.raises(
        ContractError, match=r"0\.8 times that\. 20 more loads differ\."
    ):
        tables_from_network(plain, *grid)


@pytest.mark.parametrize(
    "others, said", [(1, "1 more load differs."), (2, "2 more loads differ.")]
)
def test_a_demand_refusal_counts_the_other_loads(others, said, grid, plain):
    plain.loads_t.p_set.loc[1, plain.loads.index[: others + 1]] += 10.0
    with pytest.raises(ContractError, match=f"times that. {said}"):
        tables_from_network(plain, *grid)


def test_a_load_added_after_the_solve_is_refused_as_not_solved(grid, plain):
    plain.add("Load", "NEW", bus=BUS, p_set=25.0)
    with pytest.raises(ContractError, match="The project is not solved for load “NEW”"):
        tables_from_network(plain, *grid)


@pytest.mark.parametrize("stated, served", [(0.0, 30.0), (30.0, 0.0)])
def test_demand_on_one_side_only_is_refused(stated, served, grid, plain):
    plain.loads_t.p_set.loc[1, "LD_BUS_16"] = stated
    plain.loads_t.p.loc[1, "LD_BUS_16"] = served
    said = f"states {stated:.4g} MW.*with {served:.4g} MW"
    with pytest.raises(ContractError, match=said):
        tables_from_network(plain, *grid)


@pytest.fixture(scope="module")
def grown_path(grid, tmp_path_factory):
    """Solved with 1.2 times the stated demand in 2040, as the app does it."""
    net, _ = grid
    n = to_pypsa(net, snapshots=HOURS, res_cf=res_cf_for(net, HOURS))
    n.generators["committable"] = False
    n.generators["p_min_pu"] = 0.0
    n.set_investment_periods([2030, 2040])
    stated = n.loads_t.p_set.copy()
    n.loads_t.p_set.loc[[2040]] *= 1.2
    assert n.optimize(
        solver_name="highs",
        solver_options={"output_flag": False},
        multi_investment_periods=True,
    ) == ("ok", "optimal")
    n.loads_t.p_set = stated
    path = tmp_path_factory.mktemp("grown") / "network.nc"
    n.export_to_netcdf(str(path))
    return path


@pytest.fixture
def grown(grown_path):
    return load_solved_network(grown_path)


def test_growth_is_noted_and_the_solved_demand_is_studied(grid, grown):
    _, loads, record = tables_from_network(grown, *grid)
    (note,) = record["notes"]
    assert note.startswith("21 loads (“LD_") and "18 more) in period 2040" in note
    assert (
        "1.2 times the stated demand" in note
        and "load growth, or a uniform change" in note
    )
    by_hour = loads.groupby("hour").p_mw.sum().to_numpy()
    assert by_hour[HOURS:] == pytest.approx(1.2 * by_hour[:HOURS])


@pytest.mark.parametrize(
    "groups, more",
    [(6, "1 more group of loads was solved with another multiple of its"),
     (7, "2 more groups of loads were solved with another multiple of their")],
)  # fmt: skip
def test_growth_names_five_groups_and_counts_the_rest(groups, more, grid, grown):
    # the loads that are left as they were are one more group
    for i, name in enumerate(grown.loads.index[: groups - 1]):
        grown.loads_t.p_set.loc[[2040], name] *= 1.3 + i / 10
    notes = tables_from_network(grown, *grid)[2]["notes"]
    assert len(notes) == 6 and notes[-1] == f"{more} stated demand."


def test_growth_skips_the_hours_without_stated_demand(grid, grown):
    n = grown
    for table in (n.loads_t.p_set, n.loads_t.p):
        moved = table.loc[(2040, 1), "LD_BUS_16"]
        table.loc[(2040, 1), "LD_BUS_16"] = 0.0
    n.generators_t.p.loc[(2040, 1), "G_BUS_30"] -= moved
    assert len(tables_from_network(n, *grid)[2]["notes"]) == 1
    n.loads_t.p.loc[(2040, 1), "LD_BUS_16"] = 5.0
    with pytest.raises(ContractError, match="states 0 MW at hour 4 .period 2040"):
        tables_from_network(n, *grid)


def test_a_growth_factor_of_zero_is_refused_as_one(grid, grown):
    grown.loads_t.p.loc[[2040], "LD_BUS_16"] = 0.0
    with pytest.raises(
        ContractError, match="growth factor for the period is 0.*above 0"
    ):
        tables_from_network(grown, *grid)


@pytest.mark.parametrize("count, tail", [(3, "”)"), (4, " and 1 more)")])
def test_a_note_names_three_loads_and_counts_the_rest(count, tail, grid, grown):
    grown.loads_t.p_set.loc[[2040], grown.loads.index[:count]] *= 1.3
    notes = tables_from_network(grown, *grid)[2]["notes"]
    (note,) = [n for n in notes if n.startswith(f"{count} loads (")]
    assert note.partition(" in period")[0].endswith(tail)
    assert ("more" in note.partition(" in period")[0]) is (count > 3)


@pytest.mark.parametrize("count, more", [(5, ""), (6, " And 1 more.")])
def test_a_refusal_names_five_elements_and_counts_the_rest(count, more, grid, plain):
    for i in range(count):
        plain.add("StorageUnit", f"S{i}", bus=BUS, p_nom=10)
        plain.storage_units_t.p[f"S{i}"] = 5.0
    with pytest.raises(ContractError) as refused:
        tables_from_network(plain, *grid)
    assert f"“S4” on {BUS} injects 5.0 MW at hour 0" in str(refused.value)
    said = str(refused.value).partition("“S4”")[2].partition(" The study has")[0]
    assert said.endswith(f".{more}") and ("more" in said) is bool(more)


def test_the_sign_of_an_element_turns_its_power(grid, plain):
    plain.add("StorageUnit", "TURNED", bus=BUS, p_nom=10, sign=-1.0)
    plain.storage_units_t.p["TURNED"] = 5.0
    with pytest.raises(ContractError, match=f"“TURNED” on {BUS} draws 5.0 MW"):
        tables_from_network(plain, *grid)


def test_five_notes_are_all_there_is_to_say(grid, grown):
    for i, name in enumerate(grown.loads.index[:4]):
        grown.loads_t.p_set.loc[[2040], name] *= 1.3 + i / 10
    notes = tables_from_network(grown, *grid)[2]["notes"]
    assert len(notes) == 5 and not any("more group" in note for note in notes)


def test_a_small_growth_is_named_with_its_digits(grid, grown):
    grown.loads_t.p.loc[[2040]] /= 1.2 / 1.00002
    grown.generators_t.p.loc[[2040]] /= 1.2 / 1.00002
    notes = tables_from_network(grown, *grid)[2]["notes"]
    assert "solved with 1.00002 times" in notes[0]


def test_one_edited_hour_in_a_grown_period_is_refused(grid, grown):
    n = grown
    n.loads_t.p_set.loc[(2040, 2), "LD_BUS_16"] += 40.0
    with pytest.raises(
        ContractError, match=r"“LD_BUS_16”.*hour 5 \(period 2040, snapshot 2\)"
    ) as refused:
        tables_from_network(n, *grid)
    assert "growth factor" not in str(refused.value)


def test_a_constant_load_never_grows(grid, grown):
    """The app scales only the loads that have a series."""
    n = grown
    n.loads.loc["LD_BUS_16", "p_set"] = 300.0
    n.loads_t.p_set = n.loads_t.p_set.drop(columns="LD_BUS_16")
    n.loads_t.p["LD_BUS_16"] = [300.0] * HOURS + [360.0] * HOURS
    with pytest.raises(ContractError, match="Load “LD_BUS_16” states 300 MW at hour 3"):
        tables_from_network(n, *grid)


def test_a_battery_outside_its_lifetime_is_left_out(grid, grown):
    n = grown
    n.add("StorageUnit", "OLD BESS", bus=BUS, p_nom=800, build_year=2000, lifetime=5)
    n.storage_units_t.p["OLD BESS"] = 700.0
    notes = tables_from_network(n, *grid)[2]["notes"]
    assert (
        "“OLD BESS”" in notes[0] and "outside its build year and lifetime" in notes[0]
    )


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


def test_quiet_elements_leave_the_tables_alone_and_are_named(grid, solve, plain):
    before = tables_from_network(plain, *grid)
    n = load_solved_network(solve(_quiet))
    after = tables_from_network(n, *grid)
    pd.testing.assert_frame_equal(before[1], after[1])
    assert after[0].p_mw.sum() == pytest.approx(before[0].p_mw.sum(), abs=1e-3)
    unbuilt, empty, off = after[2]["notes"]  # not the tank: it is not on the grid
    assert "“UNBUILT” on BUS_16 has a size of 0 MW" in unbuilt and "no part" in unbuilt
    assert "“EMPTY” on BUS_16 (50 MW) has no solved power" in empty
    assert "leaves out its fault contribution and its outage" in empty
    assert "“OFF LINK” on BUS_16 is switched off" in off and "no part" in off


# ---------------------------------------------------------------------------
# the driver
# ---------------------------------------------------------------------------


def _study(out, project_file=None, **source):
    config = StudyConfig(outdir=out, k=1, screen=False, **source)
    run_study(config, project_file=project_file)
    return json.loads((out / "manifest.json").read_text())


def test_quiet_elements_reach_manifest_ledger_status_and_a_reuse(solve, tmp_path):
    first = _study(tmp_path / "first", from_network=solve(_quiet))
    source = first["dispatch_source"]
    assert source["balance"]["checked"] is True
    assert [n for n in source["notes"] if "EMPTY" in n]
    assert first["ledger"][-3:] == source["notes"] and source["unchecked"] == []
    assert stage_status(tmp_path / "first")["source_notes"] == source["notes"]
    # a reuse carries them, also from a source that lost its manifest
    (tmp_path / "first" / "manifest.json").unlink()
    assert stage_status(tmp_path / "first")["source_notes"] == source["notes"]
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
    unknown, note = source["unchecked"]
    assert unknown == PROJECT_NOTES["unknown"]  # its project is not kept
    assert source["notes"] == [] and note.startswith("Not checked: ")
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
    _, note = _study(tmp_path / "reuse", from_dispatch=old)["dispatch_source"][
        "unchecked"
    ]
    assert "MW above load, which may be grid losses" in note


@pytest.mark.parametrize("source", [None, {"external": "client.csv"}])
def test_an_old_run_that_no_project_fed_has_nothing_missing(source, tmp_path):
    old = tmp_path / "old"
    shutil.copytree(OLD_RUN, old)
    (old / "manifest.json").write_text(json.dumps({"dispatch_source": source}))
    assert (
        _study(tmp_path / "reuse", from_dispatch=old)["dispatch_source"]["unchecked"]
        == []
    )


def _old_reuse(folder, source):
    """An old run in `folder` that took its tables from the run in `source`."""
    shutil.copytree(OLD_RUN, folder)
    (folder / "manifest.json").write_text(
        json.dumps({"dispatch_source": {"path": str(source)}})
    )
    return folder


def _unchecked(tmp_path, source):
    return _study(tmp_path / "study", from_dispatch=source)["dispatch_source"][
        "unchecked"
    ]


def test_an_old_reuse_of_a_generated_run_does_not_know_that(tmp_path):
    """What the run it names holds is not asked: see the next test."""
    a = tmp_path / "a"
    shutil.copytree(OLD_RUN, a)
    (a / "manifest.json").write_text(json.dumps({"dispatch_source": None}))
    assert _unchecked(tmp_path / "one", a) == []
    (note,) = _unchecked(tmp_path, _old_reuse(tmp_path / "b", a))
    assert "has no balance record" in note


_OPENED = []


def _record_opens(event, args):
    if event == "open":
        _OPENED.append(str(args[0]))


@pytest.mark.parametrize(
    "source", [{"path": "{outside}"}, {"network": "{outside}/network.nc"},
               {"network": "{outside}/network.nc", "network_sha256": "d"}],
)  # fmt: skip
def test_nothing_that_a_manifest_names_is_opened(source, tmp_path):
    """A project bundle brings its own manifest, so its paths are a user's text."""
    outside = tmp_path / "outside"
    shutil.copytree(OLD_RUN, outside)
    (outside / "network.nc").write_bytes(b"another project")
    run = tmp_path / "run"
    shutil.copytree(OLD_RUN, run)
    source = {k: v.format(outside=outside) for k, v in source.items()}
    (run / "manifest.json").write_text(json.dumps({"dispatch_source": source}))
    sys.addaudithook(_record_opens)
    _OPENED.clear()
    assert stage_status(run, inputs={})["source_unchecked"]
    _study(tmp_path / "reuse", from_dispatch=run)
    config = StudyConfig(outdir=tmp_path / "reuse", from_dispatch=run)
    assert stage_status(tmp_path / "reuse", run_inputs(config))["source_unchecked"]
    assert any(str(run) in name for name in _OPENED)
    assert not [name for name in _OPENED if str(outside) in name]


def test_a_reuse_of_itself_ends_and_keeps_the_note(tmp_path):
    assert _unchecked(tmp_path, _old_reuse(tmp_path / "a", tmp_path / "a"))


@pytest.mark.parametrize(
    "sources, silent",
    [({}, True), ({"from_external": "d"}, True), ({"from_network": "d"}, False),
     ({"from_dispatch": {}}, False), (None, False)],
)  # fmt: skip
def test_a_run_that_ended_before_its_manifest_is_judged_by_its_inputs(
    sources, silent, tmp_path
):
    a = tmp_path / "a"
    shutil.copytree(OLD_RUN, a)
    (a / "manifest.json").unlink()
    if sources is not None:
        (a / "inputs.json").write_text(
            json.dumps({"version": RECORD_VERSION, "config": "d", "sources": sources})
        )
    assert (_unchecked(tmp_path, a) == []) is silent


def test_a_record_of_other_tables_is_not_believed(plain_path, tmp_path):
    _study(tmp_path / "first", from_network=plain_path)
    for name in ("dispatch.csv", "loads.csv"):
        shutil.copy(OLD_RUN / name, tmp_path / "first" / name)
    source = _study(tmp_path / "reuse", from_dispatch=tmp_path / "first")[
        "dispatch_source"
    ]
    assert source["balance"]["checked"] is False and source["unchecked"]


def test_a_refused_battery_ends_the_dispatch_stage_and_writes_no_tables(
    solve, tmp_path
):
    out = tmp_path / "out"
    with pytest.raises(ContractError, match="BESS"):
        _study(out, from_network=solve(_battery))
    error = json.loads((out / "error_dispatch.json").read_text())
    assert error["element_ids"] == ["BESS"]
    assert error["cause"].startswith("The planning study cannot carry")
    assert not (out / "dispatch.csv").exists() and not (out / "loads.csv").exists()


# ---------------------------------------------------------------------------
# a project edited after its dispatch was made
# ---------------------------------------------------------------------------


def _status(out, project_file=None, **source):
    config = StudyConfig(outdir=out, k=1, screen=False, **source)
    return stage_status(out, inputs=run_inputs(config), project_file=project_file)


def _change(path, edit):
    """Edit the saved project, solve it again and save it, as a user does."""
    n = load_solved_network(path)
    edit(n)
    _again(n)
    n.export_to_netcdf(str(path))


@pytest.fixture
def chain(plain_path, tmp_path):
    """A project, study A of it, and study B that reuses A."""
    project = tmp_path / "network.nc"
    shutil.copy(plain_path, project)
    a, b = tmp_path / "a", tmp_path / "b"
    _study(a, from_network=project)
    _study(b, from_dispatch=a, project_file=project)
    st = _status(b, from_dispatch=a, project_file=project)
    assert (st["freshness"], st["source_unchecked"]) == ("current", [])
    return project, a, b


def test_a_reuse_says_when_the_project_behind_it_was_edited(chain):
    project, a, b = chain
    _change(project, _battery)
    assert _status(a, from_network=project)["freshness"] == "stale"
    st = _status(b, from_dispatch=a, project_file=project)
    assert (st["status"], st["freshness"]) == ("completed", "stale")
    assert st["stale_inputs"] == ["from_dispatch"] and st["resumable"] is False
    assert st["source_unchecked"] == [PROJECT_NOTES["changed"]]
    # run again from the same old dispatch: it still says so, once, and in what it hands on
    manifest = _study(b, from_dispatch=a, project_file=project)
    st = _status(b, from_dispatch=a, project_file=project)
    assert st["freshness"] == "stale"
    assert st["source_unchecked"] == [PROJECT_NOTES["changed"]]
    assert PROJECT_NOTES["changed"] in manifest["ledger"]
    # and so does a reuse of the reuse, also once A is gone
    shutil.rmtree(a)
    c = b.parent / "c"
    _study(c, from_dispatch=b, project_file=project)
    st = _status(c, from_dispatch=b, project_file=project)
    assert st["freshness"] == "stale"
    assert st["source_unchecked"] == [PROJECT_NOTES["changed"]]


def test_running_both_studies_again_clears_the_note(chain):
    project, a, b = chain
    _change(
        project,
        lambda n: n.add(
            "StorageUnit", "IDLE", bus=BUS, p_nom=400, p_max_pu=0, p_min_pu=0
        ),
    )
    _study(a, from_network=project)
    # the tables are the same, what is said about them is not
    st = _status(b, from_dispatch=a, project_file=project)
    assert (st["freshness"], st["stale_inputs"]) == ("stale", ["from_dispatch"])
    _study(b, from_dispatch=a, project_file=project)
    st = _status(b, from_dispatch=a, project_file=project)
    assert (st["freshness"], st["source_unchecked"]) == ("current", [])
    assert any("“IDLE”" in note for note in st["source_notes"])


def test_a_project_saved_while_its_study_runs_is_not_the_one_studied(
    plain_path, tmp_path, monkeypatch
):
    project, a, b = tmp_path / "network.nc", tmp_path / "a", tmp_path / "b"
    shutil.copy(plain_path, project)
    build = year_study.tables_from_network

    def saved_meanwhile(*args):
        tables = build(*args)
        _change(project, _battery)
        return tables

    monkeypatch.setattr(year_study, "tables_from_network", saved_meanwhile)
    source = _study(a, from_network=project)["dispatch_source"]
    studied = hashlib.sha256(plain_path.read_bytes()).hexdigest()
    assert source["network_sha256"] == source["project"]["network_sha256"] == studied
    _study(b, from_dispatch=a, project_file=project)
    assert _status(a, from_network=project)["freshness"] == "stale"
    st = _status(b, from_dispatch=a, project_file=project)
    assert (st["freshness"], st["source_unchecked"]) == (
        "stale",
        [PROJECT_NOTES["changed"]],
    )


def test_a_reuse_says_when_the_project_behind_it_is_gone(chain):
    project, a, b = chain
    project.unlink()
    st = _status(b, from_dispatch=a, project_file=project)
    assert (st["freshness"], st["source_unchecked"]) == (
        "unknown",
        [PROJECT_NOTES["unknown"]],
    )
    assert "project" in st["freshness_reason"]


def test_a_reuse_that_failed_before_its_manifest_says_it_too(chain):
    project, a, b = chain
    (b / "manifest.json").unlink()
    assert _status(b, from_dispatch=a, project_file=project)["source_unchecked"] == []
    project.write_bytes(b"other")
    assert _status(b, from_dispatch=a, project_file=project)["source_unchecked"] == [
        PROJECT_NOTES["changed"]
    ]


@pytest.mark.parametrize("manifest", [True, False])
def test_a_study_of_the_project_itself_is_only_stale(manifest, chain):
    """The note is for a reuse: here running the study again is all it takes."""
    project, a, _ = chain
    if not manifest:
        (a / "manifest.json").unlink()
    project.write_bytes(b"other")
    st = _status(a, from_network=project)
    assert (st["freshness"], st["source_unchecked"]) == ("stale", [])


def test_a_reuse_of_an_old_run_checks_the_project_too(plain_path, tmp_path):
    """The source has no balance record, but its manifest has the digest."""
    project, a, b = tmp_path / "network.nc", tmp_path / "a", tmp_path / "b"
    shutil.copy(plain_path, project)
    shutil.copytree(OLD_RUN, a)
    digest = hashlib.sha256(project.read_bytes()).hexdigest()
    source = {"network": str(project), "network_sha256": digest}
    (a / "manifest.json").write_text(json.dumps({"dispatch_source": source}))
    _study(b, from_dispatch=a, project_file=project)
    st = _status(b, from_dispatch=a, project_file=project)
    (old,) = st["source_unchecked"]
    assert st["freshness"] == "current" and "has no balance record" in old
    project.write_bytes(b"other")
    st = _status(b, from_dispatch=a, project_file=project)
    assert st["freshness"] == "stale"
    assert st["source_unchecked"] == [PROJECT_NOTES["changed"], old]


def test_an_old_reuse_says_itself_that_it_was_not_checked(tmp_path):
    b = _old_reuse(tmp_path / "b", OLD_RUN)
    (note,) = stage_status(b)["source_unchecked"]
    assert "Run the source study again, then this one, to check it." in note


# ---------------------------------------------------------------------------
# runs made before the balance record, seen by themselves
# ---------------------------------------------------------------------------


def test_an_old_run_says_itself_that_it_was_not_checked():
    (note,) = stage_status(OLD_RUN)["source_unchecked"]
    assert note.startswith("Not checked: this run was made before")
    assert "Run the study again to check it." in note


@pytest.mark.parametrize("source", [None, {"external": "client.csv"}])
def test_an_old_run_without_a_project_says_nothing(source, tmp_path):
    old = tmp_path / "old"
    shutil.copytree(OLD_RUN, old)
    (old / "manifest.json").write_text(json.dumps({"dispatch_source": source}))
    assert stage_status(old)["source_unchecked"] == []


def test_an_old_manifest_that_names_no_source_is_not_vouched_for(tmp_path):
    old = tmp_path / "old"
    shutil.copytree(OLD_RUN, old)
    (old / "manifest.json").write_text("{}")
    assert project_of(old) is None
    (old / "manifest.json").write_text(json.dumps({"status": "completed"}))
    assert project_of(old) is None
    (note,) = stage_status(old)["source_unchecked"]
    assert note.startswith("Not checked: this run was made before")


@pytest.mark.parametrize("missing", ["dispatch.csv", "loads.csv"])
def test_a_run_with_half_its_tables_says_nothing_about_them(missing, tmp_path):
    old = tmp_path / "old"
    shutil.copytree(OLD_RUN, old)
    (old / missing).unlink()
    assert stage_status(old)["source_unchecked"] == []


def test_a_project_that_is_not_known_cannot_be_compared(plain_path):
    assert project_now(None, plain_path) == "unknown"


def test_a_record_without_tables_is_no_record(plain_path, tmp_path):
    out = tmp_path / "out"
    _study(out, from_network=plain_path)
    record = json.loads((out / BALANCE_JSON).read_text())
    record["dispatch_sha256"] = record["loads_sha256"] = None
    (out / BALANCE_JSON).write_text(json.dumps(record))
    for name in ("dispatch.csv", "loads.csv"):
        (out / name).unlink()
    assert read_balance(out) is None


def test_a_refusal_takes_the_tables_of_an_earlier_run_with_it(solve, tmp_path):
    """The old code accepted this project, and its inputs are the same now."""
    project, out = solve(_battery), tmp_path / "out"
    shutil.copytree(OLD_RUN, out)
    write_record(out, StudyConfig(outdir=out, k=1, screen=False, from_network=project))
    with pytest.raises(ContractError, match="BESS"):
        _study(out, from_network=project)
    left = [name for name in SUPERSEDED_ARTIFACTS if (out / name).exists()]
    st = _status(out, from_network=project)
    assert left == [] and st["resumable"] is False
    assert (st["status"], st["source_unchecked"]) == ("failed", [])
    # the grid was read before the refusal
    states = [
        st["stages"][stage]["state"] for stage in ("ingest", "dispatch", "ranking")
    ]
    assert states == ["done", "failed", "pending"]


# ---------------------------------------------------------------------------
# where the record is written and kept
# ---------------------------------------------------------------------------


def test_another_source_that_fails_early_does_not_show_the_old_notes(solve, tmp_path):
    out = tmp_path / "out"
    _study(out, from_network=solve(_quiet))
    assert stage_status(out)["source_notes"]
    broken = tmp_path / "broken.nc"
    broken.write_bytes(b"no network")
    with pytest.raises(Exception):  # noqa: B017 - whatever the reader raises
        _study(out, from_network=broken)
    assert not (out / BALANCE_JSON).exists()
    assert stage_status(out)["source_notes"] == []


def test_a_study_of_its_own_directory_keeps_the_record(solve, tmp_path):
    out = tmp_path / "out"
    first = _study(out, from_network=solve(_quiet))["dispatch_source"]
    record = (out / BALANCE_JSON).read_bytes()
    again = _study(out, from_dispatch=out)["dispatch_source"]
    assert again["notes"] == first["notes"] and again["balance"] == first["balance"]
    assert (out / BALANCE_JSON).read_bytes() == record
    st = _status(out, from_dispatch=out, project_file=tmp_path / "network.nc")
    assert (st["freshness"], st["source_unchecked"][1:]) == ("current", [])


def test_an_old_run_reused_in_its_own_directory_is_not_stale(tmp_path):
    out = tmp_path / "out"
    shutil.copytree(OLD_RUN, out)
    _study(out, from_dispatch=out)
    st = _status(out, from_dispatch=out)
    assert st["status"] == "completed" and len(st["source_unchecked"]) == 1
    # its tables and its record are its own input, so only the project is open
    assert (st["freshness"], st["stale_inputs"]) == ("unknown", [])
    assert "project" in st["freshness_reason"]


def test_a_generated_dispatch_and_a_clients_own_have_a_record(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    _study(a, hours=24, window=24, overlap=0)
    _study(b, from_external=a / "dispatch.csv", from_external_loads=a / "loads.csv")
    for run in (a, b):
        record = read_balance(run)
        assert record["project"] == {} and record["notes"] == record["unchecked"] == []
        assert record["balance"]["largest_gap_mw"] == pytest.approx(0, abs=1e-3)


def test_the_bundle_carries_what_is_said_about_the_dispatch(solve, tmp_path):
    out = tmp_path / "out"
    run_study(StudyConfig(outdir=out, k=1, from_network=solve(_quiet)))
    notes = json.loads((out / "manifest.json").read_text())["dispatch_source"]["notes"]
    ledgers = [
        json.loads(path.read_text()) for path in out.glob("bundle_h*/ledger.json")
    ]
    assert len(notes) == 3 and ledgers
    assert all(ledger["entries"][-3:] == notes for ledger in ledgers)


MISSING = object()
DEEP = "[" * 100_000 + "]" * 100_000


@pytest.mark.parametrize(
    "field, value",
    [
        ("project", MISSING), ("project", "p"), ("project", {"a": 1}), ("project", 3), ("project", ""),
        ("balance", MISSING), ("balance", 3), ("balance", []),
        ("balance", {"checked": True, "largest_gap_mw": "x", "hour": 0}),
        ("balance", {"checked": True, "largest_gap_mw": float("nan"), "hour": 0}),
        ("balance", {"checked": True, "largest_gap_mw": 0, "hour": float("inf")}),
        ("notes", MISSING), ("notes", 3), ("notes", "text"), ("notes", [{"a": 1}]),
        ("unchecked", {"a": 1}), ("unchecked", [["x"]]),
        ("dispatch_sha256", "d"), ("loads_sha256", 3),
    ],
)  # fmt: skip
def test_an_unusable_record_is_none(field, value, plain_path, tmp_path):
    out = tmp_path / "out"
    _study(out, from_network=plain_path)
    record = json.loads((out / BALANCE_JSON).read_text())
    assert read_balance(out) is not None
    del record[field]
    if value is not MISSING:
        record[field] = value
    (out / BALANCE_JSON).write_text(json.dumps(record))
    assert read_balance(out) is None
    # the same shapes in a manifest: the run then counts as one without a record
    if field not in ("dispatch_sha256", "loads_sha256"):
        (out / "manifest.json").write_text(json.dumps({"dispatch_source": record}))
        assert "Not checked: this run" in stage_status(out)["source_unchecked"][0]


@pytest.mark.parametrize("text", ["3", "[]", "null", '"x"', "{", DEEP])
def test_a_record_that_is_no_object_is_none(text, tmp_path):
    out = tmp_path / "out"
    shutil.copytree(OLD_RUN, out)
    (out / BALANCE_JSON).write_text(text)
    assert read_balance(out) is None
    (note,) = stage_status(out)["source_unchecked"]
    assert note.startswith("Not checked")
    reused = _unchecked(tmp_path, out)
    assert any("has no balance record" in said for said in reused)
    (out / "manifest.json").write_text(text)
    assert stage_status(out)["source_unchecked"] == [note]


@pytest.mark.parametrize("source", [3, "x", [1], {"path": 3}, {"path": ["x"]}, True])
def test_a_manifest_source_of_another_shape_is_not_checked(source, tmp_path):
    out = tmp_path / "out"
    shutil.copytree(OLD_RUN, out)
    (out / "manifest.json").write_text(json.dumps({"dispatch_source": source}))
    (note,) = stage_status(out)["source_unchecked"]
    assert note.startswith("Not checked")


@pytest.mark.parametrize(
    "before, now, after",
    [
        ([], "same", []), ([], "changed", ["changed"]), ([], "unknown", ["unknown"]),
        (["changed"], "changed", ["changed"]), (["unknown"], "changed", ["changed"]),
        (["changed"], "unknown", ["changed"]), (["unknown"], "unknown", ["unknown"]),
        (["changed"], "same", ["changed"]),
    ],
)  # fmt: skip
def test_one_note_about_the_project_at_most(before, now, after):
    """What was known when the run was made stays; the stronger of two is kept."""
    said = [PROJECT_NOTES[k] for k in before] + ["other"]
    expected = [PROJECT_NOTES[k] for k in after] + ["other"]
    assert with_project_note(said, {"network_sha256": "d"}, now) == expected


def test_a_dispatch_of_an_unknown_project_keeps_its_own_note():
    assert with_project_note(["old run"], None, "unknown") == ["old run"]


def test_what_a_record_says_is_limited():
    record = {
        "balance": {"checked": True, "largest_gap_mw": 0.0, "hour": 0, "more": [1]},
        "notes": ["x" * 9_000] * 900, "unchecked": [], "project": None,
    }  # fmt: skip
    said = said_of_dispatch(record)
    assert (len(said["notes"]), len(said["notes"][0])) == (50, 2_000)
    assert set(said["balance"]) == {"checked", "largest_gap_mw", "hour"}


def test_only_true_counts_as_checked():
    record = {
        "balance": {"checked": "yes", "largest_gap_mw": 0.0, "hour": 0},
        "notes": [], "unchecked": [], "project": None,
    }  # fmt: skip
    assert said_of_dispatch(record)["balance"]["checked"] is False


def test_a_record_that_is_too_large_is_not_read(plain_path, tmp_path):
    out = tmp_path / "out"
    _study(out, from_network=plain_path)
    record = json.loads((out / BALANCE_JSON).read_text())
    (out / BALANCE_JSON).write_text(json.dumps({**record, "more": "x" * 1_000_000}))
    assert read_balance(out) is None


@pytest.mark.parametrize(
    "count, more",
    [
        (6, "1 more storage unit, store or link"),
        (8, "3 more storage units, stores or links"),
    ],
)
def test_the_notes_name_five_elements_and_count_the_rest(count, more, grid, solve):
    def edit(n):
        for i in range(count):
            n.add("StorageUnit", f"IDLE {i}", bus=BUS, p_nom=10)
            n.add("Link", f"TIE {i}", bus0=BUS, bus1="BUS_01", p_nom=20, p_min_pu=1.0)

    def off(n):
        n.links["active"] = False

    record = _tables(solve(edit, after=off), grid)[2]
    assert len(record["notes"]) == len(record["unchecked"]) == 6
    assert record["notes"][-1] == f"The study leaves out {more} for reasons like these."
    assert record["unchecked"][-1] == f"Not checked: {more}, for the same reason."
    assert "“IDLE 4”" in record["notes"][4] and "“TIE 4”" in record["unchecked"][4]


@pytest.mark.parametrize(
    "solved, saved",
    [
        # no build year: in service from the first period
        ({"build_year": 2030, "lifetime": 25.0}, {"build_year": 0}),
        # an upfront cost and no lifetime: the solve assumed 25 years, so it is gone in 2040
        (
            {"build_year": 2010, "lifetime": 25.0},
            {"lifetime": np.inf, "overnight_cost": 1.0},
        ),
        ({"build_year": 2030, "lifetime": 10.0}, {}),
    ],
    ids=["no build year", "no lifetime", "as entered"],
)
def test_a_unit_of_a_staged_project_is_in_service_when_the_solve_had_it(
    solved, saved, grid, solve
):
    unit = "G_BUS_33"
    seen = {}

    def edit(n):
        n.set_investment_periods([2030, 2040])
        for column, value in solved.items():
            n.generators.loc[unit, column] = value
        n.generators.loc[unit, "marginal_cost"] = -1.0

    def after(n):
        seen["p"] = (
            n.generators_t.p.reindex(columns=[unit]).fillna(0.0)[unit].to_numpy()
        )
        for column, value in saved.items():
            n.generators.loc[unit, column] = value

    path = solve(edit, after, multi_investment_periods=True)
    dispatch, *_ = _tables(path, grid)
    mine = dispatch[dispatch["unit_id"] == unit].sort_values("hour")
    assert seen["p"].max() > 1.0
    np.testing.assert_allclose(mine["p_mw"], seen["p"], atol=1e-3)
