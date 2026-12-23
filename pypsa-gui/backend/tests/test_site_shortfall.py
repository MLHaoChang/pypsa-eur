# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-13: one site, one shortfall. The Monte Carlo run, both sizing loops, the
screening and the energy hub study count the same outages, and none of them calls
a goal met while something that can fail is left out."""

from __future__ import annotations

import dataclasses
import pathlib
import time

import numpy as np
import pytest

from services.adequacy import critical_feeders as cf
from services.adequacy import lole_verdict as lv
from services.adequacy import scope_statements as words
from services.adequacy import single_feeds, site_shortfall
from services.adequacy.link_supply import loop_scope
from tests.test_adequacy_copt_site import DIESELS, _site
from tests.test_adequacy_maintenance_store import _save as _save_windows, _w
from tests.test_adequacy_mc_endpoint import _poll, _set_goal
from tests.test_adequacy_ram_inputs import _g, _save
from tests.test_energy_hub_critical_feeder import (
    _hub_with_one_critical_feeder,
    _pack,
    _run,
    _staged,
)

GRID = [(30.0, 0.04), (25.0, 0.1)]


def _tab(client, install_network, n, goal=3.0, draws=200, **body):
    if n is not None:
        install_network(n)
    if n is not None:
        _set_goal(target_lole_h=goal)
    r = client.post(
        "/api/results/mc", json={"draws": draws, "seed": 0, "cov_target": 1.0, **body}
    )
    assert r.status_code == 200, r.text
    out = _poll(client)
    assert out["status"] == "done", out
    return out["result"]


def _hub(rate=0.01, mttr=8.0):
    n = _hub_with_one_critical_feeder(feeder_rate=rate)
    n.links.at["crit_feeder", "mttr_hours"] = mttr
    n.links["p_max_pu"] = [0.0 if x == "import_poc" else 1.0 for x in n.links.index]
    return n


# ── The run and the study ─────────────────────────────────────────────────


@pytest.mark.parametrize("staged", [False, True])
@pytest.mark.parametrize("rate, verdicts", [(0.01, ("fail", "miss")), (1e-9, ("pass",) * 2)])  # fmt: skip
def test_the_run_and_the_study_give_one_figure(client, install_network, rate, verdicts, staged):  # fmt: skip
    n = _hub(rate)
    if verdicts[0] == "fail":  # with outages to draw, so that both are sampled figures
        n.generators["outage_rate_value"] = 0.05
        n.generators["mttr_hours"] = 4.0
    if staged:
        _staged(n)
    pack = _pack()
    study = _run(n, pack).sections["certification"].payload
    res = _tab(client, install_network, n, draws=study["draws"], seed=study["seed"],
               cov_target=study["cov_target"])  # fmt: skip
    m = res["metrics"]
    if verdicts[0] == "fail":
        assert m["lole_hours"] > 1.05 * 87.6 * study["horizon_years"]
    assert m["n_samples"] == study["n_samples"]
    assert m["lole_hours"] == study["lole_h_per_horizon"]
    assert m["lole_ci"] == study["lole_ci"]
    assert (m["eue_mwh"], m["eue_ci"]) == (study["eue_mwh"], study["eue_ci"])
    assert [v["lole_hours"] for v in m["by_period"].values()] == [
        v["lole_hours"] for v in study["by_period"].values()
    ]
    assert (study["verdict"], res["goal"]["verdict"]) == verdicts


def test_the_run_draws_the_grids_own_units(client, install_network):
    """4.24 h by full enumeration (``repro/e7/grid_side.py``); 3.25 h before."""
    n = _site(DIESELS, link=(12.0, 1.0, 0.02), supply=GRID, grid_load=35.0)
    n.generators["mttr_hours"] = 4.0
    n.links["mttr_hours"] = 4.0
    want = _screened(n)["lole_hours"]
    res = _tab(client, install_network, n, draws=2000, seed=3)
    lo, hi = res["metrics"]["lole_ci"]
    assert lo - (hi - lo) / 2 <= want <= hi + (hi - lo) / 2
    assert "held" not in res["goal"]


def _screened(n):
    from services.adequacy import copt_endpoint
    from services.pypsa_service import PyPSAService

    return copt_endpoint.build_copt_payload(n, None, get_lock=PyPSAService.get_lock)[
        "metrics"
    ]


# ── Groups with a grid that can fail ──────────────────────────────────────


@pytest.mark.parametrize(
    "supply, goal, verdict, held",
    [
        (GRID, 8000.0, "not_confident", True),
        (GRID, 0.5, "miss", False),
        ([(500.0, None)], 8000.0, "pass", False),
    ],
)
def test_a_project_with_groups(client, install_network, session_ctx, supply, goal, verdict, held):  # fmt: skip
    n = _site([(20.0, 0.05), (15.0, 0.05)], link=(12.0, 1.0, 0.02), supply=supply, grid_load=5.0)  # fmt: skip
    install_network(n)
    r = client.post("/api/projects/site-groups", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text
    folder = pathlib.Path(session_ctx(client).storage_dir)
    _save(folder, [_g(members=["engine_0", "engine_1"], beta=0.3)])
    state = session_ctx(client).solver_state
    state["solver_config"] = dataclasses.replace(
        state["solver_config"], target_lole_h=goal
    )
    res = _tab(client, install_network, None)
    assert res["common_cause"]["applied"] == ["gas"]
    assert res["goal"]["verdict"] == verdict
    if held:
        assert res["goal"]["held"] == {
            "reason": "common_cause",
            "names": [],
            "text": "The outages of the grid's own units are not counted, because this "
            "project has common-cause groups. The energy hub study counts them.",
        }
    else:
        assert "held" not in res["goal"]


# ── A load's only feed, whatever it is ────────────────────────────────────


def _feed(kind, *, rate=0.01, critical=False, loads=1.0):
    n = _hub()
    n.remove("Link", "crit_feeder")
    n.buses.at["crit", "eh_critical"] = critical
    n.loads.at["hospital", "p_set"] = 10.0 * loads
    size = {"p_nom": 20.0} if kind == "Link" else {"s_nom": 20.0, "x": 0.1}
    data = {} if rate is None else dict(outage_rate_value=rate, outage_rate_basis="FOR", mttr_hours=8.0)  # fmt: skip
    n.add(kind, "feed", bus0="island", bus1="crit", **size, **data)
    return n


def _uncounted(n):
    return [(f["name"], f["component"], f["loads"], f["has_rate"])
            for f in loop_scope(n).uncounted_feeds]  # fmt: skip


@pytest.mark.parametrize(
    "kind, critical", [("Line", True), ("Transformer", True), ("Line", False), ("Link", False)]
)  # fmt: skip
def test_a_goal_is_not_met_while_a_loads_only_feed_is_left_out(
    client, install_network, kind, critical
):
    n = _feed(kind, critical=critical)
    table = kind.lower() + "s"
    assert _uncounted(n) == [("feed", table, ["crit"], True)]
    text = "The outages of “feed” are not counted, although a load can't be fully supplied without it."
    study = _run(n, _pack()).sections["certification"]
    assert study.payload["verdict"] == "inconclusive" and not study.payload["confident"]
    assert study.payload["feeder_bound"]["uncounted"] == ["feed"]
    assert study.payload["feeder_bound"]["uncounted_text"] == text
    assert text in study.note
    goal = _tab(client, install_network, n)["goal"]
    assert (goal["verdict"], goal["confident"]) == ("not_confident", False)
    assert goal["held"] == {"reason": "feeder", "names": ["feed"], "text": text}


def test_a_feed_without_outage_data_is_named_beside_the_verdict(
    client, install_network
):
    n = _feed("Transformer", rate=None)
    assert _uncounted(n) == [("feed", "transformers", ["crit"], False)]
    note = (
        "Not counted: a load can't be fully supplied without “feed”, which has no outage "
        "data. Enter its outage data and run again."
    )
    study = _run(n, _pack()).sections["certification"].payload
    assert (study["verdict"], study["feeds_without_rate_note"]) == ("pass", note)
    goal = _tab(client, install_network, n)["goal"]
    assert (goal["verdict"], goal["not_counted"]) == ("pass", note)
    n = _feed("Line", rate=0.0)
    assert _uncounted(n) == []
    assert "not_counted" not in _tab(client, install_network, n)["goal"]


def test_which_feeds_are_a_loads_only_one():
    assert _uncounted(_feed("Line", loads=0.0)) == []
    n = _feed("Line")
    n.add("Line", "second", bus0="island", bus1="crit", s_nom=10.0, x=0.1)
    assert _uncounted(n) == []
    n.lines.at["second", "s_nom"] = 0.0
    assert [f[0] for f in _uncounted(n)] == ["feed"]
    # One that a solve may still build is no way round yet.
    n.lines.loc["second", ["s_nom_extendable"]] = True
    assert [f[0] for f in _uncounted(n)] == ["feed"]
    n.lines.loc["second", "s_nom_opt"] = 10.0
    assert _uncounted(n) == []
    n.lines.loc["second", "active"] = False
    assert [f[0] for f in _uncounted(n)] == ["feed"]
    # Supply of its own, then a second bus behind the first.
    n = _feed("Line")
    n.add("Generator", "own", bus="crit", carrier="gas", p_nom=10.0)
    assert _uncounted(n) == []
    n.generators.at["own", "p_nom"] = 9.9
    assert [f[0] for f in _uncounted(n)] == ["feed"]
    n = _feed("Line")
    n.add("Bus", "far", carrier="AC")
    n.add("Load", "far", bus="far", p_set=1.0)
    n.add("Transformer", "t", bus0="crit", bus1="far", s_nom=5.0, x=0.1)
    assert _uncounted(n) == [
        ("feed", "lines", ["crit", "far"], True),
        ("t", "transformers", ["far"], False),
    ]
    # A load in no service has no feed to lose.
    n.loads["active"] = [name == "town" for name in n.loads.index]
    assert _uncounted(n) == []


@pytest.mark.parametrize(
    "size, feeds",
    [(1.0, ["feed"]), (9.9, ["feed"]), (10.0, []), (30.0, [])],
)
def test_a_way_round_must_carry_the_load(size, feeds):
    n = _feed("Line")
    n.add("Transformer", "small", bus0="island", bus1="crit", s_nom=size, x=0.1)
    assert [f[0] for f in _uncounted(n)] == feeds
    # Two that carry the load only together: neither can be missed.
    n.lines.at["feed", "s_nom"] = 5.0
    assert [f[0] for f in _uncounted(n)] == [*feeds, "small"]


def test_a_way_round_is_as_wide_as_its_narrowest_part():
    n = _feed("Line")
    n.add("Bus", "yard", carrier="AC")
    n.add("Line", "first", bus0="island", bus1="yard", s_nom=20.0, x=0.1)
    n.add("Line", "last", bus0="yard", bus1="crit", s_nom=11.0, x=0.1)
    assert _uncounted(n) == []
    n.add("Load", "yard", bus="yard", p_set=11.0)
    # 21 MW behind two ways in of 20 MW each.
    assert [f[0] for f in _uncounted(n)] == ["feed", "first"]
    # They never need it at the same time.
    n.loads.loc[["yard", "hospital"], "p_set"] = 0.0
    _series(n, "loads", "yard", "p_set", [11.0, 0.0])
    _series(n, "loads", "hospital", "p_set", [0.0, 10.0])
    assert _uncounted(n) == []
    n.lines.at["last", "s_max_pu"] = 0.95  # 10.45 MW
    assert [f[0] for f in _uncounted(n)] == ["first"]


def test_two_full_feeds_are_not_named_on_a_site_short_of_firm_supply():
    n = _feed("Line")
    n.generators["p_nom"], n.links.at["import_poc", "p_nom"] = 0.0, 0.0
    n.add("StorageUnit", "bat", bus="island", p_nom=50.0, max_hours=2.0)
    # 50 MW for the town's 50 MW and the hospital's 10 MW: as much is served
    # without the feed, and the draws see that shortfall.
    assert _uncounted(n) == []
    n.storage_units["p_nom"] = 60.0
    assert [f[0] for f in _uncounted(n)] == ["feed"]
    n.add("Line", "second", bus0="island", bus1="crit", s_nom=10.0, x=0.1)
    assert _uncounted(n) == []
    n.lines.at["second", "s_nom"] = 9.0
    assert [f[0] for f in _uncounted(n)] == ["feed"]


def _series(n, frame, name, attr, values):
    getattr(n, f"{frame}_t")[attr][name] = np.resize(values, len(n.snapshots)).astype(
        float
    )


@pytest.mark.parametrize(
    "supply",
    [
        ("Generator", dict(p_nom=0.01)),
        ("Generator", dict(p_nom=50.0, active=False)),
        ("Generator", dict(p_nom=0.0, p_nom_extendable=True)),
        ("Generator", dict(p_nom=50.0, p_max_pu=0.0)),
        ("StorageUnit", dict(p_nom=50.0, max_hours=4.0)),
        ("Store", dict(e_nom=500.0)),
        ("Link", dict(bus0="fuel", bus1="crit", p_nom=0.0)),
        ("Link", dict(bus0="fuel", bus1="crit", p_nom=50.0)),
    ],
    ids=["small", "switched off", "not built", "no sun", "battery", "store",
         "fuel link of 0 MW", "fuel link without fuel"],
)  # fmt: skip
def test_supply_that_can_not_carry_the_load_leaves_the_feed_named(supply):
    kind, data = supply
    n = _feed("Line")
    n.add("Bus", "fuel", carrier="H2")
    n.add(kind, "own", **({} if kind == "Link" else {"bus": "crit"}), **data)
    assert [f[0] for f in _uncounted(n)] == ["feed"]


def test_a_solar_panel_does_not_replace_a_feed_at_night():
    n = _feed("Line")
    n.add("Generator", "pv", bus="crit", p_nom=500.0)
    assert _uncounted(n) == []
    _series(n, "generators", "pv", "p_max_pu", [0.0, 0.9])
    assert [f[0] for f in _uncounted(n)] == ["feed"]


@pytest.mark.parametrize(
    "case", ["closed", "closed at times", "built later", "one way"]
)
def test_a_way_round_that_is_not_always_there(case):
    n = _feed("Line")
    if case == "built later":
        _staged(n)
    n.add("Link", "round", bus0="island", bus1="crit", p_nom=20.0, carrier="AC")
    assert _uncounted(n) == []
    if case == "closed":
        n.links.at["round", "p_max_pu"] = 0.0
    elif case == "closed at times":
        _series(n, "links", "round", "p_max_pu", [1.0, 0.0])
    elif case == "built later":
        n.links.at["round", "build_year"] = int(n.investment_periods[-1])
    else:
        n.links.loc["round", ["bus0", "bus1"]] = ["crit", "island"]
    assert [f[0] for f in _uncounted(n)] == ["feed"]


@pytest.mark.parametrize("data", [dict(mttr_hours=float("nan")), dict(outage_rate_basis="EFOR")])  # fmt: skip
def test_a_rate_that_can_not_be_used_is_still_outage_data(data):
    n = _feed("Line")
    for key, value in data.items():
        n.lines.at["feed", key] = value
    assert _uncounted(n) == [("feed", "lines", ["crit"], True)]


def test_a_feed_that_brings_power_from_a_far_unit():
    """The site can't cover its peak without the unit at the end of the line."""
    n = _feed("Line")
    n.loads.at["hospital", "p_set"] = 0.0
    n.add("Generator", "far", bus="crit", p_nom=20.0)
    assert _uncounted(n) == []  # 1,000 MW on the site for 50 MW
    n.generators.loc[["gen_a", "gen_b"], "p_nom"] = 5.0
    n.links.at["import_poc", "p_nom"] = 0.0
    assert _uncounted(n) == [("feed", "lines", ["island"], True)]
    n.generators.loc["gen_a", "p_nom"] = 45.0
    assert _uncounted(n) == []


