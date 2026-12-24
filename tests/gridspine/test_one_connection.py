# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Links that are one physical connection become one cable or transformer, and
a site without a load gets its outage and strength checks (integrated design,
issue 24). The plant has no load: 60 MW of wind at one hour, a 20 MW import
and a 70 MW export link on the one cable to the grid.
"""

import copy
import json
import re
import time

import numpy as np
import pandas as pd
import pypsa
import pytest
import yaml

from gridspine.drivers import campus_study
from gridspine.drivers.campus_study import (
    CAMPUS_MANIFEST,
    COMPLIANCE_CSV,
    COMPLIANCE_INVESTED_CSV,
    INVESTED_YAML,
    PLANNING_CSV,
    SPLIT_CHECKS,
    SPLIT_FAIL_NOTE,
    SPLIT_FAULT_NOTE,
    STRENGTH_CSV,
    STRENGTH_GROUPS_CSV,
    UNJUDGED_NOTE,
    UNSTATED,
    draft_from_project,
    invest_campus,
    planning_campus,
    prepare_campus,
    rank_campus,
    run_unstated,
    size_campus,
    strength_campus,
)
from gridspine.ingest.campus import build_campus
from gridspine.producers.campus import (
    PHYSICAL_CONNECTION,
    SIZING_PF,
    _open_tie_rating,
    check_connections,
    draft_campus,
    links_of,
    unstated_connections,
    unstated_reason,
)
from gridspine.schema.contracts import ContractError
from gridspine.static.contingency_set import unit_contingencies

ONE = "grid connection"


def plant(texts=(ONE, ONE), site_kv=110.0, load=0.0):
    """The plant; ``texts`` go on the import and the export link (None: no column)."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=3, freq="h"))
    n.add("Bus", "grid", v_nom=110.0)
    n.add("Bus", "poi", v_nom=site_kv)
    n.buses["eh_poc"] = [True, False]
    n.add("Generator", "market", bus="grid", carrier="grid", p_nom=500.0, p_min_pu=-1.0)
    n.add("Link", "grid_import", bus0="grid", bus1="poi", p_nom=20.0)
    n.add("Link", "grid_export", bus0="poi", bus1="grid", p_nom=70.0)
    if texts is not None:
        n.links[PHYSICAL_CONNECTION] = list(texts)
    n.add("Generator", "wind", bus="poi", carrier="wind", p_nom=70.0)
    n.add(
        "StorageUnit", "bess", bus="poi", carrier="battery", p_nom=20.0, max_hours=2.0
    )
    wind = np.array([60.0, 10.0, 0.0])
    bess = np.array([0.0, 0.0, -15.0])
    if load:
        n.add("Load", "own", bus="poi", p_set=load)
        n.loads_t.p = pd.DataFrame({"own": np.full(3, load)}, index=n.snapshots)
    net = wind + bess - load
    n.generators_t.p = pd.DataFrame({"wind": wind, "market": -net}, index=n.snapshots)
    n.storage_units_t.p = pd.DataFrame({"bess": bess}, index=n.snapshots)
    imp, exp = np.maximum(-net, 0.0), np.maximum(net, 0.0)
    n.links_t.p0 = pd.DataFrame(
        {"grid_import": imp, "grid_export": exp}, index=n.snapshots
    )
    n.links_t.p1 = -n.links_t.p0
    return n


def run(tmp_path, n, spec=None):
    """Prepare, rank and size ``n``'s campus; the draft's own when ``spec`` is None."""
    tmp_path.mkdir(exist_ok=True)
    nc = tmp_path / "network.nc"
    n.export_to_netcdf(str(nc))
    spec = spec or draft_from_project(nc).spec
    out = tmp_path / "run"
    prepare_campus(out, spec, nc)
    rank_campus(out, k=1)
    size_campus(out)
    return out


def verdicts(out):
    table = pd.read_csv(out / PLANNING_CSV)
    return (
        table.groupby("contingency_id")["verdict"]
        .agg(lambda v: sorted(set(v)))
        .to_dict()
    )


# ── the draft ──────────────────────────────────────────────────────────────


def test_links_with_the_same_text_are_one_cable_for_the_larger_flow():
    spec = draft_campus(plant()).spec
    ((eid, cable),) = spec["campus"]["cables"].items()
    assert eid == "GRID_CONNECT"
    assert (
        links_of(cable) == ("grid_import", "grid_export") and "pypsa_name" not in cable
    )
    assert cable["max_i_ka"]["value"] == pytest.approx(
        70.0 / SIZING_PF / (np.sqrt(3) * 110.0)
    )
    build_campus(spec)


def test_links_with_the_same_text_are_one_transformer_between_voltages():
    spec = draft_campus(plant(site_kv=20.0)).spec
    (tr,) = spec["campus"]["transformers"].values()
    assert links_of(tr) == ("grid_import", "grid_export")
    assert tr["sn_mva"]["value"] == 80.0  # 70 / 0.95 = 73.7, the next standard size
    assert tr["lv_bus"] == "POI"


def test_ratings_add_up_per_direction_before_the_larger_one_is_taken():
    n = plant()
    n.add("Link", "second_import", bus0="grid", bus1="poi", p_nom=60.0)
    n.links.loc["second_import", PHYSICAL_CONNECTION] = ONE
    (cable,) = draft_campus(n).spec["campus"]["cables"].values()
    assert cable["max_i_ka"]["value"] == pytest.approx(
        80.0 / SIZING_PF / (np.sqrt(3) * 110.0)
    )


def test_a_link_that_runs_backwards_counts_in_that_direction():
    n = plant()
    n.links.loc["grid_import", "p_min_pu"] = -0.5  # 10 MW more towards the grid
    (cable,) = draft_campus(n).spec["campus"]["cables"].values()
    assert cable["max_i_ka"]["value"] == pytest.approx(
        80.0 / SIZING_PF / (np.sqrt(3) * 110.0)
    )


