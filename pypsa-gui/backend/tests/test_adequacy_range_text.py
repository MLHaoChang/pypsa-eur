# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The sentences on assumed and missing failure data (ASSUMED-RANGE-1), as UX (68) set them."""

from types import SimpleNamespace

import pandas as pd
import pypsa
import pytest

from services.adequacy import range_text as T
from services.adequacy.eh_review import review_report
from services.adequacy.mc import StorageSpec


def _said(
    *names,
    cause=None,
    deciding=(),
    good=3.0,
    bad=41.2,
    every_mix=True,
    cls="battery",
    settles=True,
    matter_too=(),
):
    return {
        "units": [{"name": x, "class": cls} for x in names],
        "good_case": {"lole_h_per_year": good},
        "bad_case": {"lole_h_per_year": bad},
        "cause": cause,
        "deciding": [list(g) for g in deciding],
        "every_mix": every_mix,
        "settles": settles,
        "matter_too": list(matter_too),
    }


@pytest.mark.parametrize(
    "verdict, said, text",
    [
        (
            "pass",
            _said("Mill 1", "Crusher"),
            "Reliability goal reached even in the bad case. This rests on assumed failure data for “Mill 1” and “Crusher”.",
        ),
        (
            "fail",
            _said("Mill 1"),
            "Reliability goal not reached, even in the good case of the assumed failure data.",
        ),
        (
            "inconclusive",
            _said("Mill 1", "Crusher", cause="units", deciding=[("Mill 1",)]),
            "Reliability goal not decided. It depends on “Mill 1”: in the good case the goal is reached, in the bad case it is not reached. "
            "Enter its failure rate and repair time. That can settle it.",
        ),
        (
            "inconclusive",
            _said("Mill 1", "Mill 2", cause="units", deciding=[("Mill 1", "Mill 2")]),
            "Reliability goal not decided. It depends on “Mill 1” and “Mill 2”: in the good case the goal is reached, in the bad case "
            "it is not reached. Enter their failure rates and repair times. That can settle it.",
        ),
        (
            "inconclusive",
            _said(
                *("Feeder", "Diesel 1", "Diesel 2", "Battery"),
                cause="units",
                deciding=[("Feeder",)],
                settles=False,
                matter_too=("Diesel 1", "Diesel 2"),
            ),
            "Reliability goal not decided. It depends on “Feeder”: in the good case the goal is reached, in the bad case it is not reached. "
            "Enter its failure rate and repair time. That alone doesn't settle it: “Diesel 1” and “Diesel 2” matter too.",
        ),
        (
            "inconclusive",
            _said(
                "Battery",
                "Mill 1",
                cause="units",
                deciding=[("Battery",)],
                settles=False,
            )  # fmt: skip
            | {"crossed": True},
            "Reliability goal not decided. It depends on “Battery”: some cases reach the goal and others miss it. Enter its failure rate "
            "and repair time. That alone may not settle it.",
        ),
        (
            "inconclusive",
            _said("Mill 1", "Crusher", cause="several"),
            "Reliability goal not decided. It depends on the assumed failure data of “Mill 1” and “Crusher” together. Enter the failure "
            "rates and repair times you know.",
        ),
        (
            "inconclusive",
            _said("Battery", cause="no_bad_end", deciding=[("Battery",)]),
            "Reliability goal not decided. For “Battery” no failures in operation are published, so there is no bad case. Enter its "
            "failure rate and repair time.",
        ),
        (
            "inconclusive",
            _said("Mill 1", cause="no_bad_end", deciding=[("Mill 1",)], cls="own"),
            "Reliability goal not decided. For “Mill 1” you entered no bad case. Enter one.",
        ),
        (
            "inconclusive",
            _said("Mill 1", cause="not_looked"),
            "Reliability goal not decided. The app could not tell which machine decides. Enter the failure rates and repair times you "
            "know.",
        ),
        ("inconclusive", _said("Mill 1", cause="draws"), None),
        (None, _said("Mill 1"), None),
    ],
)
def test_each_verdict_in_words(verdict, said, text):
    assert T.verdict_text(verdict, said) == text


def test_at_most_five_names_are_written_out():
    text = T.verdict_text("pass", _said(*"abcdefg"))
    assert text.endswith("“a”, “b”, “c”, “d”, “e” and 2 more.")


