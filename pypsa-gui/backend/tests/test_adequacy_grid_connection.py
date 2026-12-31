# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""BATTERY-RELIEF-2 on networks: which Links are the grid connection, what the project states about a battery's control
and the figure beside. The rule itself: ``test_adequacy_battery_relief.py``.
"""

import dataclasses
import functools
import json

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy import elcc, link_supply
from services.adequacy import mc as M
from services.adequacy.coupling import snapshot_hash
from services.adequacy.enough_draws import _with_beside, draw_plan
from services.adequacy.grid_connection import battery_field, either_h, span_both
from services.adequacy.occurrence import OutageRateError


def _site(
    links=(("a", 60.0), ("b", 60.0)),
    load=80.0,
    control=None,
    tag="eh_role",
    q=0.05,
    hours=168,
):
    n = pypsa.Network(snapshots=pd.date_range("2030-01-01", periods=hours, freq="h"))
    for c in ("AC", "gas", "grid", "battery"):
        n.add("Carrier", c)
    n.add("Bus", ["grid", "site"], carrier="AC")
    n.add("Load", "it", bus="site", p_set=load)
    n.add("Generator", "supply", bus="grid", carrier="grid", p_nom=500.0)
    for name, mw in links:
        n.add("Link", name, bus0="grid", bus1="site", carrier="AC", p_nom=mw)
    n.add(
        "StorageUnit", "bess", bus="site", carrier="battery", p_nom=25.0, max_hours=80.0
    )
    for c, v in {
        "outage_rate_value": q,
        "outage_rate_basis": "FOR",
        "mttr_hours": 6.0,
    }.items():
        n.links[c] = v
    if tag == "eh_role":
        n.links["eh_role"] = "grid_import"
    elif tag == "eh_poc":
        n.buses["eh_poc"] = [True, False]
    for column, value in (control or {}).items():
        n.storage_units[column] = [value]
    return n


STATED = {
    "relief_control": "automatic", "relief_protects": '["a", "b"]', "relief_response_s": 2.0,
    "relief_failure_on_demand": 0.01, "relief_source": "site test",
}  # fmt: skip


def _fleet(n, **kw):
    return link_supply.sampled_fleet(n, **kw)


def _uses(inputs):
    return [(u.battery, u.use, u.code) for u in inputs.battery_uses]


def _mc(inputs, **kw):
    return M.mc_adequacy(inputs, draws=200, max_draws=400, seed=1, **kw)


# ── the connection ─────────────────────────────────────────────────────────


def test_two_import_links_are_the_connections_and_the_battery_is_held():
    inp = _fleet(_site())
    assert M.connection_names(inp) == ("a", "b") and not inp.connection_unknown
    assert _uses(inp) == [("bess", "held", "no_control_stated")]


def test_a_link_without_outage_data_never_fails():
    n = _site()
    n.links.loc["b", ["outage_rate_value", "mttr_hours"]] = np.nan
    n.links.loc["b", "outage_rate_basis"] = ""
    inp = _fleet(n)
    assert M.connection_names(inp) == ("a", "b")
    assert [name for name, _mw in inp.import_firm] == ["b"]


@pytest.mark.parametrize("change, causes", [
    (lambda n: n.add("Line", "tie", bus0="grid", bus1="site", x=0.1, s_nom=10.0), [("not_separating", ("a", "b"), "tie")]),
    (lambda n: n.remove("Link", ["a", "b"]), [("no_link", ("supply",), "")]),
    (lambda n: (n.remove("Link", ["a", "b"]), n.remove("Generator", "supply"),
                n.buses.__setitem__("eh_poc", [True, False])), [("no_link", ("grid",), "")]),
])  # fmt: skip
def test_a_connection_the_app_cannot_place_holds_the_battery(change, causes):
    n = _site()
    change(n)
    inp = _fleet(n)
    assert list(inp.connection_unknown) == causes
    assert _uses(inp) == [("bess", "connection_unknown", "connection_unknown")]


@pytest.mark.parametrize("change", [
    lambda n: (n.remove("Link", ["a", "b"]), n.remove("Generator", "supply")),
    lambda n: n.links.__setitem__("p_nom", 0.0),
])  # fmt: skip
def test_no_sign_of_a_connection_or_none_with_a_size_is_off_the_grid(change):
    n = _site()
    change(n)
    n.add("Generator", "genset", bus="site", carrier="gas", p_nom=80.0)
    for c, v in {
        "outage_rate_value": 0.05,
        "outage_rate_basis": "FOR",
        "mttr_hours": 6.0,
    }.items():
        n.generators[c] = np.where(n.generators.index == "genset", v, None)
    inp = _fleet(n)
    assert not inp.connection_unknown
    assert _uses(inp) == [("bess", "off_grid", None)]
    assert _mc(inp)["lole_hours"] == _mc(inp, battery_help=True)["lole_hours"]


def test_a_microgrid_is_no_grid_unit():
    n = _site()
    n.remove("Link", ["a", "b"])
    n.generators.loc["supply", "carrier"] = "microgrid diesel"
    assert not _fleet(n).connection_unknown


def _words(inputs):
    return _mc(inputs)["batteries"]["notes"]


def test_the_words_say_what_hides_the_connection_and_what_settles_it():
    n = _site()
    n.add("Line", "line_3", bus0="site", bus1="grid", x=0.1, s_nom=10.0)
    first, cause = _words(_fleet(n))
    assert "can't tell which connection limits this site" in first and "“bess”" in first
    assert cause.endswith(
        "“line_3” also joins the two sides. Check whether “line_3” belongs there."
    )
    n.remove("Line", "line_3")
    n.add("Bus", "way", carrier="AC")
    n.add(
        "Line",
        ["l1", "l2"],
        bus0=["grid", "way"],
        bus1=["way", "site"],
        x=0.1,
        s_nom=10.0,
    )
    assert "another line, transformer or link also joins" in _words(_fleet(n))[1]


def test_a_link_known_by_its_carrier_only_is_not_trusted():
    from models.energy_hub import ImportOverlaySpec
    from services.adequacy.eh_stages import hub_fleet_scope

    n = _site(links=(("a", 60.0),), tag=None)
    inp = link_supply.assemble_fleet(n, hub_fleet_scope(n, ImportOverlaySpec()))
    assert inp.connection_unknown == (("carrier_only", ("a",), ""),)
    assert _words(inp)[1].endswith("If it is, set its role to “Grid import”.")
    # The page folds the first ``rule_notes`` sentences: here they say what the user has to settle.
    assert battery_field(inp)["batteries"]["rule_notes"] == 0
    assert battery_field(_fleet(_site()))["batteries"]["rule_notes"] == 2


def test_an_import_link_left_out_for_its_data_is_named_beside_a_usable_one():
    from services.adequacy.eh_stages import hub_fleet_scope
    from models.energy_hub import ImportOverlaySpec

    n = _site()
    n.links.loc["b", ["outage_rate_value", "mttr_hours"]] = np.nan
    n.links.loc["b", "outage_rate_basis"] = ""
    boundary = {"import_links": ["a", "b"], "removed_buses": ["grid"],
                "excluded_import_links": [{"link": "b", "reason": "no data"}]}  # fmt: skip
    inp = link_supply.assemble_fleet(
        n, hub_fleet_scope(n, ImportOverlaySpec(), boundary=boundary)
    )
    assert inp.connection_unknown == (("no_outage_data", ("b",), ""),)
    assert _words(inp)[1] == "Enter the outage data of “b”: it has none."


# ── one cable or transformer as two Links ──────────────────────────────────


@pytest.mark.parametrize("tag", ["eh_role", "eh_poc"])
def test_one_connection_drawn_as_two_links_gives_one_result(tag):
    """100 MW as one Link, and as a pair of transformer Links that are one connection."""
    one = _mc(_fleet(_site(links=(("a", 100.0),), load=90.0, tag=tag)))
    pair = _site(links=(("a", 60.0), ("b", 40.0)), load=90.0, tag=tag)
    assert _mc(_fleet(pair))["lole_hours"] > 1.5 * one["lole_hours"]
    pair.links["physical_connection"] = "transformer 1"
    inp = _fleet(pair)
    assert [u.name for u in inp.units if u.name.startswith("link:")] == ["link:a"]
    assert _mc(inp)["lole_hours"] == one["lole_hours"] > 0.0


def test_two_statements_about_one_connection_are_refused_by_name():
    n = _site()
    n.links["physical_connection"] = "cable 1"
    n.links.loc["b", "mttr_hours"] = 12.0
    with pytest.raises(
        OutageRateError,
        match="“a” and “b” are entered as one connection .“cable 1”., but their outage",
    ):
        _fleet(n)
    n.links.loc["b", "mttr_hours"] = 6.0
    n.add("Bus", "grid 2", carrier="AC")
    n.add("Generator", "supply 2", bus="grid 2", carrier="grid", p_nom=500.0)
    n.links.loc["b", "bus0"] = "grid 2"
    with pytest.raises(OutageRateError, match="do not join the same two buses"):
        _fleet(n)


def _scope(n):
    return link_supply.loop_scope(n)


def test_only_the_links_with_the_same_text_become_one_unit_with_their_sizes_added():
    n = _site(links=(("a", 60.0), ("b", 40.0), ("c", 30.0), ("d", 20.0)))
    n.links["physical_connection"] = ["cable 1", "cable 1", "", ""]
    scope = _scope(n)
    assert {u.name: u.capacity_mw for u in scope.import_units} == {
        "link:a": 100.0, "link:c": 30.0, "link:d": 20.0,
    }  # fmt: skip
    drawn = {m.name: m.as_payload().get("drawn_with", "own") for m in scope.link_models}
    assert drawn == {"a": "own", "b": "a", "c": "own", "d": "own"}


def test_one_connection_without_outage_data_needs_no_joining():
    n = _site()
    n.links["physical_connection"] = "cable 1"
    n.links[["outage_rate_value", "mttr_hours"]] = np.nan
    n.links["outage_rate_basis"] = ""
    scope = _scope(n)
    assert scope.import_units == [] and scope.import_firm_mw.max() == 120.0


def test_the_event_with_the_grid_counts_once_for_one_connection():
    """Two Links of one cable carry the same event; a third one keeps its own."""
    n = _site(links=(("a", 60.0), ("b", 40.0), ("c", 30.0)))
    n.links["physical_connection"] = ["cable 1", "cable 1", ""]
    n.links["common_mode_rate"] = [0.02, 0.02, 0.03]
    n.links["common_mode_mttr_hours"] = 6.0
    events = {e["link"]: (e["applied"], e["reason"]) for e in _scope(n).common_mode}
    assert events == {
        "a": (True, None),
        "b": (False, "the same connection as a, whose event counts"),
        "c": (True, None),
    }
    # An event without a repair time would be left out: refused (E4-12).
    n.links["common_mode_mttr_hours"] = np.nan
    with pytest.raises(
        OutageRateError,
        match="links “a”, “b” and “c” have a rate for outages they share",
    ):
        _scope(n)
    n.links["common_mode_mttr_hours"] = [6.0, 12.0, 6.0]
    with pytest.raises(OutageRateError, match="failures together with the grid differ"):
        _scope(n)


def test_a_connection_text_on_one_link_moves_nothing():
    n = _site()
    before = _mc(_fleet(n))
    n.links["physical_connection"] = ["cable 1", ""]
    assert _mc(_fleet(n)) == before


def test_the_result_says_which_links_count_as_separate_connections():
    """Without the text that joins two Links, the user has to see that each one counts by itself."""
    note = (
        "The study counts “a” and “b” as separate connections, so one can fail while the other still works. If they "
        "are one cable or transformer, the supply is less reliable than this result says. If so, enter the same "
        "text as “Physical connection” on each of them and run the study again."
    )
    n = _site()
    assert _words(_fleet(n)).count(note) == 1
    n.links["physical_connection"] = "cable 1"
    assert not any("separate connections" in x for x in _words(_fleet(n)))
    # Nothing to tell apart: one connection, or none of them ever fails.
    n = _site(links=(("a", 60.0),))
    assert not any("separate connections" in x for x in _words(_fleet(n)))
    n = _site()
    n.links[["outage_rate_value", "mttr_hours"]] = np.nan
    n.links["outage_rate_basis"] = ""
    assert not any("separate connections" in x for x in _words(_fleet(n)))
    # The connection itself is not known, or no battery is counted beside it.
    n = _site()
    n.add("Line", "tie", bus0="grid", bus1="site", x=0.1, s_nom=10.0)
    assert not any("separate connections" in x for x in _words(_fleet(n)))
    n = _site()
    n.storage_units["eh_bess_role"] = "load_side"
    assert not any("separate connections" in x for x in _words(_fleet(n)))


# ── the stated control ─────────────────────────────────────────────────────


@pytest.mark.parametrize("change, use, code, words", [
    ({}, "controlled", None, None),
    ({"relief_control": "none"}, "held", "no_control", "has no automatic control"),
    ({"relief_control": ""}, "held", "no_control_stated", "No automatic control is stated"),
    ({"relief_failure_on_demand": np.nan}, "held", "control_incomplete", "the chance that its control fails"),
    ({"relief_failure_on_demand": 1.5}, "held", "control_incomplete", "the chance that its control fails"),
    ({"relief_response_s": 61.0}, "held", "control_incomplete", "the start time"),
    ({"relief_response_s": 0.0}, "held", "control_incomplete", "the start time"),
    ({"relief_protects": ""}, "held", "control_incomplete", "the connections its control watches"),
    ({"relief_protects": '["a", "old"]'}, "held", "control_incomplete", "watches “old”"),
    ({"relief_protects": "a, b"}, "held", "control_incomplete", "the connections its control watches"),
    ({"relief_protects": '{"a": 1}'}, "held", "control_incomplete", "the connections its control watches"),
    ({"relief_protects": '["a", 3]'}, "held", "control_incomplete", "the connections its control watches"),
    ({"relief_protects": '["a"]'}, "held", "connection_not_watched", "does not watch “b”"),
])  # fmt: skip
def test_a_statement_counts_only_when_it_is_complete(change, use, code, words):
    (got,) = _fleet(_site(control={**STATED, **change})).battery_uses
    assert (got.use, got.code) == (use, code)
    assert got.reason is None if words is None else words in got.reason


def test_the_name_of_one_link_covers_its_whole_connection():
    n = _site(control={**STATED, "relief_protects": '["b"]'})
    n.links["physical_connection"] = "cable 1"
    (got,) = _fleet(n).battery_uses
    assert got.use == "controlled"


def test_a_load_side_battery_is_named_as_not_counted():
    n = _site()
    n.storage_units["eh_bess_role"] = "load_side"
    inp = _fleet(n)
    assert _uses(inp) == [("bess", "not_counted", "ups")]


# ── hashes and replays ─────────────────────────────────────────────────────


def test_the_hashes_follow_the_control_and_the_connection():
    def keys(inp):
        return snapshot_hash(inp), elcc.baseline_key(
            inp, draws=10, seed=1, cov_target=0.1, max_draws=10, batch=10
        )

    base = _fleet(_site())
    seen = [keys(base)]
    seen.append(keys(_fleet(_site(control=STATED))))
    seen.append(
        keys(_fleet(_site(control={**STATED, "relief_failure_on_demand": 0.5})))
    )
    seen.append(
        keys(dataclasses.replace(base, connection_unknown=(("no_link", ("x",), ""),)))
    )
    seen.append(keys(dataclasses.replace(base, import_idx=())))
    for column in zip(*seen):
        assert len(set(column)) == len(seen)
    # Off the grid the keys are what they always were: nothing is added.
    assert M.relief_key(dataclasses.replace(base, import_idx=())) == b""


def test_the_figure_beside_is_the_same_run_with_the_batterys_help():
    inp = _fleet(_site())
    got = _mc(inp, beside=True)
    want = _mc(inp, battery_help=True, cov_target=-1.0)
    beside = got["batteries"]["beside"]
    assert got["batteries"]["matters"] is True and beside["id"] == "battery_help"
    assert got["n_samples"] == want["n_samples"] == 400
    for k in ("lole_hours", "lole_ci", "eue_mwh", "eue_ci", "by_period"):
        assert beside[k] == want[k]
    assert beside["lole_hours"] < got["lole_hours"]
    assert {k: v for k, v in _mc(inp).items() if k != "batteries"} == {
        k: v for k, v in got.items() if k != "batteries"
    }
    assert span_both(got) is got and either_h(got) is None


def test_with_a_control_the_figure_beside_is_without_it():
    got = _mc(_fleet(_site(control=STATED)), beside=True)
    held = _mc(_fleet(_site()))
    assert got["batteries"]["beside"]["id"] == "without_control"
    assert (
        got["batteries"]["beside"]["lole_hours"]
        == held["lole_hours"]
        > got["lole_hours"]
    )


def test_without_a_difference_there_is_no_figure_beside():
    got = _mc(_fleet(_site(load=60.0, links=(("a", 60.0),))), beside=True)["batteries"]
    assert got["matters"] is False and "beside" not in got


def test_an_unknown_connection_spans_both_and_decides_only_what_both_agree_on():
    n = _site()
    n.add("Generator", "genset", bus="site", carrier="gas", p_nom=70.0)
    for c, v in {
        "outage_rate_value": 0.05,
        "outage_rate_basis": "FOR",
        "mttr_hours": 6.0,
    }.items():
        n.generators[c] = np.where(n.generators.index == "genset", v, None)
    n.remove("Link", ["a", "b"])
    n.add("Line", "tie", bus0="grid", bus1="site", s_nom=500.0, x=0.1)
    n.generators.loc["supply", "carrier"] = "gas"
    n.buses["eh_poc"] = [True, False]
    n.loads.loc["it", "p_set"] = 60.0
    n.generators.loc["supply", "p_nom"] = 45.0
    for c, v in {
        "outage_rate_value": 0.05,
        "outage_rate_basis": "FOR",
        "mttr_hours": 6.0,
    }.items():
        n.generators[c] = v
    got = _mc(_fleet(n), beside=True)
    both = span_both(got)
    beside = got["batteries"]["beside"]
    assert beside["lole_hours"] < got["lole_hours"]
    assert both["lole_ci"] == [
        min(got["lole_ci"][0], beside["lole_ci"][0]),
        max(got["lole_ci"][1], beside["lole_ci"][1]),
    ]
    between = (beside["lole_hours"] + got["lole_hours"]) / 2

    def verdict(goal):
        """Each result is drawn until it is decided by itself."""
        return draw_plan(lambda hub, _areas, **kw: M.mc_adequacy(hub, **kw), _fleet(n), goal,
                         first=200, seed=1, limit=16_000, either=True)["goal"]  # fmt: skip

    assert (
        verdict(between)["verdict"] == "not_confident"
        and verdict(between)["settle_draws"] is None
    )
    assert verdict(beside["lole_hours"] / 2)["verdict"] == "miss"
    assert verdict(got["lole_ci"][1] * 2)["verdict"] == "pass"


# ── what a review of the branch found ──────────────────────────────────────


@pytest.mark.parametrize("links, watches, use", [
    ((("a", 0.0),), ["a"], "off_grid"),
    ((("a", 60.0), ("b", 0.0)), ["b"], "held"),
])  # fmt: skip
def test_a_control_on_a_connection_out_of_use_is_read(links, watches, use):
    n = _site(links=links, control={**STATED, "relief_protects": json.dumps(watches)})
    (battery,) = _fleet(n).battery_uses
    assert battery.use == use
    if use == "held":
        assert (
            battery.code == "connection_not_watched"
            and "does not watch “a”" in battery.reason
        )


def test_a_battery_names_the_class_that_holds_its_fields():
    """The page opens the battery's form from it."""
    from services.solver.split_storage import migrate_storage_unit

    def component(n):
        (use,) = battery_field(_fleet(n))["batteries"]["uses"]
        return use["component"]

    split = _site()
    migrate_storage_unit(split, "bess")
    assert component(_site()) == "StorageUnit" and component(split) == "Store"