def test_a_link_that_runs_both_ways_counts_in_both():
    n = plant()
    n.links.loc[["grid_import", "grid_export"], "p_nom"] = [100.0, 30.0]
    n.links.loc["grid_import", "p_min_pu"] = -0.5  # 100 MW in, 80 MW out
    (cable,) = draft_campus(n).spec["campus"]["cables"].values()
    assert cable["max_i_ka"]["value"] == pytest.approx(
        100.0 / SIZING_PF / (np.sqrt(3) * 110.0)
    )


def test_the_hourly_limits_of_a_link_are_read_before_its_fixed_ones():
    n = plant()
    n.links.loc[
        "grid_import", "p_min_pu"
    ] = -1.0  # the series below replaces it: 10 MW, not 20
    n.links_t.p_min_pu["grid_import"] = [0.0, -0.5, 0.0]
    (cable,) = draft_campus(n).spec["campus"]["cables"].values()
    assert cable["max_i_ka"]["value"] == pytest.approx(
        80.0 / SIZING_PF / (np.sqrt(3) * 110.0)
    )


def backwards(n, series=False):
    """The export link drawn from the grid to the site, running only backwards."""
    n.links.loc["grid_export", ["bus0", "bus1"]] = ["grid", "poi"]
    if series:
        n.links_t.p_max_pu["grid_export"], n.links_t.p_min_pu["grid_export"] = (
            0.0,
            [-1.0, -1.0, 0.0],
        )
    else:
        n.links.loc["grid_export", ["p_max_pu", "p_min_pu"]] = [0.0, -1.0]
    n.links_t.p0["grid_export"] *= -1.0
    n.links_t.p1["grid_export"] *= -1.0
    return n


@pytest.mark.parametrize("series", [False, True])
def test_a_link_that_runs_only_backwards_adds_nothing_forwards(series):
    (cable,) = (
        draft_campus(backwards(plant(), series)).spec["campus"]["cables"].values()
    )
    assert cable["max_i_ka"]["value"] == pytest.approx(
        70.0 / SIZING_PF / (np.sqrt(3) * 110.0)
    )


@pytest.mark.parametrize("off", ["active", "p_nom"])
def test_a_link_out_of_service_or_never_built_is_not_part_of_the_cable(off):
    n = plant()
    n.links.loc["grid_import", off] = 0
    ((name, cable),) = draft_campus(n).spec["campus"]["cables"].items()
    assert links_of(cable) == ("grid_export",) and cable["pypsa_name"] == "grid_export"
    assert name == "GRID_EXPORT"  # the link's name, not the connection's


def test_one_text_on_links_between_different_buses_is_refused_by_name():
    n = plant()
    n.add("Bus", "far", v_nom=110.0)
    n.add("Link", "other", bus0="poi", bus1="far", p_nom=5.0)
    n.links.loc["other", PHYSICAL_CONNECTION] = ONE
    with pytest.raises(
        ContractError,
        match="“grid_import”, “grid_export” and “other” have the same “Physical connection”, "
        "“grid connection”, but do not join the same two electrical buses",
    ):
        draft_campus(n)


def test_one_text_on_a_link_to_another_carrier_is_refused():
    n = plant()
    n.add("Bus", "h2", carrier="H2")
    for x in ("ely", "ely2"):
        n.add("Link", x, bus0="poi", bus1="h2", p_nom=5.0)
        n.links.loc[x, PHYSICAL_CONNECTION] = "x"
    with pytest.raises(ContractError, match="same two electrical buses"):
        draft_campus(n)
    n.links.loc["ely2", PHYSICAL_CONNECTION] = ""  # a text of its own joins nothing
    draft_campus(n)


@pytest.mark.parametrize("alone", ["", "a"])
def test_a_text_no_other_link_shares_changes_nothing(alone):
    n = plant(texts=None)
    n.remove("Link", "grid_export")
    before = draft_campus(n)
    n.links[PHYSICAL_CONNECTION] = alone
    after = draft_campus(n)
    assert yaml.safe_dump(after.spec, sort_keys=False) == yaml.safe_dump(
        before.spec, sort_keys=False
    )
    assert after.skipped == before.skipped


def test_the_open_tie_rating_counts_one_connection_once():
    n = plant()
    n.links["p_max_pu"] = 0.0
    assert _open_tie_rating(n, "grid") == 70.0
    n.links[PHYSICAL_CONNECTION] = ["a", "b"]
    assert _open_tie_rating(n, "grid") == 90.0
    assert draft_campus(n).spec["campus"]["pcc"]["p_connection_mw"]["value"] == 90.0
    n.links["p_nom"] = 0.0
    assert _open_tie_rating(n, "grid") is None


# ── what the project does not say, or says differently now ─────────────────


@pytest.mark.parametrize("texts", [None, ("", ""), (ONE, "")])
def test_opposite_links_that_do_not_say_are_listed_by_the_draft(texts):
    d = draft_campus(plant(texts))
    assert len(d.spec["campus"]["cables"]) == 2
    # one text alone says nothing: both cables stay open
    assert set(unstated_connections(plant(texts), d.spec)) == set(
        d.spec["campus"]["cables"]
    )
    assert [s for s in d.skipped if "opposite directions" in s] == [
        "The project does not say whether the links “grid_export” and “grid_import” are one connection. They join the "
        "same two buses in opposite directions. If they are one, give both the same text in “Physical connection”. If "
        "they are two, give each a different text. Then select “Draft again” under Campus file and run the study "
        "again."
    ]


@pytest.mark.parametrize("pairs", [2, 5, 6])
def test_the_reason_names_five_pairs_once_each_and_counts_the_rest(pairs):
    found = {f"{side}{i}": [f"a{i}", f"b{i}"] for i in range(pairs) for side in "xy"}
    why = unstated_reason(found)
    assert why.count("does not say whether") == min(pairs, 5) and why.startswith(
        "the project does not say whether"
    )
    assert ("And 1 more. The links of each pair join" in why) == (pairs == 6)
    assert (" more." in why) == (pairs == 6)
    assert why.count("“a1” and “b1”") == 1 and ("“a5”" in why) is False


