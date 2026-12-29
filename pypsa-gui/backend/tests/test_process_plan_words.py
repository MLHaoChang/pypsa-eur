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
    text = P.summary(_plan(gap=1e-3, method=RS.RELAXED_SIZES), None)["text"]
    assert "Its first sizes come from" in text and text.endswith(RS.BETTER_PLAN)


def test_a_plan_far_from_the_best_one_names_the_next_step():
    assert P.summary(_plan(gap=0.03), None)["text"].endswith(RS.BETTER_PLAN)
    assert RS.BETTER_PLAN not in P.summary(_plan(gap=0.02), None)["text"]


def test_a_site_no_plan_can_run_says_so_and_no_cost_of_it():
    n = _plan("linearised", why="infeasible")
    got = P.summary(n, None)
    assert got["state"] == P.NOT_VERIFIED and got["text"] == (
        "This plan lets process units run below their minimum load, because no plan with real starts exists for this "
        "site. So the site can't be run as planned. Check the minimum loads and the demand for the product."
    )
    flagged = P.summary(n, _check(_row(2027, flagged=True, delta=1.25e6, t=340.0)))
    assert "In 2027, real starts and stops add" in flagged["text"]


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
    text = P.summary(_plan("linearised", why=why), None)["text"]
    assert words in text and (RS.BETTER_PLAN in text) == (why == "time_limit")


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


def test_a_plan_over_a_whole_year_says_that_this_is_why(monkeypatch):
    monkeypatch.setattr(P.process_uc, "is_year_base", lambda n: True)
    text = P.summary(_plan("plain"), None)["text"]
    assert "minimum load, because it covers every hour of a year." in text


@pytest.mark.live_solve
def test_the_results_and_the_readiness_of_the_users_own_site_say_it(
    reset_backend, client, session_ctx
):
    """The Results page reads the sentence, and the readiness says before a study that its plans take long."""
    from tests.test_process_uc_solve_path import _run

    def said():
        got = client.get("/api/results/objective_decomposition").json()
        return got.get("process_plan", {})

    _run(_process_net())
    assert said()["warn"] is False and "real starts and stops" in said()["text"]
    _n, _result, state, _lines = _run(_process_net(), process_uc="relaxed")
    assert said()["warn"] and "It was not checked" in said()["text"]
    kept = session_ctx(client).solver_state
    kept["last_process_uc_check"] = state["last_process_uc_check"]
    assert said()["warn"] and "It was not checked" not in said()["text"]
    assert "below their minimum load" in said()["text"]
    plain = _process_net()
    plain.links["committable"] = False
    _run(plain)
    assert said() == {}


@pytest.mark.parametrize("process_uc, long", [("auto", True), ("relaxed", False)])
def test_the_readiness_of_a_study_says_when_its_plans_take_long(process_uc, long):
    from models.energy_hub import default_strong_grid_pack
    from services.adequacy.eh_readiness import eh_readiness
    from services.solver_service import SolverConfig

    got = eh_readiness(
        _process_net(),
        default_strong_grid_pack(),
        budget_solves=9,
        cfg=SolverConfig(process_uc=process_uc),
    )
    assert got.get("real_starts", False) is long


@pytest.mark.parametrize(
    "gap, warn", [(1e-4, False), (0.02, False), (0.021, True), (None, True)]
)
def test_a_real_starts_plan_far_from_the_best_one_is_a_warning(gap, warn):
    assert P.warns({"state": P.REAL, "gap": gap}) is warn
    assert P.warns({"state": P.PASSED, "gap": gap}) is True
