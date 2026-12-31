"""``critical_feeders.compose``: the pocket hours added to an MC result
(walkthrough 2026-11-17 issue 02; GK A F2–F4)."""

from __future__ import annotations

import numpy as np
import pytest

from services.adequacy.critical_feeders import (
    NOT_PER_STAGE,
    PeriodMismatch,
    Pocket,
    bounded_verdict,
    compose,
)
from services.adequacy.lole_verdict import undecided_by_start


def _res(lole, ci, eue, by_period=None):
    return {
        "lole_hours": lole,
        "lole_ci": list(ci),
        "eue_mwh": eue,
        "eue_ci": [eue - 1.0, eue + 1.0],
        "by_period": by_period or {},
    }


def test_a_pocket_alone_is_its_unavailability_times_its_loaded_hours():
    w = np.full(8760, 1.0)
    load = np.full(8760, 1.5)
    out = compose(
        _res(0.0, (0.0, 0.0), 0.0),
        [Pocket(["h"], ["f"], 0.01, load)],
        weights=w,
        periods=(("2030", 0, 8760),),
    )
    assert out["lole_hours"] == pytest.approx(87.6)
    assert out["lole_ci"] == pytest.approx([87.6, 87.6])
    assert out["eue_mwh"] == pytest.approx(131.4)  # 1.5 MW × 87.6 h
    assert out["eue_ci"] == pytest.approx([130.4, 132.4])


def test_hours_without_pocket_load_cannot_be_lost():
    w = np.ones(10)
    load = np.array([1.0] * 5 + [0.0] * 5)
    out = compose(
        _res(0.0, (0.0, 0.0), 0.0),
        [Pocket(["h"], ["f"], 0.1, load)],
        weights=w,
        periods=(),
    )
    assert out["lole_hours"] == pytest.approx(0.5)


def test_the_hub_and_the_pocket_compose_as_independent_events():
    w = np.ones(100)
    out = compose(
        _res(10.0, (8.0, 12.0), 50.0),
        [Pocket(["h"], ["f"], 0.2, np.ones(100))],
        weights=w,
        periods=(),
    )
    # 10 + 20 − 10·20/100 = 28; the CI shifts by the same deterministic term.
    assert out["lole_hours"] == pytest.approx(28.0)
    assert out["lole_ci"] == pytest.approx([8 + 20 - 1.6, 12 + 20 - 2.4])
    assert out["critical_pocket_eue_overlap_bound_mwh"] == pytest.approx(10.0)


def test_two_pockets_cut_off_in_the_same_hour_count_once():
    w = np.ones(100)
    p = [
        Pocket(["a"], ["fa"], 0.1, np.ones(100)),
        Pocket(["b"], ["fb"], 0.1, np.ones(100)),
    ]
    out = compose(_res(0.0, (0.0, 0.0), 0.0), p, weights=w, periods=())
    assert out["lole_hours"] == pytest.approx(100 * (1 - 0.9 * 0.9))


def test_each_period_composes_on_its_own_weights():
    # Two periods of 4 snapshots, weighted 10 and 20 h each.
    w = np.array([10.0] * 4 + [20.0] * 4)
    by = {
        "2030": {"lole_hours": 4.0, "lole_ci": [4.0, 4.0], "eue_mwh": 1.0},
        "2040": {"lole_hours": 0.0, "lole_ci": [0.0, 0.0], "eue_mwh": 0.0},
    }
    out = compose(
        _res(4.0, (4.0, 4.0), 1.0, by),
        [Pocket(["h"], ["f"], 0.5, np.ones(8))],
        weights=w,
        periods=(("2030", 0, 4), ("2040", 4, 8)),
    )
    # 2030: 4 + 20 − 4·20/40 = 22; 2040: 0 + 40 = 40.
    assert out["by_period"]["2030"]["lole_hours"] == pytest.approx(22.0)
    assert out["by_period"]["2040"]["lole_hours"] == pytest.approx(40.0)
    assert out["lole_hours"] == pytest.approx(62.0)


