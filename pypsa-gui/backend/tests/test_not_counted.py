# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-13, first part: nothing calls a goal met while something that can fail is in
no figure. The tab's Monte Carlo run and both sizing loops name what they leave out."""

from __future__ import annotations

import dataclasses
import time

import numpy as np
import pytest

from services.adequacy import lole_verdict as lv
from services.adequacy import not_counted, single_feeds
from services.adequacy import scope_statements as words
from services.adequacy.engine_revision import ENGINE_KEY, ENGINE_REVISION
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

FEEDER = (
    "This {} doesn't count these outages yet: the feeder “crit_feeder”, which feeds "
    "loads that must stay on. The energy hub study takes them into account."
)


def _tab(client, install_network, n, goal=3.0, draws=200, **body):
    if n is not None:
        install_network(n)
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


# ── What the run and the loops leave out ──────────────────────────────────


def test_which_outages_are_left_out():
    left = not_counted.left_out
    assert left(_hub(), None, who="run").held == {
        "names": ["crit_feeder"], "text": FEEDER.format("run"),
    }  # fmt: skip
    # Never out, or without a load behind it.
    assert left(_hub(rate=0.0), None, who="run") == not_counted.LeftOut()
    idle = _hub()
    idle.loads.at["hospital", "p_set"] = 0.0
    assert left(idle, None, who="run").held is None
    # The grid's own units, where they can fail.
    tie = dict(link=(12.0, 1.0, 0.02), grid_load=5.0)
    held = left(_site(DIESELS, supply=[(30.0, 0.04), (25.0, 0.1)], **tie), None, who="loop").held  # fmt: skip
    assert held["names"] == ["grid_0", "grid_1"]
    assert held["text"] == (
        "This loop doesn't count these outages yet: “grid_0” and “grid_1” on the grid's "
        "side. The energy hub study takes them into account."
    )
    for data in (None, 0.0):
        site = _site(DIESELS, supply=[(500.0, data)], **tie)
        assert left(site, None, who="loop").held is None


def test_the_sentence_with_the_grid_a_feeder_and_a_cable():
    n = _hub()
    n.links.loc["import_poc", ["p_max_pu", "outage_rate_value"]] = [1.0, 0.0]
    n.links.loc["import_poc", "outage_rate_basis"] = "FOR"
    n.links.loc["import_poc", "mttr_hours"] = 8.0
    grid = n.links.at["import_poc", "bus0"]
    n.add("Generator", "far", bus=grid, carrier="gas", p_nom=99.0,
          outage_rate_value=0.1, outage_rate_basis="FOR", mttr_hours=8.0)  # fmt: skip
    n.add("Bus", "shed", carrier="AC")
    n.add("Load", "shed", bus="shed", p_set=1.0)
    n.add("Line", "cable", bus0="island", bus1="shed", s_nom=9.0, x=0.1,
          outage_rate_value=0.1, outage_rate_basis="FOR", mttr_hours=8.0)  # fmt: skip
    held = not_counted.left_out(n, None, who="run").held
    assert set(held["names"]) >= {"far", "crit_feeder", "cable"}
    assert "on the grid's side, and the feeder “crit_feeder”, which feeds" in held["text"]
    assert held["text"].endswith(
        "The outages of “cable” are not counted, although a load can't be fully "
        "supplied without it."
    )


def _imported(rate=1e-6, mttr=8.0, own=1.0):
    n = _hub()
    n.remove("Link", "crit_feeder")
    n.loads.at["hospital", "bus"] = "island"
    n.links.loc["import_poc", ["p_max_pu", "outage_rate_value"]] = [1.0, rate]
    n.links.loc["import_poc", "outage_rate_basis"] = "FOR"
    n.links.loc["import_poc", "mttr_hours"] = mttr
    n.generators.loc[n.generators.bus == "island", "p_nom"] = own
    return n


def test_a_grid_link_that_the_figures_take_as_never_failing():
    left = lambda n: not_counted.left_out(n, None, who="run")  # noqa: E731
    assert left(_imported()) == not_counted.LeftOut()
    # A rate without a repair time can't be drawn, and is outage data all the same.
    assert left(_imported(mttr=float("nan"))).held["names"] == ["import_poc"]
    assert "“import_poc”, which has no outage data" in left(_imported(rate=float("nan"))).note  # fmt: skip
    # The site does without it.
    assert left(_imported(mttr=float("nan"), own=500.0)) == not_counted.LeftOut()