@pytest.mark.parametrize("loop", ["coupling_loop", "margin_loop"])
def test_no_search_while_a_feed_that_nothing_replaces_is_left_out(client, install_network, loop):  # fmt: skip
    n = install_network(_feed("Line"))
    _set_goal(voll=1000.0)
    r = client.post(f"/api/results/{loop}", json={"target_lole_h": 9.0, "draws": 200})
    assert (r.status_code, r.json()["detail"]) == (422, {
        "error_kind": "feeder_not_counted",
        "message": "The loop did not start: the outages of “feed” are not counted, although a "
        "load can't be fully supplied without it, so no plan can be shown to reach the goal. "
        "Add a second supply path to the load.",
    })  # fmt: skip
    assert n.lines.at["feed", "s_nom"] == 20.0


def test_a_loop_may_start_where_it_can_build_a_way_round():
    reach = site_shortfall.out_of_reach
    n = _feed("Line")
    assert reach(_read(n), 9.0)
    n.add("Line", "second", bus0="island", bus1="crit", s_nom=0.0, x=0.1, s_nom_extendable=True)  # fmt: skip
    assert reach(_read(n), 9.0) is None
    # Behind the feeder of a load that must stay on, a unit it may build.
    for kind in ("Generator", "StorageUnit"):
        n = _hub()
        assert reach(_read(n), 1.0)["error_kind"] == "goal_out_of_reach"
        n.add(kind, "own", bus="crit", p_nom=0.0, p_nom_extendable=True, p_nom_opt=5.0)
        if kind == "Generator":  # the draws have nothing to run on without its data
            assert reach(_read(n), 1.0)["error_kind"] == "feeder_not_counted"
            for key, value in dict(outage_rate_value=0.05, outage_rate_basis="FOR", mttr_hours=8.0).items():  # fmt: skip
                n.generators.at["own", key] = value
        assert reach(_read(n), 1.0) is None