@pytest.mark.parametrize("staged", [False, True])
def test_the_hours_from_full_storage_count_the_pocket_too(staged):
    """10 h from empty and 8 h from full storage, and a pocket cut off 5 h of the year: 10 + 5 - 10 * 5 / 8760 and
    8 + 5 - 8 * 5 / 8760. A goal of 12.5 h is missed from either start. The second stage has 3 h and 1 h."""
    row = {**_res(10.0, (6.0, 12.0), 1.0), "from_full": {"lole_hours": 8.0, "why": "x"}}
    second = {
        **_res(3.0, (0.5, 4.0), 1.0),
        "from_full": {"lole_hours": 1.0, "why": "x"},
    }
    pocket = [Pocket(["h"], ["f"], 5 / 8760, np.ones(17520 if staged else 8760))]
    res, periods = row, ()
    if staged:
        whole = {**_res(13.0, (6.5, 16.0), 2.0, {"a": row, "b": second}),
                 "from_full": {"lole_hours": 9.0, "why": "x"}}  # fmt: skip
        res, periods = whole, (("a", 0, 8760), ("b", 8760, 17520))
    out = compose(res, pocket, weights=np.ones(len(pocket[0].load)), periods=periods)
    first = out["by_period"]["a"] if staged else out
    assert first["lole_hours"] == pytest.approx(15 - 50 / 8760)
    assert first["from_full"] == {
        "lole_hours": pytest.approx(13 - 40 / 8760),
        "why": "x",
    }
    assert undecided_by_start(first["lole_hours"], first["from_full"], 12.5) is None
    if staged:
        assert out["by_period"]["b"]["from_full"]["lole_hours"] == pytest.approx(
            6 - 5 / 8760
        )
        assert out["from_full"]["lole_hours"] == pytest.approx(19 - 45 / 8760)
    assert res["from_full"]["lole_hours"] == (9.0 if staged else 8.0)


def test_a_second_run_that_was_stopped_stays_unknown_with_a_pocket():
    row = {
        **_res(10.0, (0.0, 8760.0), 1.0),
        "from_full": {"lole_hours": None, "why": "x"},
    }
    pocket = [Pocket(["h"], ["f"], 5 / 8760, np.ones(8760))]
    for res, periods in (
        (row, ()),
        ({**row, "by_period": {"a": row}}, (("a", 0, 8760),)),
    ):
        out = compose(res, pocket, weights=np.ones(8760), periods=periods)
        assert out["from_full"]["lole_hours"] is None


def test_no_pocket_leaves_the_result_as_it_was():
    res = _res(1.0, (0.5, 1.5), 2.0)
    assert compose(res, [], weights=np.ones(3), periods=()) is res


def test_a_bounded_pocket_is_not_composed():
    out = compose(
        _res(1.0, (0.5, 1.5), 2.0),
        [Pocket(["h"], ["f"], 0.5, np.ones(10), bound=True)],
        weights=np.ones(10),
        periods=(),
    )
    assert out["lole_hours"] == 1.0 and out["lole_ci"] == [0.5, 1.5]


@pytest.mark.parametrize(
    "hi, u, want",
    [
        (1.0, 0.1, "pass"),  # 1 + 0.1 × 10 = 2 ≤ 2
        (1.0, 0.2, "inconclusive"),  # 1 + 2 = 3 > 2
    ],
)
def test_the_bound_plus_the_ci_upper_bound_decides_a_pass(hi, u, want):
    rows = [
        {
            "name": "f",
            "model": "unsampled",
            "chained": False,
            "upper_bound": True,
            "buses": ["h"],
        }
    ]
    v, note, held = bounded_verdict(
        "pass",
        None,
        hi=hi,
        pockets=[Pocket(["h"], ["f"], u, np.ones(10), bound=True)],
        rows=rows,
        weights=np.ones(10),
        target_h=2.0,
        years=1.0,
    )
    assert v == want
    assert (note is None) == (want == "pass")
    assert (held is None) == (want == "pass")
    if held:
        assert held["pockets"] == [
            {
                "buses": ["h"],
                "feeders": ["f"],
                "bound_h_per_year": pytest.approx(2.0),
                "no_data": [],
                "own_units": False,
            }
        ]
        # R6: the two-area treatment is one way to clear it.
        assert (
            "A second feeder or a lower outage rate on the feeder would settle it"
            in note
        )


def test_a_bound_never_turns_a_verdict_into_a_pass_or_a_fail():
    p = [Pocket(["h"], ["f"], 0.9, np.ones(10), bound=True)]
    # A pass the bound breaks (0 + 0.9 × 10 = 9 > 2) is exactly inconclusive.
    v, _, held = bounded_verdict(
        "pass",
        None,
        hi=0.0,
        pockets=p,
        rows=[],
        weights=np.ones(10),
        target_h=2.0,
        years=1.0,
    )
    assert v == "inconclusive" and held is not None
    for v in ("fail", "inconclusive", None):
        assert bounded_verdict(
            v,
            "n",
            hi=0.0,
            pockets=p,
            rows=[],
            weights=np.ones(10),
            target_h=2.0,
            years=1.0,
        ) == (v, "n", None)