def test_opposite_links_stated_as_two_connections_and_parallel_links_are_taken_as_drawn():
    n = plant(("a", "b"))
    assert unstated_connections(n, draft_campus(n).spec) == {}
    n = plant(texts=None)
    n.links.loc["grid_export", ["bus0", "bus1"]] = [
        "grid",
        "poi",
    ]  # two in the same direction
    assert unstated_connections(n, draft_campus(n).spec) == {}


@pytest.mark.parametrize("series", [False, True])
def test_a_link_that_runs_only_backwards_is_the_opposite_direction(series):
    n = backwards(plant(texts=None), series)
    assert set(map(tuple, unstated_connections(n, draft_campus(n).spec).values())) == {
        ("grid_export", "grid_import")
    }
    n.links.loc["grid_import", ["bus0", "bus1"]] = [
        "poi",
        "grid",
    ]  # both towards the grid
    assert unstated_connections(n, draft_campus(n).spec) == {}


def nameless(spec, *cables):
    """``spec`` without the project names of its ``cables`` (all of them when none is given)."""
    for eid in cables or list(spec["campus"]["cables"]):
        spec["campus"]["cables"][eid].pop("pypsa_name", None)
    return spec


def test_cables_without_a_project_name_are_known_by_their_buses():
    """A campus file written or edited by hand: the names are optional."""
    n = plant(texts=None)
    spec = draft_campus(n).spec
    first, second = spec["campus"]["cables"]
    pair = ["grid_export", "grid_import"]
    assert unstated_connections(n, nameless(spec, first)) == {first: pair, second: pair}
    assert unstated_connections(n, nameless(spec)) == {first: pair, second: pair}
    assert unstated_connections(plant(("a", "b")), spec) == {}
    with pytest.raises(ContractError, match="draws them as separate connections"):
        check_connections(plant(), spec)
    del spec["campus"]["cables"][second]
    assert unstated_connections(n, spec) == {}  # one cable is one connection already
    check_connections(plant(), spec)


def by_hand(n, *named_buses, pcc=True):
    """
    The draft of ``n`` without project names on its cables, transformers and, but for ``named_buses``, its buses.
    ``pcc``: the connection point keeps its name, without which no run can read the project's flows.
    """
    campus = draft_campus(n).spec["campus"]
    for section in ("cables", "transformers"):
        for e in campus.get(section, {}).values():
            e.pop("pypsa_name")
    for bus in campus["buses"].values():
        if bus.get("pypsa_name") not in named_buses:
            bus.pop("pypsa_name", None)
    if not pcc:
        campus["pcc"].pop("pypsa_name")
    return {"campus": campus}


@pytest.mark.parametrize("named", [(), ("poi",)])
@pytest.mark.parametrize("kv", [110.0, 20.0])
def test_no_check_passes_on_two_halves_of_a_file_without_any_name(tmp_path, kv, named):
    n = import_plant(None, kv)
    drawn = run(tmp_path / "names", n)
    out = run(tmp_path / "none", n, spec=by_hand(n, *named))
    assert run_unstated(out) == run_unstated(drawn) != {}
    assert planning_campus(out)["not_judged"] == planning_campus(drawn)["not_judged"]
    assert verdicts(out) == verdicts(drawn) and "pass" not in str(verdicts(out))
    assert strength_campus(out)["unstated_connections"]
    status = [
        pd.read_csv(x / COMPLIANCE_CSV).set_index("check")["status_as_is"]
        for x in (out, drawn)
    ]
    pd.testing.assert_series_equal(*status)


@pytest.mark.parametrize("kept", ["grid_import", "grid_export"])
@pytest.mark.parametrize("named", [(), ("poi",)])
@pytest.mark.parametrize("kv", [110.0, 20.0])
def test_a_named_half_beside_a_nameless_one_is_a_pair(tmp_path, kv, named, kept):
    """One link drawn with its project name, the other by hand between the same two campus buses."""
    n = import_plant(None, kv)
    section = "cables" if kv == 110.0 else "transformers"
    whole = draft_campus(n).spec["campus"][section]
    name = next(eid for eid, e in whole.items() if e["pypsa_name"] == kept)

    def half(texts=None):
        spec = by_hand(import_plant(texts, kv), *named)
        spec["campus"][section][name]["pypsa_name"] = kept
        return spec

    pair = ["grid_export", "grid_import"]
    assert unstated_connections(n, half()) == dict.fromkeys(whole, pair)
    out = run(tmp_path, n, spec=half())
    assert run_unstated(out) == dict.fromkeys(whole, pair)
    assert planning_campus(out)["not_judged"] and "pass" not in str(verdicts(out))
    two = import_plant(("a", "b"), kv)
    assert unstated_connections(two, half(("a", "b"))) == {}
    check_connections(two, half(("a", "b")))
    with pytest.raises(ContractError, match="draws them as separate connections"):
        check_connections(import_plant((ONE, ONE), kv), half())


def test_a_nameless_cable_beside_a_named_one_stands_for_links_between_the_same_buses_only():
    n = plant(texts=None)
    spec = by_hand(n)
    first = next(iter(spec["campus"]["cables"]))
    spec["campus"]["cables"][first]["pypsa_name"] = "grid_import"
    n.add("Bus", "far", v_nom=110.0)
    n.links.loc["grid_export", "bus0"] = "far"  # the export now starts elsewhere
    n.links.loc["grid_export", "bus1"] = "grid"
    assert unstated_connections(n, spec) == {}
    # two cables that both draw power in are no pair
    n = plant(texts=None)
    n.links.loc["grid_export", ["bus0", "bus1"]] = n.links.loc[
        "grid_import", ["bus0", "bus1"]
    ].tolist()
    assert unstated_connections(n, spec) == {}