def test_a_met_loop_names_the_feed_without_outage_data():
    site = _read(_feed("Line", rate=None))
    note = site_shortfall.beside(site, "met")["not_counted"]
    assert "“feed”, which has no outage data" in note
    assert site_shortfall.beside(site, "unreachable") == {}
    assert site_shortfall.beside(_read(_feed("Line")), "met") == {}


def test_a_link_feeds_only_the_way_it_can_carry():
    n = _feed("Link")
    n.links.loc["feed", ["bus0", "bus1"]] = ["crit", "island"]
    # The load has no supply at all, feed or not.
    assert _uncounted(n) == [("crit", "buses", ["crit"], True)]
    n.links["p_min_pu"] = -1.0
    assert _uncounted(n) == [("feed", "links", ["crit"], True)]
    # A unit that makes power from a fuel is supply, not a feed.
    n = _feed("Link")
    n.add("Bus", "gas", carrier="gas")
    n.add("Generator", "well", bus="gas", p_nom=9.0)
    n.add(
        "Link",
        "chp",
        bus0="gas",
        bus1="crit",
        p_nom=20.0,
        efficiency=0.5,
        carrier="gas",
    )
    assert _uncounted(n) == []
    n.links.at["chp", "efficiency"] = 0.49  # 9.8 MW for 10 MW
    assert [f[0] for f in _uncounted(n)] == ["feed"]