def test_a_grid_link_that_is_not_the_sites_only_way_in():
    n = _imported(rate=0.05)
    n.links.at["import_poc", "p_nom"] = 80.0
    n.add("Generator", "far", bus="grid", carrier="gas", p_nom=500.0)
    n.add("Line", "beside", bus0="grid", bus1="island", s_nom=1.0, x=0.1)  # fmt: skip
    assert loop_scope(n).mode == "whole_network"
    held = not_counted.left_out(n, None, who="run").held
    assert held["names"] == ["import_poc"]


def test_the_grid_and_its_link_failing_together():
    n = _imported()
    n.links.loc["import_poc", ["common_mode_rate", "common_mode_mttr_hours"]] = [0.05, 8.0]  # fmt: skip
    held = not_counted.left_out(n, None, who="run").held
    assert held["text"] == (
        "This run doesn't count these outages yet: the grid and “import_poc” failing "
        "together. The energy hub study takes them into account."
    )
    n.links.loc["import_poc", "common_mode_rate"] = 0.0
    assert not_counted.left_out(n, None, who="run").held is None


def test_a_shared_failure_that_the_study_leaves_out_too_is_not_promised(monkeypatch):
    from services.adequacy import link_supply

    real = link_supply.loop_scope

    def scoped(n, **kw):
        scope = real(n, **kw)
        for event in scope.common_mode:
            event["applied"] = False
        return scope

    n = _imported()
    n.links.loc["import_poc", ["common_mode_rate", "common_mode_mttr_hours"]] = [0.05, 8.0]  # fmt: skip
    monkeypatch.setattr(link_supply, "loop_scope", scoped)
    assert not_counted.left_out(n, None, who="run").held is None


def test_the_load_is_read_with_the_projects_growth():
    from services.solver_service import SolverConfig

    n = _staged(_feed("Line"))
    n.loads_t.p_set["hospital"] = 10.0
    n.add("Generator", "backup", bus="crit", carrier="gas", p_nom=12.0)
    assert not_counted.left_out(n, None, who="run").held is None
    grown = SolverConfig(multi_investment_periods=True, load_scalers={str(n.investment_periods[-1]): 2.0})
    assert not_counted.left_out(n, grown, who="run").held["names"] == ["feed"]


def test_the_run_holds_its_pass_and_the_study_decides(client, install_network):
    n = _hub(rate=1e-9)
    res = _tab(client, install_network, n)
    assert res["goal"]["verdict"] == "not_confident"
    assert res["goal"]["held"]["text"] == FEEDER.format("run")
    assert _run(n, _pack()).sections["certification"].payload["verdict"] == "pass"


def _loop(client, loop, goal=50.0):
    body = {"target_lole_h": goal, "draws": 200, "max_solves": 2, "seed": 1}
    r = client.post(f"/api/results/{loop}", json=body)
    assert r.status_code == 200, r.text
    deadline = time.monotonic() + 60.0
    while (out := client.get(f"/api/results/{loop}").json())["status"] == "running":
        assert time.monotonic() < deadline
        time.sleep(0.02)
    return out


def _with_voll(ctx):
    cfg = ctx.solver_state["solver_config"]
    ctx.solver_state["solver_config"] = dataclasses.replace(cfg, voll=1000.0)


@pytest.mark.parametrize("loop", ["coupling_loop", "margin_loop"])
@pytest.mark.parametrize("left", [None, "note", "grid", "groups", "windows"])
def test_what_a_loop_says_of_what_it_leaves_out(
    client, install_network, session_ctx, tmp_path, loop, left
):
    supply = [(9.0, 0.01 if left == "grid" else 0.0)]
    n = _site([(30.0, 0.0001)] * 3, link=(5.0, 1.0, None), supply=supply)
    if left == "note":
        n.add("Bus", "shed", carrier="AC")
        n.add("Load", "shed", bus="shed", p_set=1.0)
        n.add("Line", "cable", bus0=n.generators.at["engine_0", "bus"], bus1="shed", s_nom=9.0, x=0.1)  # fmt: skip
    install_network(n)
    ctx = session_ctx(client)
    ctx.storage_dir = str(tmp_path)
    if left == "groups":
        _save(tmp_path, [_g(members=["engine_0", "engine_1"])])
    if left == "windows":
        _save_windows(tmp_path, [_w("engine_0", 0, 5)])
    _with_voll(ctx)
    out = _loop(client, loop)
    assert out[ENGINE_KEY] == ENGINE_REVISION
    if left in (None, "note"):
        assert out["status"] == "met" and "held" not in out
        assert ("not_counted" in out) is (left == "note")
        if left:
            assert "“cable”, which has no outage data" in out["not_counted"]
            assert out["verdict"].endswith(out["not_counted"])
        return
    assert out["status"] == "not_confident"
    text = {
        "grid": "this loop doesn't count these outages yet: “grid_0” on the grid's side",
        "groups": "this project has common-cause groups, and this loop does not count them",
        "windows": "this project has maintenance windows, and this loop does not count them",
    }[left]
    assert text in out["verdict"] and "within the goal of 50 h" in out["verdict"]