def test_a_connection_without_capacity_is_named():
    inp = _fleet(_site(links=(("a", 0.0),)))
    (note,) = battery_field(inp)["batteries"]["notes"]
    assert note.startswith(
        "“a” has no capacity in any hour. The site is treated as off the grid"
    )


@pytest.mark.parametrize("other", [60.0, 0.0])
def test_a_connection_that_nothing_can_feed_is_named(other):
    """A capacity is there; what lacks is the supply behind it."""
    n = _site(links=(("a", 60.0), ("b", other)))
    n.remove("Generator", "supply")
    inp = _fleet(n)
    assert _uses(inp) == [("bess", "off_grid", "connection_not_fed")]
    (note,) = battery_field(inp)["batteries"]["notes"]
    why = "brings nothing: no supply on the grid side has an open connection to “grid”."
    second = f"“b” {why}" if other else "“b” has no capacity in any hour."
    assert note == (
        f"“a” {why} {second} The site is treated as off the grid, so “bess” counts in full. If the grid does supply "
        "this site, add its supply or open the connection on its way."
    )


def _hidden(lole, ci, other, other_ci):
    row = lambda h, c: {"lole_hours": h, "lole_ci": c, "eue_mwh": h, "eue_ci": c}  # noqa: E731
    beside = {
        "id": "battery_help",
        **row(other, other_ci),
        "by_period": {"ALL": row(other, other_ci)},
    }
    batteries = {
        "connection_unknown": [{"cause": "no_link"}],
        "matters": True,
        "uses": [],
        "beside": beside,
    }
    return {
        **row(lole, ci),
        "by_period": {"ALL": row(lole, ci)},
        "batteries": batteries,
        "n_samples": 400,
        "event_h": 5.0,
    }