def _too_small(n):
    return [(f["name"], f["component"], f["has_rate"])
            for f in loop_scope(n).uncounted_feeds if f.get("too_small")]  # fmt: skip


@pytest.mark.parametrize("critical", [False, True])
def test_a_feeder_smaller_than_its_load_is_a_certain_shortfall(client, install_network, critical):  # fmt: skip
    """10 MW behind 8 MW without storage: 2 MW short in every hour, no outage needed."""
    n = _feed("Link", rate=0.0, critical=critical)
    n.links.at["feed", "p_nom"] = 8.0
    assert _too_small(n) == [("feed", "links", True)]
    text = (
        "“feed” is too small for the load behind it even with everything in service, and "
        "this shortfall is not counted."
    )
    study = _run(n, _pack()).sections["certification"].payload
    assert study["verdict"] == "inconclusive"
    assert study["feeder_bound"]["uncounted_text"] == text
    goal = _tab(client, install_network, n)["goal"]
    assert goal["verdict"] == "not_confident"
    assert goal["held"] == {"reason": "feeder", "names": ["feed"], "text": text}


def test_a_battery_behind_a_small_feeder_may_cover_the_rest(client, install_network):
    n = _feed("Link", rate=0.0)
    n.links.at["feed", "p_nom"] = 8.0
    n.add("StorageUnit", "ups", bus="crit", carrier="battery", p_nom=2.0, max_hours=8.0)
    assert _too_small(n) == [("feed", "links", False)]
    goal = _tab(client, install_network, n)["goal"]
    note = (
        "Not counted: “feed” carries less than the highest load behind it, so storage "
        "there has to cover the rest."
    )
    assert (goal["verdict"], goal["not_counted"]) == ("pass", note)
    # At full power it still leaves 0.1 MW short.
    n.storage_units.at["ups", "p_nom"] = 1.9
    assert _too_small(n) == [("feed", "links", True)]


