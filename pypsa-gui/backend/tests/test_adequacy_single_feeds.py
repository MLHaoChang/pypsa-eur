# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-13, second part: a branch inside the site that a load can't do without, and that no other figure counts, is on
the upper end of the range for its whole time out."""

from __future__ import annotations

import dataclasses
import threading
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy import assumed_ranges as ranges
from services.adequacy import critical_feeders, ram_inputs, single_feeds, site_shortfall
from services.adequacy.eh_review import review_report
from services.adequacy.engine_revision import ENGINE_KEY, ENGINE_REVISION, loop_outdated
from services.adequacy.mc import BatchStopped
from tests.test_adequacy_mc_endpoint import _set_goal
from tests.test_energy_hub_critical_feeder import _pack, _run, _staged
from tests.test_site_shortfall import LOOPS, _grid_site, _hub, _loop, _refusal, _site_of, _tab  # fmt: skip


def _hours(h: float) -> float:
    """The share of time out that is ``h`` hours a year."""
    return h / 8760.0


def _feed(kind="Line", *, rate=0.01, critical=False, loads=1.0):
    """The town's site with the hospital behind one branch."""
    n = _hub()
    n.remove("Link", "crit_feeder")
    n.buses.at["crit", "eh_critical"] = critical
    n.loads.at["hospital", "p_set"] = 10.0 * loads
    size = {"p_nom": 20.0} if kind == "Link" else {"s_nom": 20.0, "x": 0.1}
    data = {} if rate is None else dict(outage_rate_value=rate, outage_rate_basis="FOR", mttr_hours=8.0)  # fmt: skip
    n.add(kind, "feed", bus0="island", bus1="crit", **size, **data)
    return n


def _feeds(n) -> dict:
    return _site_of(n).scope.get("single_feeds") or {"counted": [], "no_data": []}


def _uncounted(n):
    said = _feeds(n)
    rows = [(f["name"], f["component"], f["buses"], k == "counted") for k in ("counted", "no_data") for f in said[k]]  # fmt: skip
    return sorted(rows)


# ── Which branches ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "size, feeds",
    [(1.0, ["feed"]), (9.9, ["feed"]), (10.0, []), (30.0, [])],
)
def test_a_way_round_must_carry_the_load(size, feeds):
    n = _feed("Line")
    n.add("Transformer", "small", bus0="island", bus1="crit", s_nom=size, x=0.1)
    n.lines.at["feed", "x"] = 0.1 / 20.0  # each carries its share of its size
    assert [f[0] for f in _uncounted(n)] == feeds
    # Two that carry the load only together: neither can be missed.
    n.lines.loc["feed", ["s_nom", "x"]] = 5.0, 0.1 / 5.0
    assert [f[0] for f in _uncounted(n)] == [*feeds, "small"]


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


def test_two_full_feeds_are_not_named_on_a_site_short_of_firm_supply():
    """Batteries alone: what is short without the feed is no reason by itself, only what the feed brings."""
    n = _feed("Line")
    n.generators["p_nom"], n.links.at["import_poc", "p_nom"] = 0.0, 0.0
    n.add("StorageUnit", "bat", bus="island", p_nom=60.0, max_hours=2.0)
    assert [f[0] for f in _uncounted(n)] == ["feed"]
    n.add("Line", "second", bus0="island", bus1="crit", s_nom=10.0, x=0.1)
    assert _uncounted(n) == []
    n.lines.at["second", "s_nom"] = 9.0
    assert [f[0] for f in _uncounted(n)] == ["feed"]
    # The town takes all the site has: the hospital still depends on its feed.
    n.lines.at["second", "s_nom"], n.storage_units["p_nom"] = 0.0, 50.0
    assert [f[0] for f in _uncounted(n)] == ["feed"]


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


def test_loads_in_a_ring_are_asked_about_together():
    """Each alone fits through the way that is left, both do not."""
    n = _feed("Line")
    n.add("Bus", "far", carrier="AC")
    n.add("Load", "far", bus="far", p_set=10.0)
    n.add(
        "Line",
        ["round", "last"],
        bus0=["island", "crit"],
        bus1="far",
        s_nom=20.0,
        x=0.1,
    )
    assert _uncounted(n) == []
    n.generators["p_nom"], n.links.at["import_poc", "p_nom"] = 0.0, 0.0
    n.add("StorageUnit", "bat", bus="island", p_nom=99.0, max_hours=2.0)
    assert _uncounted(n) == []
    n.lines.at["round", "s_nom"] = 19.0
    assert [f[0] for f in _uncounted(n)] == ["feed"]


def test_a_feed_that_never_fails_or_has_a_figure_of_its_own_is_left_out():
    assert _uncounted(_feed(rate=0.0)) == []
    assert _uncounted(_hub()) == []  # the hospital's Link, which the study counts
    # Among loads that must stay on, ``hub_parts`` goes through every other Link.
    n = _hub()
    n.add("Bus", "shed", carrier="AC")
    n.add("Load", "shed", bus="shed", p_set=1.0)
    data = dict(outage_rate_value=0.01, outage_rate_basis="FOR", mttr_hours=8.0)
    n.add("Link", "duct", bus0="island", bus1="shed", p_nom=9.0, carrier="AC", **data)
    site = _site_of(n)
    assert site.scope.get("single_feeds") is None
    assert [p["links"] for p in site.scope["critical_parts"]["short"]] == [["duct"]]
    n.remove("Link", "duct")
    n.add("Line", "duct", bus0="island", bus1="shed", s_nom=9.0, x=0.1, **data)
    assert _uncounted(n) == [("duct", "lines", ["shed"], True)]


