"""How a study report says its process units were planned and checked (E1-30, GK A's conditions on the report line)."""

import pytest

from harness import solve_validity as V
from services.adequacy import process_plan as P
from services.solver import real_starts as RS
from tests.test_process_uc_solve_path import _process_net


def _plan(mode="binary", *, gap=None, method=None, why=None, cost=126.5e6):
    n = _process_net()
    n._objective = cost
    rec = V.applied_record(
        "highs", {}, {"linearized_unit_commitment": mode == "linearised"}, mode
    )
    for key, value in (
        ("reached_gap", gap),
        ("plan_method", method),
        ("plan_why", why),
    ):
        if value is not None:
            rec[key] = value
    n.meta[V.APPLIED_KEY] = rec
    return n


def _row(period=2027, status="ok", flagged=False, delta=0.0, t=None):
    extra = (
        {}
        if t is None
        else {"nh3": {"value": t, "unit": "t", "t": t, "above_tolerance": True}}
    )
    return {
        "period": period,
        "status": status,
        "flagged": flagged,
        "delta": delta,
        "extra_shortfall": extra,
    }


def _check(*rows, status="ok"):
    return {
        "status": status,
        "flagged": any(r["flagged"] for r in rows),
        "periods": list(rows),
    }


def test_real_starts_say_their_precision_in_percent_and_eur():
    got = P.summary(_plan(gap=8e-4), None)
    assert (got["state"], got["gap"], got["gap_eur"]) == (
        P.REAL,
        8e-4,
        pytest.approx(101200),
    )
    assert got["text"] == (
        "Process units are planned with real starts and stops. The plan costs at most 0.08 % "
        "(101,200 EUR) more than the best possible one."
    )
    assert P.report_notes(got, compared=True) == []


def test_an_unknown_precision_is_said_and_never_a_zero():
    got = P.summary(_plan(), None)
    assert got["gap"] is None and "is not known" in got["text"]


def test_sizes_from_the_relaxed_plan_are_said():
    assert (
        "Its first sizes come from"
        in P.summary(_plan(gap=1e-3, method=RS.RELAXED_SIZES), None)["text"]
    )


def test_a_flag_names_the_period_with_eur_and_tonnes_first():
    n = _plan("linearised", why="time_limit")
    got = P.summary(
        n, _check(_row(2027, flagged=True, delta=1.25e6, t=340.0), _row(2030))
    )
    assert got["state"] == P.FLAGGED and got["gap"] is None
    assert "within the time limit" in got["text"] and "is not known" in got["text"]
    assert (
        "In 2027, real starts and stops add 1.25 million EUR and 340 t less product"
        in got["text"]
    )
    assert "%" not in got["text"] and "2030" not in got["text"]
    assert P.report_notes(got, compared=True) == [got["text"], P.UNCHECKED_TABLES]
    assert P.report_notes(got, compared=False) == [got["text"]]


@pytest.mark.parametrize(
    "check",
    [
        None,
        {},
        _check(status="unverified"),
        _check(_row(status="unverified"), status="unverified"),
        {"status": "ok", "flagged": False, "periods": []},
        {"status": "ok", "flagged": None, "periods": [_row()]},
    ],
)
def test_a_check_that_did_not_run_never_reads_as_passed(check):
    got = P.summary(_plan("linearised"), check)
    assert got["state"] == P.NOT_VERIFIED and "was not checked" in got["text"]


def test_a_passed_check_and_a_plan_with_sample_weeks_only():
    got = P.summary(_plan("plain"), _check(_row()))
    assert got["state"] == P.PASSED and "in sample weeks only" in got["text"]


def test_a_flag_with_a_period_that_could_not_be_checked_says_both():
    check = _check(
        _row(flagged=True, delta=5e4),
        _row(2030, status="unverified"),
        status="unverified",
    )
    got = P.summary(_plan("linearised"), check)
    assert got["state"] == P.FLAGGED and got["text"].endswith(
        "Other periods could not be checked."
    )


def test_no_process_unit_leaves_the_report_as_it_was():
    n = _plan()
    n.links["eh_process"] = False
    assert P.summary(n, None) is None and P.report_notes(None, compared=True) == []


def test_the_islands_relaxed_plan_is_never_called_real_starts():
    n = _plan(gap=1e-4)
    n.meta[V.APPLIED_KEY]["linearized_unit_commitment"] = True
    got = P.summary(n, None)
    assert got["state"] == P.NOT_VERIFIED and "below their minimum load" in got["text"]


def test_a_gap_without_a_plan_cost_is_no_amount():
    got = P.summary(_plan(gap=1e-3, cost=None), None)
    assert got["gap_eur"] is None and "is not known" in got["text"]


@pytest.mark.parametrize(
    "why, words",
    [
        (None, "minimum load."),
        ("time_limit", "within the time limit. How much more"),
        ("numeric", "because no plan with real starts was found. How much more"),
    ],
)
def test_a_relaxed_plan_says_why(why, words):
    assert words in P.summary(_plan("linearised", why=why), None)["text"]


def test_a_check_that_broke_off_is_never_the_whole_story():
    flagged = _row(flagged=True, delta=2e6)
    relaxed = _plan("linearised")
    assert "Other periods" not in P.summary(relaxed, _check(flagged))["text"]
    assert (
        "Other periods could not be checked."
        in P.summary(relaxed, _check(flagged, status="error"))["text"]
    )


@pytest.mark.parametrize("delta", [None, 0.0, -5.0])
def test_a_flag_for_product_alone_names_no_eur(delta):
    got = P.summary(
        _plan("linearised"), _check(_row(flagged=True, delta=delta, t=120.0))
    )
    assert "real starts and stops add 120 t less product in" in got["text"]