def test_a_single_period_reports_the_same_figure_as_the_total():
    by = {"2030": {"lole_hours": 1.0, "lole_ci": [1.0, 1.0], "eue_mwh": 2.0}}
    out = compose(
        _res(1.0, (1.0, 1.0), 2.0, by),
        [Pocket(["h"], ["f"], 0.5, np.ones(4))],
        weights=np.ones(4),
        periods=(("2030", 0, 4),),
    )
    # 1 + 2 − 1·2/4 = 2.5, in the period and in the total.
    assert out["lole_hours"] == pytest.approx(2.5)
    assert out["by_period"]["2030"]["lole_hours"] == pytest.approx(2.5)
    assert out["by_period"]["2030"]["eue_mwh"] == pytest.approx(4.0)


def test_periods_the_mc_did_not_report_compose_on_the_whole_horizon():
    by = {"2030": {"lole_hours": 0.0, "lole_ci": [0.0, 0.0], "eue_mwh": 0.0}}
    out = compose(
        _res(0.0, (0.0, 0.0), 0.0, by),
        [Pocket(["h"], ["f"], 0.5, np.ones(8))],
        weights=np.ones(8),
        periods=(("2030", 0, 4), ("2040", 4, 8)),
    )
    assert out["lole_hours"] == pytest.approx(4.0)
    # The hub's own figure, marked: never read as the stage's certified one.
    assert out["by_period"] == {"2030": {**by["2030"], "pocket_note": NOT_PER_STAGE}}
    assert "pocket_note" not in by["2030"]


def test_no_periods_given_is_the_whole_horizon():
    out = compose(
        _res(0.0, (0.0, 0.0), 0.0),
        [Pocket(["h"], ["f"], 0.5, np.ones(4))],
        weights=np.ones(4),
        periods=None,
    )
    assert out["lole_hours"] == pytest.approx(2.0)


def test_the_hub_eue_is_kept_and_a_missing_one_reads_as_zero():
    pocket = [Pocket(["h"], ["f"], 0.2, np.full(10, 3.0))]
    kept = compose(_res(1.0, (1.0, 1.0), 5.0), pocket, weights=np.ones(10), periods=())
    assert kept["eue_mwh"] == pytest.approx(5.0 + 0.2 * 10 * 3.0)
    missing = _res(1.0, (1.0, 1.0), 0.0)
    missing["eue_mwh"] = None
    missing.pop("eue_ci")
    out = compose(missing, pocket, weights=np.ones(10), periods=())
    assert out["eue_mwh"] == pytest.approx(6.0)
    assert out["critical_pocket_eue_overlap_bound_mwh"] == 0.0
    assert "eue_ci" not in out


def test_zero_weights_lose_no_hours_and_do_not_divide_by_zero():
    out = compose(
        _res(0.0, (0.0, 0.0), 1.0),
        [Pocket(["h"], ["f"], 0.5, np.ones(4))],
        weights=np.zeros(4),
        periods=(),
    )
    assert out["lole_hours"] == 0.0
    assert out["critical_pocket_eue_overlap_bound_mwh"] == 0.0


def _bounded(u=0.5, hours=4):
    return [Pocket(["h"], ["f"], u, np.ones(hours), bound=True)]


_BOUND_ROW = [
    {
        "name": "f",
        "model": "unsampled",
        "chained": False,
        "upper_bound": True,
        "buses": ["h"],
    }
]


def test_a_bound_exactly_at_the_goal_lets_the_pass_stand():
    # 0 + 0.5 × 4 = 2.0 exactly: at the goal is within it.
    v, _, held = bounded_verdict(
        "pass",
        None,
        hi=0.0,
        pockets=_bounded(),
        rows=_BOUND_ROW,
        weights=np.ones(4),
        target_h=2.0,
        years=1.0,
    )
    assert (v, held) == ("pass", None)


def test_without_a_goal_a_bound_decides_nothing():
    assert bounded_verdict(
        "pass",
        "n",
        hi=0.0,
        pockets=_bounded(u=0.9),
        rows=_BOUND_ROW,
        weights=np.ones(4),
        target_h=None,
        years=1.0,
    ) == ("pass", "n", None)