@pytest.mark.parametrize(
    "verdict, said, figure",
    [
        ("pass", _said("m", bad=8.04), "8 h a year in the bad case"),
        ("fail", _said("m", good=1234.5), "1,234 h a year even in the good case"),
        (
            "inconclusive",
            _said("m", good=0.01),
            "less than 0.1 h a year in the good case, 41.2 in the bad case",
        ),
        ("inconclusive", _said("m", cause="no_bad_end"), "3 h a year in the good case"),
    ],
)
def test_the_figure_is_the_one_of_the_case_that_decides(verdict, said, figure):
    assert T.figure(verdict, said) == figure


def test_the_notes_say_what_is_left_out():
    pair = _said("a", "b", every_mix=False)
    assert [x[:12] for x in T.notes("pass", pair, shared=False)] == [
        "Other figure",
        "Failures tha",
        "With several",
    ]
    assert len(T.notes("fail", pair, shared=True)) == 1
    assert len(T.notes("pass", _said("a"), shared=False)) == 1
    alone = T.notes("inconclusive", _said("a", cause="no_bad_end"), shared=False)
    assert alone == [
        "Other figures of this study, such as the unserved energy, are those of the good case."
    ]
    assert T.notes(None, _said("a"), shared=False)[1:] == [
        "This rests on assumed failure data for “a”."
    ]


def test_supply_without_failure_data_is_named():
    n = pypsa.Network()
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=1.0)
    for name, more in (
        ("Solar 1", {"carrier": "my source"}),
        (
            "Known",
            {
                "carrier": "my source",
                "outage_rate_value": 0.0,
                "outage_rate_basis": "FOR",
                "mttr_hours": 1.0,
            },
        ),
        ("Shed", {"carrier": "slack"}),
        ("Unbuilt", {"carrier": "my source", "p_nom": 0.0}),
    ):
        n.add("Generator", name, bus="b", **{"p_nom": 1.0, **more})
    found = T.without_data(n)
    assert found["names"] == ["Solar 1"]
    assert found["text"] == (
        "“Solar 1” has no failure data and is counted as never failing, so the real shortfall can be higher."
    )
    assert T.without_data(n, buses={"elsewhere"}) is None


def _report(**cert):
    payload = {
        "verdict": "inconclusive",
        "mc_lole_h": 41.0,
        "target_lole_h": 20.0,
        "draws": 500,
        **cert,
    }
    return {
        "archetype": "x",
        "sections": {"certification": {"status": "ok", "payload": payload}},
    }


def test_the_review_gives_the_sentence_instead_of_more_runs():
    said = {
        "text": "Reliability goal not decided. It depends on “Mill 1”.",
        "figure": "3 h a year",
        "notes": ["A note."],
    }
    cases = {
        "good_case": {"lole_h_per_year": 3.0},
        "bad_case": {"lole_h_per_year": 41.0},
    }
    review = review_report(
        _report(
            assumed_ranges={**said, **cases},
            no_failure_data={"names": ["s"], "text": "No data."},
        )
    )
    found = {f["id"]: f for f in review["findings"]}
    assert found["certification_inconclusive"]["recommendation"] == (
        "Reliability goal not decided. It depends on “Mill 1”. Shortfall: 3 h a year. A note."
    )
    assert found["certification_inconclusive"]["actions"] == []
    assert found["certification_no_failure_data"]["recommendation"] == "No data."
    assert review["summary"]["assumed_ranges"] == {
        **said,
        "good_h_per_year": 3.0,
        "bad_h_per_year": 41.0,
    }
    assert review["summary"]["no_failure_data"] == "No data."


@pytest.mark.parametrize(
    "bad",
    [
        "x",
        {"text": 3, "figure": [], "notes": "x"},
        {"notes": [1, None], "good_case": 3, "bad_case": {}},
    ],
)
def test_an_unreadable_stored_sentence_does_not_stop_the_review(bad):
    review = review_report(_report(assumed_ranges=bad, no_failure_data=bad))
    assert review["summary"]["verdict"] == "inconclusive"


def test_a_sizing_loop_says_it_uses_the_bad_case():
    from services.adequacy.eh_stages import FixedPlanSnapshot
    from services.adequacy.link_supply import sampled_fleet

    n = pypsa.Network()
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=1.0)
    n.add(
        "Generator",
        "Mill 1",
        bus="b",
        carrier="my source",
        p_nom=1.0,
        outage_rate_value=0.1,
        mttr_hours=5.0,
    )
    n.generators["outage_range"] = ""
    assert T.sizing_note(n, FixedPlanSnapshot(sampled_fleet(n))) == ""
    n.generators.loc["Mill 1", "outage_rate_value"] = float("nan")
    n.generators.loc["Mill 1", "outage_range"] = "own"
    for col, v in (
        ("failures_per_year_good", 1.0),
        ("repair_hours_good", 5.0),
        ("failures_per_year_bad", 4.0),
        ("repair_hours_bad", 9.0),
    ):
        n.generators[col] = v
    assert T.sizing_note(n, FixedPlanSnapshot(sampled_fleet(n))) == (
        " The bad case of the assumed failure data of “Mill 1” is used throughout, so the plan can be larger than it "
        "has to be."
    )
    n.generators[["failures_per_year_bad", "repair_hours_bad"]] = float("nan")
    note = T.sizing_note(n, FixedPlanSnapshot(sampled_fleet(n)))
    assert note.endswith("Where no bad case is published, the good case is used.")