@pytest.mark.parametrize("kv", [110.0, 20.0])
def test_a_file_without_any_name_is_held_against_the_texts(tmp_path, kv):
    n = import_plant(("a", "b"), kv)
    out = run(tmp_path, n, spec=by_hand(n))
    assert run_unstated(out) == {} and "not_judged" not in planning_campus(out)
    strength_campus(out)
    with pytest.raises(ContractError, match="draws them as separate connections"):
        check_connections(import_plant((ONE, ONE), kv), by_hand(n))


def test_links_no_element_names_are_sought_only_where_a_pair_can_be():
    n = plant(texts=None)
    ids = set(draft_campus(n).spec["campus"]["cables"])
    assert set(unstated_connections(n, by_hand(n))) == ids
    assert set(unstated_connections(n, by_hand(n, pcc=False))) == ids
    # one cable alone is one connection, whatever links the project has
    alone = by_hand(n)
    alone["campus"]["cables"].popitem()
    assert unstated_connections(n, alone) == {}
    # neither is a pair of cables to two different buses
    fork = by_hand(n)
    fork["campus"]["buses"]["FAR"] = {"vn_kv": 110.0}
    list(fork["campus"]["cables"].values())[1]["to_bus"] = "FAR"
    list(fork["campus"]["cables"].values())[1]["from_bus"] = "GRID"
    assert unstated_connections(n, fork) == {}
    # a cable that names a link the project does not have is as good as nameless
    old = by_hand(n)
    for cable in old["campus"]["cables"].values():
        cable["pypsa_name"] = "renamed since"
    assert set(unstated_connections(n, old)) == ids
    # links another element names, links in one direction, switched off, never built, or to another carrier are no pair
    hand = by_hand(n, pcc=False)
    named = plant(texts=None)
    for column, value in (("active", False), ("p_nom", 0.0)):
        off = plant(texts=None)
        off.links["active"] = True
        off.links.loc["grid_import", column] = value
        assert unstated_connections(off, hand) == {}
    named.links.loc["grid_export", ["bus0", "bus1"]] = ["grid", "poi"]
    assert unstated_connections(named, hand) == {}
    h2 = plant(texts=None)
    h2.remove("Link", ["grid_import", "grid_export"])
    h2.add("Bus", "h2", carrier="H2")
    h2.add("Link", "ely", bus0="poi", bus1="h2", p_nom=5.0)
    h2.add("Link", "fuel_cell", bus0="h2", bus1="poi", p_nom=5.0)
    assert unstated_connections(h2, hand) == {}
    # neither are links to a bus the project does not have
    lost = plant(texts=None)
    lost.links["bus0"] = lost.links["bus0"].replace("grid", "gone")
    lost.links["bus1"] = lost.links["bus1"].replace("grid", "gone")
    assert unstated_connections(lost, hand) == {}
    # the connection point's name counts wherever the file gives it: these links do not touch it
    entry = by_hand(n, pcc=False)
    entry["campus"]["buses"]["GRID"] = {"vn_kv": 110.0, "pypsa_name": "wind_bus"}
    beside = plant(texts=None)
    beside.add("Bus", "wind_bus", v_nom=110.0)
    assert unstated_connections(beside, entry) == {}
    # a named bus rules out the links that do not touch it
    far = plant(texts=None)
    far.add("Bus", "far", v_nom=110.0)
    far.links["bus1"] = far.links["bus1"].replace("grid", "far")
    far.links["bus0"] = far.links["bus0"].replace("grid", "far")
    assert unstated_connections(far, by_hand(n)) == {}
    assert unstated_connections(far, by_hand(n, "poi", pcc=False))
    # two cables drawn beside the named pair, between other buses
    both = draft_campus(n).spec
    both["campus"]["buses"] |= {"X": {"vn_kv": 110.0}, "Y": {"vn_kv": 110.0}}
    spare = nameless(copy.deepcopy(both))["campus"]["cables"]
    for i, cable in enumerate(spare.values()):
        both["campus"]["cables"][f"SPARE{i}"] = cable | {"from_bus": "X", "to_bus": "Y"}
    assert set(unstated_connections(n, both)) == ids
    # a bus without a carrier is an electrical one, as in the draft
    n.buses["carrier"] = None
    assert set(unstated_connections(n, by_hand(n, pcc=False))) == ids


def test_a_file_without_project_names_judges_cables_between_different_buses(tmp_path):
    drawn = plant(texts=None)
    out = run(tmp_path / "same", drawn, spec=nameless(draft_campus(drawn).spec))
    assert planning_campus(out)["not_judged"] and "pass" not in str(verdicts(out))
    n = plant(texts=None)
    n.remove("Link", "grid_export")
    n.add("Bus", "far", v_nom=110.0)
    n.add("Link", "onward", bus0="poi", bus1="far", p_nom=5.0)
    n.links_t.p0["onward"] = n.links_t.p1["onward"] = 0.0
    out = run(tmp_path / "different", n, spec=nameless(draft_campus(n).spec))
    assert run_unstated(out) == {} and "not_judged" not in planning_campus(out)


def test_a_nameless_cable_stands_only_for_the_links_between_its_own_buses():
    n = plant(texts=None)
    n.add("Bus", "far", v_nom=110.0)
    n.add("Link", "onward", bus0="poi", bus1="far", p_nom=5.0)
    spec = draft_campus(n).spec
    first, second, onward = spec["campus"]["cables"]
    assert set(unstated_connections(n, nameless(spec))) == {first, second}


def test_a_second_cable_added_by_hand_to_a_stated_connection_is_no_pair():
    n = plant()
    spec = draft_campus(n).spec
    (cable,) = spec["campus"]["cables"].values()
    spec["campus"]["cables"]["SPARE"] = {
        k: v for k, v in cable.items() if k != "pypsa_names"
    }
    check_connections(n, spec)
    assert unstated_connections(n, spec) == {}


def test_two_cables_for_one_and_the_same_link_are_no_disagreement():
    n = plant(("a", "b"))
    spec = draft_campus(n).spec
    cables = spec["campus"]["cables"]
    cables["SPARE"] = dict(next(iter(cables.values())))
    check_connections(n, spec)


