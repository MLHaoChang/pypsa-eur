"""The readers of what real starts store with a project take any value of an uploaded project without an error
(Security on #3416): a number too large for a float, infinity, text, a list, half a surrogate pair."""

import math

import pytest

from harness import solve_validity as V
from services.adequacy import process_plan
from services.results import starts_flags
from services.solver import real_starts as RS
from tests.test_process_uc_solve_path import _process_net

HALF = "\ud83d"
BAD = [
    10**400,
    -(10**400),
    float("inf"),
    float("nan"),
    1e308,
    "text",
    ["a"],
    HALF,
    {"a": 1},
    True,
    -0.1,
]


@pytest.mark.parametrize("value", BAD)
def test_a_damaged_gap_is_no_gap(value):
    assert V._is_gap(value) is False


@pytest.mark.parametrize("value", BAD)
def test_a_damaged_gap_in_the_options_that_were_asked_is_no_gap(value):
    assert V._gap_in("highs", {"mip_rel_gap": value}) is None


@pytest.mark.parametrize("value", [0, 0.0, 1e-4, 1, 1.0, 2.5, 1e6])
def test_a_gap_is_a_finite_share_of_the_cost(value):
    assert V._is_gap(value) is True


@pytest.mark.parametrize("value", BAD)
def test_a_damaged_gap_of_a_stored_option_leaves_the_ranking_open(value):
    """GK finance on 0823886e: a value that is there but is no gap is not a plan known to be exact."""
    a = {"cost_at_target_eur": 100.0, "reached_gap": value}
    b = {"cost_at_target_eur": 101.0}
    assert RS.too_close(a, b) is True
    assert RS.too_close(a | {"reached_gap": 0.05}, b) is True
    assert RS.too_close(a | {"reached_gap": None}, b) is False
    assert RS.too_close(b, {"cost_at_target_eur": 100.0}) is False


@pytest.mark.parametrize("cost, bound", [(0.0, -1.0), (math.nan, 0.0), (1.0, -math.inf)])  # fmt: skip
def test_the_record_keeps_no_gap_that_is_no_number(cost, bound):
    """SP20 on 0823886e: the record is written with the same check it is read with."""
    plan = RS.Plan("ok", "optimal", RS.REAL, "binary", {}, RS.Gap(cost, bound), None, "time_limit")  # fmt: skip
    rec = V.applied_record("highs", {"mip_rel_gap": 1e-4}, {}, "binary", plan)
    assert "reached_gap" not in rec and rec["plan_why"] == "time_limit"


def test_the_gap_the_solver_reached_is_read_before_the_one_that_was_asked():
    plan = RS.Plan("ok", "optimal", RS.REAL, "binary", {}, RS.Gap(100.0, 97.0), None, None)  # fmt: skip
    n = _process_net()
    n.meta[V.APPLIED_KEY] = V.applied_record("highs", {"mip_rel_gap": 1e-4}, {}, "binary", plan)  # fmt: skip
    assert V.applied_gap(n, None) == pytest.approx(0.03)
    n.meta[V.APPLIED_KEY].pop("reached_gap")
    assert V.applied_gap(n, None) == 1e-4


def test_the_gap_of_a_plan_is_the_one_reached_then_the_one_asked_and_not_known_for_a_stopped_plan():
    options = {"mip_rel_gap": 1e-4}
    n = _process_net()

    def stored(gap, why):
        plan = RS.Plan("ok", "optimal", RS.REAL, "binary", {}, gap, None, why)
        n.meta[V.APPLIED_KEY] = V.applied_record("highs", options, {}, "binary", plan)
        return n.meta[V.APPLIED_KEY]

    stored(RS.Gap(100.0, 97.0), None)
    assert RS.reached_gap(n) == pytest.approx(0.03)
    stored(RS.Gap(100.0, 97.0), "time_limit")
    assert RS.reached_gap(n) == pytest.approx(0.03)
    stored(None, None)
    assert RS.reached_gap(n) == 1e-4
    stored(None, "time_limit")
    assert RS.reached_gap(n) == RS.UNKNOWN_GAP
    stored(None, None)["options"] = {}
    assert RS.reached_gap(n) == RS.UNKNOWN_GAP


@pytest.mark.parametrize("damage", [{"reached_gap": "text"}, {"solver": 7}, {"options": "text"}])  # fmt: skip
def test_a_record_that_cannot_be_read_is_not_a_plan_known_to_be_exact(damage):
    """GK finance on 0823886e: a damaged gap reads as not known. Only a site with process units has such a gap."""
    plan = RS.Plan("ok", "optimal", RS.REAL, "binary", {}, None, None, None)
    n = _process_net()
    n.meta[V.APPLIED_KEY] = V.applied_record("highs", {"mip_rel_gap": 1e-4}, {}, "binary", plan) | damage  # fmt: skip
    assert RS.reached_gap(n) == RS.UNKNOWN_GAP
    n.links = n.links.assign(committable=False)
    assert RS.reached_gap(n) is None