# ── Against the goal ────────────────────────────────────────────────────────


def _judged(n, goal, hi):
    """The verdict on ``n`` for a run whose range ends at ``hi``, both in h/yr."""
    site = _site_of(n)
    years = float(site.mc_inputs.nyears)
    res = {"goal": {"verdict": "pass", "confident": True, "range_h": [0.0, hi * years]}}
    return site_shortfall.withheld(site, res, goal * years)["goal"]


def test_a_goal_stands_where_it_holds_with_the_branch_out_for_its_whole_time():
    goal = _judged(_feed(rate=_hours(0.4)), 3.0, 1.8)
    assert goal["verdict"] == "pass"
    assert goal["feeds_note"] == (
        "The goal is met even with the whole time out of “feed” (0.4 h/yr) counted as shortfall. Loads depend on it, "
        "and no second supply path can carry them alone."
    )
    goal = _judged(_feed(rate=_hours(5.0)), 3.0, 1.8)
    assert (goal["verdict"], goal["confident"]) == ("not_confident", False)
    assert goal["feeder_text"] == (
        "Loads depend on “feed” (5 h/yr), and no second supply path can carry them alone. The simulation does not draw "
        "its outages, so its whole time out counts as shortfall. With the other hours, that exceeds the goal of 3 h/yr. "
        "Add a second supply path or supply on the loads' own side, or use equipment with fewer outages."
    )
    assert "feeds_note" not in goal


def _two(h1, h2):
    n = _feed(rate=_hours(h1))
    n.add("Bus", "far", carrier="AC")
    n.add("Load", "far", bus="far", p_set=1.0)
    n.add("Transformer", "t", bus0="island", bus1="far", s_nom=5.0, x=0.1,
          outage_rate_value=_hours(h2), outage_rate_basis="FOR", mttr_hours=8.0)  # fmt: skip
    return n


def test_two_branches_that_only_together_break_the_goal():
    assert _judged(_two(0.8, 1e-9), 3.0, 1.8)["verdict"] == "pass"
    assert _judged(_two(1e-9, 0.7), 3.0, 1.8)["verdict"] == "pass"
    goal = _judged(_two(0.8, 0.7), 3.0, 1.8)
    assert goal["verdict"] == "not_confident"
    assert "“feed” (0.8 h/yr) and “t” (0.7 h/yr)" in goal["feeder_text"]


@pytest.mark.parametrize("cls", ["Generator", "Link"])
def test_what_is_built_in_a_later_period_replaces_no_branch_before_it(cls):
    n = _feed(rate=_hours(4.0))
    _staged(n)
    first, last = (int(y) for y in n.investment_periods)
    ends = {"bus": "crit"} if cls == "Generator" else {"bus0": "island", "bus1": "crit"}
    n.add(cls, "later", **ends, p_nom_extendable=True)
    n.c[cls].static.at["later", "p_nom_opt"] = 20.0  # all periods together
    n.meta["vintage_results"] = {
        cls: {"later": {"initial_capacity": 0.0,
                        "periods": [{"build_year": last, "p_nom_opt": 20.0}]}}
    }  # fmt: skip
    site = _site_of(n)
    (pocket,) = [p for p in site.critical_pockets if p.branch and p.feeders == ["feed"]]
    spans = {int(lab): slice(s, e) for lab, s, e in site.mc_inputs.periods}
    assert np.all(pocket.unmet[spans[first]] == _hours(4.0))
    assert not pocket.unmet[spans[last]].any()


def test_an_hour_without_a_value_is_sure_of_nothing():
    n = _feed(rate=_hours(5.0))
    n.add("Line", "second", bus0="island", bus1="crit", s_nom=20.0, x=0.1)
    assert not _uncounted(n)
    n.lines_t.s_max_pu = pd.DataFrame({"second": 1.0}, index=n.snapshots)
    assert not _uncounted(n)
    n.lines_t.s_max_pu.iloc[3, 0] = np.nan
    assert _uncounted(n)


def test_a_branch_that_a_load_needs_in_one_period_only():
    n = _feed(rate=_hours(4.0))
    _staged(n)
    first, last = (int(y) for y in n.investment_periods)
    # From the last period on, the hospital has a way round.
    n.add("Line", "second", bus0="island", bus1="crit", s_nom=20.0, x=0.1, build_year=last, lifetime=50.0)  # fmt: skip
    site = _site_of(n)
    (pocket,) = [p for p in site.critical_pockets if p.branch]
    spans = {int(lab): slice(s, e) for lab, s, e in site.mc_inputs.periods}
    assert np.all(pocket.unmet[spans[first]] == _hours(4.0))
    assert not pocket.unmet[spans[last]].any()
    w = np.asarray(site.mc_inputs.weights, dtype=float)
    years = {y: w[s].sum() / 8760.0 for y, s in spans.items()}
    # The hours that are said are a year's, over the whole horizon.
    (said,) = site.scope["single_feeds"]["counted"]
    assert said["lole_h"] == pytest.approx(4.0 * years[first] / sum(years.values()))
    stages = [
        {
            "period": str(y),
            "years": years[y],
            "lole_h_per_year": 0.0,
            "lole_ci_h_per_year": [0.0, 0.5],
            "verdict": "pass",
        }
        for y in (first, last)
    ]
    res = {
        "goal": {
            "verdict": "pass",
            "confident": True,
            "range_h": [0.0, 1.0],
            "stages": stages,
            "worst_stage": stages[0],
        }
    }
    goal = site_shortfall.withheld(site, res, 3.0 * float(site.mc_inputs.nyears))[
        "goal"
    ]
    assert [s["verdict"] for s in goal["stages"]] == ["not_confident", "pass"]
    assert (goal["verdict"], goal["worst_stage"]["period"]) == (
        "not_confident",
        str(first),
    )
    assert "“feed” (4 h/yr)" in goal["feeder_text"]