def test_a_campus_file_that_disagrees_with_the_project_must_be_drafted_again():
    two, one = draft_campus(plant(("a", "b"))).spec, draft_campus(plant()).spec
    check_connections(plant(("a", "b")), two)
    check_connections(plant(), one)
    check_connections(plant(texts=None), two)  # an old project and its old file
    with pytest.raises(
        ContractError,
        match="“grid_import” and “grid_export” the same “Physical connection”, but the campus file "
        "draws them as separate connections: “.*” and “.*”. Select “Draft again” under",
    ):
        check_connections(plant(), two)
    for texts in (("a", "b"), None):
        with pytest.raises(
            ContractError,
            match="“grid_import” and “grid_export” as one connection, “GRID_CONNECT”, but the "
            "project no longer gives them the same “Physical connection”. Select",
        ):
            check_connections(plant(texts), one)


def test_a_run_of_an_out_of_date_campus_file_is_refused(tmp_path):
    with pytest.raises(ContractError, match="Select “Draft again” under Campus file"):
        run(tmp_path, plant(), spec=draft_campus(plant(("a", "b"))).spec)


@pytest.mark.parametrize(
    "bad", ["x", ["x"], ["x", "x"], ["x", 1], ["x", " "], {"a": 1, "b": 2}]
)
def test_a_malformed_list_of_links_is_refused(bad):
    spec = draft_campus(plant()).spec
    spec["campus"]["cables"]["GRID_CONNECT"]["pypsa_names"] = bad
    with pytest.raises(ContractError, match="pypsa_names must list"):
        build_campus(spec)


@pytest.mark.parametrize("bad", [["x"], {"a": 1}, 7])
@pytest.mark.parametrize("where", ["pcc", "buses", "transformers", "cables"])
def test_a_project_name_that_is_no_text_is_refused_by_its_field(where, bad):
    spec = draft_campus(plant(site_kv=20.0 if where == "transformers" else 110.0)).spec
    element, name = spec["campus"][where], where
    if where != "pcc":
        eid, element = next(iter(element.items()))
        name = f"{where}.{eid}"
    element.pop("pypsa_names", None)
    element["pypsa_name"] = bad
    with pytest.raises(
        ContractError, match=f"{re.escape(name)}.pypsa_name must be text"
    ):
        build_campus(spec)


def test_a_thousand_cables_without_a_name_are_searched_in_seconds():
    n = plant((None, None))
    n.add(
        "Link", [f"out {i}" for i in range(1000)], bus0="site", bus1="grid", p_nom=1.0
    )
    n.add("Link", [f"in {i}" for i in range(1000)], bus0="grid", bus1="site", p_nom=1.0)
    c = {"pcc": {"bus": "PCC", "pypsa_name": "grid"}, "buses": {"HUB": {"pypsa_name": "site"}},
         "cables": {f"C{i}": {"from_bus": "PCC", "to_bus": "HUB"} for i in range(1000)}}  # fmt: skip
    began = time.perf_counter()
    check_connections(n, {"campus": c})
    found = unstated_connections(n, {"campus": c})
    assert time.perf_counter() - began < 10.0  # comparing all with all takes hours
    assert len(found) == 1000


def test_a_refusal_shortens_long_names_and_counts_many():
    long = "x" * 100_000
    n = plant((long, long))
    for i in range(20):
        n.add("Link", f"{i} {long}", bus0="site", bus1="grid", p_nom=1.0)
    n.links["physical_connection"] = long
    n.add("Bus", "elsewhere", v_nom=110.0)
    n.add(
        "Link",
        "far",
        bus0="grid",
        bus1="elsewhere",
        p_nom=1.0,
        physical_connection=long,
    )
    with pytest.raises(ContractError, match="and 18 more have the same") as exc:
        draft_campus(n)
    assert len(str(exc.value)) < 1000
    spec = draft_campus(plant()).spec
    spec["campus"]["cables"]["GRID_CONNECT"]["pypsa_names"] = [10**5000, long]
    with pytest.raises(ContractError, match="pypsa_names must list") as exc:
        build_campus(spec)
    assert len(str(exc.value)) < 1000


@pytest.mark.parametrize(("kv", "section"), [(110.0, "cables"), (20.0, "transformers")])
def test_a_branch_gives_one_name_or_a_list_never_both(kv, section):
    spec = draft_campus(plant(site_kv=kv)).spec
    next(iter(spec["campus"][section].values()))["pypsa_name"] = "x"
    with pytest.raises(ContractError, match="not both"):
        build_campus(spec)


# ── the checks of a site without a load ────────────────────────────────────


@pytest.mark.parametrize("kv", [110.0, 20.0])
def test_the_loss_of_the_one_connection_cuts_the_plant_off(tmp_path, kv):
    out = run(tmp_path, plant(site_kv=kv))
    s = planning_campus(out)
    got = verdicts(out)
    (branch,) = [c for c in got if c.startswith(("GRID-", "POI-"))]
    assert got.pop(branch) == ["fail"]
    assert got == {"BESS": ["pass"], "WIND": ["pass"]}
    assert s["verdict"] == "fail" and "not_judged" not in s
    table = pd.read_csv(out / PLANNING_CSV)
    assert set(table.loc[table["contingency_id"] == branch, "stage2_verdict"]) == {
        "not_solved"
    }


def test_a_site_without_a_load_gets_its_strength(tmp_path):
    out = run(tmp_path, plant())
    strength_campus(out)
    table = pd.read_csv(out / STRENGTH_CSV)
    assert len(table) and (table["scr_intact"] > 0).all()
    assert (
        table["islanding_outages"].astype(str).str.contains("GRID").all()
    )  # its one connection


REASON = "the project does not say whether the links “grid_export” and “grid_import” are one connection"