def test_what_counts_as_too_small():
    n = _feed("Line", rate=0.0)
    n.lines.at["feed", "s_nom"] = 8.0
    assert _too_small(n) == [("feed", "lines", True)]
    # A solar panel helps only in its hours.
    n.add("Generator", "pv", bus="crit", carrier="solar", p_nom=5.0)
    _series(n, "generators", "pv", "p_max_pu", [1.0, 0.0])
    assert _too_small(n) == [("feed", "lines", True)]
    _series(n, "generators", "pv", "p_max_pu", [1.0, 0.4])
    assert _too_small(n) == []
    # With an outage rate it can't be done without either, but is named once.
    n = _feed("Line")
    n.lines.at["feed", "s_nom"] = 8.0
    assert _uncounted(n) == [("feed", "lines", ["crit"], True)]
    # One that a solve may widen does not keep a loop from starting.
    refused = site_shortfall.out_of_reach(_read(n), 1.0)
    assert refused["message"].startswith("The loop did not start: “feed” is too small")
    n.lines.loc["feed", ["s_nom_extendable", "outage_rate_value"]] = [True, 0.0]
    assert site_shortfall.out_of_reach(_read(n), 1.0) is None
    # No way at all from the plant to the load.
    n = _feed("Line", rate=0.0)
    n.remove("Line", "feed")
    n.add("Link", "back", bus0="crit", bus1="island", p_nom=20.0)
    assert _too_small(n) == [("crit", "buses", True)]
    assert words.withheld_text(loop_scope(n).uncounted_feeds) == (
        "Not all of the plant's supply can reach “crit”, and this shortfall is not counted."
    )


def test_a_large_site_is_read_in_some_of_its_hours(monkeypatch):
    """Past ``_CUT_BUSES`` buses the same feeds come out of flows."""

    def feeds():
        n = _feed("Line")
        n.lines.at["feed", "s_nom"] = 8.0
        n.add("Bus", "far", carrier="AC")
        n.add("Load", "far", bus="far", p_set=1.0)
        n.add("Transformer", "t", bus0="island", bus1="far", s_nom=5.0, x=0.1)
        return _uncounted(n)

    small = feeds()
    assert [f[0] for f in small] == ["feed", "t"]
    monkeypatch.setattr(single_feeds, "_CUT_BUSES", 1)
    assert feeds() == small


# ── The loops ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("loop", ["coupling_loop", "margin_loop"])
def test_no_search_for_a_goal_the_feeder_keeps_out_of_reach(client, install_network, loop):  # fmt: skip
    n = install_network(_hub())
    _set_goal(voll=1000.0)
    sizes = n.generators.p_nom.to_dict()
    r = client.post(f"/api/results/{loop}", json={"target_lole_h": 1.0, "draws": 2000})
    assert r.status_code == 422
    # 1 h over the week's 8,760 weighted hours is 1 h/yr.
    detail = r.json()["detail"]
    assert detail["error_kind"] == "goal_out_of_reach"
    assert detail["message"] == (
        "The loop did not start: outages of “crit_feeder” (87.6 h/yr) cut off loads "
        "that must stay on, so no plant size on the grid's side can reach the goal of "
        "1 h/yr. Add a second supply path or supply on the load's own side, use "
        "equipment with fewer outages, or allow more hours in the goal."
    )
    assert client.get(f"/api/results/{loop}").status_code == 204
    assert n.generators.p_nom.to_dict() == sizes