def test_supply_without_failure_data_holds_the_verdict_back_in_words():
    assert T.hold_text(["Solar 1"]) == (
        "Reliability goal not decided. The goal is reached if “Solar 1” never fails, but it has no failure data. Enter its failure rate "
        "and repair time, or choose assumed failure data for it."
    )
    assert T.hold_text(["a", "b"]).endswith(
        "never fail, but they have no failure data. Enter their failure rates and repair times, or choose assumed "
        "failure data for them."
    )
    held = {
        "names": ["s"],
        "text": "Reliability goal not decided. No data.",
        "holds": True,
    }
    review = review_report(_report(no_failure_data=held))
    found = {f["id"]: f for f in review["findings"]}
    assert (
        found["certification_inconclusive"]["recommendation"]
        == "Reliability goal not decided. No data."
    )
    assert found["certification_inconclusive"]["actions"] == []
    assert "certification_no_failure_data" not in found
    assert review["summary"]["no_failure_data_holds"] is True


def test_the_comparison_names_several_machines_without_data_in_the_plural():
    assert T.front_note_without_data(["a", "b"]) == (
        "Every design counts “a” and “b” as never failing, because they have no failure data. The real shortfall can "
        "be higher."
    )


def test_a_met_verdict_of_a_sizing_loop_says_what_it_rests_on():
    one, two = {"names": ["Solar 1"], "text": ""}, {"names": ["a", "b"], "text": ""}
    assert T.met_condition("met", one) == (
        " This holds only if “Solar 1” never fails: it has no failure data, so a reliability study of this plan stays "
        "not decided."
    )
    assert "“a” and “b” never fail: they have" in T.met_condition("met", two)
    assert T.met_condition("unreachable", one) == T.met_condition("met", None) == ""


def test_a_sizing_loop_names_the_supply_without_failure_data():
    from services.adequacy.link_supply import sampled_fleet

    n = pypsa.Network()
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=1.0)
    n.add("Generator", "Solar 1", bus="b", carrier="my source", p_nom=1.0)
    missing = T.without_data(n, storage=sampled_fleet(n).storage)
    assert T.missing_note(missing).startswith(" “Solar 1” has no failure data")
    assert T.missing_note(None) == ""


def test_the_comparison_of_designs_says_which_case_of_which_machine():
    assert T.front_note({}) == ""
    assert T.front_note({"a": True, "b": False}) == (
        "Every design is shown for the bad case of the assumed failure data of “a”, and for the good case of “b”, which "
        "has no bad case. The real shortfall can be lower or higher."
    )
    many = T.front_note(dict.fromkeys("abcdefg", True))
    assert "“e” and 2 more" in many and "“f”" not in many


def _site() -> pypsa.Network:
    """A hub with a gas engine, an electrolyser and a mill, and a gas engine on the grid's side."""
    n = pypsa.Network()
    for bus, carrier in (
        ("grid", "AC"),
        ("hub", "AC"),
        ("h2", "H2"),
        ("ore", "ore"),
        ("fine", "ore"),
    ):
        n.add("Bus", bus, carrier=carrier)
    n.add("Load", "services", bus="hub", p_set=3.0)
    n.add("Load", "hydrogen", bus="h2", p_set=50.0)
    n.add("Generator", "engine_1", bus="hub", carrier="gas", p_nom=5.0)
    n.add("Generator", "diesel", bus="hub", carrier="diesel", p_nom=5.0)
    n.add("Generator", "far", bus="grid", carrier="gas", p_nom=5.0)
    n.add("Link", "tie", bus0="grid", bus1="hub", p_nom=5.0)
    n.add("Link", "electrolyser", bus0="hub", bus1="h2", p_nom=5.0)
    n.add(
        "Link", "mill", bus0="ore", bus1="fine", bus2="hub", efficiency2=-0.1, p_nom=5.0
    )
    n.links["eh_process"] = n.links.index == "mill"
    return n