@pytest.mark.parametrize("kv", [110.0, 20.0])
@pytest.mark.parametrize("load", [0.0, 5.0])
def test_no_case_passes_on_a_connection_that_may_be_two_halves(tmp_path, kv, load):
    """The same two links without the field, as in every project saved before it."""
    drawn, stated = (
        run(tmp_path / "a", plant(texts=None, site_kv=kv, load=load)),
        run(tmp_path / "b", plant(("a", "b"), site_kv=kv, load=load)),
    )
    s, two = planning_campus(drawn), planning_campus(stated)
    a, b = pd.read_csv(drawn / PLANNING_CSV), pd.read_csv(stated / PLANNING_CSV)
    assert len(a) == len(b) and set(a["verdict"]) <= {"fail", "not_judged"}
    # each fail of the same campus stated as two stays a fail, each pass is not judged; both say why
    assert (a["verdict"] == b["verdict"].replace("pass", "not_judged")).all()
    fails = a["verdict"] == "fail"
    assert a.loc[~fails, "note"].str.startswith(f"Not judged: {REASON}").all()
    assert a.loc[fails, "note"].str.contains(f"may be the only cause: {REASON}").all()
    assert (s["failures"], s["not_judged"]) == (two["failures"], int((~fails).sum()))
    assert (
        s["verdict"] == ("fail" if fails.any() else "incomplete")
        and REASON in s[UNSTATED]["reason"]
    )
    assert s[UNSTATED]["links"] == ["grid_export", "grid_import"]
    assert not {"not_judged", UNSTATED} & set(two)
    json.dumps(s)


def import_plant(texts, kv):
    """GK's case: a load of 140 MW, wind of 60 MW, an import of 80 MW over links of 90 and 100 MW."""
    n = plant(texts, site_kv=kv, load=140.0)
    n.links.loc[["grid_import", "grid_export"], "p_nom"] = [90.0, 100.0]
    n.generators_t.p["wind"], n.storage_units_t.p["bess"] = 60.0, 0.0
    n.generators_t.p["market"] = 80.0
    n.links_t.p0["grid_import"], n.links_t.p0["grid_export"] = 80.0, 0.0
    n.links_t.p1 = -n.links_t.p0
    return n


@pytest.mark.parametrize("kv", [110.0, 20.0])
def test_no_strength_is_given_on_two_halves(tmp_path, kv):
    drawn, stated = (
        run(tmp_path / "a", plant(None, site_kv=kv)),
        run(tmp_path / "b", plant(("a", "b"), site_kv=kv)),
    )
    s, two = strength_campus(drawn), strength_campus(stated)
    for name in (STRENGTH_CSV, STRENGTH_GROUPS_CSV):
        a, b = pd.read_csv(drawn / name), pd.read_csv(stated / name)
        assert len(a) == len(b) > 0 and list(a.columns) == list(
            b.columns
        )  # no row is dropped
        judged = [
            c
            for c in a.columns
            if c.startswith(("sk_", "scr_", "escr_", "wscr_", "band_"))
        ]
        assert judged and a[judged].isna().all().all() and b[judged].notna().any().any()
        assert a["note"].str.startswith(f"Not judged: {REASON}").all()
    assert REASON in s[UNSTATED]["reason"] and s[UNSTATED]["links"] == [
        "grid_export",
        "grid_import",
    ]
    assert UNSTATED not in two
    json.dumps(s)


@pytest.mark.parametrize("kv", [110.0, 20.0])
@pytest.mark.parametrize(
    ("texts", "verdict"),
    [(None, "not_judged"), ((ONE, ONE), "fail"), (("a", "b"), "pass")],
)
def test_the_loss_of_the_wind_farm_never_passes_on_two_halves(
    tmp_path, kv, texts, verdict
):
    """140 MW on one connection of 100 MW fails; on two halves it "passes" with the backup of one half by the other."""
    out = run(tmp_path, import_plant(texts, kv))
    planning_campus(out)
    assert verdicts(out)["WIND"] == [verdict]


def test_an_imported_list_passes_no_case_on_two_halves(tmp_path):
    out = run(tmp_path, plant(texts=None, site_kv=20.0))
    listed = unit_contingencies(
        pd.DataFrame({"kind": ["res"], "bus": ["POI"]}, index=["WIND"])
    ).assign(contingency_id="TSO_1")
    s = planning_campus(out, contingencies=listed)
    assert (
        set(verdicts(out)) == {"TSO_1"}
        and "pass" not in verdicts(out)["TSO_1"]
        and s["verdict"] != "pass"
    )


def test_a_run_prepared_before_the_pair_was_recorded_is_not_judged_either(tmp_path):
    out = run(tmp_path, import_plant(None, 20.0))
    m = json.loads((out / CAMPUS_MANIFEST).read_text())
    recorded = m.pop(UNSTATED)
    (out / CAMPUS_MANIFEST).write_text(json.dumps(m))
    assert run_unstated(out) == recorded
    # an edit of the project afterwards does not take back what a run recorded
    (out / CAMPUS_MANIFEST).write_text(json.dumps({**m, UNSTATED: recorded}))
    network = tmp_path / "network.nc"
    saved = network.read_bytes()
    network.write_bytes(b"edited since")
    assert run_unstated(out) == recorded
    network.write_bytes(saved)
    (out / CAMPUS_MANIFEST).write_text(json.dumps(m))
    size_campus(out)
    assert loading(out)[0]["status_as_is"] == "unknown"
    assert planning_campus(out)["not_judged"]