def _decided(run, target):
    """``run`` with the goal block of a study, each of its results decided by its own range."""

    def one(res):
        low, high = res["lole_ci"]
        word = "pass" if high <= target else "miss" if low > target else "not_confident"
        goal = {"verdict": word, "confident": word == "pass", "range_h": [low, high],
                "settle_draws": None, "settle_reason": None}  # fmt: skip
        return {**res, "goal": goal}

    def once(simulate):
        second = isinstance(simulate, functools.partial)
        return one({**run, **run["batteries"]["beside"]} if second else run)

    return _with_beside(M.mc_adequacy, once, lambda res: res)


def test_the_goal_of_a_run_reads_the_range_over_both_results():
    from services.adequacy.mc_loop_runner import _goal_block

    goal = {"value": 2.0, "source": "project"}
    run = _hidden(1.9, [1.7, 1.99], 1.8, [1.4, 2.4])
    assert _goal_block(_decided(run, 2.0), goal, 2.0)["verdict"] == "not_confident"
    run = _hidden(1.9, [1.7, 1.99], 1.8, [1.4, 1.95])
    assert _goal_block(_decided(run, 2.0), goal, 2.0)["verdict"] == "pass"


def test_a_stopped_run_without_the_other_result_decides_no_goal():
    from services.adequacy.mc_loop_runner import _goal_block

    run = _hidden(15.8, [15.0, 16.0], 0.4, [0.1, 0.9])
    del run["batteries"]["beside"]
    goal = {"value": 3.0, "source": "project"}
    got = _goal_block(_decided(run, 3.0), goal, 3.0)
    assert got["verdict"] == "not_confident" and "stopped" in got["settle_reason"]
    assert got["undecided_by_battery"] is True
    run["batteries"]["matters"] = False
    assert _goal_block(_decided(run, 3.0), goal, 3.0)["verdict"] == "miss"


