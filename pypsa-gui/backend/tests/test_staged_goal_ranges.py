# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""E4-11 with ASSUMED-RANGE-1: every period of a staged plan is judged at both ends of assumed failure data."""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from services.adequacy import range_text
from services.adequacy import assumed_ranges as A
from services.adequacy import range_certificate as R
from services.adequacy.eh_review import review_report
from services.adequacy.lole_verdict import (
    read_stages,
    stages_at_both_ends,
    undecided_stages,
)
from tests._against_goal import plan_verdict

GOAL = 3.0
YEARS = {"2030": 5.0, "2035": 10.0}


def _word(hours):
    lo, hi = hours - 0.5, hours + 0.5
    return "pass" if hi <= GOAL else "fail" if lo > GOAL else "inconclusive"


def _case(**hours):
    """One end's certificate: hours a year per period, each with a range of half an hour either way."""
    stages = [
        {
            "period": p.removeprefix("y"),
            "years": YEARS[p.removeprefix("y")],
            "lole_h_per_year": h,
            "lole_ci_h_per_year": [h - 0.5, h + 0.5],
            "verdict": _word(h),
        }
        for p, h in hours.items()
    ]
    rank = {"pass": 0, "inconclusive": 1, "fail": 2}
    worst = max(stages, key=lambda s: (rank[s["verdict"]], s["lole_h_per_year"]))
    return {"verdict": worst["verdict"], "stages": stages, "worst_stage": worst}


def _words(judged):
    return {s["period"]: s["verdict"] for s in judged["stages"]}


def _both(bad, good, verdict, **kw):
    kw = {"undecided": "inconclusive", "ends_settle": True, **kw}
    return stages_at_both_ends(bad, good, verdict, **kw)


def test_a_period_is_decided_only_where_both_ends_agree():
    bad, good = _case(y2030=1.0, y2035=9.0), _case(y2030=0.6, y2035=1.0)
    out = _both(bad, good, "inconclusive")
    assert _words(out) == {"2030": "pass", "2035": "inconclusive"}
    worst = out["worst_stage"]
    assert worst["period"] == "2035" and worst["lole_h_per_year"] == 9.0
    assert worst["lole_ci_h_per_year"] == [0.5, 9.5]  # from the good to the bad end
    assert read_stages(out) is not None
    assert _words(bad)["2035"] == "fail"  # the cases themselves are not touched


def test_a_miss_at_the_good_end_is_a_miss():
    out = _both(_case(y2030=9.0, y2035=5.0), _case(y2030=1.0, y2035=4.0), "fail")
    assert _words(out) == {"2030": "inconclusive", "2035": "fail"}
    # 2030 has more hours at the bad end, but only 2035 is missed whatever the data.
    assert out["worst_stage"]["period"] == "2035"


def test_a_missed_period_leaves_the_range_open_at_the_top():
    """A miss is settled before every rare outage was drawn, so it has no upper end (E4-32)."""
    bad, good = _case(y2030=1.0, y2035=9.0), _case(y2030=0.6, y2035=1.0)
    bad["stages"][1]["lole_ci_h_per_year"][1] = None
    out = _both(bad, good, "inconclusive")
    assert [s["lole_ci_h_per_year"] for s in out["stages"]] == [
        [pytest.approx(0.1), 1.5],
        [0.5, None],
    ]
    assert read_stages(out) is not None and read_stages(bad) is not None
    said = R._figures(1.0, [1.0, 2.0], 15.0, bad, "2035")
    assert said["lole_ci_h_per_year"] == [8.5, None]
    assert R._figures(30.0, [15.0, None], 15.0)["lole_ci_h_per_year"] == [1.0, None]
    for word in (
        "pass",
        None,
    ):  # only a period that does not reach the goal can be open
        bad["stages"][1]["verdict"] = word
        assert read_stages(bad) is None