def test_an_assumed_range_counts_with_its_bad_end():
    n = _feed("Transformer", rate=None)
    good = dict(zip(ranges.GOOD_COLS, (0.01, 10.0)))
    bad = dict(zip(ranges.BAD_COLS, (0.05, 100.0)))
    n.transformers[ranges.CLASS_COL] = ranges.OWN
    for key, value in {**good, **bad}.items():
        n.transformers[key] = value
    out = 0.05 * 100.0 / 8760.0
    (row,) = _feeds(n)["counted"]
    assert row["lole_h"] == pytest.approx(8760.0 * out, rel=0.01)
    # Without a bad end nobody knows how long it may be out.
    n.transformers[list(ranges.BAD_COLS)] = float("nan")
    assert _uncounted(n) == [("feed", "transformers", ["crit"], False)]


@pytest.mark.parametrize("kind, critical", [("Line", True), ("Transformer", False), ("Link", False)])  # fmt: skip
def test_the_study_and_the_tab_say_the_same(client, install_network, kind, critical):
    held = _feed(kind, critical=critical, rate=_hours(5.0))
    cert = _run(held, _pack()).sections["certification"]
    assert (cert.payload["verdict"], cert.payload["confident"]) == (
        "inconclusive",
        False,
    )
    assert cert.payload["critical_pocket_bound_h_per_year"] == pytest.approx(5.0)
    assert cert.payload["feeder_bound"]["branches"] == ["feed"]
    (text,) = cert.payload["feeder_bound"]["unbounded"]
    assert "“feed” (5 h/yr)" in text
    goal = _tab(client, install_network, held)["goal"]
    assert (goal["verdict"], goal["feeder_text"]) == ("not_confident", f"{text}.")
    met = _feed(kind, critical=critical, rate=_hours(0.4))
    cert = _run(met, _pack()).sections["certification"].payload
    goal = _tab(client, install_network, met)["goal"]
    assert (cert["verdict"], goal["verdict"]) == ("pass", "pass")
    assert cert["feeds_note"] == goal["feeds_note"]
    assert "“feed” (0.4 h/yr)" in goal["feeds_note"]


def test_a_feed_without_outage_data_stands_beside_the_verdict(client, install_network):
    n = _feed("Transformer", rate=None)
    assert _uncounted(n) == [("feed", "transformers", ["crit"], False)]
    note = (
        "Not counted: outages of “feed”, which loads depend on. It has no usable outage data, so the real shortfall can "
        "be higher. Enter the data and run again."
    )
    cert = _run(n, _pack()).sections["certification"].payload
    goal = _tab(client, install_network, n)["goal"]
    assert (cert["verdict"], cert["feeds_note"]) == ("pass", note)
    assert (goal["verdict"], goal["feeds_note"]) == ("pass", note)
    n.transformers.loc["feed", ["outage_rate_value", "outage_rate_basis"]] = [
        0.01,
        "EFOR",
    ]
    assert _uncounted(n)[0][3] is False


def test_a_missed_goal_stays_missed(client, install_network):
    n = _feed(rate=_hours(5.0))
    n.generators["p_nom"], n.links.at["import_poc", "p_nom"] = 0.0, 0.0
    n.add("Generator", "main", bus="island", p_nom=70.0, outage_rate_value=0.2, outage_rate_basis="FOR", mttr_hours=8.0)  # fmt: skip
    goal = _tab(client, install_network, n)["goal"]
    assert goal["verdict"] == "miss" and "feeds_note" not in goal


def test_what_the_review_says_of_a_held_goal():
    study = _run(_feed(rate=_hours(5.0)), _pack())
    cert = study.sections["certification"].payload
    report = {
        "mc_lole_h": study.mc_lole_h,
        "sections": {"certification": {"payload": cert}},
    }
    (said,) = [
        f
        for f in review_report(report)["findings"]
        if f["id"] == "certification_inconclusive"
    ]
    assert (
        said["title"]
        == "Reliability goal not decided: no shortfall expected, under the 3 h/yr goal."
    )
    assert "“feed” (5 h/yr)" in said["recommendation"]
    cert = {**cert, "verdict": "pass", "feeder_bound": None, "feeds_note": "Beside it."}
    report["sections"]["certification"]["payload"] = cert
    assert review_report(report)["summary"]["feeds_note"] == "Beside it."


# ── How far the draws go ────────────────────────────────────────────────────