@pytest.mark.parametrize("one, two", [(True, True), (True, False), (False, True)])
def test_without_a_goal_both_results_have_to_be_precise(one, two):
    """A stop of either is one of the run; the ranges span both."""
    run = _hidden(1.9, [1.7, 2.0], 0.4, [0.1, 0.9])

    def once(simulate):
        second = isinstance(simulate, functools.partial)
        said = {
            "precise": two if second else one,
            "stopped": not (two if second else one),
        }
        return {**run, **(run["batteries"]["beside"] if second else {}), **said}

    got = _with_beside(M.mc_adequacy, once, lambda res: res)
    assert "goal" not in got
    assert (got["precise"], got["stopped"]) == (one and two, not (one and two))
    assert list(got["lole_ci"]) == [0.1, 2.0]
    # Stopped before the second result: no verdict to take back, only the mark.
    del run["batteries"]["beside"]
    assert _with_beside(M.mc_adequacy, once, lambda res: res)["stopped"] is True


def test_the_result_beside_is_of_the_draws_of_the_run_itself():
    """An extra run for a rare outage asks for no result beside, and its draws are not the run's."""
    asked, told = [], []

    def simulate(_hub, _sides, *, beside, **sampling):
        asked.append(beside)
        return {"n_samples": 700 if "until" in sampling else 2000}

    def once(sim):
        res = sim(None, (), until=object())
        sim(None, (), draws=2000)
        return {**res, "batteries": {"beside": {"lole_hours": 1.0}}}

    def with_pockets(res):
        told.append(res["n_samples"])
        return {**res, "lole_hours": 3.0}

    got = _with_beside(simulate, once, with_pockets)
    assert (asked, told) == ([True, False], [700])
    assert got["batteries"]["beside"] == {"lole_hours": 3.0}