def test_no_period_is_decided_where_the_ends_do_not_settle_it():
    ends = _case(y2030=1.0, y2035=2.0), _case(y2030=0.6, y2035=1.0)
    out = _both(*ends, "inconclusive", ends_settle=False)
    assert set(_words(out).values()) == {"inconclusive"}
    assert set(_words(_both(*ends, "pass", ends_settle=False)).values()) == {"pass"}


def test_ends_that_miss_in_different_periods_leave_none_decided():
    bad = _case(y2030=9.0, y2035=1.0)
    out = _both(bad, _case(y2030=1.0, y2035=9.0), "fail")
    assert set(_words(out).values()) == {"inconclusive"}
    worst = out["worst_stage"]
    assert (worst["period"], worst["lole_h_per_year"]) == ("2030", 9.0)
    assert worst["lole_ci_h_per_year"] == [0.5, 9.5]
    assert read_stages(out) is not None


def test_a_unit_without_a_bad_end_leaves_no_period_reached(monkeypatch):
    case = _case(y2030=0.6, y2035=1.0)
    p = _certified(monkeypatch, case, case, "inconclusive", "no_bad_end")
    assert set(_words(p).values()) == {"inconclusive"}
    assert _words(case)["2035"] == "pass"


@pytest.mark.parametrize(
    "floor, reads",
    [(0.1, True), (None, True), (-1.0, False), ("0", False), (float("inf"), False)],
)
def test_a_stored_resolution_floor_is_a_number(floor, reads):
    case = _case(y2030=0.6, y2035=1.0)
    case["stages"][0]["resolution_floor_h_per_year"] = floor
    assert (read_stages(case) is not None) is reads


def test_the_worst_of_several_open_periods_has_the_most_hours_at_the_bad_end(
    monkeypatch,
):
    """Both ends are open, and the good one's own worst period, which the note is about, is another (UX on #3385)."""
    bad = {**_case(y2030=3.2, y2035=3.4)}
    good = {**_case(y2030=2.9, y2035=2.8)}
    assert good["worst_stage"]["period"] == "2030"
    assert _both(bad, good, "inconclusive")["worst_stage"]["period"] == "2035"
    p = _certified(monkeypatch, bad, good, "inconclusive", "draws")
    assert p["worst_stage"]["period"] == "2035"
    assert p["worst_stage"]["lole_h_per_year"] == 3.4


def test_a_plan_with_one_period_or_no_goal():
    assert _both({"stages": None}, {"stages": None}, "pass") == {}
    assert undecided_stages({"stages": None}, "inconclusive") == {}
    bad, good = _case(y2030=1.0, y2035=9.0), _case(y2030=0.6, y2035=1.0)
    for case in (bad, good):
        for s in case["stages"]:
            s["verdict"] = None
    out = _both(bad, good, None)
    assert _words(out) == {"2030": None, "2035": None}
    assert out["worst_stage"]["period"] == "2035"


# ── the certificate and the reliability check ───────────────────────────────


def _found(bad, good, verdict, cause):
    return A.Bracket(bad, good, verdict, cause, (("gt",),) if cause == "units" else ())


def _certified(monkeypatch, bad, good, verdict, cause, *, missing=None):
    def payload(case):
        hours = sum(s["lole_h_per_year"] * s["years"] for s in case["stages"])
        return {
            **case,
            "horizon_years": 15.0,
            "lole_h_per_horizon": hours,
            "mc_lole_h": hours / 15.0,
            "lole_ci": [hours - 1, hours + 1],
            "confident": case["verdict"] == "pass",
            "_note": "In the case",
            **({"no_failure_data": {"names": ["PV"]}} if missing else {}),
        }

    found = _found(payload(bad), payload(good), verdict, cause)
    monkeypatch.setattr(A, "bracket", lambda *a, **k: found)
    unit = ("generators", "gt")
    monkeypatch.setattr(
        R, "ranged_units", lambda _n: {unit: (A.Range(A.End(1, 1), A.End(2, 2)), "own")}
    )
    monkeypatch.setattr(R, "_drawn", lambda _f: {"gt"})
    monkeypatch.setattr(R, "_alike", lambda *a: lambda u: u)
    from services.adequacy import rare_outages

    monkeypatch.setattr(rare_outages, "_stores", lambda *a: ())
    monkeypatch.setattr(rare_outages, "_stores_alike", lambda *a: True)
    st = SimpleNamespace(network=None, sections={}, mark=lambda *a, **k: None)
    frozen = SimpleNamespace(zonal_inputs=None, mc_inputs=None, critical_pockets=())
    R.certify(st, None, lambda _st: ({}, frozen))
    return st.sections["certification"][1]


