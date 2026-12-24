# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: CC0-1.0
"""
E6-09: a solver leaves an asset it does not build at 1e-14 MW rather than at 0.
At or below 1 W (``P_TOL_MW``) an asset is not built: no unit in the draft, and
no hour in service for a unit that the campus file already has.
"""

import copy

import pandas as pd
import pytest

from gridspine.drivers import campus_study as cs
from gridspine.producers.campus import campus_hourly, draft_campus, is_built, not_built
from gridspine.schema.campus import P_TOL_MW
from gridspine.schema.contracts import ContractError
from gridspine.static.campus_bays import feeders
from tests.gridspine.test_campus_hourly import solved_hub

DUST = 1.4e-14


def hub(mw, periods=None):
    """The solved hub with a second battery, PV plant and load Link, each at ``mw``."""
    n = solved_hub(periods)
    n.add("Bus", "h2", carrier="H2")
    size = {"p_nom_extendable": True, "p_nom_opt": mw}
    n.add("StorageUnit", "bess_new", bus="mv", carrier="battery", max_hours=2.0, **size)
    n.add("Generator", "pv_new", bus="mv", carrier="solar", **size)
    n.add("Link", "electrolyser", bus0="mv", bus1="h2", carrier="H2", **size)
    n.add("Load", "office", bus="mv", p_set=mw)
    return n


@pytest.mark.parametrize("mw", [DUST, P_TOL_MW])
def test_an_asset_at_or_below_the_limit_is_drafted_as_at_zero(mw):
    zero, dust = draft_campus(hub(0.0)), draft_campus(hub(mw))
    assert dust.spec == zero.spec
    assert dust.skipped == zero.skipped
    said = " ".join(dust.skipped)
    for name in ("storage unit bess_new", "generator pv_new", "link electrolyser"):
        assert f"{name}: built at 0 MW" in said
    assert "load office: never draws power" in said


def test_a_small_unit_is_drafted_and_named():
    """0.3 kW may be meant or be what a solver left over: the user is asked."""
    got = draft_campus(hub(3e-4))
    names = {u["pypsa_name"] for u in got.spec["campus"]["units"].values()}
    assert {"bess_new", "pv_new", "electrolyser", "office"} <= names
    said = [s for s in got.skipped if "check whether it is meant" in s]
    assert said == [
        f"{x} is in the draft at 0.3 kW: check whether it is meant"
        for x in (
            "link electrolyser",
            "generator pv_new",
            "storage unit bess_new",
            "load office",
        )
    ]


def test_a_unit_of_one_kilowatt_is_not_named():
    said = draft_campus(hub(1e-3)).skipped
    assert not [s for s in said if "check whether it is meant" in s]


@pytest.mark.parametrize(
    "mw, on", [(0.0, 0), (DUST, 0), (P_TOL_MW, 0), (2e-6, 1), (5.0, 1)]
)
def test_a_unit_the_file_has_is_out_of_service_when_the_solve_does_not_build_it(mw, on):
    campus = draft_campus(hub(5.0)).spec
    hourly, _ = campus_hourly(hub(mw), {"campus": campus["campus"]})
    names = {k: u["pypsa_name"] for k, u in campus["campus"]["units"].items()}
    got = hourly.assign(name=hourly["unit_id"].map(names)).groupby("name")["status"]
    for name in ("bess_new", "pv_new", "electrolyser"):
        assert set(got.get_group(name)) == {on}, name
    assert set(got.get_group("pv")) == {1}


def test_a_unit_that_is_switched_off_is_out_of_service_too():
    """The table has 0 for it as for a unit that is not built, so no reader can name the cause from it."""
    n, campus = hub(5.0), draft_campus(hub(5.0)).spec
    n.storage_units["active"] = n.storage_units.index != "bess_new"
    hourly, _ = campus_hourly(n, campus)
    names = {k: u["pypsa_name"] for k, u in campus["campus"]["units"].items()}
    got = hourly.assign(name=hourly["unit_id"].map(names)).groupby("name")["status"]
    assert set(got.get_group("bess_new")) == {0}
    assert set(got.get_group("electrolyser")) == {1}