def test_two_equal_results_leave_no_figure_beside():
    # Short in every hour: the battery is empty after the first ones, with its help and without.
    n = _site(load=160.0)
    n.storage_units["max_hours"] = 1e-6
    got = _mc(_fleet(n), beside=True)["batteries"]
    assert got["matters"] is False and "beside" not in got


def test_one_connection_with_two_common_mode_statements_is_refused():
    from services.adequacy.occurrence import OutageRateError

    n = _site()
    n.links["physical_connection"] = "cable 1"
    n.links["common_mode_rate"], n.links["common_mode_mttr_hours"] = (
        [0.01, 0.05],
        [10.0, 100.0],
    )
    with pytest.raises(OutageRateError, match="failures together with the grid"):
        _fleet(n)
    n.links["common_mode_rate"], n.links["common_mode_mttr_hours"] = 0.01, 10.0
    assert _fleet(n)


def test_one_physical_connection_moves_the_fingerprint_and_marks_an_older_study():
    from services.adequacy.engine_revision import ENGINE_KEY, outdated
    from services.adequacy.portfolio import network_fingerprint

    n = _site()
    n.remove("StorageUnit", "bess")
    plain = network_fingerprint(n)
    n.links["physical_connection"] = ""
    assert network_fingerprint(n) == plain
    record = {"study": "eh_study", ENGINE_KEY: 6, "report": {"mc_lole_h": 1.0}}
    assert outdated(record, n) is False
    n.links["physical_connection"] = "cable 1"
    assert network_fingerprint(n) != plain and outdated(record, n) is True