def test_the_draws_go_on_while_they_can_make_room_for_the_branch(monkeypatch):
    """An early "reached" with a range too wide for the branch is no reason to stop, unless no draw count helps."""
    n = _feed(rate=1e-9)
    n.generators["p_nom"], n.links.at["import_poc", "p_nom"] = 0.0, 0.0
    n.add("Generator", ["a", "b"], bus="island", p_nom=70.0, outage_rate_value=0.02, outage_rate_basis="FOR", mttr_hours=8.0)  # fmt: skip
    site = _site_of(n)
    years = float(site.mc_inputs.nyears)
    goal_h = 6.0 * years

    def drawn(branch_h, **most):
        pockets = [dataclasses.replace(p, unmet=np.full_like(p.unmet, _hours(branch_h))) for p in site.critical_pockets]  # fmt: skip
        case = dataclasses.replace(site, critical_pockets=pockets)
        res = site_shortfall.draw(case, goal_h, first=500, seed=3, **most)
        return res, site_shortfall.withheld(case, res, goal_h)["goal"]

    alone, goal = drawn(1e-6)
    assert goal["verdict"] == "pass"
    mean, hi = alone["lole_hours"] / years, alone["goal"]["range_h"][1] / years
    between = 6.0 - (mean + hi) / 2.0
    more, goal = drawn(between)
    assert goal["verdict"] == "pass"
    assert more["n_samples"] > alone["n_samples"]
    # With no more draws to come the branch is what is left to settle, and is named.
    most, goal = drawn(between, limit=alone["n_samples"])
    assert most["goal"]["verdict"] == "pass"
    assert (goal["verdict"], "“feed”" in goal["feeder_text"]) == ("not_confident", True)
    # Over the goal with the estimate itself: the same draws, and the branch is named.
    same, goal = drawn(6.0 - 0.5 * mean)
    assert same["n_samples"] == alone["n_samples"]
    assert (goal["verdict"], "“feed”" in goal["feeder_text"]) == ("not_confident", True)


# ── The sizing loops ────────────────────────────────────────────────────────


def _no_search(n, goal_h, stop=None):
    read = site_shortfall.read_loop(n, None, None)[0]
    # Not known when the request reads the site: that check is for the worker.
    assert _refusal(n, goal_h) is None
    return site_shortfall.no_search(n, read, goal_h, threading.RLock(), stop or threading.Event())  # fmt: skip


def test_no_search_for_a_goal_that_a_branch_keeps_out_of_reach():
    n = _feed(rate=_hours(5.0))
    goal_h = 3.0 * float(_site_of(n).mc_inputs.nyears)
    ended = _no_search(n, goal_h)
    assert ended["status"] == "not_confident"
    assert ended["not_decided"].startswith(
        "The search did not start: loads depend on “feed” (5 h/yr)"
    )
    assert _no_search(n, 2.0 * goal_h) is None
    # Supply that a solve may build behind it, or a second way it may enlarge.
    n.add("Generator", "own", bus="crit", p_nom_extendable=True)
    assert _no_search(n, goal_h) is None
    n.remove("Generator", "own")
    n.add("Line", "second", bus0="island", bus1="crit", s_nom=1.0, s_nom_extendable=True, x=0.1)  # fmt: skip
    assert _no_search(n, goal_h) is None
    n.lines.loc["second", "s_nom_extendable"] = False
    assert _no_search(n, goal_h) is not None
    # What a solve may build before the branch comes over the branch itself.
    n.remove("Line", "second")
    n.add("Generator", "before", bus="island", p_nom_extendable=True)
    assert _no_search(n, goal_h) is not None


@pytest.mark.parametrize("loop", LOOPS)
def test_a_loop_checks_the_branches_before_its_first_solve_and_without_the_lock(
    client, install_network, loop, monkeypatch
):
    from services.adequacy.single_feeds import Feeds
    from services.pypsa_service import PyPSAService

    install_network(_feed(rate=_hours(5.0)))
    _set_goal(voll=1000.0)
    lock, free, search = PyPSAService.get_lock(), [], Feeds.pockets

    def other_thread_gets_the_lock():
        if got := lock.acquire(timeout=5.0):
            lock.release()
        free.append(got)

    def pockets(self, stop_event=None):
        # Neither this thread nor the request holds it.
        t = threading.Thread(target=other_thread_gets_the_lock)
        t.start()
        t.join()
        return search(self, stop_event)

    monkeypatch.setattr(Feeds, "pockets", pockets)
    out = _loop(client, loop, target_lole_h=3.0, max_solves=3)
    assert free and all(free)
    assert (out["status"], out["solves_used"], out["iterations"]) == (
        "not_confident",
        0,
        [],
    )
    assert out["verdict"] == out["not_decided"]
    assert out["verdict"].startswith(
        "The search did not start: loads depend on “feed” (5 h/yr)"
    )
    assert out["base_restored"] is True
    # And while it judges its plans.
    free.clear()
    out = _loop(client, loop, target_lole_h=50.0, max_solves=3)
    assert out["status"] == "met", out
    assert len(free) > 1 and all(free)