def test_the_certificate_names_the_period_and_its_hours_in_both_cases(monkeypatch):
    bad, good = _case(y2030=1.0, y2035=9.0), _case(y2030=0.6, y2035=1.0)
    p = _certified(monkeypatch, bad, good, "inconclusive", "units")
    assert p["verdict"] == "inconclusive" and _words(p)["2035"] == "inconclusive"
    said = p["assumed_ranges"]
    assert said["good_case"]["lole_h_per_year"] == 1.0  # the period's, not the average
    assert said["bad_case"]["lole_h_per_year"] == 9.0
    assert said["bad_case"]["lole_ci_h_per_year"] == [8.5, 9.5]  # that case's own
    assert said["figure"] == (
        "1 h a year in the good case, 9 in the bad case, in the 2035 period"
    )
    report = {
        "mc_lole_h": p["mc_lole_h"],
        "sections": {"certification": {"payload": {**p, "target_lole_h": GOAL}}},
    }
    summary = review_report(report)["summary"]
    assert summary["worst_stage"]["verdict"] == "inconclusive"
    assert summary["assumed_ranges"]["bad_h_per_year"] == 9.0
    broken = {**p, "worst_stage": {"period": "2099"}, "target_lole_h": GOAL}
    report["sections"]["certification"]["payload"] = broken
    summary = review_report(report)["summary"]
    assert summary["verdict"] is None
    assert "assumed_ranges" not in summary and "no_failure_data" not in summary


BOTH = (
    "These hours are for the bad case of the assumed failure data. The ranges in brackets run from the good case to "
    "the bad case."
)


@pytest.mark.parametrize("study", ["certificate", "check"])
def test_both_cases_miss_in_different_periods(monkeypatch, study):
    """A missed goal never shows hours that reach it (UX (68)). Only unlike stores can make the bad case the
    better one in a period; elsewhere that is a fault (E4-32)."""
    from services.adequacy import rare_outages

    monkeypatch.setattr(rare_outages, "_stores_alike", lambda _storage: False)
    if study == "check":
        said = _checked(_metrics(y2030=9.0, y2035=1.0), _metrics(y2030=1.0, y2035=8.0))[
            2
        ]
    else:
        ends = _case(y2030=9.0, y2035=1.0), _case(y2030=1.0, y2035=8.0)
        p = _certified(monkeypatch, *ends, "fail", None)
        said = p["assumed_ranges"]
        report = {
            "sections": {"certification": {"payload": {**p, "target_lole_h": GOAL}}}
        }
        shown = review_report(report)["summary"]["assumed_ranges"]
        assert (shown["good_period"], shown["period"]) == ("2035", "2030")
        assert (shown["good_h_per_year"], shown["bad_h_per_year"]) == (8.0, 9.0)
    assert (said["good_period"], said["period"]) == ("2035", "2030")
    assert said["good_case"]["lole_h_per_year"] == pytest.approx(8.0)
    assert (
        said["figure"]
        == "8 h a year in 2035 in the good case, 9 in 2030 in the bad case"
    )
    assert said["stages_note"] == BOTH