def test_the_power_a_solver_leaves_on_an_unbuilt_unit_is_not_carried_over():
    campus = draft_campus(hub(5.0)).spec
    n = hub(DUST)
    n.storage_units_t.p["bess_new"] = DUST
    hourly, _ = campus_hourly(n, campus)
    row = hourly[
        hourly["unit_id"].map(
            lambda k: campus["campus"]["units"][k]["pypsa_name"] == "bess_new"
        )
    ]
    assert (row["p_mw"] == 0.0).all()


def test_a_staged_unit_counts_only_in_the_periods_it_is_built_in():
    n = hub(5.0, periods=[2030, 2040])
    n.storage_units.loc["bess_new", ["build_year", "lifetime"]] = [2040, 30.0]
    campus = draft_campus(n).spec
    hourly, _ = campus_hourly(n, campus)
    uid = next(
        k for k, u in campus["campus"]["units"].items() if u["pypsa_name"] == "bess_new"
    )
    status = hourly[hourly["unit_id"] == uid].groupby("period")["status"].agg(set)
    assert status.to_dict() == {2030: {0}, 2040: {1}}


@pytest.mark.parametrize("built", [5.0, 0.0])
def test_the_purchase_has_no_bay_for_a_unit_that_no_period_builds(tmp_path, built):
    """The file still has the battery, PV plant and Link; the solve decides on their bays."""
    n, spec = hub(built), draft_campus(hub(5.0)).spec
    n.links.loc["electrolyser", ["marginal_cost"]] = 0.0
    path = tmp_path / "network.nc"
    n.export_to_netcdf(str(path))
    run = tmp_path / "run"
    cs.prepare_campus(run, spec, path)
    cs.rank_campus(run)
    cs.size_campus(run)
    cs.invest_campus(run)
    table = pd.read_csv(run / cs.INVESTMENT_CSV)
    (bays,) = table.loc[
        (table["need"] == "switchgear MV") & (table["purchase"] == 1), "units"
    ]
    # the transformer, DC load, PV plant, battery and office; the three others when built. The transformer and the
    # DC load carry more than the 1250 A of one bay, so they have two each
    assert bays == (10 if built else 7)


def purchases(run, n, spec):
    """The run through to the purchase: its table."""
    n.links.loc["electrolyser", ["marginal_cost"]] = 0.0
    path = run.parent / f"{run.name}.nc"
    n.export_to_netcdf(str(path))
    cs.prepare_campus(run, spec, path)
    cs.rank_campus(run)
    cs.size_campus(run)
    cs.invest_campus(run)
    return pd.read_csv(run / cs.INVESTMENT_CSV)


def test_units_named_by_numbers_keep_their_bays(tmp_path):
    """YAML reads the name ``1:`` as a number, and the hourly table has texts."""
    spec = draft_campus(hub(5.0)).spec
    numbered = copy.deepcopy(spec)
    units = numbered["campus"]["units"]
    numbered["campus"]["units"] = {i: u for i, u in enumerate(units.values(), 1)}
    first = purchases(tmp_path / "a", hub(5.0), spec)
    second = purchases(tmp_path / "b", hub(5.0), numbered)
    names = {
        f"“{i}” has": f"“{k}” has" for i, k in enumerate(units, 1)
    }  # the reason names the unit
    second["reason"] = second["reason"].replace(names, regex=True)
    pd.testing.assert_frame_equal(first, second)