@pytest.mark.parametrize("loop", LOOPS)
def test_a_loops_verdict_names_the_branch(client, install_network, loop, monkeypatch):
    reads = []
    ready = site_shortfall.ready
    monkeypatch.setattr(
        site_shortfall, "ready", lambda *a, **k: reads.append(1) or ready(*a, **k)
    )
    install_network(_feed(rate=_hours(0.4)))
    _set_goal(voll=1000.0)
    out = _loop(client, loop, target_lole_h=50.0, max_solves=3)
    assert out["status"] == "met", out
    assert "“feed” (0.4 h/yr)" in out["verdict"]
    assert out["feeds_note"] in out["verdict"]
    # A plan's hash and its judging read the site once; the refusal reads it before the first solve.
    assert len(reads) <= out["solves_used"] + 1
    assert out[ENGINE_KEY] == ENGINE_REVISION


@pytest.mark.parametrize(
    "rate, made, status, old",
    [
        (_hours(0.4), None, "met", True),  # a record from before the mark
        (_hours(0.4), 19, "met", True),
        (_hours(0.4), ENGINE_REVISION, "met", False),
        (_hours(0.4), 19, "unreachable", False),  # only a "met" could be wrong
        (0.0, 19, "met", False),  # nothing on this site was left out
    ],
)
def test_a_kept_met_from_before_the_correction_no_longer_counts(
    tmp_path, rate, made, status, old
):
    ctx = SimpleNamespace(network=_feed(rate=rate), storage_dir=str(tmp_path))
    loop = {"status": status} | ({} if made is None else {ENGINE_KEY: made})
    assert loop_outdated(loop, ctx) is old


@pytest.mark.parametrize("file", [ram_inputs.CC_FILE, ram_inputs.MW_FILE])
def test_a_kept_met_ends_for_stored_groups_and_windows(tmp_path, file):
    ctx = SimpleNamespace(network=_feed(rate=0.0), storage_dir=str(tmp_path))
    old = {"status": "met", ENGINE_KEY: 19}
    assert loop_outdated(old, ctx) is False
    (tmp_path / file).write_text("not to be read")
    assert loop_outdated(old, ctx) is True


@pytest.mark.parametrize("site", [_hub, _grid_site])
def test_a_kept_met_ends_for_the_feeders_and_the_grid_side_too(tmp_path, site):
    ctx = SimpleNamespace(network=site(), storage_dir=str(tmp_path))
    assert loop_outdated({"status": "met", ENGINE_KEY: 19}, ctx) is True


def test_a_kept_met_on_a_site_that_cannot_be_read_no_longer_counts():
    assert loop_outdated({"status": "met"}, None) is True


# ── What makes a way round no way round ───────────────────────────────────


def _named(n) -> dict[str, list[str]]:
    return {f["name"]: f["buses"] for f in _feeds(n)["counted"]}


def _neighbour(kind, own_load):
    """Bus C with an engine of 10 MW, as much as the hospital needs."""
    n = _feed()
    n.add("Bus", "C", carrier="AC")
    n.add("Load", "c", bus="C", p_set=own_load)
    n.add("Generator", "gc", bus="C", p_nom=10.0)
    size = {"p_nom": 10.0} if kind == "Link" else {"s_nom": 10.0, "x": 0.1}
    n.add(kind, "nb", bus0="C", bus1="crit", **size)
    return n


@pytest.mark.parametrize("kind", ["Link", "Line"])
def test_a_neighbours_supply_counts_once(kind):
    assert "crit" in _named(_neighbour(kind, 10.0))["feed"]
    assert "feed" not in _named(_neighbour(kind, 0.0))


@pytest.mark.parametrize("backup, needed", [([0.0, 1.0], True), ([1.0, 0.0], False)])
def test_ways_count_in_the_hours_they_are_open(backup, needed):
    n = _feed()
    n.add("Bus", "mid", carrier="AC")
    n.lines.at["feed", "bus0"] = "mid"
    n.add("Link", ["up", "round"], bus0="island", bus1=["mid", "crit"], p_nom=20.0)
    _series(n, "links", "up", "p_max_pu", [1.0, 0.0])
    _series(n, "links", "round", "p_max_pu", backup)
    # Open whenever the feed can bring something, the way round replaces it.
    assert ("feed" in _named(n)) is needed


@pytest.mark.parametrize("mw, needed", [(65.0, True), (71.0, False)])
def test_a_way_round_takes_its_losses_from_the_supply(mw, needed):
    # 50 MW for the town and 10 MW for the hospital, which take 20 MW at 50 %.
    n = _feed()
    n.links.at["import_poc", "p_nom"] = 0.0
    n.generators["p_nom"] = [mw, 0.0]
    n.add("Link", "round", bus0="island", bus1="crit", p_nom=30.0, efficiency=0.5)
    assert ("feed" in _named(n)) is needed


@pytest.mark.parametrize("x, needed", [(1.0, True), (0.1, False)])
def test_a_ring_shares_its_flow_by_reactance(x, needed):
    # Two of 6 MW: 10 MW only where they take equal parts.
    n = _feed()
    n.add("Line", ["a", "b"], bus0="island", bus1="crit", s_nom=6.0, x=[0.1, x])
    assert ("feed" in _named(n)) is needed


def test_a_ring_reads_a_transformers_reactance_on_its_size():
    n = _feed()
    n.buses["v_nom"] = 10.0
    n.add("Line", "a", bus0="island", bus1="crit", s_nom=6.0, x=10.0)  # 0.1 at 10 kV
    n.add("Transformer", "b", bus0="island", bus1="crit", s_nom=6.0, x=0.6)
    assert "feed" not in _named(n)
    n.transformers.at["b", "x"] = 6.0
    assert "feed" in _named(n)