def _read(n):
    return site_shortfall.loop_site(n, None)


def test_a_connection_without_a_size_yet_still_belongs_to_its_grid():
    """The loops keep it as a unit of 0 MW, on the grid it will draw from."""
    n = _site(DIESELS, link=(12.0, 1.0, 0.02), supply=GRID, grid_load=35.0)
    n.generators["mttr_hours"] = 4.0
    n.links["mttr_hours"] = 4.0
    name = n.links.index[0]
    sized = _read(n)
    n.links.loc[name, ["p_nom", "p_nom_opt", "p_nom_extendable"]] = 0.0, 0.0, True
    bare = _read(n)
    assert [u.name for u in bare.inputs.units] == [u.name for u in sized.inputs.units]
    (area,), (want,) = bare.zonal.areas, sized.zonal.areas
    assert (area.import_idx, area.grid.units) == (want.import_idx, want.grid.units)
    lole = [site_shortfall.sample(s, draws=200, seed=0)["lole_hours"] for s in (bare, sized)]  # fmt: skip
    assert lole[0] > lole[1]


def _with_ups(role="load_side"):
    """A battery the loop may size behind the feeder. One that only smooths the
    load is credited nothing in the draws."""
    n = _hub()
    n.add("StorageUnit", "ups", bus="crit", carrier="battery", p_nom=0.0, max_hours=0.5,
          p_nom_extendable=True, p_nom_opt=5.0, capital_cost=10.0, eh_bess_role=role)  # fmt: skip
    return n


@pytest.mark.parametrize("loop", ["coupling_loop", "margin_loop"])
def test_misses_prove_nothing_with_supply_behind_the_feeder_not_counted(client, install_network, monkeypatch, loop):  # fmt: skip
    from services.adequacy import coupling

    n = _with_ups()
    n.add("StorageUnit", "bess", bus="crit", carrier="battery", p_nom=0.0, max_hours=4.0,
          p_nom_extendable=True, capital_cost=10.0, eh_bess_role="generation_side")  # fmt: skip
    install_network(n)
    _set_goal(voll=1000.0)
    ended = {"status": "unreachable", "iterations": [], "solves_used": 2}
    monkeypatch.setattr(coupling, "run_coupling_loop", lambda *a, **k: ended)
    body = {"target_lole_h": 1.0, "draws": 200, "max_solves": 4, "seed": 1}
    r = client.post(f"/api/results/{loop}", json=body)
    assert r.status_code == 200, r.text
    deadline = time.monotonic() + 60.0
    while (out := client.get(f"/api/results/{loop}").json())["status"] == "running":
        assert time.monotonic() < deadline
        time.sleep(0.02)
    assert (out["status"], out["confident"]) == ("not_confident", False)
    assert out["held"]["reason"] == "supply_not_counted"
    assert out["held"]["names"] == ["crit_feeder"]
    assert out["verdict"].startswith(
        "Not decided: this check can't show that the goal is reached, because it does "
        "not count “ups” behind “crit_feeder”. Add a second supply path to the load. "
        "The study ran on a copy"
    )


@pytest.mark.parametrize(
    "stored, ends, status, reason",
    [
        (None, "met", "met", None),
        ("groups", "met", "not_confident", "common_cause"),
        ("windows", "met", "not_confident", "maintenance"),
        # A group can lower the hours, a maintenance window can't.
        ("groups", "unreachable", "not_confident", "common_cause"),
        ("windows", "unreachable", "unreachable", None),
    ],
)
@pytest.mark.parametrize("loop", ["coupling_loop", "margin_loop"])
def test_what_a_loop_says_without_the_projects_groups_and_windows(
    client, install_network, session_ctx, tmp_path, monkeypatch, loop, stored, ends, status, reason
):  # fmt: skip
    from services.adequacy import coupling

    install_network(
        _site([(30.0, 0.0001)] * 3, link=(5.0, 1.0, None), supply=[(9.0, 0.0)])
    )
    ctx = session_ctx(client)
    ctx.storage_dir = str(tmp_path)
    if stored == "groups":
        _save(tmp_path, [_g(members=["engine_0", "engine_1"])])
    if stored == "windows":
        _save_windows(tmp_path, [_w("engine_0", 0, 5)])
    if ends == "unreachable":
        ended = {"status": ends, "iterations": [], "solves_used": 2}
        monkeypatch.setattr(coupling, "run_coupling_loop", lambda *a, **k: ended)
    state = ctx.solver_state
    state["solver_config"] = dataclasses.replace(state["solver_config"], voll=1000.0)
    body = {"target_lole_h": 50.0, "draws": 200, "max_solves": 2, "seed": 1}
    r = client.post(f"/api/results/{loop}", json=body)
    assert r.status_code == 200, r.text
    deadline = time.monotonic() + 60.0
    while (out := client.get(f"/api/results/{loop}").json())["status"] == "running":
        assert time.monotonic() < deadline
        time.sleep(0.02)
    assert out["status"] == status
    if reason is None:
        assert "held" not in out
        return
    assert out["held"]["reason"] == reason
    named = {"groups": "common-cause groups", "windows": "maintenance windows"}[stored]
    assert (
        f"project has {named}, and this search does not count them." in out["verdict"]
    )
    assert ("lower the expected shortfall" in out["verdict"]) == (ends == "unreachable")