def test_the_list_of_periods_says_whose_hours_it_shows(monkeypatch):
    from services.reports.evidence import _stage_rows

    ends = _case(y2030=1.0, y2035=5.0), _case(y2030=0.6, y2035=4.0)
    p = _certified(monkeypatch, *ends, "fail", None)
    said = p["assumed_ranges"]
    assert "good_period" not in said and said["stages_note"] == BOTH
    assert said["figure"] == "4 h a year even in the good case, in the 2035 period"
    assert _stage_rows(p)[-1] == (
        "Periods, on assumed failure data",
        BOTH.replace(" in brackets", ""),
    )
    p["assumed_ranges"]["stages_note"] = ["not a text"]
    assert len(_stage_rows(p)) == 2
    without = {**said, "units": [{**said["units"][0], "bad": None}]}
    assert range_text.stages_note(without) == (
        BOTH + " Where there is no bad case, the good case is used."
    )


def test_supply_without_failure_data_leaves_no_period_reached(monkeypatch):
    bad, good = _case(y2030=1.0, y2035=2.0), _case(y2030=0.6, y2035=1.0)
    p = _certified(monkeypatch, bad, good, "pass", None, missing=True)
    assert p["verdict"] == "inconclusive"
    assert set(_words(p).values()) == {"inconclusive"}
    assert p["worst_stage"]["verdict"] == "inconclusive"
    assert p["assumed_ranges"]["figure"].endswith("in the 2035 period")


def _metrics(**hours):
    by_period = {
        p.removeprefix("y"): {
            "years": YEARS[p.removeprefix("y")],
            "lole_hours": h * YEARS[p.removeprefix("y")],
            "lole_ci": [x * YEARS[p.removeprefix("y")] for x in (h - 0.5, h + 0.5)],
            "event_h": 0.1,
        }
        for p, h in hours.items()
    }
    total = sum(r["lole_hours"] for r in by_period.values())
    return {
        "lole_hours": total,
        "lole_ci": [total - 1, total + 1],
        "eue_ci": [0, 0],
        "event_h": 0.1,
        "n_samples": 500,
        "by_period": by_period,
    }


def _checked(bad, good):
    def goal_of(m):
        return {"target_lole_h": GOAL, **plan_verdict(m, GOAL * 15.0, 5000)}

    unit = ("generators", "gt")
    return R.check(
        bad,
        lambda ends: good if ends[unit].failures_per_year == 1 else bad,
        {unit: (A.Range(A.End(1, 1), A.End(2, 2)), "own")},
        alike={unit: unit},
        goal_of=goal_of,
        frozen=SimpleNamespace(
            mc_inputs=SimpleNamespace(
                units=(), storage=(), nyears=15.0, common_cause=()
            ),
            zonal_inputs=None,
        ),
        stop_event=threading.Event(),
    )


@pytest.mark.parametrize(
    "bad, good, plan, words, hours",
    [
        ((1.0, 9.0), (0.6, 1.0), "not_confident", ("pass", "not_confident"), (1, 9)),
        ((1.0, 2.0), (0.6, 1.0), "pass", ("pass", "pass"), (1, 2)),
        ((2.0, 9.0), (0.6, 5.0), "miss", ("pass", "miss"), (5, 9)),
    ],
)
def test_the_check_judges_every_period_at_both_ends(bad, good, plan, words, hours):
    m_bad, m_good = (_metrics(y2030=a, y2035=b) for a, b in (bad, good))
    _m, goal, said = _checked(m_bad, m_good)
    assert goal["verdict"] == plan
    assert tuple(_words(goal).values()) == words
    assert goal["worst_stage"]["period"] == "2035" == said["period"]
    assert goal["worst_stage"]["lole_h_per_year"] == bad[1]  # as the metrics shown
    cases = (said[k]["lole_h_per_year"] for k in ("good_case", "bad_case"))
    assert tuple(cases) == pytest.approx(hours)


def test_the_check_holds_every_period_back_without_failure_data():
    _m, goal, said = _checked(
        _metrics(y2030=1.0, y2035=2.0), _metrics(y2030=0.6, y2035=1.0)
    )
    goal, _said, _missing = R.hold_check(goal, said, {"names": ["PV"]})
    assert goal["verdict"] == "not_confident"
    assert set(_words(goal).values()) == {"not_confident"}