@pytest.mark.parametrize("limits, needed", [({}, False), ({"e_sum_max": 20.0}, True)])
def test_a_unit_with_little_fuel_is_not_firm(limits, needed):
    n = _feed()
    n.add("Generator", "diesel", bus="crit", p_nom=10.0, **limits)
    assert ("feed" in _named(n)) is needed


@pytest.mark.parametrize("well, needed", [(1.0, True), (19.0, True), (20.0, False)])
def test_a_plant_gives_what_its_fuel_supply_brings(well, needed):
    n = _feed()
    n.add("Bus", "gas", carrier="gas")
    n.add("Generator", "well", bus="gas", p_nom=well)
    n.add("Link", "chp", bus0="gas", bus1="crit", p_nom=50.0, efficiency=0.5)
    assert ("feed" in _named(n)) is needed


def test_supply_that_only_stands_for_a_shortfall_replaces_no_branch():
    n = _feed()
    n.add("Generator", "load_shedding_crit", bus="crit", p_nom=1e6, carrier="load_shedding")  # fmt: skip
    assert "feed" in _named(n)


def _without_need():
    """A site where only the long check tells that the feed is no cause."""
    # No firm supply at all, and a second feed that carries everything.
    n = _feed()
    n.links.at["import_poc", "p_nom"] = 0.0
    _series(n, "generators", "gen_a", "p_max_pu", [1.0, 0.0])
    _series(n, "generators", "gen_b", "p_max_pu", [0.0, 1.0])
    n.add("Link", "round", bus0="island", bus1="crit", p_nom=20.0)
    return n


def test_a_check_that_takes_too_long_names_the_branch(monkeypatch):
    n = _without_need()
    assert "feed" not in _named(n)
    assert critical_feeders.feeds_note(_feeds(_feed()), "pass").count("time limit") == 0
    monkeypatch.setattr(single_feeds, "_MOST_SECONDS", 0.0)
    assert "feed" in _named(n)
    # And whoever reads the branch reads that it isn't settled.
    unsettled = "The check for second supply paths stopped at its time limit of 10 minutes. So a branch named here may have one after all, and its outages would then count for less."  # fmt: skip
    for verdict in ("pass", "not_confident"):
        assert critical_feeders.feeds_note(_feeds(n), verdict).endswith(unsettled)
    assert _no_search(n, 3.0)["not_decided"].endswith(f"fewer outages. {unsettled}")