@pytest.mark.parametrize("pair", ["cables", "transformers"])
def test_a_compliance_row_drops_only_what_the_open_question_overrides(
    monkeypatch, pair
):
    """The size recommended for a possible half and "passes ..." on an unjudged row go; every other figure stays."""
    unstated = {"IMP": ["export", "import"], "EXP": ["export", "import"]}
    campus = {pair: {"IMP": {}, "EXP": {}}}
    monkeypatch.setattr(campus_study, "run_unstated", lambda run: unstated)
    monkeypatch.setattr(
        campus_study, "_run_campus_spec", lambda run, study: {"campus": campus}
    )
    ours = "EXP+IMP: 2 x 40 MVA recommended (now 20 MVA)"
    other = "PARK: 1 x 25 MVA recommended (now 16 MVA)"
    rows = {
        "transformer_loading": f"EXP+IMP: 90 %; {ours}; {other}",
        "pcc_reactive": "passes within the solver tolerance; 3 Mvar",
        "switchgear": "passes on its rating; every bus",
        "pcc_voltage": "passes at every hour",
        "switch_loading": "BC: 40 %",
        "switch_fault_level": "BC: 18 kA",
    }
    table = pd.DataFrame({"check": list(rows), "detail": list(rows.values())})
    table[["status_as_is", "status_with_measures"]] = "pass"
    out = campus_study._compliance_not_judged(None, table).set_index("check")
    status, detail = out["status_as_is"].to_dict(), out["detail"].to_dict()
    assert detail["pcc_reactive"].endswith("As drawn: 3 Mvar")
    assert detail["switchgear"].startswith(rows["switchgear"])
    assert detail["pcc_voltage"] == rows["pcc_voltage"]
    assert status["switchgear"] == status["pcc_voltage"] == "pass"
    assert status["pcc_reactive"] == status["switch_loading"] == "unknown"
    assert status["switch_fault_level"] == "pass"
    assert "higher fault level" in detail["switch_fault_level"]
    if pair == "cables":  # no transformer is half of the connection
        assert status["transformer_loading"] == "pass"
        assert detail["transformer_loading"] == rows["transformer_loading"]
    else:
        assert status["transformer_loading"] == "unknown"
        assert detail["transformer_loading"].endswith(
            f"As drawn: EXP+IMP: 90 %; {other}"
        )


def test_two_connections_stated_as_two_are_judged_as_drawn(tmp_path):
    out = run(tmp_path, plant(("a", "b")))
    s = planning_campus(out)
    assert "not_judged" not in s and "not_judged" not in str(verdicts(out))


def loading(out, name=COMPLIANCE_CSV):
    table = pd.read_csv(out / name).set_index("check")
    return table.loc["transformer_loading"], table.drop(index="transformer_loading")


def test_the_loading_of_a_transformer_that_may_be_half_a_connection_is_unknown(
    tmp_path,
):
    """Each half carries part of the one unit's flow, so its loading is no evidence, nor is any row that rests on it."""
    out = run(tmp_path, import_plant(None, 20.0))
    row, rest = loading(out)
    assert (row["status_as_is"], row["status_with_measures"]) == ("unknown", "unknown")
    assert "Physical connection" in row["detail"]
    judged = rest.index.difference(SPLIT_CHECKS)
    assert (
        set(judged) == {"pcc_voltage", "switchgear"}
        and rest.at["pcc_voltage", "status_as_is"] == "pass"
    )
    assert "pass" not in set(
        rest.loc[rest.index.intersection(SPLIT_CHECKS), "status_as_is"]
    )
    assert SPLIT_FAULT_NOTE in rest.at["switchgear", "detail"]
    # the figures are marked as drawn, and no detail says that the check passes
    unjudged = rest.loc[rest["status_as_is"] == "unknown", "detail"]
    assert (
        unjudged.str.contains("run the study again. As drawn: ").any()
        and not unjudged.str.contains("passes").any()
    )
    invest_campus(out)
    row, rest = loading(out, COMPLIANCE_INVESTED_CSV)
    assert (row["status_as_is"], row["status_with_measures"]) == ("unknown", "unknown")
    assert (
        "Physical connection" in row["detail"]
        and "Physical connection" in row["detail_with_measures"]
    )
    assert rest.at["pcc_voltage", "status_with_measures"] == "pass"
    # no cable is a possible half here, so the cables are judged
    assert rest.at["cable_loading", "status_with_measures"] == "pass"
    rests = rest.index.intersection(SPLIT_CHECKS).drop("cable_loading")
    assert "pass" not in set(rest.loc[rests, "status_with_measures"])


@pytest.mark.parametrize(
    "utilisation, adequate, note",
    [
        (0.8, None, UNJUDGED_NOTE),
        (1.2, False, SPLIT_FAIL_NOTE),
    ],
)
def test_a_group_without_a_result_is_not_called_too_small(
    monkeypatch, utilisation, adequate, note
):
    """``size_transformers`` says False for both: too small, and an hour without a solution or without supply."""
    monkeypatch.setattr(campus_study, "trafo_groups", lambda campus: {"T1": ["T1"]})
    sizing = pd.DataFrame(
        [{"group": "T1", "adequate": False, "utilisation": utilisation, "recommended_unit_mva": 40.0}]
    )  # fmt: skip
    row = campus_study._sizing_not_judged(None, sizing, {"T1": ["a", "b"]}).iloc[0]
    assert row["adequate"] is adequate and row["note"].startswith(note)
    assert pd.isna(row["recommended_unit_mva"])


def test_the_loading_is_unknown_with_transformers_named_by_numbers(tmp_path):
    """YAML reads the names ``1:`` and ``2:`` as numbers."""
    n = import_plant(None, 20.0)
    spec = yaml.safe_load(yaml.safe_dump(draft_campus(n).spec))
    trafos = spec["campus"]["transformers"]
    spec["campus"]["transformers"] = dict(enumerate(trafos.values(), 1))
    assert set(spec["campus"]["transformers"]) == {1, 2}
    row = loading(run(tmp_path, n, spec))[0]
    assert row["status_as_is"] == row["status_with_measures"] == "unknown"
    assert row["detail"].startswith(campus_study.UNJUDGED_NOTE)


def test_a_project_changed_since_the_run_names_no_pair(tmp_path):
    """The run is out of date then, and the stages that need the project refuse by themselves."""
    out = run(tmp_path, plant(None))
    m = json.loads((out / CAMPUS_MANIFEST).read_text())
    m.pop("unstated_connections")
    (out / CAMPUS_MANIFEST).write_text(json.dumps(m))
    assert run_unstated(out)
    (tmp_path / "network.nc").write_bytes(b"edited since")
    assert run_unstated(out) == {}


