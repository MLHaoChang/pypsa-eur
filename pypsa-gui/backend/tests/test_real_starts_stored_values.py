"""The readers of what real starts store with a project take any value of an uploaded project without an error
(Security on #3416): a number too large for a float, infinity, text, a list, half a surrogate pair."""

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
    1.5,
]


@pytest.mark.parametrize("value", BAD)
def test_a_damaged_gap_is_no_gap(value):
    assert V._is_gap(value) is False


@pytest.mark.parametrize("value", [0, 0.0, 1e-4, 1, 1.0])
def test_a_gap_is_a_finite_share_of_the_cost(value):
    assert V._is_gap(value) is True


@pytest.mark.parametrize("value", BAD)
def test_a_damaged_gap_of_a_stored_option_decides_nothing(value):
    a = {"cost_at_target_eur": 100.0, "reached_gap": value}
    b = {"cost_at_target_eur": 100.5}
    assert RS.too_close(a, b) is False
    assert RS.too_close(a | {"reached_gap": 0.01}, b) is True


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