def test_a_result_with_gas_engines_says_the_gas_line_is_not_counted():
    n = _site()
    gas, _load = T.not_counted(n, buses={"hub"})
    assert gas == (
        "A failure of the gas supply line is not counted. It would stop “engine_1”, so the real shortfall can be higher."
    )
    n.add("Generator", "engine_2", bus="hub", carrier="gas", p_nom=5.0)
    assert "“engine_1” and “engine_2” at once" in T.not_counted(n, buses={"hub"})[0]
    # A common-cause group that lets the supply fail already counts it.
    left = T.not_counted(n, buses={"hub"}, gas_counted=["engine_1"])[0]
    assert "“engine_2”," in left and "engine_1" not in left


def test_gas_units_and_batteries_behind_the_grid_connection_are_named_too():
    """Where the grid's own units are simulated. Their gas comes over other lines than the site's."""
    unit = SimpleNamespace(name="far", capacity_mw=5.0)
    held = SimpleNamespace(name="grid_bess", q=0.1, p_nom_mw=2.0)
    grid = SimpleNamespace(units=(unit,), storage=(held,))
    said = T.not_counted(_site(), buses={"hub"}, grids=[grid])
    assert "It would stop “engine_1”," in said[0]
    assert said[1] == (
        "A failure of the gas supply behind the grid connection is not counted. It would stop “far”, so the real "
        "shortfall can be higher."
    )
    assert "“grid_bess”" in said[2]


def test_a_gas_engine_nobody_built_is_not_named():
    n = _site()
    n.generators.loc["engine_1", ["p_nom_extendable", "p_nom_opt"]] = (True, 0.0)
    assert not any("gas" in x for x in T.not_counted(n, buses={"hub"}))


def test_a_result_with_process_machines_says_which_demand_it_covers():
    assert T.not_counted(_site(), buses={"hub"})[1] == (
        "The hours without electricity cover only the site's fixed electricity demand, at most 3 MW. Lost production of "
        "“electrolyser” and “mill” is not counted."
    )


def test_the_demand_it_names_is_the_one_the_simulation_serves():
    """Demand grown from stage to stage, and without loads and machines that are switched off."""
    n = _site()
    stages = pd.MultiIndex.from_product([[2030, 2035], range(2)])
    n.set_snapshots(stages)
    n.set_investment_periods([2030, 2035])
    n.loads_t.p_set["services"] = [3.0, 2.0, 3.0, 2.0]
    n.add("Load", "spare hall", bus="hub", p_set=7.0, active=False)
    cfg = SimpleNamespace(multi_investment_periods=True, load_scalers={"2035": 2.5})
    said = T.not_counted(n, buses={"hub"}, cfg=cfg)[1]
    assert "at most 7.5 MW" in said  # 3 MW x 2.5
    n.links.loc["mill", "active"] = False
    said = T.not_counted(n, buses={"hub"}, cfg=cfg)[1]
    assert "Lost production of “electrolyser” is" in said
    n.add(
        *("Link", "gas unit"),
        bus0="gas",
        bus1="hub",
        carrier="gas",
        p_nom=5.0,
        active=False,
    )
    assert "gas unit" not in T.not_counted(n, buses={"hub"}, cfg=cfg)[0]


def test_the_failures_of_a_battery_are_said_to_count_on_average_only():
    def store(name, q, mw=5.0):
        return StorageSpec(name, mw, 20.0, 1.0, 1.0, q=q)

    stores = [store("bess", 0.03), store("no data", 0.0), store("not built", 0.03, 0.0)]
    [said] = [
        x for x in T.not_counted(_site(), buses={"hub"}, storage=stores) if "bess" in x
    ]
    assert said == (
        "The failures of “bess” are counted on average only: a part of its power and energy is always taken off, but "
        "it never stops altogether. The real shortfall can therefore be higher."
    )
    two = T.not_counted(
        _site(), buses={"hub"}, storage=[store("a", 0.1), store("b", 0.1)]
    )
    assert any(
        "“a” and “b”" in x and "none of them ever stops altogether" in x for x in two
    )


def test_a_site_with_neither_says_nothing():
    n = pypsa.Network()
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=1.0)
    n.add("Generator", "diesel", bus="b", carrier="diesel", p_nom=1.0)
    assert T.not_counted(n) == []


def test_the_review_hands_on_what_the_hours_leave_out():
    report = {
        "sections": {
            "certification": {
                "status": "ok",
                "payload": {"verdict": "pass", "not_counted": ["G.", 3]},
            }
        }
    }
    assert review_report(report)["summary"]["not_counted"] == ["G."]