def test_an_overload_of_a_possible_half_stays_a_fail_with_the_reason(tmp_path):
    n = plant(texts=None, site_kv=20.0)
    spec = draft_campus(n).spec
    for tr in spec["campus"]["transformers"].values():
        tr["sn_mva"]["value"] = 16.0
    row, _ = loading(run(tmp_path, n, spec=spec))
    assert row["status_as_is"] == "fail" and row["detail"].startswith(
        f"{SPLIT_FAIL_NOTE}{REASON}"
    )
    assert row["status_with_measures"] != "pass" and "recommended" not in row["detail"]


@pytest.mark.parametrize("texts", [(ONE, ONE), ("a", "b")])
def test_the_loading_of_a_stated_connection_is_judged(tmp_path, texts):
    out = run(tmp_path, plant(texts, site_kv=20.0))
    assert loading(out)[0]["status_as_is"] in ("pass", "fail")
    assert UNSTATED not in json.loads((out / CAMPUS_MANIFEST).read_text())


def test_the_loading_is_judged_when_only_a_cable_pair_is_unstated(tmp_path):
    """A plant behind its own transformer, whose grid cable is drawn twice: the transformer carries the whole flow."""
    n = plant(texts=None)
    n.add("Bus", "mv", v_nom=20.0)
    n.add("Link", "site_transformer", bus0="mv", bus1="poi", p_nom=70.0)
    n.generators.loc["wind", "bus"] = "mv"
    n.links_t.p0["site_transformer"] = n.generators_t.p["wind"]
    n.links_t.p1["site_transformer"] = -n.generators_t.p["wind"]
    out = run(tmp_path, n)
    assert json.loads((out / CAMPUS_MANIFEST).read_text())[UNSTATED]
    assert loading(out)[0]["status_as_is"] in ("pass", "fail")


def test_the_invested_campus_still_says_which_links_the_transformer_stands_for(
    tmp_path,
):
    n = plant(site_kv=20.0)
    spec = draft_campus(n).spec
    (tr,) = spec["campus"]["transformers"].values()
    tr["sn_mva"]["value"] = 25.0  # too small for 60 MW: the study buys another
    out = run(tmp_path, n, spec=spec)
    invest_campus(out)
    bought = yaml.safe_load((out / INVESTED_YAML).read_text())["campus"][
        "transformers"
    ].values()
    assert all(b["sn_mva"]["value"] != 25.0 for b in bought)
    assert [links_of(b) for b in bought if links_of(b)] == [
        ("grid_import", "grid_export")
    ]


def test_a_psse_grid_whose_buses_are_named_by_numbers_gives_names_that_are_text(
    tmp_path,
):
    from gridspine.handoff.raw_writer import SECTIONS
    from gridspine.ingest.psse_import import read_psse

    rows = {
        "BUS": ["1,'101', 110.0,3", "2,'201', 110.0,1"],
        "LOAD": ["2,'1',1,1,1,30.0,5.0"],
        "GENERATOR": [
            "1,'1',30.0,0.0,99.0,-99.0,1.0,0,100.0,0,1,0,0,1,1,100,200.0,0.0"
        ],
        "BRANCH": ["1,2,'1',0.01,0.1,0.0121,100.0"],
    }
    lines = [" 0, 100.00, 33, 0, 0, 50", "title", "second"]
    for section in SECTIONS[33]:
        lines += [*rows.get(section, []), "0"]
    (tmp_path / "grid.raw").write_text("\n".join(lines) + "\nQ\n")
    n = read_psse([tmp_path / "grid.raw"], {}).network
    n.generators["carrier"] = "gas"
    n.buses["eh_poc"] = [True, False]
    n.export_to_netcdf(tmp_path / "grid.nc")
    text = yaml.safe_dump(draft_campus(pypsa.Network(tmp_path / "grid.nc")).spec)
    campus = yaml.safe_load(text)["campus"]
    assert campus["pcc"]["pypsa_name"] == "101"
    assert [b["pypsa_name"] for b in campus["buses"].values()] == ["201"]
    build_campus({"campus": campus})


@pytest.mark.parametrize(
    "site_kv, status", [(110.0, "unknown"), (20.0, "pass")], ids=["cables", "trafos"]
)
def test_the_cable_loading_after_the_purchases_is_judged_unless_a_cable_may_be_a_half(
    tmp_path, site_kv, status
):
    """The links are cables on a site at the grid's voltage, else transformers and the site has no cable."""
    out = run(tmp_path, plant(None, site_kv=site_kv, load=20.0))
    invest_campus(out)
    row = pd.read_csv(out / COMPLIANCE_INVESTED_CSV).set_index("check")
    row = row.loc["cable_loading"]
    assert row["status_as_is"] == row["status_with_measures"] == status
    assert ("Physical connection" in str(row["detail"])) == (status == "unknown")


@pytest.mark.parametrize("site_kv", [110.0, 20.0], ids=["cables", "trafos"])
def test_another_load_power_factor_gives_no_pass_on_links_that_may_be_one(
    tmp_path, site_kv
):
    out = run(tmp_path, plant(None, site_kv=site_kv, load=20.0))
    checks = campus_study.load_pf_campus(out)["checks"]
    assert set(checks["case"]) == {"lower", "unity"}
    assert not (checks["check"].isin(SPLIT_CHECKS) & (checks["status"] == "pass")).any()
    judged = checks[checks["check"] == "campus_voltage"]
    assert judged["detail"].str.contains("Physical connection").all()
    written = pd.read_csv(out / campus_study.LOAD_PF_CSV)
    assert list(written["status"]) == list(checks["status"])
    assert list(written.columns) == list(campus_study.LOAD_PF_COLUMNS)


def test_another_load_power_factor_is_judged_on_a_stated_connection(tmp_path):
    out = run(tmp_path, plant(site_kv=110.0, load=20.0))
    checks = campus_study.load_pf_campus(out)["checks"]
    assert set(checks.loc[checks["check"] == "campus_voltage", "status"]) == {"pass"}