def test_no_search_when_nothing_it_may_build_behind_the_feeder_is_counted():
    refused = site_shortfall.out_of_reach(_read(_with_ups()), 1.0)
    assert refused == {
        "error_kind": "feeder_not_counted",
        "message": "The loop did not start: this check can't show that the goal is "
        "reached, because it does not count “ups” behind “crit_feeder”. Add a second "
        "supply path to the load.",
    }
    assert site_shortfall.out_of_reach(_read(_with_ups()), 90.0) is None


def test_when_a_loops_misses_prove_nothing():
    def shown(site, status, goal, record=None):
        held = site_shortfall.not_shown(site, record or {}, status, goal)
        assert held is None or held["found_no_plan"]
        return held and held["reason"]

    site = _read(_with_ups())
    assert shown(site, "unreachable", 1.0) == "supply_not_counted"
    # The feeder leaves room for the goal: then the misses are the plants'.
    assert shown(site, "unreachable", 90.0) is None
    for status in ("met", "not_confident", "budget_exhausted", "failed"):
        assert shown(site, status, 1.0, {"common_cause_note": "1 group"}) is None
    assert shown(_read(_hub()), "unreachable", 1.0) is None
    # Counted, but no plan of the search has more of it for the feeder.
    counted = _read(_with_ups("generation_side"))
    assert shown(counted, "unreachable", 1.0) == "supply_not_sized"
    assert shown(counted, "unreachable", 90.0) is None
    text = words.supply_not_counted_text([(["f", "g"], ["a"]), (["h"], ["b"])])
    assert "count “a” behind “f” and “g” and “b” behind “h”. Add" in text
    text = words.supply_not_counted_text([(["f"], ["a"])] * 7)
    assert text.count("“a”") == 5 and "and supply behind 2 more. Add" in text
    assert words.supply_not_sized_text([(["f"], ["bess"])]) == (
        "This search can't reach the goal, because it never makes “bess” behind “f” "
        "larger for the outages of the feeder. Enter a larger size by hand, add supply on "
        "the load's own side or a second supply path, or use equipment with fewer outages."
    )


def test_what_a_loop_may_build_behind_a_feeder():
    n = _hub()
    build = lambda: single_feeds.supply_to_build(n, ["crit"])  # noqa: E731
    assert build() == {}
    n.add("Bus", "cells", carrier="battery")
    n.add("Store", "store", bus="cells", e_nom=10.0)
    n.add("Link", "discharge", bus0="cells", bus1="crit", p_nom=5.0, carrier="battery")
    assert build() == {}
    n.stores["e_nom_extendable"] = True
    assert build() == {"crit": ["store"]}
    n.links.at["discharge", "p_nom_extendable"] = True
    assert build() == {"crit": ["discharge", "store"]}
    n.add("Generator", "pv", bus="crit", carrier="solar", p_nom_extendable=True)
    assert build() == {"crit": ["pv", "discharge", "store"]}


def test_which_goals_a_feeder_keeps_out_of_reach():
    site = _read(_hub())
    reach = site_shortfall.out_of_reach
    assert reach(site, 87.5) and not reach(site, 87.6 * (1 + 1e-9))
    assert reach(site, None) is None
    assert reach(_read(_feed("Line", rate=None)), 0.1) is None
    chained = _hub()
    chained.add("Bus", "mid", carrier="AC")
    chained.links.at["crit_feeder", "bus1"] = "mid"
    chained.add("Link", "f2", bus0="mid", bus1="crit", p_nom=20.0, carrier="AC",
                outage_rate_value=1e-6, outage_rate_basis="FOR", mttr_hours=8.0)  # fmt: skip
    # The first of the chain is in no figure; without its rate the last one bars it.
    assert "“crit_feeder” are not counted" in reach(_read(chained), 1e6)["message"]
    chained.links.at["crit_feeder", "outage_rate_value"] = 0.0
    assert "“f2” (hours not known here)" in reach(_read(chained), 1e6)["message"]


def test_what_a_loops_verdict_adds():
    note, site = site_shortfall.loop_note, _read(_hub())
    missed = (
        " Outages of “crit_feeder” (87.6 h/yr) cut off loads that must stay on. Only "
        "supply on the load's own side, a second supply path or equipment with fewer outages helps "
        "against them."
    )
    assert (
        note(site, "unreachable", 1.0) == note(site, "budget_exhausted", 1.0) == missed
    )
    assert note(site, "unreachable", 90.0) == note(site, "aborted", 1.0) == ""
    assert note(site, "met", 1.0) == ""
    bare = _read(_feed("Line", rate=None))
    assert note(bare, "met", 1.0).startswith(" Not counted: a load can't be")
    assert note(bare, "unreachable", 1.0) == ""