def test_a_long_list_of_names_is_cut_and_counted():
    from services.adequacy.grid_connection import _quoted

    assert _quoted("abcde") == "“a”, “b”, “c”, “d” and “e”"
    assert _quoted(iter("abcdefg")) == "“a”, “b”, “c”, “d”, “e” and 2 more"


def test_a_connection_is_looked_for_where_there_is_no_generator():
    from services.adequacy.grid_connection import _grid_units

    n = _site()
    n.remove("Generator", "supply")
    assert _grid_units(n, {"grid", "site"}) == []


def test_import_links_that_do_not_separate_and_have_no_size_hide_nothing():
    n = _site(links=(("a", 0.0), ("b", 0.0)))
    n.add("Line", "around", bus0="grid", bus1="site", s_nom=10.0, x=0.1)
    assert _fleet(n).connection_unknown == ()


def test_many_batteries_are_cut_with_their_true_number():
    from services.adequacy.grid_connection import BatteryUse, _notes, shortened

    uses = [BatteryUse(f"b{i}", "held", "no_control_stated", f"No automatic control is stated for “b{i}”.")
            for i in range(30)]  # fmt: skip
    notes = _notes(uses, ())
    assert len([x for x in notes if x.startswith("No automatic")]) == 10
    assert "20 more batteries are not counted at the grid connection either." in notes
    whole = {
        "a": [{"batteries": {"uses": [u.as_payload() for u in uses], "notes": []}}],
        "b": 1,
    }
    short = shortened(whole)["a"][0]["batteries"]
    assert len(short["uses"]) == 25 and short["uses_total"] == 30
    assert len(whole["a"][0]["batteries"]["uses"]) == 30
    small = {"batteries": {"uses": [u.as_payload() for u in uses[:25]]}}
    assert shortened(small) is small