def test_a_unit_of_the_first_period_only_keeps_its_bay(tmp_path):
    """It was bought; that it is gone in the last period takes no bay away."""
    n = hub(5.0, periods=[2030, 2040])
    n.storage_units.loc["bess_new", ["build_year", "lifetime"]] = [2030, 10.0]
    spec = draft_campus(hub(5.0, periods=[2030, 2040])).spec
    table = purchases(tmp_path / "run", n, spec)
    hourly = pd.read_csv(tmp_path / "run" / cs.HOURLY_CSV)
    (uid,) = [
        k for k, u in spec["campus"]["units"].items() if u["pypsa_name"] == "bess_new"
    ]
    status = hourly[hourly["unit_id"] == uid].groupby("period")["status"].max()
    assert status.to_dict() == {2030: 1, 2040: 0}
    bays = table.loc[table["need"] == "switchgear MV", "units"]
    assert bays.max() == 10  # eight feeders, two of them with two bays


@pytest.mark.parametrize("mw, counted", [(DUST, True), (5.0, False)])
def test_a_run_that_counted_a_unit_the_solve_did_not_build_is_found(
    tmp_path, mw, counted
):
    """As the runs from before the limit did: status 1 at no power."""
    run, path = tmp_path / "run", tmp_path / "n.nc"
    hub(mw).export_to_netcdf(str(path))
    spec = draft_campus(hub(5.0)).spec
    cs.prepare_campus(run, spec, path)
    assert cs.counted_unbuilt(run) == []
    hourly = pd.read_csv(run / cs.HOURLY_CSV)
    names = {k: u["pypsa_name"] for k, u in spec["campus"]["units"].items()}
    old = hourly["unit_id"].map(names) == "bess_new"
    hourly.loc[old, ["p_mw", "status"]] = [
        0.0,
        1,
    ]  # a battery that stands still, built or not
    hourly.to_csv(run / cs.HOURLY_CSV, index=False)
    (uid,) = set(hourly.loc[old, "unit_id"])
    assert cs.counted_unbuilt(run) == ([uid] if counted else [])


def test_an_hourly_table_that_cannot_be_read_counts_no_unit(tmp_path):
    """No stage reads such a run; the page asks this first and must not fail on it."""
    (tmp_path / cs.HOURLY_CSV).write_text("a\n1\n")
    assert cs.counted_unbuilt(tmp_path) == []


def test_before_any_solve_an_extendable_unit_counts_as_built():
    """Its solved size is still 0 then, and says nothing."""
    n = hub(0.0)
    assert not is_built(n, "links", "electrolyser")
    for frames in (n.generators_t, n.storage_units_t, n.links_t, n.loads_t):
        for name in ("p", "p0", "p1"):
            if name in frames:
                frames[name] = frames[name].iloc[:, :0]
    assert is_built(n, "links", "electrolyser") and not not_built(n, "electrolyser")
    n.links.loc["electrolyser", ["p_nom_extendable", "p_nom"]] = [False, 0.0]
    assert not is_built(n, "links", "electrolyser")  # a fixed size is known


def test_a_name_the_project_has_not_as_a_unit_is_not_called_unbuilt():
    """Only a generator, storage unit or link that the solve left at 0 is."""
    n = hub(0.0)
    assert not_built(n, "bess_new")
    assert not not_built(n, "office") and not not_built(n, "gone")
    # switched off by the user: the solve had no say in it
    n.storage_units["active"] = n.storage_units.index != "bess_new"
    assert not not_built(n, "bess_new") and not_built(n, "pv_new")


def test_a_line_built_at_the_limit_has_no_rating():
    n = hub(5.0)
    n.add("Bus", "mv2", v_nom=float(n.buses.at["mv", "v_nom"]), carrier="AC")
    n.add(
        "Line",
        "feeder",
        bus0="mv",
        bus1="mv2",
        s_nom=P_TOL_MW,
        x=0.5,
        r=0.1,
        length=1.0,
    )
    with pytest.raises(ContractError, match="line feeder has no rating"):
        draft_campus(n)


def test_a_bay_is_counted_at_its_own_bus():
    units = {"A": {"bus": "MV"}, "B": {"bus": "LV"}, "C": {"bus": "MV"}}
    campus = {"units": units, "pcc": {"bus": "PCC"}}
    assert feeders(campus, "MV", {"A", "B", "C"}) == ["A", "C"]
    assert feeders(campus, "MV", {"A", "B"}) == ["A"]