@pytest.mark.parametrize("years, per_year", [(2.0, 1.0), (0.0, 2.0)])
def test_the_bound_and_the_goal_are_stated_per_year(years, per_year):
    # 0.5 × 4 h = 2 h over the horizon; a goal of 1 h over it.
    v, note, held = bounded_verdict(
        "pass",
        None,
        hi=0.0,
        pockets=_bounded(),
        rows=_BOUND_ROW,
        weights=np.ones(4),
        target_h=1.0,
        years=years,
    )
    assert v == "inconclusive"
    assert held["pockets"][0]["bound_h_per_year"] == pytest.approx(per_year)
    assert held["target_h_per_year"] == pytest.approx(per_year / 2.0)


def test_a_chained_pocket_alone_withholds_the_pass_and_names_the_feeder():
    rows = [
        {
            "name": "g",
            "model": "unsampled",
            "chained": True,
            "upper_bound": False,
            "buses": ["h"],
        }
    ]
    v, note, held = bounded_verdict(
        "pass",
        None,
        hi=0.0,
        pockets=[],
        rows=rows,
        weights=np.ones(4),
        target_h=2.0,
        years=1.0,
    )
    assert v == "inconclusive"
    assert held == {"pockets": [], "chained": ["g"], "target_h_per_year": 2.0}
    assert note.startswith("“g” feeds a must-stay-on bus") and "straight from" in note
    # template-e2e 42 (GK A TE42-3): the whole sentence, pinned byte for byte.
    assert note == (
        "“g” feeds a must-stay-on bus through another bus with no supply of its "
        "own, so its hours are not known here. A feeder straight from a "
        "bus with supply would settle it."
    )


def test_uneven_weights_count_each_loaded_hour_at_its_own_weight():
    # GK R3: P is Σ u·w over the loaded hours, not count × mean weight
    # (2 × 3 × 0.5 = 3), and E is Σ u·w·load, not the mean weight's (9).
    w = np.array([1.0, 3.0, 2.0, 6.0])
    load = np.array([2.0, 0.0, 4.0, 0.0])
    out = compose(
        _res(0.0, (0.0, 0.0), 0.0),
        [Pocket(["h"], ["f"], 0.5, load)],
        weights=w,
        periods=(),
    )
    assert out["critical_pocket_lole_hours"] == pytest.approx(1.5)
    assert out["lole_hours"] == pytest.approx(1.5)
    assert out["critical_pocket_eue_mwh"] == pytest.approx(0.5 * (1 * 2 + 2 * 4))
    assert out["eue_mwh"] == pytest.approx(5.0)


def test_a_periods_eue_interval_moves_with_its_eue():
    # GK R4: 0.01 × 10 MW × 8,760 h = 876 MWh, in the value and its interval.
    by = {
        "2030": {
            "lole_hours": 0.0,
            "lole_ci": [0.0, 0.0],
            "eue_mwh": 0.0,
            "eue_ci": [0.0, 0.0],
        }
    }
    out = compose(
        _res(0.0, (0.0, 0.0), 0.0, by),
        [Pocket(["h"], ["f"], 0.01, np.full(8760, 10.0))],
        weights=np.ones(8760),
        periods=(("2030", 0, 8760),),
    )
    period = out["by_period"]["2030"]
    assert period["eue_mwh"] == pytest.approx(876.0)
    assert period["eue_ci"] == pytest.approx([876.0, 876.0])


def test_a_period_without_an_eue_interval_does_not_get_one():
    by = {"2030": {"lole_hours": 0.0, "lole_ci": [0.0, 0.0], "eue_mwh": 0.0}}
    out = compose(
        _res(0.0, (0.0, 0.0), 0.0, by),
        [Pocket(["h"], ["f"], 0.5, np.ones(4))],
        weights=np.ones(4),
        periods=(("2030", 0, 4),),
    )
    assert "eue_ci" not in out["by_period"]["2030"]


def test_a_no_data_pockets_bound_names_the_data_that_would_clear_it():
    # GK R2: an unread rate is taken as 1; the note says so and names the
    # outage data as a way to settle it, never "never failing".
    v, note, held = bounded_verdict(
        "pass",
        None,
        hi=0.0,
        pockets=[Pocket(["h"], ["f", "g"], 0.5, np.ones(4), bound=True, no_data=["g"])],
        rows=[],
        weights=np.ones(4),
        target_h=1.0,
        years=1.0,
    )
    assert v == "inconclusive"
    assert held["pockets"][0]["no_data"] == ["g"]
    assert held["pockets"][0]["bound_h_per_year"] == pytest.approx(2.0)
    assert note == (
        "“g” has no outage data, and “h”, which must stay on, depends on it. So it can't be shown that this plan "
        "meets the goal of 1 h/yr. Enter the outage data of “g”, then run again."
    )
    assert "never failing" not in note and "own units" not in note