def test_the_note_says_what_the_range_covers_only_where_it_covers_both():
    from services.adequacy.grid_connection import with_range_note

    held = {"battery": "b", "use": "unknown"}
    base = {
        "uses": [held],
        "connection_unknown": [{"cause": "no_link"}],
        "notes": ["first", "last"],
    }
    assert (
        with_range_note(base) is base
    )  # the run was stopped, or both results are equal
    got = with_range_note({**base, "beside": {"id": "battery_help"}})["notes"]
    one = "The range goes from the result with the battery's help to the result without it."
    assert got == ["first", one, "last"]
    two = with_range_note(
        {**base, "beside": {"id": "battery_help"}, "uses": [held, held]}
    )["notes"][1]
    assert two == one.replace("battery's", "batteries'")
    known = {**base, "beside": {"id": "battery_help"}, "connection_unknown": []}
    assert with_range_note(known) is known


@pytest.mark.parametrize("use, one, two", [
    ("held", "1 more battery is not counted at the grid connection either.",
     "2 more batteries are not counted at the grid connection either."),
    ("controlled", "1 more battery counts through its own automatic control.",
     "2 more batteries count, each through its own automatic control."),
])  # fmt: skip
def test_the_batteries_past_the_tenth_are_counted_in_words(use, one, two):
    from services.adequacy.grid_connection import BatteryUse, _notes

    def notes(count):
        return _notes(
            [
                BatteryUse(f"b{i}", use, None, "x", (), 0.1, "test")
                for i in range(count)
            ],
            (),
        )

    assert (
        one in notes(11)
        and two in notes(12)
        and not any(" more batter" in x for x in notes(10))
    )


def test_several_strange_or_left_out_names_read_in_the_plural():
    from services.adequacy.grid_connection import _cause_text, check_protected

    with pytest.raises(
        ValueError, match="“x” and “y” are no grid connections of this site"
    ):
        check_protected(_site(), ["x", "y"])
    n = _site(control={**STATED, "relief_protects": '["x", "y"]'})
    assert (
        "which are no grid connections of this site" in _fleet(n).battery_uses[0].reason
    )
    assert _cause_text("left_out", ["b", "c"], "") == (
        "The study can't count “b” and “c” as grid connections, because their yearly energy is limited."
    )


def test_the_notes_state_the_order_where_only_the_chance_to_fail_differs():
    from services.adequacy.grid_connection import RULE_NOTES, BatteryUse, _notes

    def notes(*fails):
        return _notes([BatteryUse(f"b{i}", "controlled", None, "x", (), q, "test") for i, q in enumerate(fails)], ())  # fmt: skip

    order = (
        "The fullest battery is taken to cover the planned use first. While the automatic control of a battery has "
        "failed to start, the batteries whose control fails more often come first, so that the others stay free for a "
        "failure."
    )
    assert notes(0.1, 0.01)[RULE_NOTES] == order
    assert order not in notes(0.1) and order not in notes(0.1, 0.1)


def test_the_notes_on_controls_say_what_is_assumed():
    from services.adequacy.grid_connection import RULE_NOTES, BatteryUse, _notes

    def notes(*uses):
        return _notes(
            [
                BatteryUse(f"b{i}", use, None, "x", (), 0.1, "test")
                for i, use in enumerate(uses)
            ],
            (),
        )

    start = "The start time is not compared with how long the connection can carry an overload."
    apart = "The app assumes that the controls of “b0” and “b1” fail independently of each other."
    assert start not in notes("held") and start in notes("controlled")
    assert apart not in notes("controlled") and apart in notes(
        "controlled", "controlled"
    )
    first = (
        "Batteries without an automatic control are taken to cover the planned use first, so that the others stay free "
        "for a failure."
    )
    # Right after the rule itself, so that the page never folds it.
    assert notes("held", "controlled")[RULE_NOTES] == first
    assert first not in notes("held", "held") + notes("controlled", "controlled")
    alone = "The study assumes that the site can then run on its own;"
    assert notes("held")[1].startswith(alone) and not any(
        alone in x for x in notes("off_grid")
    )


def test_without_a_battery_that_counts_there_is_nothing_to_say():
    from services.adequacy.grid_connection import BatteryUse, _notes

    assert _notes([BatteryUse("ups", "not_counted", "ups", "x")], ()) == []
    n = _site()
    n.remove("StorageUnit", "bess")
    assert battery_field(_fleet(n)) == {}


def test_a_grid_sign_is_a_real_generator_on_a_bus_of_the_site():
    from services.adequacy.grid_connection import _grid_units

    n = _site()
    assert _grid_units(n, {"grid", "site"}) == ["supply"]
    assert _grid_units(n, {"site"}) == []
    n.generators.loc["supply", "p_nom"] = 0.0
    assert _grid_units(n, {"grid"}) == []


def test_the_stored_list_is_sorted_and_names_each_once():
    from services.adequacy.grid_connection import protected_text

    assert protected_text(["b", "a", "b"]) == '["a", "b"]' and protected_text([]) == ""