def test_the_fingerprint_reads_all_that_is_drawn():
    def print_of(n):
        return site_shortfall.fingerprint(_read(n))

    link = dict(link=(12.0, 1.0, 0.02), grid_load=5.0)
    base = print_of(_site(DIESELS, supply=GRID, **link))
    assert base == print_of(_site(DIESELS, supply=GRID, **link))
    for other in (
        _site(DIESELS, supply=[(30.0, 0.04), (25.0, 0.2)], **link),
        _site(DIESELS, supply=[(31.0, 0.04), (25.0, 0.1)], **link),
        _site(DIESELS[:2], supply=GRID, **link),
        _site(DIESELS, supply=GRID, **{**link, "grid_load": 6.0}),
    ):
        assert print_of(other) != base
    assert print_of(_hub()) != print_of(_hub(rate=0.02))
    shifted = _hub()
    shifted.loads["p_set"] = [51.0, 9.0]  # the same total, split otherwise
    assert print_of(shifted) != print_of(_hub())


# ── The verdict and its words ─────────────────────────────────────────────


def test_only_a_pass_is_held():
    held = {"reason": "feeder", "names": ["f"], "text": "Why."}
    goal = {"verdict": "pass", "confident": True, "event_h": 0.1,
            "settle_draws": None, "settle_reason": None}  # fmt: skip
    out = lv.hold(goal, held)
    assert (out["verdict"], out["confident"], out["held"]) == (
        "not_confident",
        False,
        held,
    )
    assert lv.hold(goal, None) is goal and lv.hold(None, held) is None
    for verdict in ("miss", "not_confident"):
        other = {**goal, "verdict": verdict}
        assert lv.hold(other, held) is other
    text = lv.not_confident_copy({"goal": out, "lole_hours": 0.5, "lole_ci": [0, 1]}, 1.0, "ε = 2‱")  # fmt: skip
    assert text == (
        "Not decided: at ε = 2‱ the plan estimates 0.5 h, within the goal of 1 h, "
        "but why. The study ran on a copy, so "
        "your network is unchanged and does not hold that plan."
    )


def test_a_bounded_feeder_holds_a_pass_by_the_studys_rule():
    """A load-side unit that is not credited: the feeder's hours are a bound."""
    site = _read(_hub())
    (pocket,) = site.pockets
    site = dataclasses.replace(site, pockets=[dataclasses.replace(pocket, bound=True)])
    metrics = {"lole_hours": 0.0, "lole_ci": [0.0, 1.0]}
    held = site_shortfall.withheld(site, metrics, 88.0)
    assert held["names"] == ["crit_feeder"]
    assert held["text"] == (
        "Outages of “crit_feeder” (at most 87.6 h/yr) could put it above the goal, "
        "because it feeds loads that must stay on."
    )
    assert site_shortfall.withheld(site, metrics, 89.0) is None
    assert site_shortfall.withheld(site, metrics, None) is None
    assert cf.bounded_verdict("pass", None, hi=1.0, pockets=site.pockets, rows=[],
                              weights=site.inputs.weights, target_h=88.0,
                              years=site.years)[0] == "inconclusive"  # fmt: skip


def test_several_feeds_in_one_sentence():
    feeds = [{"name": x, "has_rate": x != "c"} for x in "abcd"]
    assert words.withheld_text(feeds[:2]) == (
        "The outages of “a” and “b” are not counted, although a load can't be fully supplied without them."
    )
    assert words.no_rate_text(feeds[:2]) is None
    two = [{**f, "has_rate": False} for f in feeds[2:]]
    assert words.no_rate_text(two) == (
        "Not counted: a load can't be fully supplied without “c” and “d”, which have no outage data. Enter their outage data and run again."
    )


@pytest.mark.parametrize(
    "size, active, named",
    [(10.0, True, []), (5.0, True, ["a", "b"]), (10.0, False, ["a"])],
)
def test_side_by_side_feeders_of_a_load_that_must_stay_on(size, active, named):
    """The study multiplies their outage rates, as if each alone were enough."""
    n = _hub(1e-6)
    n.remove("Link", "crit_feeder")
    n.add("Link", ["a", "b"], bus0="island", bus1="crit", p_nom=size, carrier="AC",
          outage_rate_value=1e-6, outage_rate_basis="FOR", mttr_hours=8.0)  # fmt: skip
    n.links.at["b", "active"] = active
    assert [f[0] for f in _uncounted(n)] == named
    cert = _run(n, _pack()).sections["certification"].payload
    assert cert["verdict"] == ("inconclusive" if named else "pass")
    text = cert["feeder_bound"]["uncounted_text"] if named else ""
    assert all(f"“{name}”" in text for name in named)