@pytest.mark.parametrize("loop", ["coupling_loop", "margin_loop"])
def test_a_site_with_nothing_left_out_gets_the_same_result(
    client, install_network, session_ctx, monkeypatch, loop
):
    """GK A2: the hold leaves every other field of the record as it was."""
    from services.adequacy import coupling_loop_runner, margin_loop_runner

    install_network(
        _site([(30.0, 0.05)] * 3, link=(5.0, 1.0, None), supply=[(9.0, 0.0)])
    )
    _with_voll(session_ctx(client))
    timed = {"started_at", "finished_at", "study_id", "id"}
    records = [_loop(client, loop)]
    for runner in (coupling_loop_runner, margin_loop_runner):
        monkeypatch.setattr(runner, "loop_left_out", lambda *a: not_counted.LeftOut())
    records.append(_loop(client, loop))
    with_, without = [{k: v for k, v in r.items() if k not in timed} for r in records]
    assert with_["status"] != "failed" and "held" not in with_
    assert with_ == without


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
    assert goal["held"] == {"names": ["feed"], "text": text}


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
        ("Generator", dict(p_nom=float("inf"))),
        ("StorageUnit", dict(p_nom=50.0, max_hours=4.0)),
        ("Store", dict(e_nom=500.0)),
        ("Link", dict(bus0="fuel", bus1="crit", p_nom=0.0)),
        ("Link", dict(bus0="fuel", bus1="crit", p_nom=50.0)),
    ],
    ids=["small", "switched off", "not built", "no sun", "no size", "battery", "store",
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


@pytest.mark.parametrize("fuel", ["well", "tank", "dry well", "none"])
def test_a_feed_that_brings_power_from_a_far_fuel_unit(fuel):
    n = _feed("Line")
    n.loads.at["hospital", "p_set"] = 0.0
    n.generators.loc[["gen_a", "gen_b"], "p_nom"] = 5.0
    n.links.at["import_poc", "p_nom"] = 0.0
    n.add("Bus", "gas", carrier="gas")
    n.add("Link", "chp", bus0="gas", bus1="crit", p_nom=100.0, efficiency=0.5, carrier="gas")  # fmt: skip
    if fuel == "well":
        n.add("Generator", "well", bus="gas", p_nom=200.0)
    elif fuel == "dry well":
        n.add("Generator", "well", bus="gas", p_nom=200.0, p_max_pu=0.0)
    elif fuel == "tank":
        n.add("Store", "tank", bus="gas", e_nom=1e6)
    named = {f[0] for f in _uncounted(n)}
    assert ("feed" in named) is (fuel in ("well", "tank"))


def _with_chp(n, source="gas"):
    n.add("Bus", ["gas", "field"], carrier="gas")
    n.add("Link", "chp", bus0="gas", bus1="crit", p_nom=20.0, efficiency=0.5, carrier="gas")  # fmt: skip
    if source == "tank":
        n.add("Store", "tank", bus="gas", e_nom=1e6)
    else:
        n.add("Generator", "well", bus=source, p_nom=200.0)


@pytest.mark.parametrize("pipe, named", [([1.0, 1.0], []), ([1.0, 0.0], ["feed"])])
def test_a_fuel_unit_stands_in_only_while_its_pipe_is_open(pipe, named):
    n = _feed("Line")
    _with_chp(n, "field")
    n.add("Link", "pipe", bus0="field", bus1="gas", p_nom=200.0, carrier="gas")
    _series(n, "links", "pipe", "p_max_pu", pipe)
    assert [f[0] for f in _uncounted(n)] == named


def test_an_electrolyser_changes_nothing():
    n = _feed("Line")
    n.add("Bus", "h2", carrier="H2")
    n.add("Link", "electrolyser", bus0="island", bus1="h2", p_nom=20.0, efficiency=0.7, carrier="H2")  # fmt: skip
    assert _uncounted(n) == [("feed", "lines", ["crit"], True)]


def test_a_fuel_unit_helps_a_small_feed_for_sure_only_with_a_well():
    n = _feed("Line")
    n.lines.at["feed", "s_nom"] = 5.0
    _with_chp(n)
    assert _too_small(n) == []
    n = _feed("Line")
    n.lines.at["feed", "s_nom"] = 5.0
    _with_chp(n, "tank")
    assert _too_small(n) == [("feed", "lines", False)]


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
    assert goal["held"] == {"names": ["feed"], "text": text}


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
    # No way at all from the plant to the load.
    n = _feed("Line", rate=0.0)
    n.remove("Line", "feed")
    n.add("Link", "back", bus0="crit", bus1="island", p_nom=20.0)
    assert _too_small(n) == [("crit", "buses", True)]
    assert words.withheld_text(loop_scope(n).uncounted_feeds) == (
        "Not all of the plant's supply can reach “crit”, and this shortfall is not counted."
    )


def _no_own_supply(n):
    n.generators.loc[["gen_a", "gen_b"], "p_nom"] = 0.0
    n.loads.loc["town", "p_set"] = 0.0
    return n


@pytest.mark.parametrize("size, limit, eff, named", [
    (10.0, 1.0, 1.0, []), (20.0, 0.5, 1.0, []), (20.0, 0.4, 1.0, ["feed"]),
    (20.0, 1.0, 0.5, []), (20.0, 1.0, 0.4, ["feed"]), (10.0, 1.0, 1.5, []),
])  # fmt: skip
@pytest.mark.parametrize("supply", ["way round", "unit", "grid link", "fuel unit"])
def test_a_second_supply_counts_with_its_limit_and_its_losses(supply, size, limit, eff, named):  # fmt: skip
    n = _feed("Line")
    data = dict(p_nom=size, p_max_pu=limit)
    if supply == "unit":
        n.add("Generator", "own", bus="crit", **{**data, "p_nom": size * min(eff, 1.0)})
    elif supply == "grid link":
        n.links.loc["import_poc", ["bus1", "p_nom", "p_max_pu", "efficiency"]] = ["crit", size, limit, eff]  # fmt: skip
    else:
        n.add("Bus", "gas", carrier="gas")
        n.add("Generator", "well", bus="gas", p_nom=500.0)
        start = "gas" if supply == "fuel unit" else "island"
        n.add("Link", "own", bus0=start, bus1="crit", efficiency=eff, **data)
    assert [f[0] for f in _uncounted(n)] == named


@pytest.mark.parametrize("frame, attr", [("lines", "s_max_pu"), ("links", "p_max_pu"), ("links", "efficiency")])  # fmt: skip
def test_a_feeder_is_as_small_as_its_limit_and_its_losses_make_it(frame, attr):
    n = _feed("Line" if frame == "lines" else "Link", rate=0.0)
    df = getattr(n, frame)
    df.at["feed", "s_nom" if frame == "lines" else "p_nom"] = 20.0
    df.at["feed", attr] = 0.5
    assert _too_small(n) == []
    df.at["feed", attr] = 0.4
    assert _too_small(n) == [("feed", frame, True)]


def test_what_the_grid_brings_to_a_small_feeder():
    """8 MW of feeder for 10 MW: short only while the plant could give more."""
    n = _no_own_supply(_feed("Line", rate=0.0))
    n.lines.at["feed", "s_nom"] = 8.0
    n.links.loc["import_poc", ["p_nom", "p_max_pu"]] = [10.0, 1.0]
    assert _too_small(n) == [("feed", "lines", True)]
    # No more comes in than the feeder carries: not the feeder's shortfall.
    n.links.at["import_poc", "p_nom"] = 8.0
    assert _too_small(n) == []
    n.links.loc["import_poc", ["p_nom", "efficiency"]] = [16.0, 0.5]
    assert _too_small(n) == []
    n.links.at["import_poc", "efficiency"] = 1.0
    _series(n, "links", "import_poc", "p_max_pu", [0.5, 0.0])
    assert _too_small(n) == []
    _series(n, "links", "import_poc", "p_max_pu", [0.6, 0.0])
    assert _too_small(n) == [("feed", "lines", True)]
    # A size the solve has yet to choose is no limit, but closed is closed.
    n.links.loc["import_poc", ["p_nom_extendable", "p_nom_opt"]] = [True, 0.0]
    _series(n, "links", "import_poc", "p_max_pu", [0.1, 0.0])
    assert _too_small(n) == [("feed", "lines", True)]
    _series(n, "links", "import_poc", "p_max_pu", [0.0, 0.0])
    assert _too_small(n) == []


def test_a_feeder_with_no_size_yet_and_one_of_0_mw():
    n = _feed("Line", rate=0.0)
    n.lines.at["feed", "s_nom"] = 0.0
    assert _too_small(n) == [("crit", "buses", True)]
    n.lines.at["feed", "s_nom_extendable"] = True
    n.lines.at["feed", "s_nom_opt"] = 0.0
    assert _too_small(n) == []


@pytest.mark.parametrize("own, named", [(10.0, []), (9.0, ["feed"])])
@pytest.mark.parametrize("first", ["crit", "near"])
def test_loads_that_peak_in_different_hours(first, own, named):
    """10 MW behind the feed in every hour, at one bus or at the other."""
    n = _feed("Line")
    n.add("Bus", "near", carrier="AC")
    n.add("Line", "joint", bus0="crit", bus1="near", s_nom=50.0, x=0.1, outage_rate_value=0.0)  # fmt: skip
    n.add("Load", "near", bus="near")
    n.add("Generator", "own", bus="crit", p_nom=own)
    turns = [10.0, 0.0] if first == "crit" else [0.0, 10.0]
    _series(n, "loads", "hospital", "p_set", turns)
    _series(n, "loads", "near", "p_set", turns[::-1])
    n.lines.loc["joint", "outage_rate_basis"] = "FOR"
    assert [f[0] for f in _uncounted(n) if f[0] == "feed"] == named


def test_a_load_that_is_short_only_when_the_site_uses_less():
    n = _feed("Line")
    n.add("Generator", "own", bus="crit", p_nom=8.0)
    _series(n, "loads", "town", "p_set", [50.0, 0.0])
    _series(n, "loads", "hospital", "p_set", [5.0, 10.0])
    assert [f[0] for f in _uncounted(n)] == ["feed"]


def _behind_a_yard():
    """The hospital behind a yard without a load: island, feed, yard, last, crit."""
    n = _feed("Line")
    n.add("Bus", "yard", carrier="AC")
    n.lines.at["feed", "bus1"] = "yard"
    n.add("Line", "last", bus0="yard", bus1="crit", s_nom=50.0, x=0.1)
    return n


def test_only_loads_are_named_and_only_the_feed_that_is_too_small():
    n = _behind_a_yard()
    assert _uncounted(n) == [
        ("feed", "lines", ["crit"], True), ("last", "lines", ["crit"], False)]  # fmt: skip
    n.lines.at["feed", "s_nom"] = 8.0
    assert _too_small(n) == [("feed", "lines", True)]
    n = _behind_a_yard()
    n.lines.at["last", "s_nom"] = 8.0
    assert _too_small(n) == [("last", "lines", True)]


def test_a_short_load_before_the_feed_is_not_behind_it():
    n = _feed("Line")
    n.generators.loc[["gen_a", "gen_b"], "p_nom"] = [15.0, 0.0]
    n.add("StorageUnit", "bat", bus="island", p_nom=60.0, max_hours=2.0)
    assert _uncounted(n) == [("feed", "lines", ["crit"], True)]


def test_a_period_without_demand():
    n = _feed("Line")
    n.loads["p_set"] = 0.0
    n.lines.at["feed", "s_nom"] = 0.0
    with np.errstate(all="raise"):
        assert _uncounted(n) == []


def test_a_line_with_the_name_of_a_grid_link_is_a_feed_of_its_own():
    n = _feed("Line")
    n.lines = n.lines.rename(index={"feed": "import_poc"})
    assert _uncounted(n) == [("import_poc", "lines", ["crit"], True)]


@pytest.mark.parametrize("limit, eff", [(0.5, 1.0), (1.0, 0.5)])
@pytest.mark.parametrize("kind", ["unit", "fuel unit"])
def test_a_plant_that_gives_too_little_for_the_town_alone(kind, limit, eff):
    """50 MW at its best for 60 MW: as much is served without the feed."""
    n = _feed("Line")
    n.generators["p_nom"], n.links.at["import_poc", "p_nom"] = 0.0, 0.0
    if kind == "unit":
        n.add("Generator", "main", bus="island", p_nom=100.0, p_max_pu=limit * eff)
    else:
        n.add("Bus", "gas", carrier="gas")
        n.add("Generator", "well", bus="gas", p_nom=500.0)
        n.add("Link", "main", bus0="gas", bus1="island", p_nom=100.0, p_max_pu=limit, efficiency=eff)  # fmt: skip
    assert _uncounted(n) == []


def test_hydrogen_made_on_the_site_is_no_firm_supply():
    n = _feed("Line")
    n.add("Bus", "h2", carrier="H2")
    n.add("Link", "electrolyser", bus0="island", bus1="h2", p_nom=50.0, carrier="H2")
    n.add("Link", "cell", bus0="h2", bus1="crit", p_nom=20.0, carrier="H2")
    assert _uncounted(n) == [("feed", "lines", ["crit"], True)]


def test_a_way_round_that_must_run_backwards_at_times():
    n = _feed("Line")
    n.add("Link", "round", bus0="crit", bus1="island", p_nom=20.0, carrier="AC")
    n.links.at["round", "p_min_pu"] = -1.0
    assert _uncounted(n) == []
    _series(n, "links", "round", "p_min_pu", [-1.0, 0.3])
    assert [f[0] for f in _uncounted(n)] == ["feed"]


def test_a_line_with_the_name_of_a_grid_link_that_never_fails():
    n = _imported(mttr=float("nan"))
    n.links.at["import_poc", "p_nom"] = 100.0
    n.add("Bus", "far", carrier="AC")
    n.add("Load", "far", bus="far", p_set=1.0)
    n.add("Line", "import_poc", bus0="island", bus1="far", s_nom=5.0, x=0.1)
    assert _uncounted(n) == [
        ("import_poc", "links", ["far", "island"], True),
        ("import_poc", "lines", ["far"], False),
    ]


def test_a_large_site_is_read_in_some_of_its_hours(monkeypatch):
    """Past ``_CUT_BUSES`` buses the same feeds come out of flows."""

    def feeds():
        n = _feed("Line")
        n.lines.at["feed", "s_nom"] = 8.0
        n.add("Bus", "far", carrier="AC")
        n.add("Load", "far", bus="far", p_set=1.0)
        n.add("Transformer", "t", bus0="island", bus1="far", s_nom=5.0, x=0.1)
        return _uncounted(n), _too_small(n)

    small = feeds()
    assert [f[0] for f in small[0]] == ["feed", "t"]
    assert small[1] == [("feed", "lines", True)]
    monkeypatch.setattr(single_feeds, "_CUT_BUSES", 1)
    assert feeds() == small


# ── The verdict and its words ─────────────────────────────────────────────


def test_only_a_pass_is_held():
    held = {"names": ["f"], "text": "Why."}
    goal = {"verdict": "pass", "confident": True, "event_h": 0.1,
            "settle_draws": None, "settle_reason": None}  # fmt: skip
    out = lv.hold(goal, held)
    assert (out["verdict"], out["confident"], out["held"]) == (
        "not_confident",
        False,
        held,
    )
    assert lv.hold(goal, None) is goal and lv.hold(None, held) is None
    # A feed without outage data stands beside the verdict, whatever it reads.
    assert lv.hold(goal, None, "Note.") == {**goal, "not_counted": "Note."}
    assert lv.hold(None, None, "Note.") is None
    noted = {"mc": {"goal": lv.hold(goal, None, "Note.")}}
    assert lv.goal_fields(None, noted)["not_counted"] == "Note."
    assert lv.goal_fields({"mc": {"goal": out}}, None)["held"] == held
    missed = {"mc": {"goal": {**goal, "verdict": "miss", "not_counted": "Note."}}}
    assert "not_counted" not in lv.goal_fields(None, missed)
    for verdict in ("miss", "not_confident"):
        other = {**goal, "verdict": verdict}
        assert lv.hold(other, held) is other
    text = lv.not_confident_copy({"goal": out, "lole_hours": 0.5, "lole_ci": [0, 1]}, 1.0, "ε = 2‱")  # fmt: skip
    assert text == (
        "Not decided: at ε = 2‱ the plan estimates 0.5 h, within the goal of 1 h, "
        "but why. The study ran on a copy, so "
        "your network is unchanged and does not hold that plan."
    )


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