def test_one_connection_with_two_outage_rates_is_refused():
    n = _site()
    n.links["physical_connection"] = "cable 1"
    n.links["outage_rate_value"] = [0.05, 0.01]
    with pytest.raises(
        OutageRateError, match="“a” and “b” .* their outage data differ"
    ):
        _fleet(n)


@pytest.mark.parametrize("first, second", [(2.0, 2.9), (2.9, 2.0)])
def test_a_goal_is_judged_on_the_worse_of_two_results(first, second):
    got = _decided(_hidden(first, [1.8, 3.4], second, [1.8, 3.4]), 3.0)["goal"]
    assert got["verdict"] == "not_confident"


@pytest.mark.parametrize("first, second", [(3.0, 2.9), (2.9, 3.0)])
def test_a_result_exactly_at_the_goal_agrees_with_one_below_it(first, second):
    got = _decided(_hidden(first, [2.8, 3.4], second, [2.8, 3.4]), 3.0)["goal"]
    assert "only one of the two results" not in str(got["settle_reason"])


def test_a_connection_without_a_size_need_not_be_watched():
    n = _site(control={**STATED, "relief_protects": '["a"]'})
    n.links.loc["b", "p_nom"] = 0.0
    (got,) = _fleet(n, keep_zero_capacity=True).battery_uses
    assert got.use == "controlled"


def test_a_control_without_a_source_says_so():
    note = "No source is given for the control of “bess”."
    for source in ("", None, np.nan):
        inp = _fleet(_site(control={**STATED, "relief_source": source}))
        assert inp.battery_uses[0].source is None
        assert note in battery_field(inp)["batteries"]["notes"]
    inp = _fleet(_site(control={**STATED, "relief_source": "site test"}))
    assert inp.battery_uses[0].source == "site test"
    assert note not in battery_field(inp)["batteries"]["notes"]


@pytest.mark.parametrize("change, complete", [
    ({"relief_failure_on_demand": 0.0}, True), ({"relief_failure_on_demand": 1.0}, True),
    ({"relief_response_s": 60.0}, True), ({"relief_response_s": 60.1}, False), ({"relief_response_s": None}, False),
])  # fmt: skip
def test_the_limits_of_a_statement_count_as_stated(change, complete):
    (use,) = _fleet(_site(control={**STATED, **change})).battery_uses
    assert (use.code != "control_incomplete") is complete


@pytest.mark.parametrize("name, carrier, size", [
    ("empty", "battery", 0.0), ("voll_slack_x", "AC", 5.0), ("x", "load_shedding", 5.0),
])  # fmt: skip
def test_a_store_that_is_no_battery_of_the_site_is_not_listed(name, carrier, size):
    n = _site()
    n.add("StorageUnit", name, bus="site", carrier=carrier, p_nom=size, max_hours=4.0)
    assert [u.battery for u in _fleet(n).battery_uses] == ["bess"]


def test_what_counts_as_a_sign_of_a_grid():
    from services.adequacy.grid_connection import _grid_units

    n = _site()
    n.generators.loc["supply", ["p_nom", "p_nom_extendable"]] = [0.0, True]
    assert _grid_units(n, {"grid"}) == ["supply"]
    n.generators["carrier"] = "gas"
    assert _grid_units(n, {"grid"}) == []
    n.generators["eh_role"] = "grid_supply"
    assert _grid_units(n, {"grid"}) == ["supply"]
    n.add("Generator", "voll_slack_grid", bus="grid", carrier="grid", p_nom=9.0)
    assert _grid_units(n, {"grid"}) == ["supply"]


def test_any_link_may_be_watched_where_none_is_marked_as_the_connection():
    from services.adequacy.grid_connection import check_protected

    n = _site(tag="none")
    assert check_protected(n, ["a"]) is None
    with pytest.raises(ValueError, match="“x” is no grid connection of this site"):
        check_protected(n, ["x"])


def test_one_control_is_not_called_independent_and_one_name_reads_in_the_singular():
    inp = _fleet(_site(control=STATED))
    assert not any(
        "independently" in x for x in battery_field(inp)["batteries"]["notes"]
    )
    (use,) = _fleet(_site(control={**STATED, "relief_protects": '["x"]'})).battery_uses
    assert "“x”, which is no grid connection of this site" in use.reason


def test_a_run_without_batteries_or_with_a_known_connection_is_decided():
    from services.adequacy.grid_connection import undecided

    plain = {"lole_hours": 1.0}
    assert (
        span_both(plain) is plain
        and either_h(plain) is None
        and undecided(plain) is False
    )
    known = {"batteries": {"connection_unknown": [], "matters": True}}
    assert undecided(known) is False


def test_several_links_known_only_by_their_carrier_read_in_the_plural():
    from services.adequacy.grid_connection import _cause_text

    assert _cause_text("carrier_only", ["a", "b"], "") == (
        "“a” and “b” may be grid connections: only their carriers say so. Set the role of each one that is to "
        "“Grid import”."
    )