def test_the_time_limit_is_for_all_branches_and_periods_together(monkeypatch):
    now, flow = [0.0], single_feeds._Plan._flow

    def slow(self, *a, **k):
        now[0] += 1.0
        return flow(self, *a, **k)

    monkeypatch.setattr(single_feeds.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(single_feeds, "_MOST_SECONDS", 5.0)
    monkeypatch.setattr(single_feeds._Plan, "_flow", slow)
    n = _without_need()
    feeds = site_shortfall.read_loop(n, None, None)[0].feeds
    feeds.plans = feeds.plans * 4
    feeds.rates = {**feeds.rates, ("links", "round"): None}
    feeds.pockets()
    feeds.no_data()
    # Past the limit each period of a branch asks no more than it takes to see that the time is over.
    assert now[0] <= 5.0 + 3 * len(feeds.plans) * len(feeds.rates)


def test_a_stop_ends_the_check(monkeypatch):
    stop, flow, flows = threading.Event(), single_feeds._Plan._flow, []

    def stopping(self, *a, **k):
        flows.append(1)
        if len(flows) == 3:
            stop.set()
        return flow(self, *a, **k)

    monkeypatch.setattr(single_feeds._Plan, "_flow", stopping)
    n = _without_need()
    with pytest.raises(BatchStopped):
        site_shortfall.ready(*site_shortfall.read_loop(n, None, None), stop_event=stop)
    assert len(flows) == 3
    assert _no_search(n, 3.0, stop) == {"status": "aborted"}


def test_a_stopped_check_leaves_the_study_without_a_verdict(monkeypatch):
    search = single_feeds.Feeds.pockets

    def stopped(self, stop_event=None):
        stop_event.set()
        return search(self, stop_event)

    monkeypatch.setattr(single_feeds.Feeds, "pockets", stopped)
    report = _run(_feed(), _pack()).model_dump()
    stage = next(s for s in report["pipeline"]["stages"] if s["stage"] == "mc_certify")
    assert stage["status"] == "aborted", stage
    assert report["sections"]["certification"]["status"] == "not_established"


def test_a_problem_the_solver_refuses_names_the_branch():
    n = _without_need()
    n.add("Bus", "far")
    n.add("Link", "odd", bus0="far", bus1="crit", p_nom=1.0, efficiency=1e300)
    assert "feed" in _named(n)


def test_only_the_first_buses_behind_a_branch_are_stored():
    n = _feed()
    for i in range(8):
        n.add("Bus", f"b{i}" + "x" * 200, eh_critical=False)
        n.add("Line", f"l{i}", bus0="crit", bus1=f"b{i}" + "x" * 200, s_nom=20.0, x=0.1)
        n.add("Load", f"d{i}", bus=f"b{i}" + "x" * 200, p_set=0.1)
    row = next(x for x in _feeds(n)["counted"] if x["name"] == "feed")
    assert (len(row["buses"]), row["n_buses"]) == (5, 9)
    assert max(map(len, row["buses"])) == 80
    row = next(x for x in _feeds(n)["no_data"] if x["name"] == "l0")
    assert (len(row["buses"]), row["n_buses"]) == (1, 1)


def test_a_link_without_data_stands_beside_the_verdict_of_a_site_that_must_stay_on():
    n = _hub()
    n.links.at["crit_feeder", "outage_rate_value"] = 0.0
    n.add("Bus", "shed", carrier="AC")
    n.add("Load", "shed", bus="shed", p_set=1.0)
    n.add("Link", "duct", bus0="island", bus1="shed", p_nom=9.0)
    said = site_shortfall.noted(_site_of(n), {"verdict": "pass"})
    assert said["feeds_note"] == (
        "Taken as never failing: “duct”, which has no usable outage data. The real shortfall can be higher. Enter the "
        "data and run again."
    )
    assert "feeds_note" not in site_shortfall.noted(_site_of(n), {"verdict": "miss"})


def test_only_the_loads_that_go_short_are_named_where_a_way_loses():
    # The hospital's engine carries it and a part of the town.
    n = _feed()
    n.links.at["import_poc", "p_nom"] = 0.0
    n.generators["p_nom"] = [45.0, 0.0]
    n.add("Generator", "own", bus="crit", p_nom=30.0)
    n.add("Bus", "far", carrier="AC")
    n.add("Load", "far", bus="far", p_set=1.0)
    n.add("Link", "lossy", bus0="island", bus1="far", p_nom=5.0, efficiency=0.9)
    assert _named(n)["feed"] == ["far", "island"]


@pytest.mark.parametrize("chosen, typed, solved, want", [
    (False, 7.0, 9.0, 7.0), (True, 7.0, 9.0, 9.0), (True, 7.0, 0.0, np.inf),
    (False, np.nan, 0.0, 0.0), (False, -1.0, 0.0, 0.0), (False, np.inf, 0.0, 0.0),
])  # fmt: skip
def test_the_size_a_branch_counts_with(chosen, typed, solved, want):
    from services.adequacy.single_feeds import _size

    row = {"s_nom_extendable": chosen, "s_nom": typed, "s_nom_opt": solved}
    assert _size(row, "s_nom") == want


def test_a_link_out_of_the_site_is_no_way_round():
    n = _feed()
    grid = n.links.at["import_poc", "bus0"]
    n.add("Link", "export", bus0="crit", bus1=grid, p_nom=50.0)
    assert _named(n) == {"feed": ["crit"]}


def test_a_fuel_plant_is_a_unit_and_no_branch():
    # The simulation draws its outages.
    n = _feed()
    n.remove("Line", "feed")
    n.add("Bus", "gas", carrier="gas")
    n.add("Generator", "well", bus="gas", p_nom=100.0)
    n.add("Link", "chp", bus0="gas", bus1="crit", p_nom=50.0, efficiency=0.5,
          outage_rate_value=0.01, outage_rate_basis="FOR", mttr_hours=8.0)  # fmt: skip
    assert _feeds(n) == {"counted": [], "no_data": []}


@pytest.mark.parametrize("mw, needed", [(15.0, True), (20.0, False)])
def test_a_way_round_carries_its_size_less_its_losses(mw, needed):
    n = _feed()
    n.add("Link", "round", bus0="island", bus1="crit", p_nom=mw, efficiency=0.5)
    assert ("feed" in _named(n)) is needed


def test_a_rate_no_branch_can_have_is_no_data():
    said = _feeds(_feed(rate=7.0))
    assert ([], ["feed"]) == (said["counted"], [f["name"] for f in said["no_data"]])


def test_a_note_goes_when_the_verdict_it_stands_beside_does():
    site = _site_of(_feed(rate=None))
    goal = site_shortfall.noted(site, {"verdict": "pass"})
    assert "“feed”" in goal["feeds_note"]
    assert site_shortfall.noted(site, {**goal, "verdict": "miss"}) == {
        "verdict": "miss"
    }


def test_the_branches_that_are_out_longest_are_named_first():
    said = critical_feeders._hours_listed([(1.0, "a"), (3.0, "b"), (0.5, "e"), (2.0, "d"), (2.0, "c")])  # fmt: skip
    assert said == "“b” (3 h/yr), “c” (2 h/yr), “d” (2 h/yr) and 2 more (1.5 h/yr)"


def test_three_branches_are_all_named():
    said = critical_feeders._hours_listed([(1.0, "a"), (3.0, "b"), (0.01, "c")])
    assert said == "“b” (3 h/yr), “a” (1 h/yr) and “c” (0.01 h/yr)"


@pytest.mark.parametrize(
    "hours, said",
    [
        # (hours of a feeder with a bound only, of a part of the hub, of a branch)
        ((2.0, 0.0, 0.0), ["feeder"]),
        ((0.0, 2.0, 0.0), ["part"]),
        ((0.0, 0.004, 0.0), ["parts"]),  # too short to be named by itself
        ((0.0, 0.0, 2.0), ["branch"]),
        ((0.5, 0.0, 2.0), ["branch"]),  # the feeder alone would leave the goal met
        ((2.0, 0.0, 2.0), ["feeder", "branch"]),
        ((0.0, 0.004, 2.0), ["branch"]),
        ((0.0, 2.0, 2.0), ["part", "branch"]),
        ((2.0, 0.004, 0.0), ["feeder"]),
        ((0.3, 0.3, 0.3), []),
    ],
)
def test_a_held_goal_names_all_that_can_break_it(hours, said):
    year, load = np.array([8760.0]), np.ones(1)
    part, branch = (np.array([h / 8760.0]) for h in hours[1:])
    pockets, parts = [], {}
    if hours[0]:
        pockets.append(critical_feeders.Pocket(["crit"], ["way in"], hours[0] / 8760.0, load, bound=True))  # fmt: skip
    if part[0]:
        pockets.append(
            critical_feeders.Pocket(["ward"], [], 0.0, load, bound=True, unmet=part)
        )
        parts = {
            "short": [
                {"buses": ["ward"], "links": [], "lole_h": hours[1], "no_data": []}
            ]
        }
    if branch[0]:
        pockets.append(
            critical_feeders.Pocket(
                ["town"], ["cable"], 0.0, load, bound=True, unmet=branch, branch="lines"
            )
        )
    # The simulation's own upper end leaves this much room.
    room = 0.002 if hours[1] == 0.004 and not hours[0] and not hours[2] else 1.0
    verdict, note, held = critical_feeders.bounded_verdict(
        "pass",
        None,
        hi=10.0 - room,
        pockets=pockets,
        rows=[],
        weights=year,
        target_h=10.0,
        years=1.0,
        short=parts,
    )
    marks = {
        "feeder": "behind “way in”",
        "part": "“ward”",
        "parts": "Parts of the hub",
        "branch": "depend on “cable”",
    }
    assert (verdict, held is None) == (
        ("inconclusive", False) if said else ("pass", True)
    )
    want = set(said) | ({"part"} if "parts" in said else set())
    assert {k for k, mark in marks.items() if mark in (note or "")} == want, note


@pytest.mark.parametrize("efficiency", [1.0, 0.95])
def test_a_branch_whose_outage_leaves_another_load_short_is_named(efficiency):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=24, freq="h"))
    n.add("Bus", list("ABCD"), carrier="AC", v_nom=20.0)
    n.add("Generator", ["at_a", "at_c"], bus=["A", "C"], p_nom=[10.5, 10.6])
    n.add("Load", ["b", "d"], bus=["B", "D"], p_set=10.0)
    n.add("Link", ["feed", "c_b", "c_d"], bus0=["A", "C", "C"], bus1=["B", "B", "D"], p_nom=20.0,
          efficiency=[1.0, 1.0, efficiency])  # fmt: skip
    n.links.loc["feed", ["outage_rate_value", "outage_rate_basis", "mttr_hours"]] = [0.01, "FOR", 8.0]  # fmt: skip
    named = _named(n)
    assert named["feed"] == (["B"] if efficiency == 1.0 else ["D"])
    # With supply for both without it, nothing depends on it.
    n.generators.at["at_c", "p_nom"] = 30.0
    assert "feed" not in _named(n)
    # And short with it too, the site lacks more without it.
    n.generators["p_nom"] = [9.0, 9.0]
    assert "feed" in _named(n)