def test_a_plan_stopped_more_than_its_cost_from_its_bound_keeps_its_gap():
    """GK finance on 0823886e: the gap is measured on the cost net of revenue, so it can pass 100 %."""
    gap = RS.Gap(1_000_000.0, -1_500_000.0)
    plan = RS.Plan("ok", "optimal", RS.REAL, "binary", {}, gap, None, "time_limit")
    options = {"mip_rel_gap": 1e-4, "time_limit": 3600.0}
    n = _process_net()
    n.meta[V.APPLIED_KEY] = V.applied_record("highs", options, {}, "binary", plan)
    n._objective = 1_000_000.0
    assert V.applied_record_of(n)["reached_gap"] == 2.5
    assert V.applied_gap(n, None) == 2.5
    assert (
        V.classify(n, None)["gap"] == 2.5
        and "gap of 2.5;" in V.classify(n, None)["disclosure"]
    )
    assert RS.gap_eur(n) == 2_500_000.0
    # Stopped, and no gap on the record: never the gap that was asked for.
    unknown = RS.Plan("ok", "optimal", RS.REAL, "binary", {}, None, None, "time_limit")
    n.meta[V.APPLIED_KEY] = V.applied_record("highs", options, {}, "binary", unknown)
    assert V.applied_gap(n, None) is None
    assert V.classify(n, None)["disclosure"].endswith("was not recorded.")
    finished = RS.Plan("ok", "optimal", RS.REAL, "binary", {}, None, None, None)
    n.meta[V.APPLIED_KEY] = V.applied_record("highs", options, {}, "binary", finished)
    assert V.applied_gap(n, None) == 1e-4


@pytest.mark.parametrize(
    "said", ["text", 7, {"a": 1}, HALF, None, [["a"]], [10**400], [HALF]]
)
def test_flags_that_are_no_list_of_flags_say_nothing_of_the_precision(said):
    assert starts_flags.reach(said) is None


@pytest.mark.parametrize("eur", ["text", "inf", "nan", "1e999", "", HALF, "[1]"])
def test_a_precision_that_is_no_finite_number_is_not_known(eur):
    assert starts_flags.reach([f"{starts_flags.PRECISION}:{eur}"]) is None
    assert starts_flags.reach([f"{starts_flags.PRECISION}:1200"]) == 1200.0


def _flagged(**row):
    return {
        "status": "ok",
        "flagged": True,
        "periods": [{"status": "ok", "flagged": True, **row}],
    }


_SHORT = {"above_tolerance": True, "value": 5.0, "unit": "t", "t": 5.0}
CHECKS = [
    "text",
    ["a"],
    7,
    {"periods": "text"},
    {"periods": {"a": 1}},
    {"periods": ["text"]},
    {"periods": [["a"]]},
    *[_flagged(delta=v) for v in (10**400, float("inf"), "text", ["a"], True)],
    *[
        _flagged(extra_shortfall=v)
        for v in ("text", ["a"], {"nh3": "text"}, {"nh3": ["a"]})
    ],
    *[
        _flagged(extra_shortfall={"nh3": _SHORT | {"t": v}})
        for v in (10**400, float("inf"), "text", ["a"])
    ],
    _flagged(
        extra_shortfall={"nh3": {"above_tolerance": True, "value": "text", "unit": "t"}}
    ),
    _flagged(
        extra_shortfall={"nh3": {"above_tolerance": True, "value": 1.0, "unit": HALF}}
    ),
    _flagged(
        extra_shortfall={HALF: {"above_tolerance": True, "value": 1.0, "unit": "t"}}
    ),
    _flagged(delta=5.0, period=HALF),
]


@pytest.mark.parametrize("check", CHECKS)
def test_a_damaged_check_counts_as_not_checked(check):
    plan = process_plan.summary(_process_net(), check)
    assert plan["state"] == process_plan.NOT_VERIFIED
    assert plan["text"].endswith("It was not checked against real starts and stops.")
    plan["text"].encode()


def test_a_readable_check_still_says_what_it_found():
    plan = process_plan.summary(
        _process_net(),
        _flagged(delta=5.0, period=2030, extra_shortfall={"nh3": _SHORT}),
    )
    assert (
        plan["state"] == process_plan.FLAGGED
        and "In 2030" in plan["text"]
        and "5 t less product" in plan["text"]
    )