def test_the_bound_of_the_bounded_pockets_is_their_union():
    from services.adequacy.critical_feeders import bound_hours

    p = [
        Pocket(["a"], ["fa"], 0.5, np.ones(4), bound=True),
        Pocket(["b"], ["fb"], 0.5, np.ones(4), bound=True),
        Pocket(["c"], ["fc"], 0.9, np.ones(4)),  # composed: not a bound
    ]
    assert bound_hours(p, np.ones(4)) == pytest.approx(4 * (1 - 0.25))
    assert bound_hours(p[2:], np.ones(4)) is None


def _zero():
    return {"lole_hours": 0.0, "lole_ci": [0.0, 0.0], "eue_mwh": 0.0}


# The network's label beside the MC's, for the stages 2030 and 2040.
@pytest.mark.parametrize(
    "ours, theirs",
    [
        (int, int),
        (int, str),
        (str, int),
        (float, int),
        (int, float),
        (np.int64, int),
        (int, lambda y: f"{y}.0"),
    ],
)
def test_a_period_pairs_however_its_label_is_written(ours, theirs):
    # e2e 2026-12-22 microgrid 01: the MC keys ``by_period`` with the
    # network's own labels, whole numbers on a staged project; the total
    # carried the feeder's hours while every stage read 0.
    out = compose(
        _res(0.0, (0.0, 0.0), 0.0, {theirs(2030): _zero(), theirs(2040): _zero()}),
        [Pocket(["h"], ["f"], 0.5, np.ones(8))],
        weights=np.array([10.0] * 4 + [20.0] * 4),
        periods=((ours(2030), 0, 4), (ours(2040), 4, 8)),
    )
    assert out["lole_hours"] == pytest.approx(60.0)
    # The MC's own keys, not a second set beside them.
    assert list(out["by_period"]) == [theirs(2030), theirs(2040)]
    first, second = out["by_period"].values()
    assert first["lole_hours"] == pytest.approx(20.0)
    assert second["lole_hours"] == pytest.approx(40.0)
    assert second["lole_ci"] == pytest.approx([40.0, 40.0])
    assert "pocket_note" not in first


@pytest.mark.parametrize(
    "keys, named",
    [
        ((2030, 2050), "2050"),  # every stage reported, one under a wrong label
        ((2030, 2040, 2050), "2050"),
        ((2030, "2030"), "2030"),  # two entries for one stage
        ((2030.5, 2040), "2030.5"),
    ],
)
def test_a_period_the_network_does_not_have_is_refused_by_name(keys, named):
    with pytest.raises(PeriodMismatch) as exc:
        compose(
            _res(0.0, (0.0, 0.0), 0.0, {k: _zero() for k in keys}),
            [Pocket(["h"], ["f"], 0.5, np.ones(8))],
            weights=np.ones(8),
            periods=((2030, 0, 4), (2040, 4, 8)),
        )
    assert f"period {named} does not match" in str(exc.value)
    assert "[2030, 2040]" in str(exc.value)


def test_the_total_is_the_stages_sum_when_the_hub_is_short_in_one_stage():
    # The hub is short in 2030 only, the pocket has load in 2040 only: they
    # never overlap, so nothing is taken off. One union over the horizon took
    # 10 · 5 / 20 = 2.5 h off a total no stage could explain.
    by = {2030: {**_zero(), "lole_hours": 10.0, "lole_ci": [7.0, 10.0]}, 2040: _zero()}
    out = compose(
        _res(10.0, (8.0, 10.0), 0.0, by),
        [Pocket(["h"], ["f"], 0.5, np.array([0.0] * 10 + [1.0] * 10))],
        weights=np.ones(20),
        periods=((2030, 0, 10), (2040, 10, 20)),
    )
    assert [v["lole_hours"] for v in out["by_period"].values()] == [10.0, 5.0]
    assert out["lole_hours"] == pytest.approx(15.0)
    # The interval is the MC's own over the horizon, moved by the same 5 h.
    # The stages' ends summed to [12, 15], as if every stage were at its worst
    # in the same runs.
    assert out["lole_ci"] == pytest.approx([13.0, 15.0])


def test_stages_reported_without_the_networks_periods_are_noted_not_refused():
    out = compose(
        _res(0.0, (0.0, 0.0), 0.0, {2030: _zero()}),
        [Pocket(["h"], ["f"], 0.5, np.ones(4))],
        weights=np.ones(4),
        periods=None,
    )
    assert out["lole_hours"] == pytest.approx(2.0)
    assert out["by_period"][2030]["pocket_note"] == NOT_PER_STAGE