@pytest.mark.parametrize("written", [False, True])
@pytest.mark.parametrize("kind", ["Line", "Transformer"])
def test_a_branch_of_a_type_counts_before_a_solve_has_written_its_figures(
    kind, written
):
    n = _feed()
    n.remove("Line", "feed")
    if kind == "Line":
        n.add("Line", ["feed", "round"], bus0="island", bus1="crit", length=[1.0, 9.0], s_nom=[20.0, 9.9],
              type="149-AL1/24-ST1A 110.0")  # fmt: skip
        named = ["feed"]
    else:
        n.add(
            "Transformer", "feed", bus0="island", bus1="crit", type="40 MVA 110/20 kV"
        )
        n.add("Transformer", "small", bus0="island", bus1="crit", s_nom=1.0, x=0.1)
        named = ["feed"]
    if written:
        n.calculate_dependent_values()
    before = n.lines.copy(), n.transformers.copy()
    assert [f[0] for f in _uncounted(n)] == named
    pd.testing.assert_frame_equal(n.lines, before[0])
    pd.testing.assert_frame_equal(n.transformers, before[1])


def test_a_type_nobody_knows_leaves_the_typed_figures():
    n = _feed("Transformer")
    n.transformers.at["feed", "type"] = "no such type"
    assert "feed" in _named(n)


@pytest.mark.parametrize("with_pack", [False, True])
def test_a_point_of_the_front_leaves_the_check_out(monkeypatch, with_pack):
    """Its record doesn't read the result, and on a meshed site the check takes minutes for each point."""
    from services.adequacy import front, single_feeds

    n = _feed()
    ran = []
    pockets = single_feeds.Feeds.pockets
    monkeypatch.setattr(single_feeds.Feeds, "pockets", lambda self, *a: ran.append(1) or pockets(self, *a))  # fmt: skip
    record, error = front._mc_point(n, None, threading.RLock(), _pack() if with_pack else None, 50, 1)  # fmt: skip
    assert error is None and record["lole_hours"] is not None
    assert not ran
    _site_of(n)
    assert ran
